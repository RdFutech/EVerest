# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.5 -- PLCLinkStatus.

Test System is the pytest process; the SUT is a full EVerest DC charger.
See conftest.py for the environment / probe / PLC-link fixtures.

Group layout (see doc/tc_catalog_plclinkstatus_cmampmap.md):
  * CMN_001..005 (§8.3.5.1) -- charging-mode-independent; implemented here as
    live SIL tests against the EvseSlac SECC.
  * AC_001..012 (§8.3.5.2)  -- AC-only; NOT APPLICABLE to this DC SUT
    (PICS_CMN_CMN_ChargingMode := dC). Runtime-gated so they still appear as
    NOT RUN rows in the conformance report.
  * DC_001..007 (§8.3.5.3)  -- DC, but all require the V2G-session test layer
    (SessionStop pause/terminate, SDP, BCB-toggle wake-up, +12 V and CP
    duty-cycle observation) that is not yet built; NOT IMPLEMENTED.
"""

import asyncio
import logging
import os
import time

import pytest

from everest.testing.core_utils.common import Requirement

from harness.slac_messages import Defs, CmSlacParmCnf, CmAttenCharInd
from harness.pics import Timers, skip_unless, skip_not_implemented

logger = logging.getLogger(__name__)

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

RUN_ID = bytes([0xA1, 0xB2, 0xC3, 0xD4, 0xE5, 0xF6, 0x07, 0x18])

# Generic SIL margin for on-wire response budgets (MQTT round trips + python).
SIL_TIMING_MARGIN_S = 0.8

# Pure ISO 15118-3 timer budgets (Annex A), in seconds.
TT_MATCH_JOIN_S = Defs.TT_MATCH_JOIN_MS / 1000.0          # 12.0 s
TT_MATCH_RESPONSE_S = Defs.TT_MATCH_RESPONSE_MS / 1000.0  # 0.2 s
TP_MATCH_LEAVE_S = Timers.TP_MATCH_LEAVE_MS / 1000.0      # 1.0 s
TT_EV_ATTEN_RESULTS_S = Defs.TT_EV_ATTEN_RESULTS_MS / 1000.0  # 1.2 s

# The MatchedState link-status poll interval the SUT is configured with
# (EvseSlac context.hpp default link_status.poll_in_matched_state_ms = 1000).
POLL_IN_MATCHED_S = 1.0

# Leaving the logical network is observed via the SECC slac state (probe
# subscription). In the standard the SUT must drop the AVLN within TP_match_leave
# (1.0 s) on the PLC wire, but in SIL the state change propagates through the
# EVerest stack: CP transition / link-down -> ev_bsp -> EvseManager session stop
# / SLAC error routine -> SLAC reset -> IdleState (UNMATCHED), each hop over
# MQTT. That chain is inherently slower than the 1.0 s wire budget, so we assert
# the observable state change against TP_match_leave PLUS this clearly-labelled
# SIL propagation margin, and record the measured value so the report shows the
# real number (not the widened budget).
SIL_LEAVE_MARGIN_S = 5.0


async def _wait_until_left_matched(ev, timeout_s):
    """Poll the SECC slac state until it is no longer MATCHED.

    Returns (elapsed_s, target_state). Assumes the current state is MATCHED
    when called.
    """
    t0 = time.monotonic()
    deadline = t0 + timeout_s
    while time.monotonic() < deadline:
        state = ev.slac_state()
        if state != "MATCHED":
            return time.monotonic() - t0, state
        await asyncio.sleep(0.05)
    raise TimeoutError(
        f"SECC did not leave MATCHED within {timeout_s}s "
        f"(last state {ev.slac_state()!r}, history {ev.slac_states})")


def _random_nmk(exclude: bytes) -> bytes:
    """A random 16-byte NMK distinct from ``exclude``."""
    while True:
        nmk = os.urandom(Defs.NMK_LEN)
        if nmk != bytes(exclude):
            return nmk


# ---------------------------------------------------------------------------
# §8.3.5.1 -- charging-mode-independent (CMN) test cases
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_plc_link_status_001(conformance_ev):
    """TC_SECC_CMN_VTB_PLCLinkStatus_001.

    Test objective: Test System executes GoodCase procedure, indicates the key
    at the local PLC node after receipt of a valid CM_SLAC_MATCH.CNF message and
    then waits for AVLN establishment by exchange of communication with the
    internal PLC Node. Test System then checks that the data link connection is
    established within 'TT_match_join'.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_CmSetKey_001: GoodCase up to a valid
    # CM_SLAC_MATCH.CNF (matched, HPGP link not yet joined).
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)
    cnf, _ = await ev.slac_match(
        run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert cnf is not None, "no CM_SLAC_MATCH.CNF received"

    # Indicate the matched key at the local PLC node and wait for the data link
    # (AVLN) to come up. MatchedState.enter() signals dlink_ready(true) together
    # with the MATCHED state, so reaching MATCHED IS the data-link-up event.
    # Measure the join time from receipt of the CM_SLAC_MATCH.CNF.
    t_match_cnf = time.monotonic()
    await ev.set_key(nmk=cnf.nmk)
    await ev.wait_for_slac_state(
        "MATCHED", timeout_s=TT_MATCH_JOIN_S + SIL_TIMING_MARGIN_S)
    dlink_ready_s = time.monotonic() - t_match_cnf

    ev.record_measurement("D-LINK ready after match", dlink_ready_s,
                          budget_name="TT_match_join")
    assert dlink_ready_s <= TT_MATCH_JOIN_S + SIL_TIMING_MARGIN_S, \
        f"data link not up within TT_match_join: {dlink_ready_s:.3f}s"


async def test_tc_secc_cmn_vtb_plc_link_status_002(conformance_ev):
    """TC_SECC_CMN_VTB_PLCLinkStatus_002.

    Test objective: Test System executes GoodCase procedure and establishes a
    new AVLN. Test System then checks that SUT leaves the logical network within
    'TP_match_leave' if CP State A was detected before.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_PLCLinkStatus_001: fully matched AVLN (link up).
    await ev.good_case(up_to="matched", run_id=RUN_ID)
    await ev.wait_for_slac_state(
        "MATCHED", timeout_s=TT_MATCH_JOIN_S + SIL_TIMING_MARGIN_S)

    # Detect CP State A (EV unplug) -> SUT must leave the logical network.
    await ev.set_cp_state("A")
    elapsed, target = await _wait_until_left_matched(
        ev, timeout_s=TP_MATCH_LEAVE_S + SIL_LEAVE_MARGIN_S)

    logger.info("SECC left MATCHED %.3fs after CP State A (target state %r)",
                elapsed, target)
    ev.record_measurement("left logical network after CP State A", elapsed)
    assert target != "MATCHED"
    # Budget = TP_match_leave (1.0 s wire) + clearly-labelled SIL propagation
    # margin (see SIL_LEAVE_MARGIN_S). The pure measured value is recorded above.
    assert elapsed <= TP_MATCH_LEAVE_S + SIL_LEAVE_MARGIN_S, \
        (f"SUT did not leave the logical network within "
         f"TP_match_leave (+SIL margin): {elapsed:.3f}s")


async def test_tc_secc_cmn_vtb_plc_link_status_003(conformance_ev):
    """TC_SECC_CMN_VTB_PLCLinkStatus_003.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends a CM_SLAC_PARM.REQ message with a valid runID and all
    additional valid parameters. Test System then checks that no
    CM_SLAC_PARM.CNF message is sent by the SUT until the TT_match_response
    timer has expired if the SUT is in state 'Matched'.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_PLCLinkStatus_001: matched AVLN up.
    await ev.good_case(up_to="matched", run_id=RUN_ID)
    await ev.wait_for_slac_state(
        "MATCHED", timeout_s=TT_MATCH_JOIN_S + SIL_TIMING_MARGIN_S)

    # SUT in 'Matched': a fresh CM_SLAC_PARM.REQ from the SAME EV MAC but a NEW
    # runID must not start a new session -> no CM_SLAC_PARM.CNF is produced.
    ev.link.drain()
    new_run_id = bytes([0x5A, 0x69, 0x78, 0x87, 0x96, 0xA5, 0xB4, 0xC3])
    assert new_run_id != RUN_ID
    await ev.slac_parm(run_id=new_run_id, wait=False)
    # expect_none raises AssertionError if a CM_SLAC_PARM.CNF is seen in-window.
    await asyncio.to_thread(
        ev.link.expect_none, CmSlacParmCnf.MMTYPE,
        TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_plc_link_status_004(conformance_ev):
    """TC_SECC_CMN_VTB_PLCLinkStatus_004.

    Test objective: Test System starts GoodCase procedure five times in parallel
    and starts five independent SLAC processes. Test System then checks that the
    SUT will respond to each EVCC instance with a CM_ATTEN_CHAR.IND message with
    the current runID, EV MAC and all additional valid parameters. Futhermore a
    successful link establishment with the first instance will be checked.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_StateB_001: bring CP to State B (plug in once).
    await ev.plug_in(cp_state="B")

    # Five concurrent, independent SLAC identities (distinct EV MAC + runID),
    # all sharing the single virtual PLC wire.
    sessions = [
        ev.session(
            mac=bytes([0x02, 0x00, 0x5E, 0x00, 0x00, 0x11 + i]),
            run_id=bytes([0xA0 + i, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07]))
        for i in range(5)
    ]

    # Start all five SLAC processes (CM_SLAC_PARM.REQ) first -- all must be
    # accepted concurrently within TT_EVSE_SLAC_init. Generous per-CNF timeout.
    for s in sessions:
        cnf, _ = await s.slac_parm(
            timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
        assert cnf is not None, \
            f"no CM_SLAC_PARM.CNF for session run_id={s.run_id.hex()}"
        assert cnf.run_id == s.run_id

    # Sounding must run truly in parallel: each SECC session only waits
    # TT_EVSE_match_MNBC (600 ms) for its sounds, so sequential per-session
    # sounding starves sessions 2..5. Interleave in rounds (one frame per
    # session back-to-back, one batch interval per round): 3 START rounds +
    # 10 sound rounds ~= 530 ms, inside every session's window.
    interval = Defs.TP_EV_BATCH_MSG_INTERVAL_MS / 1000.0
    n_sounds = Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS
    for _ in range(Defs.C_EV_START_ATTEN_CHAR_INDS):
        for s in sessions:
            await s.start_atten_char()
        await asyncio.sleep(interval)
    for i in range(n_sounds):
        remaining = n_sounds - 1 - i
        for s in sessions:
            await s.mnbc_sound(remaining_sound_count=remaining)
        await asyncio.sleep(interval)

    # Collect the five CM_ATTEN_CHAR.INDs with a single reader (parallel
    # expect() calls on the shared socket would steal each other's frames).
    by_run_id = {s.run_id: s for s in sessions}
    received = {}
    while by_run_id:
        frame, _ = await ev._expect(
            CmAttenCharInd.MMTYPE, TT_EV_ATTEN_RESULTS_S + 3.0,
            predicate=lambda f: f.decode().run_id in by_run_id)
        ind = frame.decode()
        s = by_run_id.pop(ind.run_id)
        received[ind.run_id] = ind
        assert ind.source_address == s.mac, \
            (f"CM_ATTEN_CHAR.IND source_address must be the session EV MAC, "
             f"got {ind.source_address.hex()} != {s.mac.hex()}")
        assert ind.num_groups == Defs.AAG_LIST_LEN
    assert len(received) == len(sessions)

    # Successful link establishment with the first instance: complete its match
    # and bring its data link up (SECC -> MATCHED).
    first = sessions[0]
    await first.atten_char_rsp()
    cnf, _ = await first.slac_match(
        timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert cnf is not None, "no CM_SLAC_MATCH.CNF for the first instance"
    await ev.set_key(nmk=cnf.nmk)
    await ev.wait_for_slac_state(
        "MATCHED", timeout_s=TT_MATCH_JOIN_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_plc_link_status_005(conformance_ev):
    """TC_SECC_CMN_VTB_PLCLinkStatus_005.

    Test objective: Test System executes GoodCase procedure and establishes a
    new AVLN. Afterwards Test System initiates a connection loss by setting a
    new key at the local node. Test System then checks that the SUT leaves the
    logical network (setting previous key again on Test System side).
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_PLCLinkStatus_001: matched AVLN up.
    res = await ev.good_case(up_to="matched", run_id=RUN_ID)
    await ev.wait_for_slac_state(
        "MATCHED", timeout_s=TT_MATCH_JOIN_S + SIL_TIMING_MARGIN_S)
    matched_nmk = res["match_cnf"].nmk

    # Initiate a connection loss: program a DIFFERENT random NMK on the EV modem
    # so the two modems no longer share the AVLN key -> the HPGP link drops.
    new_nmk = _random_nmk(exclude=matched_nmk)
    await ev.set_key(nmk=new_nmk)

    # The SECC MatchedState polls the link status every poll_in_matched_state_ms
    # (1.0 s); on link-down it requests the error routine, which drives a SLAC
    # reset -> the SUT leaves the logical network. Detection window is roughly
    # the poll interval plus TP_match_leave, plus the SIL propagation margin.
    detect_budget_s = POLL_IN_MATCHED_S + TP_MATCH_LEAVE_S
    elapsed, target = await _wait_until_left_matched(
        ev, timeout_s=detect_budget_s + SIL_LEAVE_MARGIN_S)

    # The target state may be UNMATCHED (reset -> Idle) or MATCHING (restart of
    # matching), depending on the SUT's error-routine / reset_instead_of_fail
    # behavior; only assert that MATCHED was left, and log where it went.
    logger.info("SECC left MATCHED %.3fs after connection loss "
                "(target state %r)", elapsed, target)
    ev.record_measurement("left logical network on connection loss", elapsed)
    assert target != "MATCHED", \
        f"SUT stayed MATCHED after connection loss (state {target!r})"
    assert elapsed <= detect_budget_s + SIL_LEAVE_MARGIN_S, \
        (f"SUT did not leave the logical network after connection loss "
         f"within the expected window: {elapsed:.3f}s")

    # Restore the previous (matched) NMK on the Test System side, per the TC
    # narrative ("setting previous key again on Test System side").
    await ev.set_key(nmk=matched_nmk)


# ---------------------------------------------------------------------------
# §8.3.5.2 -- AC-specific test cases (NOT APPLICABLE to this DC SUT)
# ---------------------------------------------------------------------------
# All AC PLCLinkStatus TCs require PICS_CMN_CMN_ChargingMode := aC. This SUT is
# a DC config, so each is runtime-gated (skip_unless as the first statement) and
# takes no conformance_ev fixture -- they show up as NOT RUN rows in the report.
async def test_tc_secc_ac_vtb_plc_link_status_001():
    """TC_SECC_AC_VTB_PLCLinkStatus_001.

    Test objective: Test System executes GoodCase procedure, initiates an EIM
    authorization during the SLAC process, indicates the key at the local PLC
    node and then checks that the data link connection is established within
    'TT_match_join'. Test System then checks if the SUT has changed from 5 %
    initial duty cycle to a nominal duty cycle during the matching process by
    detecting X2(5 %) to X1(100 %) to X2(nominal) transition after successful
    EIM process during the matching process.
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_002():
    """TC_SECC_AC_VTB_PLCLinkStatus_002.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously
    paused session by initiating a BCB toggle and waits for successful data link
    detection triggered by the SUT. Test System checks that the SUT shall not
    turn off the +12 V supply during the sleeping phase. Furthermore Test System
    checks the wake-up process (BCB toggle detection) and the successful data
    link detection within 'par_T_conn_resume'.
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_003():
    """TC_SECC_AC_VTB_PLCLinkStatus_003.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PIXIT_CMN_CMN_WakeUp' the SUT resumes the previously
    paused session by initiating a B1/B2 transition. Test System checks that the
    SUT shall not turn off the +12 V supply during the sleeping phase.
    Furthermore Test System checks the wake-up process (initiating a B1/B2
    transition) and the successful data link detection within 'par_T_conn_resume'
    and the processing of the SDP procedure (SUT is ready for Binding process).
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_004():
    """TC_SECC_AC_VTB_PLCLinkStatus_004.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously
    paused session by initiating a BCB toggle and waits for failed link
    detection (new logical network parameter was set from the Test System
    before). Test System checks that the SUT shall not turn off the +12 V supply
    during the sleeping phase. Furthermore Test System checks that the SUT applys
    CP State E or F for T_step_EF and will process the start of a new matching
    process.
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_005():
    """TC_SECC_AC_VTB_PLCLinkStatus_005.

    Test objective: Test System executes GoodCase procedure (5 % duty cycle),
    indicates the key at the local PLC node and then checks that the data link
    connection is established within 'TT_match_join'. Afterwards Test System
    initiates a connection loss by setting a new key at the local node. Test
    System then checks that the SUT performs a CP State X2 to X1 to E/F
    transition. Furthermore Test System checks that the SUT applies CP State E or
    F for T_step_EF and will switch to CP State X1 or X2 afterwards.
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_006():
    """TC_SECC_AC_VTB_PLCLinkStatus_006.

    Test objective: Test System executes GoodCase procedure (Nominal duty
    cycle), indicates the key at the local PLC node and then checks that the data
    link connection is established within 'TT_match_join'. Afterwards Test System
    initiates a connection loss by setting a new key at the local node. Test
    System then checks that the SUT performs a CP State X2 to X1 to E/F
    transition. Furthermore Test System checks that the SUT applys CP State E or
    F for T_step_EF and will switch to CP State X1 or X2 afterwards (Option A).
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_007():
    """TC_SECC_AC_VTB_PLCLinkStatus_007.

    Test objective: Test System executes GoodCase procedure (Nominal duty
    cycle), indicates the key at the local PLC node and then checks that the data
    link connection is established within 'TT_match_join'. Afterwards Test System
    initiates a connection loss by setting a new key at the local node. Test
    System then checks that the SUT stays in CP State X2 and will process the
    start of a new matching process (Option B).
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_008():
    """TC_SECC_AC_VTB_PLCLinkStatus_008.

    Test objective: Test System executes GoodCase procedure and initiates a
    terminated V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Terminate' and all additional
    mandatory parameters and waits for a SessionStopRes message with the current
    SessionID and all additional mandatory parameters. Furthermore Test System
    checks if the SUT terminates the TCP connection after. Test System then
    checks that the SUT leaves the logical network after 'TP_match_leave' by
    using the CM_NW_STATS message sequence.
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_009():
    """TC_SECC_AC_VTB_PLCLinkStatus_009.

    Test objective: Test System executes GoodCase procedure, initiates an EIM
    authorization during the SLAC process, indicates the key at the local PLC
    node and then checks that the data link connection is established within
    'TT_match_join'. Test System then checks if the SUT has changed from 100 %
    initial duty cycle to a nominal duty cycle during the matching process by
    detecting X1(100 %) to X2(nominal) transition after successful EIM process
    during the matching process.
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_010():
    """TC_SECC_AC_VTB_PLCLinkStatus_010.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously
    paused session by initiating a BCB toggle. Test System checks that the SUT
    shall not turn off the +12 V supply during the sleeping phase. Furthermore
    Test System checks the wake-up process (BCB toggle detection), the B1/B2
    transition by the oscillator and the processing of the SDP procedure (SUT is
    ready for Binding process).
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_011():
    """TC_SECC_AC_VTB_PLCLinkStatus_011.

    Test objective: Test System executes GoodCase procedure (100 % duty cycle),
    indicates the key at the local PLC node and then checks that the data link
    connection is established within 'TT_match_join'. Afterwards Test System
    initiates a connection loss by setting a new key at the local node. Test
    System then checks that the SUT performs a CP State X1 to E/F transition.
    Furthermore Test System checks that the SUT applies CP State E or F for
    T_step_EF and will switch to CP State X1 or X2 afterwards.
    """
    skip_unless("charging_mode", "AC")


async def test_tc_secc_ac_vtb_plc_link_status_012():
    """TC_SECC_AC_VTB_PLCLinkStatus_012.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1' Test System
    resumes the previously paused session by initiating a BCB toggle. Test System
    checks that the SUT shall not turn off the +12 V supply during the sleeping
    phase. Furthermore Test System checks the wake-up process (BCB toggle
    detection) and the B1/B2 transition by the oscillator. As a result of
    'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1', SUT shall signal B1/B2
    transition earlier than 'par_SECC_T_step_X1' within B1.
    """
    skip_unless("charging_mode", "AC")


# ---------------------------------------------------------------------------
# §8.3.5.3 -- DC-specific test cases (NOT IMPLEMENTED)
# ---------------------------------------------------------------------------
# These apply to the DC SUT, but every one needs the V2G-session test layer
# (SessionStop pause/terminate, SDP, BCB-toggle wake-up) plus +12 V supply and
# CP pilot / duty-cycle observation that the current SLAC-only rig does not
# provide. Runtime-gated NOT IMPLEMENTED so they appear as NOT RUN rows.
_DC_NOT_IMPLEMENTED = (
    "requires the V2G-session test layer (SessionStop pause/terminate, SDP, "
    "BCB-toggle wake-up) planned with the ISO 15118-4 test work")


async def test_tc_secc_dc_vtb_plc_link_status_001():
    """TC_SECC_DC_VTB_PLCLinkStatus_001.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously
    paused session by initiating a BCB toggle and waits for successful data link
    detection triggered by the SUT. Test System checks that the SUT shall not
    turn off the +12 V supply during the sleeping phase. Furthermore Test System
    checks the wake-up process (BCB toggle detection) and the successful data
    link detection within 'par_T_conn_resume'.
    """
    skip_not_implemented(_DC_NOT_IMPLEMENTED)


async def test_tc_secc_dc_vtb_plc_link_status_002():
    """TC_SECC_DC_VTB_PLCLinkStatus_002.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PIXIT_CMN_CMN_WakeUp' the SUT resumes the previously
    paused session by initiating 5 % duty cycle. Test System checks that the SUT
    shall not turn off the +12 V supply during the sleeping phase. Furthermore
    Test System checks the wake-up process (initiating 5 % duty cycle) and the
    successful data link detection within 'par_T_conn_resume' and the processing
    of the SDP procedure (SUT is ready for Binding process).
    """
    skip_not_implemented(_DC_NOT_IMPLEMENTED)


async def test_tc_secc_dc_vtb_plc_link_status_003():
    """TC_SECC_DC_VTB_PLCLinkStatus_003.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session. After 'PICS_CMN_CMN_WakeUp' Test System
    resumes the previously paused session by initiating a BCB toggle and waits
    for failed link detection (new logical network parameter was set from the
    Test System before). Test System checks that the SUT shall not turn off the
    +12 V supply during the sleeping phase. Furthermore Test System checks that
    the SUT applys CP State E or F for T_step_EF and will process the start of a
    new matching process.
    """
    skip_not_implemented(_DC_NOT_IMPLEMENTED)


async def test_tc_secc_dc_vtb_plc_link_status_004():
    """TC_SECC_DC_VTB_PLCLinkStatus_004.

    Test objective: Test System executes GoodCase procedure, indicates the key
    at the local PLC node and then checks that the data link connection is
    established within 'TT_match_join'. Afterwards Test System initiates a
    connection loss by setting a new key at the local node. Test System then
    checks that the SUT performs a CP State X2 to X1 to E/F transition.
    Furthermore Test System checks that the SUT applys CP State E or F for
    T_step_EF and will switch to CP State X1 or X2 afterwards.
    """
    skip_not_implemented(_DC_NOT_IMPLEMENTED)


async def test_tc_secc_dc_vtb_plc_link_status_005():
    """TC_SECC_DC_VTB_PLCLinkStatus_005.

    Test objective: Test System executes GoodCase procedure and initiates a
    terminated V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Terminate' and all additional
    mandatory parameters and waits for a SessionStopRes message with the current
    SessionID and all additional mandatory parameters. Furthermore Test System
    checks if the SUT terminates the TCP connection after successful charging
    process. Test System then checks that the SUT leaves the logical network
    after 'TP_match_leave' by using the CM_NW_STATS message sequence.
    """
    skip_not_implemented(_DC_NOT_IMPLEMENTED)


async def test_tc_secc_dc_vtb_plc_link_status_006():
    """TC_SECC_DC_VTB_PLCLinkStatus_006.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously
    paused session by initiating a BCB toggle. Test System checks that the SUT
    shall not turn off the +12 V supply during the sleeping phase. Furthermore
    Test System checks the wake-up process (BCB toggle detection), the 5 % duty
    cycle detection and the processing of the SDP procedure (SUT is ready for
    Binding process).
    """
    skip_not_implemented(_DC_NOT_IMPLEMENTED)


async def test_tc_secc_dc_vtb_plc_link_status_007():
    """TC_SECC_DC_VTB_PLCLinkStatus_007.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with
    the current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1' Test System
    resumes the previously paused session by initiating a BCB toggle. Test System
    checks that the SUT shall not turn off the +12 V supply during the sleeping
    phase. Furthermore Test System checks the wake-up process (BCB toggle
    detection) and the 5 % duty cycle detection by the oscillator. As a result of
    'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1', SUT shall signal 5 % duty cycle
    not earlier than 'par_SECC_T_step_X1' within B1.
    """
    skip_not_implemented(_DC_NOT_IMPLEMENTED)
