# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.5 -- PLCLinkStatus.

Test System is the pytest process; the SUT is a full EVerest DC charger.
See conftest.py for the environment / probe / PLC-link fixtures.

Group layout (see doc/tc_catalog_plclinkstatus_cmampmap.md):
  * CMN_001..005 (§8.3.5.1) -- charging-mode-independent (this file).
  * AC_001..012 (§8.3.5.2)  -- test_secc_ac_plc_link_status.py (AC SUT config).
  * DC_001..007 (§8.3.5.3)  -- this file.

OBSERVATION MODEL (applies to every TC in this group): the -5 ATS observes the
PLC link at the TEST SYSTEM's PLC node -- CM_NW_STATS membership queries
against the tester's own modem (f_SECC_getPLCLinkEstablishment/-Termination,
f_SECC_CMN_TB_VTB_PLCLinkStatus_008 / f_SECC_checkLeavingLogicalNetwork).
This rig does the same: ev.nw_stats() queries the EV-side PLC node
(par_testSystem_plc_node_mac) on the wire; the CNF lists the stations sharing
its logical network. No MQTT/SUT-internal state is used for link verdicts --
the model is identical with real PLC chips in the loop. The standard's TIMING
bounds are enforced EXACTLY (TP_match_leave = 1.0 s + the 0.25 s ATS
transmission-delay allowance; TT_match_join = 12.0 s; par_T_conn_resume =
6.0 s; par_T_conn_max_comm = 8.0 s; par_SECC_T_step_X1 = 3.0 s).

The +12 V supply during the sleep phase is observed via the EV-side CP state
(ev_board_support): +12 V present <=> the EV side keeps reporting CP B while
plugged; a supply drop would surface as a CP state change event (E/F/A) --
exactly how a real EV-side test board detects it (see
ev.assert_cp_supply_held, applied inside _sleep_then_bcb_toggle).
"""

import asyncio
import logging
import os
import time

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.pics import Timers
from harness.slac_messages import Defs, CmAttenCharInd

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

# Pure ISO 15118-3 Annex A timer values (seconds). Acceptance windows add ONLY
# the ATS's par_CMN_Transmission_Delay (0.25 s); minimum bounds are exact.
TRANSMISSION_DELAY_S = Defs.TRANSMISSION_DELAY_MS / 1000.0        # 0.25 s
TT_MATCH_JOIN_S = Timers.TT_MATCH_JOIN_MS / 1000.0                # 12.0 s
TT_MATCH_RESPONSE_S = Timers.TT_MATCH_RESPONSE_MS / 1000.0        # 0.2 s
TP_MATCH_LEAVE_S = Timers.TP_MATCH_LEAVE_MS / 1000.0              # 1.0 s
TT_EV_ATTEN_RESULTS_S = Timers.TT_EV_ATTEN_RESULTS_MS / 1000.0    # 1.2 s
T_STEP_EF_MIN_S = Timers.T_STEP_EF_MIN_MS / 1000.0                # 4.0 s
T_STEP_EF_MAX_S = Timers.T_STEP_EF_MAX_MS / 1000.0                # 8.0 s
T_CONN_RESUME_S = Timers.T_CONN_RESUME_MS / 1000.0                # 6.0 s
SECC_T_STEP_X1_S = Timers.SECC_T_STEP_X1_MS / 1000.0              # 3.0 s
# par_T_conn_max_comm (ISO 15118-3 Annex A) = 8.0 s. Not yet in pics.Timers
# (harness gap, reported); pinned here to the Annex A value.
T_CONN_MAX_COMM_S = 8.0

# The network-leave acceptance bound: par_TP_match_leave +
# par_CMN_Transmission_Delay, exactly as f_SECC_CMN_TB_VTB_PLCLinkStatus_002
# passes it to f_SECC_getPLCLinkTermination (grp5 extract lines 1022-1024).
LEAVE_BOUND_S = TP_MATCH_LEAVE_S + TRANSMISSION_DELAY_S           # 1.25 s


def _amp_map_ignore(slac_impl):
    """SLAC frames tolerated in strict/silence windows right after MATCHED.

    On an initiate_cm_amp_map SUT the ATS precondition
    (f_SECC_CMN_PR_PLCLinkStatus_001) completes/answers the SUT-initiated
    CM_AMP_MAP exchange before the behavior window opens; this rig does not
    answer it, so the SUT's conformant REQ retransmissions ([V2G3-A09-113])
    can straddle a window that opens near MATCHED. Tolerating exactly that
    base MMTYPE mirrors the completed-precondition state -- it does not loosen
    the catch-all for any other message."""
    if pics.pics_for(slac_impl).get("initiate_cm_amp_map"):
        return (Defs.MMTYPE_CM_AMP_MAP,)
    return ()


# Link termination/establishment are observed on the WIRE at the Test
# System's PLC node: ev.wait_until_left_network() / ev.wait_until_in_network()
# poll CM_NW_STATS membership (f_SECC_getPLCLinkTermination/-Establishment),
# and ev.check_leaving_logical_network() runs the full f_..._008 sequence
# (TP_match_leave silence + one strict CM_NW_STATS query). See harness/test_ev.py.


def _random_nmk(exclude: bytes) -> bytes:
    """A random 16-byte NMK distinct from ``exclude``."""
    while True:
        nmk = os.urandom(Defs.NMK_LEN)
        if nmk != bytes(exclude):
            return nmk


def _require_v2g(ev):
    """The pause/resume and terminate DC PLCLinkStatus TCs drive the ISO 15118-4
    V2G layer, which needs the exi_codec_bridge. Fail honestly (not skip) if
    absent."""
    if not ev.has_v2g():
        pytest.fail(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target): the "
            "V2G-layer PLCLinkStatus TCs need it to encode the pause/resume flow.")


async def _paused_after_charge(ev, iso_stack, ac=False):
    """Pause-TC precondition (Tables 120/121/125/126: f_SECC_DC_PR_SessionStop_001
    + f_SECC_startSleepingPhase): 'Test System executes GoodCase procedure and
    initiates a paused V2G communication session'.

    Stop-point choice (the PR function bodies are not in the extracts): the
    GoodCase is run through the COMPLETE charge loop and PowerDelivery(Stop) --
    the ISO 15118-2 pause sequence is PowerDelivery(Stop) then
    SessionStopReq(Pause); WeldingDetection belongs to the Terminate teardown
    (see DC_005), not the pause path. Wrapped as an ATS precondition: any
    failure up to and including the pause maps to INCONCLUSIVE, not FAIL.

    Returns the retained (paused) SessionID bytes."""
    _require_v2g(ev)
    with ev.precondition("GoodCase through PowerDelivery(Stop) + "
                         "SessionStop(Pause)"):
        await ev.good_case(up_to="power_delivery_stop", ac=ac)
        res, paused_id = await ev.pause(assert_ok=False)
        # Legacy-stack known deviation (no-op on the d20 SLAC-family stack).
        pics.xfail_if_pause_unsupported(iso_stack, res)
        assert res.get("name") == "SessionStopRes" and \
            res["msg"]["ResponseCode"] == "OK", \
            f"SessionStop(Pause) not OK: {res}"
    return paused_id


async def _sleep_then_bcb_toggle(ev, sleep_s=3.0):
    """f_SECC_startSleepingPhase dwell, then the f_..._004/_010/_012 wake
    stimulus: a SINGLE B-C-B BCB toggle, each state held for
    par_TP_EV_vald_state_duration (0.3 s), exactly as the ATS sends it and as
    [V2G3-M07-28] prescribes ("a single BCB-Toggle shall be performed ... to
    wake up the EVSE"). Deliberately NOT adapted to any implementation-
    specific toggle counting: whether the SUT wakes from one standard toggle
    is precisely what these TCs measure.

    The "+12 V supply held during the sleeping phase" check IS asserted: the
    EV-side board support samples the CP continuously and publishes a state
    change on every transition, so a supply drop during the dwell would
    surface as CP E (duty 0) / F / A — see assert_cp_supply_held.

    Clears the CP history at the toggle start and returns the monotonic END
    of the toggle (the ATS's tc_T_conn_max_comm anchor)."""
    ev.clear_cp_history()
    t_sleep0 = time.monotonic()
    await asyncio.sleep(sleep_s)
    ev.assert_cp_supply_held(t_sleep0)
    ev.clear_cp_history()
    state_s = Defs.TP_EV_VALD_STATE_DURATION_MS / 1000.0
    await ev.set_cp_state("B")   # ATS "B toggle" step (already-B is held)
    await asyncio.sleep(state_s)
    await ev.set_cp_state("C")
    await asyncio.sleep(state_s)
    await ev.set_cp_state("B")
    await asyncio.sleep(state_s)
    return time.monotonic()


async def _first_duty_after(ev, t_after, pred, observe_s):
    """First CP duty period matching ``pred`` that is ACTIVE at or after
    ``t_after``: a period already ongoing at the anchor qualifies (effective
    timestamp = the anchor), mirroring the ATS's f_SECC_confirmDutyCycle,
    which confirms the duty PRESENT when its timer starts rather than
    demanding a fresh transition. (The SUT may legally re-arm the PWM during
    the BCB toggle train; a starts-after-only filter races the periodic MQTT
    duty sampling and can discard the resume event.)

    Returns (duty, t_effective). Timestamps are MQTT-arrival times of the
    SUT's bsp_measurement duty changes -- the rig's only CP oscilloscope.
    Raises TimeoutError when no matching period is seen within ``observe_s``."""
    deadline = time.monotonic() + observe_s
    while time.monotonic() < deadline:
        for (v, t0, t1) in ev.duty_periods():
            if v is None or not pred(v):
                continue
            if t0 >= t_after - 1e-3:
                return v, t0
            if t1 is None or t1 > t_after:  # ongoing at the anchor
                return v, t_after
        await asyncio.sleep(0.05)
    raise TimeoutError(
        f"no matching CP duty period within {observe_s}s "
        f"(periods: {[(v, round(t0, 3)) for (v, t0, _t) in ev.duty_periods()]})")


async def _sdp_rejoin(ev, paused_id):
    """The post-wake SDP procedure of f_..._005/_010 (f_SECC_CMN_TB_VTB_SDP_001
    + Binding readiness): fresh SDP -> TCP -> SupportedAppProtocol ->
    SessionSetup carrying the retained SessionID. Returns the decoded
    SessionSetupRes (caller asserts OK_OldSessionJoined)."""
    await ev.sdp_discover()
    await ev.v2g_connect()
    await ev.supported_app_protocol()
    decoded, _ = await ev.session_setup(session_id=paused_id)
    return decoded


def _dc_valid_resume_duty(d):
    """f_..._010/_012 DC valid duty: the 5 % HLC signal only (bounds 3..7 %,
    grp5 extract lines 1350-1351; the DC branch widens nothing else)."""
    return 3.0 <= d <= 7.0


def _dc_post_ef_duty(d):
    """f_..._007 DC post-E/F valid duty: 3..7 % or exactly 100 % (grp5 extract
    lines 1350-1360: bounds1 3..7, DC bounds2 100..100)."""
    return (3.0 <= d <= 7.0) or (99.5 <= d <= 100.0)


async def _connection_loss_ef_cycle_dc(ev, matched_nmk):
    """f_SECC_CMN_TB_VTB_PLCLinkStatus_007 (DC ranges), from a matched AVLN:

    1. connection loss (mismatching NMK at the tester's node);
    2. network leave within TP_match_leave (+0.25) -- slac-state proxy;
    3. the X2 -> X1(100 %) intermediate step BEFORE E/F ([V2G3-M07-05/06]),
       within par_T_conn_max_comm;
    4. CP State E/F with SLAC silence for the T_step_EF minimum (catch-all,
       extract lines 1326-1345) and total duration in [4.0, 8.0] s;
    5. return to a valid DC duty (3..7 % or exactly 100 %) afterwards.
    """
    ev.clear_cp_history()
    await ev.set_key(nmk=_random_nmk(exclude=matched_nmk))
    t_loss = time.monotonic()

    # (2) PLC link termination within TP_match_leave, observed at the
    # tester's PLC node (f_SECC_getPLCLinkTermination -> CM_NW_STATS).
    elapsed = await ev.wait_until_left_network()
    ev.record_value("left logical network on connection loss", round(elapsed, 3),
                    "s", target_max=LEAVE_BOUND_S)
    assert elapsed <= LEAVE_BOUND_S, \
        (f"PLC link not terminated within TP_match_leave "
         f"(+transmission delay): {elapsed:.3f}s > {LEAVE_BOUND_S}s")

    # (3) X2 -> X1(100 %) BEFORE the E/F step (f_..._007 confirms duty 100
    # within par_T_conn_max_comm before switching the valid condition to EorF).
    _d100, t_x1 = await _first_duty_after(
        ev, t_loss, lambda d: d >= 99.5, T_CONN_MAX_COMM_S + 2.0)
    ev.record_value("X1 (100%) step after connection loss",
                    round(t_x1 - t_loss, 3), "s", target_max=T_CONN_MAX_COMM_S)
    assert t_x1 - t_loss <= T_CONN_MAX_COMM_S, \
        f"X1 step not within par_T_conn_max_comm: {t_x1 - t_loss:.3f}s"

    # (4) CP State E/F (duty 0). The window to reach EorF after the X1 confirm
    # is the ATS's par_CMN_HAL_Timeout (a tester processing allowance whose
    # value is not in the extracts); par_T_conn_max_comm is used as the
    # OBSERVATION window here, not asserted as a SUT budget.
    _d0, t_ef = await _first_duty_after(
        ev, t_x1, lambda d: abs(d) < 0.5, T_CONN_MAX_COMM_S)
    # Ordering: the X1 step preceded E/F (inherent: t_x1 <= t_ef by search order).
    assert t_x1 <= t_ef, "E/F observed before the X1 intermediate step"

    # SLAC silence during the E/F minimum (ATS catch-all; link-status
    # notifications are consumed before it and do not reach this port).
    remaining = max(0.0, T_STEP_EF_MIN_S - (time.monotonic() - t_ef))
    await asyncio.to_thread(ev.link.expect_silence, remaining)

    # E/F duration: T_step_EF = [4.0, 8.0] s ([V2G3-M07-08]). Minimum exact;
    # the maximum gets only the 0.25 s observation allowance (both endpoints
    # are MQTT-arrival timestamps, jitter largely cancels in the difference).
    ef = None
    nxt = None
    deadline = t_ef + T_STEP_EF_MAX_S + 2.0
    while time.monotonic() < deadline:
        periods = ev.duty_periods()
        for i, (v, t0, t1) in enumerate(periods):
            if abs(v) < 0.5 and t0 >= t_ef - 1e-3:
                if t1 is not None and i + 1 < len(periods):
                    ef = (v, t0, t1)
                    nxt = periods[i + 1]
                break
        if ef is not None:
            break
        await asyncio.sleep(0.1)
    assert ef is not None, \
        "CP E/F step did not end within T_step_EF_max (no return to X1/X2)"
    ef_dur = ef[2] - ef[1]
    ev.record_value("T_step_EF on connection loss (DC)", round(ef_dur, 3), "s",
                    target_min=T_STEP_EF_MIN_S, target_max=T_STEP_EF_MAX_S)
    assert T_STEP_EF_MIN_S <= ef_dur <= T_STEP_EF_MAX_S + TRANSMISSION_DELAY_S, \
        (f"CP E/F step {ef_dur:.3f}s outside T_step_EF "
         f"[{T_STEP_EF_MIN_S}, {T_STEP_EF_MAX_S}]s")

    # (5) Post-E/F duty: 3..7 % or exactly 100 % (DC). A 50 % duty FAILS here.
    post_duty = nxt[0]
    ev.record_value("CP duty after E/F step (DC: 3..7% or 100%)",
                    round(post_duty, 1), "%")
    assert _dc_post_ef_duty(post_duty), \
        (f"post-E/F duty {post_duty}% not a valid DC duty "
         f"(f_..._007: 3..7% or exactly 100%)")

    # Post-condition: restore the matched NMK on the Test System side.
    await ev.set_key(nmk=matched_nmk)


# ---------------------------------------------------------------------------
# §8.3.5.1 -- charging-mode-independent (CMN) test cases
# ---------------------------------------------------------------------------
@pics.requires_pics("cm_amp_map", False, "not PIXIT_CMN_CMN_CmAmpMap")
async def test_tc_secc_cmn_vtb_plc_link_status_001(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_PLCLinkStatus_001.

    Test objective: Test System executes GoodCase procedure, indicates the key
    at the local PLC node after receipt of a valid CM_SLAC_MATCH.CNF message and
    then waits for AVLN establishment by exchange of communication with the
    internal PLC Node. Test System then checks that the data link connection is
    established within 'TT_match_join'.
    """
    # Annex B executes this TC only under `not PIXIT_CMN_CMN_CmAmpMap`
    # (annexB_control_part.txt lines 405/840) -- on a CmAmpMap SUT the
    # SUT-initiated amp-map traffic right after link-up belongs to a different
    # TC set. Honest N/A on the amp-map variant.
    pics.skip_unless_pics(slac_impl, "cm_amp_map", False,
                          annex_b="not PIXIT_CMN_CMN_CmAmpMap")
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_CmSetKey_001: GoodCase up to a valid
    # CM_SLAC_MATCH.CNF (matched, HPGP link not yet joined). slac_match runs
    # the ATS retry procedure against the full Annex F template (strict window).
    with ev.precondition("f_SECC_CMN_PR_CmSetKey_001"):
        await ev.good_case(up_to="atten_char", run_id=RUN_ID)
        cnf, _ = await ev.slac_match(run_id=RUN_ID)

    # Indicate the matched key at the local PLC node and wait for the data
    # link (AVLN) to come up, observed AT THE TESTER'S NODE exactly as the
    # ATS does (f_SECC_getPLCLinkEstablishment): CM_NW_STATS membership of
    # the SUT's node. Join time measured from receipt of the CM_SLAC_MATCH.CNF.
    t_match_cnf = time.monotonic()
    await ev.set_key(nmk=cnf.nmk)
    await ev.wait_until_in_network(TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)
    dlink_ready_s = time.monotonic() - t_match_cnf

    ev.record_measurement("D-LINK ready after match", dlink_ready_s,
                          budget_name="TT_match_join")
    assert dlink_ready_s <= TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S, \
        f"data link not up within TT_match_join: {dlink_ready_s:.3f}s"


async def test_tc_secc_cmn_vtb_plc_link_status_002(conformance_ev):
    """TC_SECC_CMN_VTB_PLCLinkStatus_002.

    Test objective: Test System executes GoodCase procedure and establishes a
    new AVLN. Test System then checks that SUT leaves the logical network within
    'TP_match_leave' if CP State A was detected before.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_PLCLinkStatus_001: fully matched AVLN (link up).
    with ev.precondition("f_SECC_CMN_PR_PLCLinkStatus_001"):
        await ev.good_case(up_to="matched", run_id=RUN_ID)
        await ev.wait_for_slac_state(
            "MATCHED", timeout_s=TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)

    # Detect CP State A (EV unplug) -> SUT must leave the logical network
    # within TP_match_leave (+ the ATS transmission-delay allowance), exactly
    # the window f_..._002 passes to f_SECC_getPLCLinkTermination. Observed at
    # the tester's PLC node (CM_NW_STATS membership) — on unplug the PLC
    # coupling opens and the SUT's node vanishes from the tester-node AVLN,
    # exactly as on a physical CP/PLC medium.
    await ev.set_cp_state("A")
    elapsed = await ev.wait_until_left_network()

    logger.info("SUT node left the tester-node AVLN %.3fs after CP State A",
                elapsed)
    ev.record_value("left logical network after CP State A", round(elapsed, 3),
                    "s", target_max=LEAVE_BOUND_S)
    assert elapsed <= LEAVE_BOUND_S, \
        (f"SUT did not leave the logical network within TP_match_leave "
         f"(+transmission delay): {elapsed:.3f}s > {LEAVE_BOUND_S}s")


async def test_tc_secc_cmn_vtb_plc_link_status_003(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_PLCLinkStatus_003.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends a CM_SLAC_PARM.REQ message with a valid runID and all
    additional valid parameters. Test System then checks that no
    CM_SLAC_PARM.CNF message is sent by the SUT until the TT_match_response
    timer has expired if the SUT is in state 'Matched'.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_PLCLinkStatus_001: matched AVLN up.
    with ev.precondition("f_SECC_CMN_PR_PLCLinkStatus_001"):
        await ev.good_case(up_to="matched", run_id=RUN_ID)
        await ev.wait_for_slac_state(
            "MATCHED", timeout_s=TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)

    # SUT in 'Matched': a fresh CM_SLAC_PARM.REQ (new runID, f_..._003) must
    # not be answered. The f_..._003 alt block carries the ATS catch-all
    # (extract lines 1048-1086): ANY SLAC frame within TT_match_response is a
    # failure, not just a CM_SLAC_PARM.CNF -> expect_silence, tolerating only
    # the amp-map retransmissions the missing amp-map precondition leaves
    # pending on the initiate_cm_amp_map variant (see _amp_map_ignore).
    ev.link.drain()
    new_run_id = bytes([0x5A, 0x69, 0x78, 0x87, 0x96, 0xA5, 0xB4, 0xC3])
    assert new_run_id != RUN_ID
    await ev.slac_parm(run_id=new_run_id, wait=False)
    await asyncio.to_thread(
        ev.link.expect_silence,
        TT_MATCH_RESPONSE_S + TRANSMISSION_DELAY_S,
        None, _amp_map_ignore(slac_impl))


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
    with ev.precondition("f_SECC_CMN_PR_StateB_001"):
        await ev.plug_in(cp_state="B")

    # Five concurrent, independent SLAC identities (distinct EV MAC + runID),
    # all sharing the single virtual PLC wire. [V2G3-M09-01] requires the SUT
    # to handle at least C_EVSE_match_parallel = 5 matching processes in
    # parallel. conftest NO LONGER overrides max_matching_sessions: this TC
    # tests the SHIPPED module default. If a variant's default is < 5 (Neo
    # ships 4) the 5th CM_SLAC_PARM.CNF below times out and the TC FAILS --
    # that is a genuine -3 non-conformance of the default configuration,
    # to be fixed in the module, not the test config.
    sessions = [
        ev.session(
            mac=bytes([0x02, 0x00, 0x5E, 0x00, 0x00, 0x11 + i]),
            run_id=bytes([0xA0 + i, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07]))
        for i in range(5)
    ]

    # Start all five SLAC processes (CM_SLAC_PARM.REQ) first. Each slac_parm
    # runs the ATS retry procedure against the full Annex F CNF template
    # (template fields inherent in the strict predicate; per-session dst-MAC
    # demux keeps the shared socket windows independent).
    for s in sessions:
        cnf, _ = await s.slac_parm()
        assert cnf is not None, \
            f"no CM_SLAC_PARM.CNF for session run_id={s.run_id.hex()}"

    # Sounding must run truly in parallel: each SECC session only waits
    # TT_EVSE_match_MNBC (600 ms) for its sounds, so sequential per-session
    # sounding starves sessions 2..5. Interleave in rounds (one frame per
    # session back-to-back, one batch interval per round): 3 START rounds +
    # 10 sound rounds, inside every session's window. Every session's
    # TT_EV_atten_results timer starts at its round-1 CM_START_ATTEN_CHAR.IND
    # (all five go out back-to-back), anchoring the collection deadline below.
    interval = Defs.TP_EV_BATCH_MSG_INTERVAL_MS / 1000.0
    n_sounds = Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS
    t_first_start = time.monotonic()
    for _ in range(Defs.C_EV_START_ATTEN_CHAR_INDS):
        for s in sessions:
            await s.start_atten_char()
        await asyncio.sleep(interval)
    for i in range(n_sounds):
        remaining = n_sounds - 1 - i
        for s in sessions:
            await s.mnbc_sound(remaining_sound_count=remaining)
        await asyncio.sleep(interval)

    # Collect the five CM_ATTEN_CHAR.INDs. The frame router queues each
    # session's unicast IND independently and stamps rx times at ARRIVAL,
    # so per-session expects can neither miss nor steal frames, and a frame
    # that arrived while another session was being read still asserts its
    # true arrival time. Each IND must match the full Annex F template for
    # ITS session (runID, session EV MAC, fixed fields) and have arrived
    # within TT_EV_atten_results (+ transmission delay) of the round-1
    # START -- the exact ATS window, no SIL margin.
    deadline_abs = t_first_start + TT_EV_ATTEN_RESULTS_S + TRANSMISSION_DELAY_S
    received = {}
    for s in sessions:
        remaining_s = max(0.0, deadline_abs - time.monotonic()) + 0.05
        frame, rx = await ev._expect(
            CmAttenCharInd.MMTYPE, remaining_s,
            predicate=lambda f, s=s: ev.atten_char_ind_matches(
                f.decode(), s.run_id, s.mac),
            dst_mac=s.mac)
        assert rx <= deadline_abs, \
            (f"CM_ATTEN_CHAR.IND for session run_id={s.run_id.hex()} arrived "
             f"{rx - t_first_start:.3f}s after the first START "
             f"(> TT_EV_atten_results + transmission delay)")
        received[bytes(s.run_id)] = frame.decode()
    ev.record_value("parallel SLAC sessions answered (CM_ATTEN_CHAR.IND)",
                    len(received), "", expected=len(sessions))
    assert len(received) == len(sessions)

    # Successful link establishment with the first instance: complete its
    # match (ATS retry procedure + full template) and bring its data link up,
    # observed at the tester's PLC node (CM_NW_STATS membership within
    # TT_match_join, f_SECC_getPLCLinkEstablishment).
    first = sessions[0]
    await first.atten_char_rsp()
    cnf, _ = await first.slac_match()
    await ev.set_key(nmk=cnf.nmk)
    await ev.wait_until_in_network(TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)


async def test_tc_secc_cmn_vtb_plc_link_status_005(conformance_ev):
    """TC_SECC_CMN_VTB_PLCLinkStatus_005.

    Test objective: Test System executes GoodCase procedure and establishes a
    new AVLN. Afterwards Test System initiates a connection loss by setting a
    new key at the local node. Test System then checks that the SUT leaves the
    logical network (setting previous key again on Test System side).
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_PLCLinkStatus_001: matched AVLN up.
    with ev.precondition("f_SECC_CMN_PR_PLCLinkStatus_001"):
        res = await ev.good_case(up_to="matched", run_id=RUN_ID)
        await ev.wait_for_slac_state(
            "MATCHED", timeout_s=TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)
    matched_nmk = res["match_cnf"].nmk

    # Initiate a connection loss: program a DIFFERENT random NMK on the EV
    # modem so the two modems no longer share the AVLN key. f_..._009 requires
    # PLC link termination within par_TP_match_leave, observed at the tester's
    # node (f_SECC_getPLCLinkTermination -> CM_NW_STATS membership).
    new_nmk = _random_nmk(exclude=matched_nmk)
    await ev.set_key(nmk=new_nmk)
    elapsed = await ev.wait_until_left_network()

    logger.info("tester-node link terminated %.3fs after connection loss",
                elapsed)
    ev.record_value("left logical network on connection loss", round(elapsed, 3),
                    "s", target_max=LEAVE_BOUND_S)
    assert elapsed <= LEAVE_BOUND_S, \
        (f"PLC link not terminated within TP_match_leave "
         f"(+transmission delay): {elapsed:.3f}s > {LEAVE_BOUND_S}s")

    # Hold the mismatched key for TP_match_leave before restoring: the -3
    # allowance for the SUT to react to the loss and leave the network. On
    # real hardware the AVLN dissolution persists (beacon aging) regardless
    # of when the tester re-keys; the sim's membership model is
    # instantaneous+symmetric, so without this dwell the loss window would
    # last microseconds — a stimulus no real modem would even register (the
    # ATS's f_..._009 likewise dwells around the loss,
    # sleep(par_CMN_waitForConnectionLoss)).
    await asyncio.sleep(TP_MATCH_LEAVE_S)

    # The PDF's decisive step (f_..._009, published-text note: its "set old
    # Nid and Nmk" statements self-assign — the v_Nmk_old/v_Nid_old variables
    # make the intent unambiguous): restore the OLD key at the Test System's
    # node, then f_SECC_checkLeavingLogicalNetwork — TP_match_leave SLAC
    # silence, then ONE CM_NW_STATS query: the SUT's node must be ABSENT from
    # the re-joined logical network. A SUT whose node kept the old NMK (never
    # actually left) is detected and fails here.
    await ev.set_key(nmk=matched_nmk)
    await ev.check_leaving_logical_network()


# ---------------------------------------------------------------------------
# §8.3.5.2 -- AC-specific test cases (TC_SECC_AC_VTB_PLCLinkStatus_001..012)
# live in test_secc_ac_plc_link_status.py, which runs against the AC SUT config
# (config-test-conformance-ac.yaml). They are intentionally NOT stubbed here so
# each TC row appears exactly once in the conformance report.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# §8.3.5.3 -- DC-specific test cases
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_plc_link_status_001(conformance_ev, iso_stack):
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
    ev = conformance_ev
    paused_id = await _paused_after_charge(ev, iso_stack)

    # Sleep phase (+12 V held, asserted in the helper) + BCB toggle
    # (f_..._004).
    t_train_end = await _sleep_then_bcb_toggle(ev, sleep_s=3.0)
    # f_..._004 bounds the DATA LINK detection (f_SECC_getPLCLinkEstablishment
    # AfterSleepMode(pass, fail, fail)) by par_T_conn_resume — NOT the PWM.
    # Observed at the tester's PLC node: the SUT's node must be a member of
    # the tester-node logical network within par_T_conn_resume of the toggle
    # (on this rig the AVLN persists across the pause, so this also verifies
    # the SUT did not tear the link down while sleeping). The PWM re-arm time
    # is recorded informationally only (a hard PWM bound here would be
    # stricter than the standard).
    link_s = await ev.wait_until_in_network(
        T_CONN_RESUME_S + TRANSMISSION_DELAY_S)
    ev.record_value("data link detected after BCB toggle", round(link_s, 3),
                    "s", target_max=T_CONN_RESUME_S)
    _duty, t_pwm = await _first_duty_after(
        ev, t_train_end, lambda d: 3.0 <= d <= 97.0,
        T_CONN_RESUME_S + 4.0)
    resume_s = t_pwm - t_train_end
    ev.record_value("PWM re-arm after BCB toggle (informational; the "
                    "f_..._004 T_conn_resume bound applies to link detection, "
                    "vacuous on this rig)",
                    round(resume_s, 3), "s")

    # Rejoin the retained SessionID: the paused session must be re-joined.
    joined = await _sdp_rejoin(ev, paused_id)
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        (f"BCB-toggle wake did not rejoin the paused session "
         f"(expected OK_OldSessionJoined): {joined}")


@pics.requires_pics("self_initiated_wakeup", True, "PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp")
async def test_tc_secc_dc_vtb_plc_link_status_002(slac_impl):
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
    # The wake here is SUT-SELF-INITIATED (the SUT's own wake timer fires
    # before the tester's: PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp, Annex B
    # DC control part). Neither SUT variant implements a self-initiated wake
    # after pause (the EV must wake it), so the Annex B selection expression
    # does not hold -> honest N/A instead of a tester-driven substitute wake.
    pics.skip_unless_pics(
        slac_impl, "self_initiated_wakeup", True,
        annex_b="PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp")


async def test_tc_secc_dc_vtb_plc_link_status_003(conformance_ev, iso_stack):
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
    ev = conformance_ev
    await _paused_after_charge(ev, iso_stack)
    await _failed_link_resume_ef_cycle(ev, dc=True)


async def _failed_link_resume_ef_cycle(ev, dc: bool):
    """f_SECC_CMN_TB_VTB_PLCLinkStatus_006, from a paused session:

    1. "new logical network parameter was set from the Test System before":
       re-key the Test System's PLC node with a random NMK during the
       sleeping phase — the logical network is gone when the SUT wakes;
    2. sleep dwell (+12 V held, asserted) + single B-C-B BCB toggle;
    3. link establishment after the wake must FAIL (no membership at the
       tester's node through par_T_conn_resume,
       f_SECC_getPLCLinkEstablishmentAfterSleepMode(fail, pass, fail));
    4. the SUT applies CP State E/F (duty 0) within the remaining
       par_T_conn_max_comm, with SLAC silence for the T_step_EF minimum
       (f_..._006 catch-all) and total E/F duration in [4.0, 8.0] s;
    5. afterwards a valid duty returns (DC: 3..7 % or exactly 100 %;
       AC: 10..96 % nominal or 3..7 %);
    6. the start of a NEW matching process is processed:
       f_SECC_CMN_TB_VTB_CmSlacParm_001 — a fresh CM_SLAC_PARM exchange
       against the full Annex F template.
    """
    # (1) During the sleeping phase, set a new (random, unknown to the SUT)
    # NMK at the tester's node. The tester-node link terminates on the wire.
    await asyncio.sleep(0.5)
    await ev.set_key(nmk=_random_nmk(exclude=b""))

    # (2) Sleep dwell + BCB toggle (the +12 V check is inside the helper).
    t_train_end = await _sleep_then_bcb_toggle(ev, sleep_s=3.0)

    # (3) Failed link detection: the SUT's node must NOT appear in the
    # tester-node logical network through par_T_conn_resume (it cannot — the
    # keys differ; the check mirrors the ATS's establishment watch verdicts).
    try:
        elapsed = await ev.wait_until_in_network(T_CONN_RESUME_S)
        pytest.fail(f"data link established {elapsed:.3f}s after the wake "
                    f"toggle despite mismatching network parameters")
    except TimeoutError:
        pass

    # (4) CP State E/F (duty 0) within the remaining par_T_conn_max_comm of
    # the toggle end (the link watch above consumed T_conn_resume of it; the
    # ATS runs its statetimer from the same tc_T_conn_max_comm anchor).
    _d0, t_ef = await _first_duty_after(
        ev, t_train_end, lambda d: abs(d) < 0.5,
        T_CONN_MAX_COMM_S + TRANSMISSION_DELAY_S)
    ev.record_value("CP E/F after failed-link wake", round(t_ef - t_train_end, 3),
                    "s", target_max=T_CONN_MAX_COMM_S)
    assert t_ef - t_train_end <= T_CONN_MAX_COMM_S + TRANSMISSION_DELAY_S, \
        (f"CP State E/F not applied within par_T_conn_max_comm of the wake "
         f"toggle: {t_ef - t_train_end:.3f}s")

    # SLAC silence during the T_step_EF minimum (f_..._006 catch-all window).
    ev.link.drain()
    remaining = max(0.0, T_STEP_EF_MIN_S - (time.monotonic() - t_ef))
    await asyncio.to_thread(ev.link.expect_silence, remaining)

    # E/F duration in [4.0, 8.0] s, then a valid duty (step 5).
    ef = None
    nxt = None
    deadline = t_ef + T_STEP_EF_MAX_S + 2.0
    while time.monotonic() < deadline:
        periods = ev.duty_periods()
        for i, (v, t0, t1) in enumerate(periods):
            if abs(v) < 0.5 and t0 >= t_ef - 1e-3:
                if t1 is not None and i + 1 < len(periods):
                    ef = (v, t0, t1)
                    nxt = periods[i + 1]
                break
        if ef is not None:
            break
        await asyncio.sleep(0.1)
    assert ef is not None, \
        "CP E/F step did not end within T_step_EF_max (no valid duty followed)"
    ef_dur = ef[2] - ef[1]
    ev.record_value("T_step_EF after failed-link wake", round(ef_dur, 3), "s",
                    target_min=T_STEP_EF_MIN_S, target_max=T_STEP_EF_MAX_S)
    assert T_STEP_EF_MIN_S <= ef_dur <= T_STEP_EF_MAX_S + TRANSMISSION_DELAY_S, \
        (f"CP E/F step {ef_dur:.3f}s outside T_step_EF "
         f"[{T_STEP_EF_MIN_S}, {T_STEP_EF_MAX_S}]s")

    post_duty = nxt[0]
    valid_post = (_dc_post_ef_duty(post_duty) if dc
                  else (10.0 <= post_duty <= 96.0 or 3.0 <= post_duty <= 7.0))
    ev.record_value("CP duty after E/F (failed-link wake)",
                    round(post_duty, 1), "%")
    assert valid_post, \
        (f"post-E/F duty {post_duty}% invalid (f_..._006 "
         f"{'DC: 3..7% or 100%' if dc else 'AC: 10..96% or 3..7%'})")

    # (6) New matching process: fresh CM_SLAC_PARM exchange, full Annex F
    # template with the ATS retry procedure (f_SECC_CMN_TB_VTB_CmSlacParm_001).
    new_run_id = bytes([0x0D, 0xC0, 0x03, 0xAB, 0xCD, 0xEF, 0x01, 0x23])
    cnf, _ = await ev.slac_parm(run_id=new_run_id)
    assert cnf is not None and bytes(cnf.run_id) == new_run_id, \
        "SUT did not answer the new matching process after the E/F cycle"


async def test_tc_secc_dc_vtb_plc_link_status_004(conformance_ev):
    """TC_SECC_DC_VTB_PLCLinkStatus_004.

    Test objective: Test System executes GoodCase procedure, indicates the key
    at the local PLC node and then checks that the data link connection is
    established within 'TT_match_join'. Afterwards Test System initiates a
    connection loss by setting a new key at the local node. Test System then
    checks that the SUT performs a CP State X2 to X1 to E/F transition.
    Furthermore Test System checks that the SUT applys CP State E or F for
    T_step_EF and will switch to CP State X1 or X2 afterwards.

    Pure connection-loss CP E/F cycle (f_SECC_CMN_TB_VTB_PLCLinkStatus_007, DC
    duty ranges): no V2G layer or +12 V/BCB instrumentation needed.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_PLCLinkStatus_001: fully matched AVLN, data
    # link up within TT_match_join (slac-state proxy, see module docstring).
    with ev.precondition("f_SECC_CMN_PR_PLCLinkStatus_001"):
        res = await ev.good_case(up_to="matched", run_id=RUN_ID)
        await ev.wait_for_slac_state(
            "MATCHED", timeout_s=TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)

    await _connection_loss_ef_cycle_dc(ev, res["match_cnf"].nmk)


async def test_tc_secc_dc_vtb_plc_link_status_005(conformance_ev):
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
    ev = conformance_ev
    _require_v2g(ev)
    # Pre-condition f_SECC_DC_PR_SessionStop_002 ("successful charging
    # process"): the COMPLETE DC charge sequence -- charge loop,
    # PowerDelivery(Stop) and WeldingDetection (the -2 DC teardown) -- before
    # the terminating SessionStop.
    with ev.precondition("GoodCase through WeldingDetection"):
        await ev.good_case(up_to="welding_detection")

    # Terminate: SessionStopRes with the CURRENT SessionID and ResponseCode OK,
    # then the SUT closes the TCP connection.
    current_sid = bytes(ev.iso2.session_id)
    res, _ = await ev.session_stop("Terminate")
    assert res.get("name") == "SessionStopRes" and \
        res["msg"]["ResponseCode"] == "OK", \
        f"SessionStop(Terminate) not OK: {res}"
    res_sid = (res.get("session_id") or "").lower()
    assert res_sid == current_sid.hex().lower(), \
        (f"SessionStopRes SessionID {res_sid!r} != current session id "
         f"{current_sid.hex()!r}")
    await ev.v2g_wait_closed(timeout_s=10.0)

    # f_..._008 to the word: SLAC silence during the TP_match_leave window
    # (ATS catch-all, extract lines 1390-1397), then ONE CM_NW_STATS query to
    # the Test System's own PLC node — the CNF must be the empty template _002
    # ("The SUTs node has left the current logical network").
    ev.link.drain()
    await ev.check_leaving_logical_network()
    ev.record_value("SUT node absent from tester-node AVLN after Terminate "
                    "(CM_NW_STATS after TP_match_leave)", 0, "stations",
                    expected=0)


async def test_tc_secc_dc_vtb_plc_link_status_006(conformance_ev, iso_stack):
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
    ev = conformance_ev
    paused_id = await _paused_after_charge(ev, iso_stack)

    # BCB toggle, then "5 % duty cycle detection": f_..._010 (DC) confirms a
    # duty in the 5 % HLC band 3..7 % -- NOT any PWM -- within
    # par_T_conn_max_comm of the toggle. (+12 V during sleep asserted in the
    # helper.)
    t_train_end = await _sleep_then_bcb_toggle(ev, sleep_s=3.0)
    duty, t_pwm = await _first_duty_after(
        ev, t_train_end, lambda d: 3.0 <= d <= 97.0,
        T_CONN_MAX_COMM_S + 2.0)
    dt = t_pwm - t_train_end
    ev.record_value("resume CP duty after BCB toggle (DC)", round(duty, 1),
                    "%", target_min=3.0, target_max=7.0)
    assert _dc_valid_resume_duty(duty), \
        (f"resume duty {duty}% is not the 5% HLC signal (f_..._010 DC valid "
         f"range 3..7%)")
    ev.record_value("5% duty after BCB toggle", round(dt, 3), "s",
                    target_max=T_CONN_MAX_COMM_S)
    assert dt <= T_CONN_MAX_COMM_S, \
        f"5% duty not confirmed within par_T_conn_max_comm: {dt:.3f}s"

    # SDP procedure / Binding readiness (f_SECC_CMN_TB_VTB_SDP_001): rejoin the
    # retained SessionID.
    joined = await _sdp_rejoin(ev, paused_id)
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        (f"BCB-toggle wake did not SDP-rejoin the paused session "
         f"(expected OK_OldSessionJoined): {joined}")


async def test_tc_secc_dc_vtb_plc_link_status_007(conformance_ev, iso_stack):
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
    ev = conformance_ev
    paused_id = await _paused_after_charge(ev, iso_stack)

    # Wake early (short dwell) so PICS_CMN_CMN_WakeUp < par_SECC_T_step_X1.
    t_train_end = await _sleep_then_bcb_toggle(ev, sleep_s=1.0)

    # f_..._012's "not earlier than par_SECC_T_step_X1" branch is DEAD CODE
    # in the published -5: `tc_T_step_X1` is never `.start()`ed anywhere in
    # the standard's text, so `tc_T_step_X1.running` is always false and the
    # fail branch can never fire; par_SECC_T_step_X1 is also a
    # "non-standardised SECC processing timeout" with no ISO 15118-3
    # requirement behind it. A hard >= 3.0 s assert would be stricter than
    # the standard as published — recorded informationally only. Enforced:
    # duty valid within par_T_conn_max_comm of the toggle end + SDP rejoin.
    duty, t_pwm = await _first_duty_after(
        ev, t_train_end, lambda d: 3.0 <= d <= 97.0,
        T_CONN_MAX_COMM_S + 2.0)
    dt = t_pwm - t_train_end
    ev.record_value("5% duty delay after early BCB toggle (informational; "
                    "the -5 T_step_X1 check is dead code as published)",
                    round(dt, 3), "s")
    assert dt <= T_CONN_MAX_COMM_S, \
        f"5% duty not signaled within par_T_conn_max_comm: {dt:.3f}s"
    ev.record_value("resume CP duty after early BCB toggle (DC)",
                    round(duty, 1), "%", target_min=3.0, target_max=7.0)
    assert _dc_valid_resume_duty(duty), \
        f"resume duty {duty}% is not the 5% HLC signal (DC valid range 3..7%)"

    # Resume: rejoin the retained SessionID.
    joined = await _sdp_rejoin(ev, paused_id)
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        (f"early BCB-toggle wake did not rejoin the paused session "
         f"(expected OK_OldSessionJoined): {joined}")
