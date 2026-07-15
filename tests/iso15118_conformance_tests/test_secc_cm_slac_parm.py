# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.1 -- CmSlacParm (CMN 001-009).

Test System is the pytest process; the SUT is a full EVerest DC charger.
See conftest.py for the environment / probe / PLC-link fixtures.

Timing policy (ISO 15118-5 Annex A): acceptance and negative windows are the
ISO 15118-3 timer values plus ONLY par_CMN_Transmission_Delay (0.25 s) -- the
single latency allowance the ATS itself folds on top of the -3 timers. No
additional SIL margin is applied anywhere, and nothing is subtracted from
minimum bounds. CNF response acceptance follows the ATS retry procedure
(ev.slac_parm(): per-attempt TT_match_response + 0.25 s window,
C_EV_match_retry = 2 retransmissions, exhaustion = "matching FAILED") and the
readiness bound after plug-in is TT_matching_repetition = 10 s
(ev.slac_parm_until_ready()); there is no white-box gating on the SUT's
MQTT-published SLAC state in any TC.

Negative observation windows are watched with link.expect_silence(), which
mirrors the Annex E catch-all alt branch ("Invalid message type or content
was received."): ANY ISO 15118-3 A.9-set frame during the window fails the
TC; vendor MMEs / non-A.9 traffic are ignored, exactly like the ATS's
pt_SLAC_Port scoping.
"""

import asyncio
import time

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.slac_messages import Defs

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.xdist_group(name="iso15118_5_slac_conformance"),
    pytest.mark.everest_core_config("config-test-conformance-dc.yaml"),
    pytest.mark.probe_module(connections={
        "ev_bsp": [Requirement("ev_bsp", "main")],
        "slac": [Requirement("slac", "main")],
        "evse_manager": [Requirement("connector_1", "evse")],
    }),
]

RUN_ID = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88])

# TT_match_response (200 ms) + par_CMN_Transmission_Delay (0.25 s): the exact
# ATS per-attempt window, used both as the acceptance window of a single REQ
# attempt and as the negative silence window after a REQ that must not be
# answered (f_SECC_CMN_TB_VTB_CmSlacParm_002/_003 pass on the
# tc_TT_match_response timeout; watching the extra 0.25 s is strict-side on a
# negative window).
RESPONSE_WINDOW_S = (Defs.TT_MATCH_RESPONSE_MS
                     + Defs.TRANSMISSION_DELAY_MS) / 1000.0

# par_T_conn_max_comm (ISO 15118-5 Annex A): the bound within which the SUT
# must be ready for communication after wakeup by plug-in (CmSlacParm_008)
# resp. signal the 5 % duty cycle (CmSlacParm_009).
T_CONN_MAX_COMM_S = 8.0

# CmSlacParm_004/005/006 dwell: the ATS waits par_TT_EVSE_SLAC_init_max
# (50 s) before sending the valid REQ. This rig pins the SUT's timer to the
# ISO 15118-3 minimum (slac_init_timeout_ms = 20000 in
# config-test-conformance-dc.yaml, mirrored by pics.SUT_TT_EVSE_SLAC_INIT_MS),
# so dwelling that pinned value + 2 s guarantees the timer has expired.
# Strict-side deviation: it cannot hide a violation (the SUT timer HAS
# expired when the valid REQ is sent); it could only false-fail a SUT with a
# longer (but still <= 50 s) timer, which this configuration excludes.
SLAC_INIT_DWELL_S = pics.SUT_TT_EVSE_SLAC_INIT_MS / 1000.0 + 2.0

# CmSlacParm_008/009 sleep phase: the ATS dwells par_SECC_waitForPlugin
# (Annex A default 600 s -- a "non-standardised" ATS module parameter) in CP
# State A so that the SUT enters its sleep mode before the wakeup-by-plug-in.
# Its purpose is to outlast the SUT's sleep-entry time; the exact value is
# rig-tunable. This SUT (EVerest EvseManager/EvseSlac) has no sleep mode -- a
# re-plug is a normal CP State B entry -- so the dwell is shortened to a
# value that comfortably outlasts any SUT-internal unplug/reset handling.
# Accepted rig deviation: the "SUT asleep" precondition cannot be established
# on a SUT without a sleep mode; the wakeup-by-plug-in behavior (readiness /
# 5 % duty within par_T_conn_max_comm) is still asserted exactly.
WAIT_FOR_PLUGIN_DWELL_S = 5.0


def _assert_valid_parm_cnf(ev, cnf, ev_mac, run_id):
    assert cnf is not None, "no CM_SLAC_PARM.CNF received"
    assert cnf.run_id == run_id, \
        f"run_id mismatch: cnf={cnf.run_id.hex()} req={run_id.hex()}"
    assert cnf.application_type == Defs.COMMON_APPLICATION_TYPE
    assert cnf.security_type == Defs.COMMON_SECURITY_TYPE
    assert cnf.m_sound_target == Defs.BROADCAST_MAC, \
        f"m_sound_target must be broadcast, got {cnf.m_sound_target.hex()}"
    # Record the numeric CM_SLAC_PARM.CNF fields checked against their exact
    # ISO 15118-3 values so they land in the report measurement table.
    ev.record_value("CM_SLAC_PARM.CNF num_sounds", cnf.num_sounds, "",
                    expected=Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS)
    assert cnf.num_sounds == Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS
    ev.record_value("CM_SLAC_PARM.CNF timeout", cnf.timeout, "",
                    expected=Defs.CM_SLAC_PARM_CNF_TIMEOUT)
    assert cnf.timeout == Defs.CM_SLAC_PARM_CNF_TIMEOUT
    ev.record_value("CM_SLAC_PARM.CNF resp_type", cnf.resp_type, "",
                    expected=Defs.CM_SLAC_PARM_CNF_RESP_TYPE)
    assert cnf.resp_type == Defs.CM_SLAC_PARM_CNF_RESP_TYPE
    assert cnf.forwarding_sta == ev_mac, \
        f"forwarding_sta must be EV MAC, got {cnf.forwarding_sta.hex()}"


async def _state_b_precondition(ev, cp_state="B"):
    """f_SECC_CMN_PR_StateB_001: enable the EV BSP and apply the initial CP
    state as the FIRST plug-in transition. Annex C sets ``vc_state`` before
    invoking the precondition, so for CmSlacParm_002/_003 the plug-in
    transition is A->C resp. A->D directly -- never B first. The SECC's 5 %
    duty cycle is then confirmed as part of the DC precondition; any failure
    here maps to INCONCLUSIVE (the ATS invokes precondition functions with
    the `inconc` verdict), never PASS or FAIL. No white-box gating on the
    SUT's internal SLAC state."""
    with ev.precondition(f"f_SECC_CMN_PR_StateB_001 (CP {cp_state} + 5% "
                         f"duty)"):
        await ev.probe.call_command(ev._ev_bsp, "enable", {"value": True})
        await ev.set_cp_state(cp_state)
        # Precondition-phase readiness absorbs SUT boot; it is not a
        # conformance verdict (timeout => INCONCLUSIVE, not FAIL).
        await ev.wait_for_duty(5.0, timeout_s=30.0)


async def _run_cm_slac_parm(ev, cp_state):
    """Shared body for CmSlacParm_001/002/003: StateB precondition with the
    given initial CP state, then f_SECC_CMN_TB_VTB_CmSlacParm_001 -- REQ
    attempts per the ATS retry procedure until a template-matching CNF
    arrives, bounded by TT_matching_repetition (10 s + 0.25 s). Per-attempt
    latency (TT_match_response + 0.25 s) is enforced inside slac_parm()."""
    await _state_b_precondition(ev, cp_state)
    cnf, _latency = await ev.slac_parm_until_ready(run_id=RUN_ID)
    _assert_valid_parm_cnf(ev, cnf, ev.mac, RUN_ID)


async def test_tc_secc_cmn_vtb_cm_slac_parm_001(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_001.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B transition independent of duty cycle. Test System then
    sends a CM_SLAC_PARM.REQ message with a valid runID and all additional
    valid parameters and waits for the CM_SLAC_PARM.CNF message. Test System
    then checks that a CM_SLAC_PARM.CNF message with the current runID, EV MAC
    and all additional valid parameters is sent by the SUT.
    """
    await _run_cm_slac_parm(conformance_ev, cp_state="B")


async def test_tc_secc_cmn_vtb_cm_slac_parm_002(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_002.

    Test objective: as _001 but Test System indicates the initial CP State C
    transition independent of duty cycle before sending CM_SLAC_PARM.REQ, and
    checks the CM_SLAC_PARM.CNF with the current runID, EV MAC and all
    additional valid parameters is sent by the SUT. Annex C sets vc_state := C
    before the StateB precondition: the plug-in transition is A->C directly.
    """
    await _run_cm_slac_parm(conformance_ev, cp_state="C")


async def test_tc_secc_cmn_vtb_cm_slac_parm_003(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_003.

    Test objective: as _001 but Test System indicates the initial CP State D
    transition independent of duty cycle before sending CM_SLAC_PARM.REQ, and
    checks the CM_SLAC_PARM.CNF with the current runID, EV MAC and all
    additional valid parameters is sent by the SUT. Annex C sets vc_state := D
    before the StateB precondition: the plug-in transition is A->D directly.
    """
    await _run_cm_slac_parm(conformance_ev, cp_state="D")


async def _run_slac_init_timeout_tc(ev, invalid_overrides=None):
    """Shared body for CmSlacParm_004/005/006, mirroring
    f_SECC_CMN_TB_VTB_CmSlacParm_002: the ATS starts tc_TT_EVSE_SLAC_init and
    (for _005/_006) immediately sends the additional CM_SLAC_PARM.REQ with an
    invalid header field; it then fails on a CNF answering that REQ AND on any
    other A.9-set frame across the whole init window (catch-all branch), waits
    out the timer, sends the valid CM_SLAC_PARM.REQ and passes only on the
    tc_TT_match_response timeout (again failing on ANY frame in that window).
    """
    await _state_b_precondition(ev, "B")
    if invalid_overrides is not None:
        # The invalid REQ is sent at the START of the init window (the ATS
        # sends it right after starting tc_TT_EVSE_SLAC_init) with the same
        # runID the later valid REQ uses (vc_RunID is drawn once).
        await ev.slac_parm(run_id=RUN_ID, wait=False, **invalid_overrides)
    # Actively watched dwell across the entire init window: the Annex E alt
    # fails on ANY A.9-set frame ("Invalid CM_SLAC_PARM.REQ message was not
    # ignored." / "Invalid message type or content was received."), not only
    # on a CNF. No blind sleeping.
    await asyncio.to_thread(ev.link.expect_silence, SLAC_INIT_DWELL_S)
    # After the timer expiry the valid CM_SLAC_PARM.REQ must go unanswered:
    # silence (any A.9-set frame fails) for TT_match_response + 0.25 s.
    await ev.slac_parm(run_id=RUN_ID, wait=False)
    await asyncio.to_thread(ev.link.expect_silence, RESPONSE_WINDOW_S)


async def test_tc_secc_cmn_vtb_cm_slac_parm_004(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_004.

    Test objective: Test System executes GoodCase procedure and indicates the
    initial CP State B transition. Test System then waits until the
    TT_EVSE_SLAC_init timer (maximum value) has expired before sending the
    CM_SLAC_PARM.REQ message with a valid runID and all additional valid
    parameters. Test System then checks that no CM_SLAC_PARM.CNF message is sent
    by the SUT until the TT_match_response timer has expired.
    """
    await _run_slac_init_timeout_tc(conformance_ev)


async def test_tc_secc_cmn_vtb_cm_slac_parm_005(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_005.

    Test objective: Test System executes GoodCase procedure and indicates the
    initial CP State B transition. Test System then waits until the
    TT_EVSE_SLAC_init timer (maximum value) has expired before sending the
    CM_SLAC_PARM.REQ message with a valid runID and all additional valid
    parameters. Furthermore an additional CM_SLAC_PARM.REQ message with an
    invalid 'applicationType' equals to 'FF'H was sent before timeout was
    triggered. Test System then checks that no CM_SLAC_PARM.CNF message is sent
    by the SUT until the TT_match_response timer has expired.
    """
    # m_CMN_CMN_SlacPayloadHeaderInvalid_001: applicationType 'FF'H,
    # securityType '00'H.
    await _run_slac_init_timeout_tc(conformance_ev,
                                    invalid_overrides={"application_type": 0xFF})


async def test_tc_secc_cmn_vtb_cm_slac_parm_006(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_006.

    Test objective: Test System executes GoodCase procedure and indicates the
    initial CP State B transition. Test System then waits until the
    TT_EVSE_SLAC_init timer (maximum value) has expired before sending the
    CM_SLAC_PARM.REQ message with a valid runID and all additional valid
    parameters. Furthermore an additional CM_SLAC_PARM.REQ message with an
    invalid 'securityType' equals to 'FF'H was sent before timeout was
    triggered. Test System then checks that no CM_SLAC_PARM.CNF message is sent
    by the SUT until the TT_match_response timer has expired.
    """
    # m_CMN_CMN_SlacPayloadHeaderInvalid_002: applicationType '00'H,
    # securityType 'FF'H.
    await _run_slac_init_timeout_tc(conformance_ev,
                                    invalid_overrides={"security_type": 0xFF})


async def test_tc_secc_cmn_vtb_cm_slac_parm_007(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_007.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B transition, CP State A again and sends a CM_SLAC_PARM.REQ
    message with a valid runID and all additional valid parameters. Test System
    then checks that no CM_SLAC_PARM.CNF message is sent by the SUT until the
    TT_match_response timer has expired.
    """
    ev = conformance_ev
    await _state_b_precondition(ev, "B")
    # f_SECC_CMN_TB_VTB_CmSlacParm_003: sleep(1.0) in State B, then CP State A
    # and the REQ IMMEDIATELY afterwards -- the A-to-REQ race is the point of
    # the TC. No settle delay, no drain between CP A and the REQ.
    await asyncio.sleep(1.0)
    await ev.set_cp_state("A")
    await ev.slac_parm(run_id=RUN_ID, wait=False)
    # Pass only on TT_match_response expiry; any A.9-set frame in the window
    # (a CNF, or anything else -- catch-all branch) fails.
    await asyncio.to_thread(ev.link.expect_silence, RESPONSE_WINDOW_S)


# ---------------------------------------------------------------------------
# CmSlacParm_008/009: the "sleep after plug-out / wake on plug-in" variants.
# Annex B executes both unconditionally (`if (true)`). The Annex C test cases
# set vc_sleepAfterPlugOut := true, which makes the SetProximityPilot
# precondition dwell par_SECC_waitForPlugin (600 s) unplugged before the CP
# State B plug-in; see WAIT_FOR_PLUGIN_DWELL_S above for the documented rig
# deviation (this SUT has no sleep mode). The wakeup behaviors themselves are
# implemented exactly: _008 = f_SECC_CMN_TB_VTB_CmSlacParm_004 (REQ probe loop
# for as long as par_T_conn_max_comm runs, valid CNF required within the 8 s
# bound); _009 = f_SECC_CMN_TB_VTB_CmSlacParm_005 (5 % duty confirmed within
# par_T_conn_max_comm with a FAIL verdict, then exactly ONE REQ answered
# within TT_match_response).
# ---------------------------------------------------------------------------
async def _wait_for_plugin_precondition(ev):
    """Precondition for CmSlacParm_008/009: idle unplugged (CP State A) for
    the par_SECC_waitForPlugin stand-in dwell, then plug in (CP State B) --
    WITHOUT any white-box readiness or duty gating: the post-plug-in bounds
    are the behavior under test."""
    with ev.precondition("vc_sleepAfterPlugOut dwell + CP State B plug-in"):
        await ev.probe.call_command(ev._ev_bsp, "enable", {"value": True})
        await ev.set_cp_state("A")
        await asyncio.sleep(WAIT_FOR_PLUGIN_DWELL_S)
        await ev.set_cp_state("B")


async def test_tc_secc_cmn_vtb_cm_slac_parm_008(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_008.

    Test objective: Test System executes GoodCase procedure and stays for
    'par_SECC_waitForPlugin' in CP State A (SUT goes to sleep after time period
    in CP State A). After 'par_SECC_waitForPlugin' Test System indicates the
    initial CP State B transition, sends CM_SLAC_PARM.REQ messages with a valid
    runID and all additional valid parameters and waits for the CM_SLAC_PARM.CNF
    message as long as 'par_T_conn_max_comm' is running. Test System then checks
    that a CM_SLAC_PARM.CNF message with the current runID, EV MAC and all
    additional valid parameters is sent by the SUT after wakeup by plug-in.
    """
    ev = conformance_ev
    await _wait_for_plugin_precondition(ev)
    # f_SECC_CMN_TB_VTB_CmSlacParm_004: tc_T_conn_max_comm starts at plug-in;
    # CM_SLAC_PARM.REQ is sent every TT_match_response(+0.25 s) for as long
    # as the 8 s bound runs. tc_T_conn_max_comm.timeout => FAIL ("The SUT was
    # not ready for communication within 'T_conn_max_comm' after wakeup by
    # plug-in").
    t_start = time.monotonic()
    t_end = t_start + T_CONN_MAX_COMM_S
    cnf = None
    while cnf is None:
        if time.monotonic() >= t_end:
            pytest.fail(
                f"par_T_conn_max_comm ({T_CONN_MAX_COMM_S:.1f}s) expired: "
                f"the SUT was not ready for communication (no valid "
                f"CM_SLAC_PARM.CNF) after wakeup by plug-in")
        try:
            cnf, _latency = await ev.slac_parm(run_id=RUN_ID, retries=0)
        except TimeoutError:
            continue
    ev.record_measurement("readiness after wakeup by plug-in",
                          time.monotonic() - t_start, "T_conn_max_comm")
    _assert_valid_parm_cnf(ev, cnf, ev.mac, RUN_ID)


async def test_tc_secc_cmn_vtb_cm_slac_parm_009(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_009.

    Test objective: Test System executes GoodCase procedure and stays for
    'par_SECC_waitForPlugin' in CP State A (SUT goes to sleep after time period
    in CP State A). After 'par_SECC_waitForPlugin' Test System indicates the
    initial CP State B transition and waits for a 5 % duty cycle as long as
    'par_T_conn_max_comm' is running. After duty cycle detection Test System
    sends one CM_SLAC_PARM.REQ message with a valid runID and all additional
    valid parameters and waits for the CM_SLAC_PARM.CNF message. Test System
    then checks that a CM_SLAC_PARM.CNF message with the current runID, EV MAC
    and all additional valid parameters is sent by the SUT after wakeup by
    plug-in.
    """
    ev = conformance_ev
    await _wait_for_plugin_precondition(ev)
    # f_SECC_CMN_TB_VTB_CmSlacParm_005: f_SECC_confirmDutyCycle(...,
    # par_T_conn_max_comm, fail) -- the 5 % duty within 8 s is a hard FAIL
    # bound of the behavior phase, not a precondition.
    t_start = time.monotonic()
    try:
        await ev.wait_for_duty(5.0, timeout_s=T_CONN_MAX_COMM_S)
    except TimeoutError:
        pytest.fail(
            f"no 5% duty cycle detected within par_T_conn_max_comm "
            f"({T_CONN_MAX_COMM_S:.1f}s) after wakeup by plug-in")
    ev.record_measurement("5% duty after wakeup by plug-in",
                          time.monotonic() - t_start, "T_conn_max_comm")
    # Exactly ONE CM_SLAC_PARM.REQ (the ATS function sends a single REQ and
    # fails on tc_TT_match_response timeout -- no retries): retries=0.
    cnf, _latency = await ev.slac_parm(run_id=RUN_ID, retries=0)
    _assert_valid_parm_cnf(ev, cnf, ev.mac, RUN_ID)


# ---------------------------------------------------------------------------
# §8.3.1.2 AC-specific CmSlacParm test cases (TC_SECC_AC_VTB_CmSlacParm_001..004)
# live in test_secc_ac_cm_slac_parm.py, which runs against the AC SUT config
# (config-test-conformance-ac.yaml). They are intentionally NOT stubbed here so
# each TC row appears exactly once in the conformance report.
# ---------------------------------------------------------------------------
