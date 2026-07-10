# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.1 -- CmSlacParm.

Test System is the pytest process; the SUT is a full EVerest DC charger.
See conftest.py for the environment / probe / PLC-link fixtures.
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.slac_messages import Defs, CmSlacParmCnf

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
# Response time budget: TT_match_response (200 ms) plus a generous SIL margin
# (MQTT round trips + python), per the "-3 timer + small margin" guidance.
SIL_TIMING_MARGIN_S = 0.8
TT_MATCH_RESPONSE_S = Defs.TT_MATCH_RESPONSE_MS / 1000.0

# Dwell the SUT's configured SLAC-init timeout (pics.SUT_TT_EVSE_SLAC_INIT_MS,
# 20 s, matching slac_init_timeout_ms in config-test-conformance-dc.yaml) plus a
# small margin, so the SECC has definitely abandoned SLAC before the REQ is sent
# (CmSlacParm_004/005/006). Kept tight -- these are already long tests.
SLAC_INIT_DWELL_S = pics.SUT_TT_EVSE_SLAC_INIT_MS / 1000.0 + 2.0


def _assert_valid_parm_cnf(cnf, ev_mac, run_id):
    assert cnf is not None, "no CM_SLAC_PARM.CNF received"
    assert cnf.run_id == run_id, \
        f"run_id mismatch: cnf={cnf.run_id.hex()} req={run_id.hex()}"
    assert cnf.application_type == Defs.COMMON_APPLICATION_TYPE
    assert cnf.security_type == Defs.COMMON_SECURITY_TYPE
    assert cnf.m_sound_target == Defs.BROADCAST_MAC, \
        f"m_sound_target must be broadcast, got {cnf.m_sound_target.hex()}"
    assert cnf.num_sounds == Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS
    assert cnf.timeout == Defs.CM_SLAC_PARM_CNF_TIMEOUT
    assert cnf.resp_type == Defs.CM_SLAC_PARM_CNF_RESP_TYPE
    assert cnf.forwarding_sta == ev_mac, \
        f"forwarding_sta must be EV MAC, got {cnf.forwarding_sta.hex()}"


async def _run_cm_slac_parm(ev, cp_state):
    await ev.plug_in(cp_state=cp_state)
    cnf, latency = await ev.slac_parm(run_id=RUN_ID,
                                      timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    _assert_valid_parm_cnf(cnf, ev.mac, RUN_ID)
    assert latency <= TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S, \
        f"CM_SLAC_PARM.CNF latency {latency:.3f}s exceeds TT_match_response budget"
    # The SECC must have entered the SLAC MATCHING state.
    await ev.wait_for_slac_state("MATCHING", timeout_s=2.0)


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
    additional valid parameters is sent by the SUT.
    """
    await _run_cm_slac_parm(conformance_ev, cp_state="C")


async def test_tc_secc_cmn_vtb_cm_slac_parm_003(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_003.

    Test objective: as _001 but Test System indicates the initial CP State D
    transition independent of duty cycle before sending CM_SLAC_PARM.REQ, and
    checks the CM_SLAC_PARM.CNF with the current runID, EV MAC and all
    additional valid parameters is sent by the SUT.
    """
    await _run_cm_slac_parm(conformance_ev, cp_state="D")


async def _run_slac_init_timeout_tc(ev, invalid_overrides=None):
    """Shared body for CmSlacParm_004/005/006: plug in (CP B), optionally emit
    one additional CM_SLAC_PARM.REQ with an invalid header field before the
    SLAC-init timeout is triggered, dwell until the SUT's TT_EVSE_SLAC_init
    timer has expired, then send a valid CM_SLAC_PARM.REQ and assert that NO
    CM_SLAC_PARM.CNF is returned within TT_match_response."""
    await ev.plug_in(cp_state="B")
    if invalid_overrides is not None:
        # Additional CM_SLAC_PARM.REQ with an invalid header field, sent before
        # the SLAC-init timeout is triggered (per the Annex _002 TB "true" arg).
        await ev.slac_parm(run_id=RUN_ID, wait=False, **invalid_overrides)
    # Dwell until the SUT's TT_EVSE_SLAC_init timer has expired (SLAC abandoned).
    await asyncio.sleep(SLAC_INIT_DWELL_S)
    # The (valid) CM_SLAC_PARM.REQ must now go unanswered.
    await ev.slac_parm(run_id=RUN_ID, wait=False)
    assert await asyncio.to_thread(
        ev.link.expect_none, CmSlacParmCnf.MMTYPE,
        TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S), \
        "unexpected CM_SLAC_PARM.CNF after the SLAC-init timeout expired"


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
    await ev.plug_in(cp_state="B")
    # Go back to CP State A (disconnect); the session must be torn down.
    await ev.set_cp_state("A")
    await asyncio.sleep(0.3)
    await ev.slac_parm(run_id=RUN_ID, wait=False)
    assert await asyncio.to_thread(
        ev.link.expect_none, CmSlacParmCnf.MMTYPE,
        TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S), \
        "unexpected CM_SLAC_PARM.CNF after CP State A"


# ---------------------------------------------------------------------------
# CmSlacParm_008/009: the "sleep after plug-out / wake on plug-in" variants.
# They require the SUT to implement par_SECC_waitForPlugin (sleep in CP A then
# wake on plug-in), which this SUT/rig does not (SUT_PICS["wait_for_plugin"] is
# False), so they are NOT APPLICABLE. The runtime skip_unless() gate keeps them
# as proper NOT RUN rows in the conformance report (no EVerest boot: they do not
# request the conformance_ev fixture).
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_cm_slac_parm_008():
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
    pics.skip_unless("wait_for_plugin", True)


async def test_tc_secc_cmn_vtb_cm_slac_parm_009():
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
    pics.skip_unless("wait_for_plugin", True)


# ---------------------------------------------------------------------------
# §8.3.1.2 AC-specific CmSlacParm test cases.
# These require an AC HLC SUT config (this suite runs DC,
# config-test-conformance-dc.yaml, so SUT_PICS["charging_mode"] == "DC") plus
# SUT-side observables the rig does not expose (CP E/F transition detection,
# nominal/5 %/100 % duty detection, EIM authorization hooks, fallback-sequence
# counting, oscillator-shutdown detection). They are therefore NOT APPLICABLE
# here. The runtime skip_unless("charging_mode", "AC") gate keeps them as proper
# NOT RUN rows (no EVerest boot: they do not request conformance_ev).
# NOTE: these become implementable once an AC HLC SUT config and the AC CP-E/F /
# duty-detection observables are added to the rig.
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_cm_slac_parm_001():
    """TC_SECC_AC_VTB_CmSlacParm_001.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B, waits for 5 % duty cycle and executes successful EIM
    process. Test System then checks that a nominal duty cycle can be detected
    after SUT changes CP State to E or F for T_step_EF. Furthermore a successful
    SLAC matching process shall be performed afterwards.
    """
    pics.skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_cm_slac_parm_002():
    """TC_SECC_AC_VTB_CmSlacParm_002.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B transition and waits for 5 % duty cycle fallback if the
    TT_EVSE_SLAC_init timer has expired and no CM_SLAC_PARM.REQ messages was
    sent before. Test System then counts the number of fallback sequences. Test
    System then checks that a 5 % duty cycle can be detected after SUT changes
    CP State to E or F for T_step_EF and whether this sequence is limited to 2
    retries by the SUT. When the repetition limit is reached, the Test System
    checks if the SUT is initiating a oscillator shutdown.
    """
    pics.skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_cm_slac_parm_003():
    """TC_SECC_AC_VTB_CmSlacParm_003.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B waits for 100 % duty cycle and executes successful EIM
    process. Test System then checks that a nominal duty cycle can be detected
    after SUT changes CP State to E or F for T_step_EF. Furthermore a successful
    SLAC matching process shall be performed afterwards.
    """
    pics.skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_cm_slac_parm_004():
    """TC_SECC_AC_VTB_CmSlacParm_004.

    Test objective: Test System executes successful EIM process before plug-in,
    the GoodCase procedure and indicates the initial CP State B. Test System
    then checks that a nominal duty cycle can be detected. Furthermore a
    successful SLAC matching process shall be performed afterwards.
    """
    pics.skip_unless("charging_mode", "AC")
