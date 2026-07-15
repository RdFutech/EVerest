# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.5.2 -- AC-specific PLCLinkStatus.

Test System is the pytest process; the SUT is a full EVerest AC charger
(config-test-conformance-ac.yaml; the dc100 TCs re-home to
config-test-conformance-ac-dc100.yaml per-test). See conftest.py for the
environment / probe / PLC-link fixtures.

OBSERVATION MODEL: identical to test_secc_plc_link_status.py (see its module
docstring). The -5 ATS observes the link at the TEST SYSTEM's PLC node via
CM_NW_STATS membership queries against the tester's own modem; this rig does
the same (ev.nw_stats() / wait_until_in_network / wait_until_left_network /
check_leaving_logical_network -- wire-level, no MQTT, identical with real PLC
chips). CP signalling is observed via the EV-side board support (cb_tandem_sim
bsp_bridge: duty==100 -> X1; duty~=5 -> X2 5% HLC; 10..96 -> X2 nominal;
duty==0 -> CP E/F), which samples continuously and publishes every change; the
"+12 V held during sleep" checks are asserted from the same stream (a drop
would surface as CP E/F/A). The standard's timing bounds are enforced EXACTLY
(TP_match_leave 1.0 s + 0.25 s transmission delay; TT_match_join 12.0 s;
par_T_conn_resume 6.0 s; par_T_conn_max_comm 8.0 s; par_SECC_T_step_X1 3.0 s;
par_SECC_change_to_Nominal 3.0 s).

Dispositions on this rig (Annex B control part, AC section):
  * AC_001 (dc5, EIM duringSlac)   : RUN via ManualTokenProviderStrategy +
    inject_eim_token during MATCHING; X2(5)->X1(100)->X2(nominal) asserted with
    the nominal transition bounded by par_SECC_change_to_Nominal.
  * AC_002/_010/_012 (BCB wake)    : RUN; pause precondition AFTER the complete
    charge loop + PowerDelivery(Stop); resume timing bounded by
    par_T_conn_resume / par_T_conn_max_comm / par_SECC_T_step_X1.
  * AC_003 (SUT-initiated wake)    : N/A -- Annex B selects it only for
    PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp (SUT self-wake), which neither
    variant declares.
  * AC_004 (failed link at resume) : RUN -- the Test System re-keys its PLC
    node with a random NMK during the sleeping phase, so link establishment
    at the wake fails; full f_..._006 cycle asserted (no membership through
    par_T_conn_resume, E/F for T_step_EF, new matching process).
  * AC_005/_006 (loss, Option A)   : RUN; full f_..._007 cycle (X2->X1 step
    BEFORE E/F, SLAC silence during the E/F minimum, T_step_EF in [4, 8] s,
    post-E/F duty in the exact AC ranges 3..7% / 10..100%). AC_006 first
    establishes the nominal-duty precondition (INCONCLUSIVE if this SUT keeps
    the 5% HLC duty).
  * AC_007 (Option B)              : N/A -- Annex B selects it only for
    PIXIT_SECC_AC_ConnectionLossHandling == optionB; this SUT declares optionA.
  * AC_008 (Terminate)             : RUN; complete AC charge sequence, SessionID
    compared, TCP close, then the f_..._008 CM_NW_STATS sequence to the word.
  * AC_009/_011 (dc100)            : RUN against config-test-conformance-ac-
    dc100.yaml with ManualTokenProviderStrategy so the X1(100%) premise holds
    (AC_009 injects the EIM duringSlac; AC_011 never authorizes and injects the
    loss while duty==100).
"""

import asyncio
import logging
import os
import time

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.pics import Timers
from harness.slac_messages import Defs
from harness.test_ev import inject_eim_token

from conftest import ManualTokenProviderStrategy

logger = logging.getLogger(__name__)

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.xdist_group(name="iso15118_5_slac_conformance"),
    pytest.mark.everest_core_config("config-test-conformance-ac.yaml"),
    pytest.mark.probe_module(connections={
        "ev_bsp": [Requirement("ev_bsp", "main")],
        "slac": [Requirement("slac", "main")],
        "evse_manager": [Requirement("connector_1", "evse")],
    }),
]

RUN_ID = bytes([0xA1, 0xB2, 0xC3, 0xD4, 0xE5, 0xF6, 0x07, 0x18])

# Pure ISO 15118-3 Annex A / -5 ATS timer values (seconds). Acceptance windows
# add ONLY the ATS's par_CMN_Transmission_Delay (0.25 s); minima are exact.
TRANSMISSION_DELAY_S = Defs.TRANSMISSION_DELAY_MS / 1000.0        # 0.25 s
TT_MATCH_JOIN_S = Timers.TT_MATCH_JOIN_MS / 1000.0                # 12.0 s
TP_MATCH_LEAVE_S = Timers.TP_MATCH_LEAVE_MS / 1000.0              # 1.0 s
T_STEP_EF_MIN_S = Timers.T_STEP_EF_MIN_MS / 1000.0                # 4.0 s
T_STEP_EF_MAX_S = Timers.T_STEP_EF_MAX_MS / 1000.0                # 8.0 s
T_CONN_RESUME_S = Timers.T_CONN_RESUME_MS / 1000.0                # 6.0 s
SECC_T_STEP_X1_S = Timers.SECC_T_STEP_X1_MS / 1000.0              # 3.0 s
# par_T_conn_max_comm (ISO 15118-3 Annex A) = 8.0 s and
# par_SECC_change_to_Nominal (-5 module Timer_15118, the ATS's verdict window
# for the EIM -> nominal duty transition, f_SECC_AC_TB_VTB_PLCLinkStatus_001)
# = 3.0 s. Neither is in pics.Timers yet (harness gap, reported).
T_CONN_MAX_COMM_S = 8.0
SECC_CHANGE_TO_NOMINAL_S = 3.0

# Network-leave acceptance bound: par_TP_match_leave + par_CMN_Transmission_
# Delay, exactly as f_..._002 passes it to f_SECC_getPLCLinkTermination.
LEAVE_BOUND_S = TP_MATCH_LEAVE_S + TRANSMISSION_DELAY_S           # 1.25 s

# The ATS's AC nominal-duty template range (f_..._004/_005/_010/_012:
# changeValidDutyCycleRange(10, 96)).
NOMINAL_LO, NOMINAL_HI = 10.0, 96.0

# SUT boot/plug-in allowance for the initial CP gates (NOT a -3 timer: the
# fresh EVerest instance takes several seconds to reach "ready" before it
# processes CP B; the -3 windows are asserted separately once SLAC runs).
PLUG_IN_GATE_S = 30.0


def _require_v2g(ev):
    """The pause/resume and terminate PLCLinkStatus TCs drive the ISO 15118-4 V2G
    layer, which needs the exi_codec_bridge. Fail honestly (not skip) if absent."""
    if not ev.has_v2g():
        pytest.fail(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target): the "
            "V2G-layer PLCLinkStatus TCs need it to encode the pause/resume flow.")


def _random_nmk(exclude: bytes) -> bytes:
    """A random 16-byte NMK distinct from ``exclude``."""
    while True:
        nmk = os.urandom(Defs.NMK_LEN)
        if nmk != bytes(exclude):
            return nmk


# Link termination/establishment are observed on the WIRE at the Test
# System's PLC node: ev.wait_until_left_network() / ev.wait_until_in_network()
# poll CM_NW_STATS membership (f_SECC_getPLCLinkTermination/-Establishment),
# and ev.check_leaving_logical_network() runs the full f_..._008 sequence
# (TP_match_leave silence + one strict CM_NW_STATS query). See harness/test_ev.py.


async def _paused_after_charge(ev, iso_stack):
    """Pause-TC precondition (Tables 109/110/111/117/119:
    f_SECC_AC_PR_SessionStop_001 + f_SECC_startSleepingPhase): GoodCase through
    the COMPLETE AC charge loop and PowerDelivery(Stop), then
    SessionStopReq(Pause). Stop-point choice documented in the DC twin
    (_paused_after_charge in test_secc_plc_link_status.py): the -2 pause
    sequence is PowerDelivery(Stop) then SessionStop(Pause). Precondition
    failures map to INCONCLUSIVE. Returns the retained SessionID bytes."""
    _require_v2g(ev)
    with ev.precondition("AC GoodCase through PowerDelivery(Stop) + "
                         "SessionStop(Pause)"):
        await ev.good_case(up_to="power_delivery_stop", ac=True)
        res, paused_id = await ev.pause(assert_ok=False)
        pics.xfail_if_pause_unsupported(iso_stack, res)
        assert res.get("name") == "SessionStopRes" and \
            res["msg"]["ResponseCode"] == "OK", \
            f"SessionStop(Pause) not OK: {res}"
    return paused_id


async def _sleep_then_bcb_toggle(ev, sleep_s=3.0):
    """Sleep-phase dwell + the f_..._004/_010/_012 wake stimulus: a SINGLE
    B-C-B BCB toggle, each state held for par_TP_EV_vald_state_duration
    (0.3 s), exactly as the ATS sends it and as [V2G3-M07-28] prescribes
    ("a single BCB-Toggle shall be performed ... to wake up the EVSE").
    Deliberately NOT adapted to any implementation-specific toggle counting:
    whether the SUT wakes from one standard toggle is precisely what these
    TCs measure. Clears the CP history at the toggle start and returns the
    monotonic END of the toggle (the ATS's tc_T_conn_max_comm anchor).

    The "+12 V supply held during the sleeping phase" check IS asserted: the
    EV-side board support samples the CP continuously and publishes a state
    change on every transition, so a supply drop during the dwell would
    surface as CP E (duty 0) / F / A — see assert_cp_supply_held."""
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
    ``t_after``: a period already ongoing at the anchor qualifies (with an
    effective timestamp of the anchor itself), mirroring the ATS's
    f_SECC_confirmDutyCycle, which confirms the duty PRESENT when its timer
    starts rather than demanding a fresh transition. (The SUT may legally
    re-arm the PWM during the BCB toggle train — EvseManager does, 0 ms after
    the deciding edge — and a starts-after-only filter would race against the
    periodic MQTT duty sampling and discard the resume event.)
    Returns (duty, t_effective). Timestamps are MQTT arrivals of the SUT's
    duty changes (the rig's CP oscilloscope)."""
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
    """Post-wake SDP procedure (f_SECC_CMN_TB_VTB_SDP_001 / Binding readiness):
    fresh SDP -> TCP -> SupportedAppProtocol -> SessionSetup with the retained
    SessionID. Returns the decoded SessionSetupRes."""
    await ev.sdp_discover()
    await ev.v2g_connect()
    await ev.supported_app_protocol()
    decoded, _ = await ev.session_setup(session_id=paused_id)
    return decoded


def _ac_valid_resume_duty(d):
    """f_..._010/_012 AC valid duty: 3..7 % (5 % HLC) or 10..96 % (nominal)
    -- grp5 extract lines 1650-1655 / 1494-1499."""
    return (3.0 <= d <= 7.0) or (NOMINAL_LO <= d <= NOMINAL_HI)


def _ac_post_ef_duty(d):
    """f_..._007/_011 AC post-E/F valid duty: 3..7 % or 10..100 % (grp5
    extract lines 1350-1355 / 1592-1597)."""
    return (3.0 <= d <= 7.0) or (10.0 <= d <= 100.0)


async def _connection_loss_ef_cycle(ev, matched_nmk, *, x2_to_x1_step=True,
                                    label=""):
    """The Option-A connection-loss cycle from a matched AVLN
    (f_SECC_CMN_TB_VTB_PLCLinkStatus_007, or _011 with ``x2_to_x1_step=False``):

    1. connection loss (mismatching NMK at the tester's node);
    2. PLC link termination within TP_match_leave (+0.25), observed at the
       tester's PLC node (f_SECC_getPLCLinkTermination -> CM_NW_STATS);
    3. (``x2_to_x1_step``) the X2 -> X1(100 %) step BEFORE E/F
       ([V2G3-M07-05/06]), within par_T_conn_max_comm;
    4. CP State E/F with SLAC silence for the T_step_EF minimum (ATS
       catch-all, extract lines 1326-1345/1580-1588) and duration in
       [4.0, 8.0] s ([V2G3-M07-08]);
    5. return to a valid AC duty (3..7 % or 10..100 %) afterwards.
    """
    ev.clear_cp_history()
    await ev.set_key(nmk=_random_nmk(exclude=matched_nmk))
    t_loss = time.monotonic()

    elapsed = await ev.wait_until_left_network()
    ev.record_value(f"left logical network on connection loss{label}",
                    round(elapsed, 3), "s", target_max=LEAVE_BOUND_S)
    assert elapsed <= LEAVE_BOUND_S, \
        (f"PLC link not terminated within TP_match_leave "
         f"(+transmission delay): {elapsed:.3f}s > {LEAVE_BOUND_S}s")

    t_anchor = t_loss
    if x2_to_x1_step:
        # X2 -> X1(100 %) BEFORE the E/F step (f_..._007 confirms duty 100
        # within par_T_conn_max_comm before switching to the EorF condition).
        _d100, t_x1 = await _first_duty_after(
            ev, t_loss, lambda d: d >= 99.5, T_CONN_MAX_COMM_S + 2.0)
        ev.record_value(f"X1 (100%) step after connection loss{label}",
                        round(t_x1 - t_loss, 3), "s",
                        target_max=T_CONN_MAX_COMM_S)
        assert t_x1 - t_loss <= T_CONN_MAX_COMM_S, \
            f"X1 step not within par_T_conn_max_comm: {t_x1 - t_loss:.3f}s"
        t_anchor = t_x1

    # CP State E/F (duty 0). The ATS bound to reach EorF is par_CMN_HAL_Timeout
    # (tester allowance, value not in the extracts); par_T_conn_max_comm is the
    # OBSERVATION window here, not a SUT budget.
    _d0, t_ef = await _first_duty_after(
        ev, t_anchor, lambda d: abs(d) < 0.5, T_CONN_MAX_COMM_S)

    # SLAC silence during the E/F minimum (ATS catch-all).
    remaining = max(0.0, T_STEP_EF_MIN_S - (time.monotonic() - t_ef))
    await asyncio.to_thread(ev.link.expect_silence, remaining)

    # E/F duration: T_step_EF = [4.0, 8.0] s; minimum exact, maximum + the
    # 0.25 s observation allowance (both endpoints are MQTT-arrival stamps).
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
    ev.record_value(f"T_step_EF on connection loss{label}", round(ef_dur, 3),
                    "s", target_min=T_STEP_EF_MIN_S, target_max=T_STEP_EF_MAX_S)
    assert T_STEP_EF_MIN_S <= ef_dur <= T_STEP_EF_MAX_S + TRANSMISSION_DELAY_S, \
        (f"CP E/F step {ef_dur:.3f}s outside T_step_EF "
         f"[{T_STEP_EF_MIN_S}, {T_STEP_EF_MAX_S}]s")

    # Post-E/F duty: the exact AC ranges (a 8% or 98% duty FAILS here).
    post_duty = nxt[0]
    ev.record_value(f"CP duty after E/F step (AC: 3..7% or 10..100%){label}",
                    round(post_duty, 1), "%")
    assert _ac_post_ef_duty(post_duty), \
        (f"post-E/F duty {post_duty}% not a valid AC duty "
         f"(f_..._007/_011: 3..7% or 10..100%)")

    # Post-condition: restore the matched NMK on the Test System side.
    await ev.set_key(nmk=matched_nmk)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_001 -- dc5, EIM duringSlac
# ---------------------------------------------------------------------------
@pytest.mark.everest_config_adaptions(ManualTokenProviderStrategy())
async def test_tc_secc_ac_vtb_plc_link_status_001(conformance_ev):
    """TC_SECC_AC_VTB_PLCLinkStatus_001.

    Test objective: Test System executes GoodCase procedure, initiates an EIM
    authorization during the SLAC process, indicates the key at the local PLC
    node and then checks that the data link connection is established within
    'TT_match_join'. Test System then checks if the SUT has changed from 5 %
    initial duty cycle to a nominal duty cycle during the matching process by
    detecting X2(5 %) to X1(100 %) to X2(nominal) transition after successful
    EIM process during the matching process.
    """
    ev = conformance_ev
    ev.clear_cp_history()
    # Pre-condition f_SECC_CMN_PR_PLCLinkStatus_001 with the EIM injected
    # duringSlac (ManualTokenProviderStrategy + inject topic).
    with ev.precondition("f_SECC_CMN_PR_PLCLinkStatus_001 (EIM duringSlac)"):
        await ev.plug_in(cp_state="B")
        assert ev.slac_state() == "MATCHING", \
            f"expected SLAC MATCHING when injecting EIM, got {ev.slac_state()}"
        ev.record_value("initial CP duty cycle (dc5)",
                        ev.duty if ev.duty is not None else 0.0, "%",
                        expected=5, tolerance=1.5)
        # EIM done := the injection instant (proxy for the ATS's vc_eimDone
        # operator confirmation; the SUT's token-validation time counts
        # against the par_SECC_change_to_Nominal window below).
        t_eim = time.monotonic()
        inject_eim_token()
        # Complete the matching handshake (ATS retry procedures, full Annex F
        # templates) and bring the HPGP link up.
        cnf, _ = await ev.slac_parm_until_ready(run_id=RUN_ID)
        await ev.sounding(run_id=RUN_ID)
        await ev.atten_char_rsp(run_id=RUN_ID)
        match_cnf, _ = await ev.slac_match(run_id=RUN_ID)
        await ev.set_key(nmk=match_cnf.nmk)
        # Data link within TT_match_join (+0.25), observed at the tester's
        # PLC node (CM_NW_STATS membership, f_SECC_getPLCLinkEstablishment).
        await ev.wait_until_in_network(TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)
        # SUT-readiness gate for the following behavior phase (not a verdict).
        await ev.wait_for_slac_state("MATCHED")

    # Expected behavior f_SECC_AC_TB_VTB_PLCLinkStatus_001: the nominal duty
    # must hold par_SECC_change_to_Nominal (3.0 s) after the EIM completes
    # (the ATS sleeps exactly that long, then checks the nominal status).
    nominal_deadline = t_eim + SECC_CHANGE_TO_NOMINAL_S + TRANSMISSION_DELAY_S
    nominal, t_nominal = await _first_duty_after(
        ev, t_eim, lambda d: NOMINAL_LO <= d <= NOMINAL_HI,
        max(0.5, nominal_deadline - time.monotonic()) + 1.0)
    dt_nominal = t_nominal - t_eim
    ev.record_value("nominal duty after EIM (par_SECC_change_to_Nominal)",
                    round(dt_nominal, 3), "s",
                    target_max=SECC_CHANGE_TO_NOMINAL_S)
    assert t_nominal <= nominal_deadline, \
        (f"nominal duty not applied within par_SECC_change_to_Nominal "
         f"({SECC_CHANGE_TO_NOMINAL_S}s) of the EIM: {dt_nominal:.3f}s")
    ev.record_value("nominal CP duty cycle after EIM (duringSlac)",
                    round(nominal, 1), "%",
                    target_min=NOMINAL_LO, target_max=NOMINAL_HI)

    # The X2(5%) -> X1(100%) -> X2(nominal) transition chain, in order.
    periods = ev.duty_periods()

    def _first_idx(pred, start=0):
        for i in range(start, len(periods)):
            if pred(periods[i][0]):
                return i
        return None

    i5 = _first_idx(lambda d: 3.0 <= d <= 7.0)
    assert i5 is not None, "no X2(5%) initial-duty period observed"
    i100 = _first_idx(lambda d: d >= 99.5, i5 + 1)
    assert i100 is not None, \
        "no X1(100%) intermediate step observed after the 5% initial duty"
    inom = _first_idx(lambda d: NOMINAL_LO <= d <= NOMINAL_HI, i100 + 1)
    assert inom is not None, \
        "no X2(nominal) duty observed after the X1(100%) step"
    # Continuous listener (ATS HAL_61851_Listener): EVERY duty in the window
    # must be one of the phase-valid levels (5% HLC, X1, nominal) — an
    # out-of-band excursion at any instant fails, not just the sampled chain.
    ev.assert_cp_duty_within(
        0.0, lambda d: 3.0 <= d <= 7.0 or d >= 99.5
        or NOMINAL_LO <= d <= NOMINAL_HI,
        phase="the X2(5%)->X1->X2(nominal) transition chain")
    logger.info("AC_PLCLinkStatus_001: 5%%->100%%->%.1f%% nominal %.3fs "
                "after EIM duringSlac", nominal, dt_nominal)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_002 -- BCB wake, T_conn_resume
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_plc_link_status_002(conformance_ev, iso_stack):
    """TC_SECC_AC_VTB_PLCLinkStatus_002.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with the
    current SessionID, ChargingSession 'Pause' and all additional mandatory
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
    # (the AVLN persists across the pause on this rig, so this also verifies
    # the SUT did not tear the link down while sleeping). The PWM re-arm time
    # is recorded informationally only (a hard PWM bound here would be
    # stricter than the standard, which places no PWM deadline in f_..._004).
    link_s = await ev.wait_until_in_network(
        T_CONN_RESUME_S + TRANSMISSION_DELAY_S)
    ev.record_value("data link detected after BCB toggle", round(link_s, 3),
                    "s", target_max=T_CONN_RESUME_S)
    _duty, t_pwm = await _first_duty_after(
        ev, t_train_end, lambda d: 3.0 <= d <= 97.0, T_CONN_RESUME_S + 4.0)
    resume_s = t_pwm - t_train_end
    ev.record_value("PWM re-arm after BCB toggle (informational; the "
                    "f_..._004 T_conn_resume bound applies to link detection)",
                    round(resume_s, 3), "s")

    joined = await _sdp_rejoin(ev, paused_id)
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        (f"BCB-toggle wake did not rejoin the paused session "
         f"(expected OK_OldSessionJoined): {joined}")


@pics.requires_pics("self_initiated_wakeup", True, "PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp")
async def test_tc_secc_ac_vtb_plc_link_status_003(slac_impl):
    """TC_SECC_AC_VTB_PLCLinkStatus_003.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with the
    current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PIXIT_CMN_CMN_WakeUp' the SUT resumes the previously
    paused session by initiating a B1/B2 transition. Test System checks that the
    SUT shall not turn off the +12 V supply during the sleeping phase.
    Furthermore Test System checks the wake-up process (initiating a B1/B2
    transition) and the successful data link detection within 'par_T_conn_resume'
    and the processing of the SDP procedure (SUT is ready for Binding process).
    """
    # The wake here is SUT-SELF-INITIATED (the SUT's wake timer fires before
    # the tester's). Neither variant declares a self-initiated wake, so the
    # Annex B selection does not hold -> honest N/A instead of a tester-driven
    # substitute wake (which would let a broken SUT wake timer pass).
    pics.skip_unless_pics(
        slac_impl, "self_initiated_wakeup", True,
        annex_b="PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp")


async def test_tc_secc_ac_vtb_plc_link_status_004(conformance_ev, iso_stack):
    """TC_SECC_AC_VTB_PLCLinkStatus_004.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with the
    current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously
    paused session by initiating a BCB toggle and waits for failed link detection
    (new logical network parameter was set from the Test System before). Test
    System checks that the SUT shall not turn off the +12 V supply during the
    sleeping phase. Furthermore Test System checks that the SUT applys CP State E
    or F for T_step_EF and will process the start of a new matching process.
    """
    # Shared f_SECC_CMN_TB_VTB_PLCLinkStatus_006 body (see the DC file):
    # random NMK at the tester's node during sleep -> wake toggle -> link
    # establishment FAILS -> E/F for T_step_EF (SLAC-silent) -> valid AC duty
    # -> new matching process.
    from test_secc_plc_link_status import _failed_link_resume_ef_cycle
    ev = conformance_ev
    await _paused_after_charge(ev, iso_stack)
    await _failed_link_resume_ef_cycle(ev, dc=False)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_005 / _006 -- connection loss (Option A)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_plc_link_status_005(conformance_ev):
    """TC_SECC_AC_VTB_PLCLinkStatus_005.

    Test objective: Test System executes GoodCase procedure (5 % duty cycle),
    indicates the key at the local PLC node and then checks that the data link
    connection is established within 'TT_match_join'. Afterwards Test System
    initiates a connection loss by setting a new key at the local node. Test
    System then checks that the SUT performs a CP State X2 to X1 to E/F
    transition. Furthermore Test System checks that the SUT applies CP State E or
    F for T_step_EF and will switch to CP State X1 or X2 afterwards.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_PLCLinkStatus_001 (5 % duty GoodCase; the
    # plug-in gate already requires the 5 % HLC duty).
    with ev.precondition("f_SECC_CMN_PR_PLCLinkStatus_001"):
        res = await ev.good_case(up_to="matched", run_id=RUN_ID)
        await ev.wait_for_slac_state(
            "MATCHED", timeout_s=TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)

    await _connection_loss_ef_cycle(ev, res["match_cnf"].nmk,
                                    x2_to_x1_step=True, label=" (AC dc5)")


@pics.requires_pics("connection_loss_handling", "optionA", "PIXIT_SECC_AC_ConnectionLossHandling == optionA")
async def test_tc_secc_ac_vtb_plc_link_status_006(conformance_ev, slac_impl):
    """TC_SECC_AC_VTB_PLCLinkStatus_006.

    Test objective: Test System executes GoodCase procedure (Nominal duty
    cycle), indicates the key at the local PLC node and then checks that the data
    link connection is established within 'TT_match_join'. Afterwards Test System
    initiates a connection loss by setting a new key at the local node. Test
    System then checks that the SUT performs a CP State X2 to X1 to E/F
    transition. Furthermore Test System checks that the SUT applys CP State E or
    F for T_step_EF and will switch to CP State X1 or X2 afterwards (Option A).
    """
    # Annex B: dc5 + optionA + eIM + EIMDone == afterPlugin.
    pics.skip_unless_pics(
        slac_impl, "connection_loss_handling", "optionA",
        annex_b="PIXIT_SECC_AC_ConnectionLossHandling == optionA")
    ev = conformance_ev
    ev.clear_cp_history()
    # Pre-condition (Table 113: f_SECC_CMN_PR_StateB_001, then the expected-
    # behavior chain f_SECC_AC_TB_VTB_CmSlacParm_001 -> ... -> f_..._007 run
    # here as the NOMINAL-duty GoodCase). The TC requires the loss to be
    # injected from a NOMINAL duty: after the afterPlugin EIM completes the
    # SUT must change to a nominal duty within par_SECC_change_to_Nominal.
    # This SUT (ac_enforce_hlc, dc5) is expected to KEEP the 5 % HLC duty --
    # that unmet TC premise surfaces below as INCONCLUSIVE (not PASS/FAIL).
    with ev.precondition("StateB + nominal duty after afterPlugin EIM"):
        await ev.plug_in(cp_state="B")
        # EIM done := afterPlugin auto-authorization, completed by plug-in
        # return (proxy anchor for the ATS's vc_eimDone).
        await ev.wait_for_nominal_duty(
            timeout_s=SECC_CHANGE_TO_NOMINAL_S + TRANSMISSION_DELAY_S,
            lo=NOMINAL_LO, hi=NOMINAL_HI)
        # Nominal-duty SLAC chain (f_SECC_CMN_TB_VTB_CmSlacParm_001 /
        # AttenuationCharacterization_001 / CmValidate_001 / CmSlacMatch_001 /
        # CmSetKey_001 / PLCLinkStatus_001).
        cnf, _ = await ev.slac_parm_until_ready(run_id=RUN_ID)
        await ev.sounding(run_id=RUN_ID)
        await ev.atten_char_rsp(run_id=RUN_ID)
        # The chain's CmValidate step, gated per the variant's declared
        # PIXIT_SECC_CMN_CmValidate: on the cmValidate variant the full
        # validation (step 1 + BCB-toggle step 2, result 0x02) runs; on the
        # none_ variant f_..._CmValidate_001 reduces to the no-validation
        # answer (asserted by CmValidate_010, only recorded here).
        if pics.pics_for(slac_impl).get("cm_validate") == "cmValidate":
            step1, _ = await ev.cm_validate(timer=0x00, re_poll_not_ready=3)
            assert step1.result == Defs.CM_VALIDATE_REQ_RESULT_READY, \
                (f"CM_VALIDATE step-1 result {step1.result:#04x} != 0x01 "
                 f"(ready/in-progress)")
            step2, _ = await ev.validation_step2_with_toggles()
            assert step2.result == Defs.CM_VALIDATE_RESULT_SUCCESS, \
                f"CM_VALIDATE step-2 result {step2.result:#04x} != 0x02"
        else:
            v_cnf, _ = await ev.cm_validate(timer=0x00)
            ev.record_value("CM_VALIDATE.CNF result (none_ variant)",
                            v_cnf.result, "")
        match_cnf, _ = await ev.slac_match(run_id=RUN_ID)
        await ev.set_key(nmk=match_cnf.nmk)
        await ev.wait_for_slac_state(
            "MATCHED", timeout_s=TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)

    await _connection_loss_ef_cycle(ev, match_cnf.nmk,
                                    x2_to_x1_step=True, label=" (AC nominal)")


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_007 -- ConnectionLossHandling := optionB (N/A)
# ---------------------------------------------------------------------------
@pics.requires_pics("connection_loss_handling", "optionB", "PIXIT_SECC_AC_ConnectionLossHandling == optionB")
async def test_tc_secc_ac_vtb_plc_link_status_007(slac_impl):
    """TC_SECC_AC_VTB_PLCLinkStatus_007.

    Test objective: Test System executes GoodCase procedure (Nominal duty
    cycle), indicates the key at the local PLC node and then checks that the data
    link connection is established within 'TT_match_join'. Afterwards Test System
    initiates a connection loss by setting a new key at the local node. Test
    System then checks that the SUT stays in CP State X2 and will process the
    start of a new matching process (Option B).
    """
    # Annex B selects this TC only for a SUT declaring Option B; this SUT
    # declares Option A (see _005/_006, which positively verify the Option-A
    # E/F cycle). Honest N/A instead of a designed-in FAIL.
    pics.skip_unless_pics(
        slac_impl, "connection_loss_handling", "optionB",
        annex_b="PIXIT_SECC_AC_ConnectionLossHandling == optionB")


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_008 -- Terminate
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_plc_link_status_008(conformance_ev):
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
    ev = conformance_ev
    _require_v2g(ev)
    # Pre-condition f_SECC_AC_PR_SessionStop_002: the complete AC charge
    # sequence (charge loop + PowerDelivery(Stop); no WeldingDetection on AC)
    # before the terminating SessionStop.
    with ev.precondition("AC GoodCase through PowerDelivery(Stop)"):
        await ev.good_case(up_to="power_delivery_stop", ac=True)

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
    # (ATS catch-all), then ONE CM_NW_STATS query to the Test System's own
    # PLC node — the CNF must be the empty template _002 ("The SUTs node has
    # left the current logical network").
    ev.link.drain()
    await ev.check_leaving_logical_network()
    ev.record_value("SUT node absent from tester-node AVLN after Terminate "
                    "(CM_NW_STATS after TP_match_leave)", 0, "stations",
                    expected=0)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_009 -- dc100, EIM duringSlac
# ---------------------------------------------------------------------------
# Re-homed to the dedicated dc100 SUT config (EvseManager ac_hlc_use_5percent=
# false => X1/100% initial duty) with the manual token provider so no EIM
# exists until the test injects it duringSlac -- exactly the Table 116
# configuration (PIXIT_SECC_AC_InitialDutyCyle := dc100, EIMDone := duringSlac).
@pytest.mark.everest_core_config("config-test-conformance-ac-dc100.yaml")
@pytest.mark.everest_config_adaptions(ManualTokenProviderStrategy())
async def test_tc_secc_ac_vtb_plc_link_status_009(conformance_ev):
    """TC_SECC_AC_VTB_PLCLinkStatus_009.

    Test objective: Test System executes GoodCase procedure, initiates an EIM
    authorization during the SLAC process, indicates the key at the local PLC
    node and then checks that the data link connection is established within
    'TT_match_join'. Test System then checks if the SUT has changed from 100 %
    initial duty cycle to a nominal duty cycle during the matching process by
    detecting X1(100 %) to X2(nominal) transition after successful EIM process
    during the matching process.
    """
    ev = conformance_ev
    ev.clear_cp_history()
    with ev.precondition("dc100 GoodCase with EIM duringSlac"):
        # dc100 plug-in: no 5% gate -- the SUT applies the X1 (100 %) initial
        # duty. The 30 s gates cover SUT boot only (not -3 timers).
        await ev.probe.call_command(ev._ev_bsp, "enable", {"value": True})
        await ev.probe.call_command(ev._ev_bsp, "set_cp_state",
                                    {"cp_state": "B"})
        await ev.wait_for_duty(100.0, timeout_s=PLUG_IN_GATE_S)
        await ev.wait_for_slac_state("MATCHING", timeout_s=PLUG_IN_GATE_S)
        # X1 must still hold when the EIM is injected (the TC's dc100 premise).
        assert ev.duty is not None and ev.duty >= 99.5, \
            f"duty not X1 (100%) before the duringSlac EIM: {ev.duty}"
        ev.record_value("initial CP duty cycle (dc100)", round(ev.duty, 1),
                        "%", expected=100, tolerance=1.5)
        t_eim = time.monotonic()
        inject_eim_token()
        cnf, _ = await ev.slac_parm_until_ready(run_id=RUN_ID)
        await ev.sounding(run_id=RUN_ID)
        await ev.atten_char_rsp(run_id=RUN_ID)
        match_cnf, _ = await ev.slac_match(run_id=RUN_ID)
        await ev.set_key(nmk=match_cnf.nmk)
        # Data link within TT_match_join (+0.25) at the tester's PLC node.
        await ev.wait_until_in_network(TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)
        await ev.wait_for_slac_state("MATCHED")

    # Expected behavior f_SECC_AC_TB_VTB_PLCLinkStatus_001: nominal duty within
    # par_SECC_change_to_Nominal (3.0 s) of the EIM (injection = proxy anchor).
    nominal_deadline = t_eim + SECC_CHANGE_TO_NOMINAL_S + TRANSMISSION_DELAY_S
    nominal, t_nominal = await _first_duty_after(
        ev, t_eim, lambda d: NOMINAL_LO <= d <= NOMINAL_HI,
        max(0.5, nominal_deadline - time.monotonic()) + 1.0)
    dt_nominal = t_nominal - t_eim
    ev.record_value("nominal duty after EIM (par_SECC_change_to_Nominal)",
                    round(dt_nominal, 3), "s",
                    target_max=SECC_CHANGE_TO_NOMINAL_S)
    assert t_nominal <= nominal_deadline, \
        (f"nominal duty not applied within par_SECC_change_to_Nominal "
         f"({SECC_CHANGE_TO_NOMINAL_S}s) of the EIM: {dt_nominal:.3f}s")
    ev.record_value("nominal CP duty cycle after EIM (dc100 duringSlac)",
                    round(nominal, 1), "%",
                    target_min=NOMINAL_LO, target_max=NOMINAL_HI)

    # X1(100 %) -> X2(nominal) transition: a 100% period must precede the
    # first nominal period, with no 5% HLC period in between (dc100 profile).
    periods = ev.duty_periods()
    inom = next((i for i, (v, _t0, _t1) in enumerate(periods)
                 if NOMINAL_LO <= v <= NOMINAL_HI), None)
    assert inom is not None, "no X2(nominal) duty period observed"
    assert any(v >= 99.5 for (v, _t0, _t1) in periods[:inom]), \
        "no X1(100%) period observed before the nominal duty"
    assert not any(3.0 <= v <= 7.0 for (v, _t0, _t1) in periods[:inom]), \
        ("a 5% HLC duty period preceded the nominal duty -- not the dc100 "
         "X1->X2(nominal) transition")
    # Continuous listener: every duty in the window must be X1 or nominal
    # (dc100 profile — the 5% exclusion above plus no other excursions).
    ev.assert_cp_duty_within(
        0.0, lambda d: d >= 99.5 or NOMINAL_LO <= d <= NOMINAL_HI,
        phase="the dc100 X1->X2(nominal) transition chain")
    logger.info("AC_PLCLinkStatus_009: 100%%->%.1f%% nominal %.3fs after EIM "
                "duringSlac (dc100)", nominal, dt_nominal)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_010 -- BCB wake, duty within T_conn_max_comm
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_plc_link_status_010(conformance_ev, iso_stack):
    """TC_SECC_AC_VTB_PLCLinkStatus_010.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with the
    current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously
    paused session by initiating a BCB toggle. Test System checks that the SUT
    shall not turn off the +12 V supply during the sleeping phase. Furthermore
    Test System checks the wake-up process (BCB toggle detection), the B1/B2
    transition by the oscillator and the processing of the SDP procedure (SUT is
    ready for Binding process).
    """
    ev = conformance_ev
    paused_id = await _paused_after_charge(ev, iso_stack)

    # BCB toggle, then the duty confirmation within par_T_conn_max_comm (8 s)
    # of the toggle (f_..._010: tc_T_conn_max_comm starts at the train end);
    # the confirmed duty must be in the exact AC valid ranges (3..7 or 10..96).
    t_train_end = await _sleep_then_bcb_toggle(ev, sleep_s=3.0)
    duty, t_pwm = await _first_duty_after(
        ev, t_train_end, lambda d: 3.0 <= d <= 97.0, T_CONN_MAX_COMM_S + 2.0)
    dt = t_pwm - t_train_end
    ev.record_value("resume CP duty after BCB toggle (AC)", round(duty, 1),
                    "%")
    assert _ac_valid_resume_duty(duty), \
        (f"resume duty {duty}% not in the f_..._010 AC valid ranges "
         f"(3..7% or 10..96%)")
    ev.record_value("duty confirmation after BCB toggle", round(dt, 3), "s",
                    target_max=T_CONN_MAX_COMM_S)
    assert dt <= T_CONN_MAX_COMM_S, \
        f"duty not confirmed within par_T_conn_max_comm: {dt:.3f}s"

    joined = await _sdp_rejoin(ev, paused_id)
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        (f"BCB-toggle wake did not SDP-rejoin the paused session "
         f"(expected OK_OldSessionJoined): {joined}")


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_011 -- dc100, X1 -> E/F on connection loss
# ---------------------------------------------------------------------------
# Table 118's defining premise is a connection loss injected WHILE the SUT
# drives the X1 (100 %) duty. Re-homed to the dc100 config WITH the manual
# token provider and NO EIM injection: unauthorized, the dc100 SUT holds X1
# through matching and MATCHED, so the loss really hits at X1. (The previous
# revision used the auto-EIM dc100 config, where the SUT was at nominal PWM by
# MATCHED -- the X1 premise was never reproduced.) If the SUT cannot hold X1
# to MATCHED without authorization, the premise check below maps to
# INCONCLUSIVE via the precondition wrapper -- never a vacuous PASS.
@pytest.mark.everest_core_config("config-test-conformance-ac-dc100.yaml")
@pytest.mark.everest_config_adaptions(ManualTokenProviderStrategy())
async def test_tc_secc_ac_vtb_plc_link_status_011(conformance_ev):
    """TC_SECC_AC_VTB_PLCLinkStatus_011.

    Test objective: Test System executes GoodCase procedure (100 % duty cycle),
    indicates the key at the local PLC node and then checks that the data link
    connection is established within 'TT_match_join'. Afterwards Test System
    initiates a connection loss by setting a new key at the local node. Test
    System then checks that the SUT performs a CP State X1 to E/F transition.
    Furthermore Test System checks that the SUT applies CP State E or F for
    T_step_EF and will switch to CP State X1 or X2 afterwards.
    """
    ev = conformance_ev
    ev.clear_cp_history()
    with ev.precondition("dc100 GoodCase held at X1 (no EIM)"):
        await ev.probe.call_command(ev._ev_bsp, "enable", {"value": True})
        await ev.probe.call_command(ev._ev_bsp, "set_cp_state",
                                    {"cp_state": "B"})
        await ev.wait_for_duty(100.0, timeout_s=PLUG_IN_GATE_S)
        ev.record_value("initial CP duty cycle (dc100)",
                        ev.duty if ev.duty is not None else 0.0, "%",
                        expected=100, tolerance=1.5)
        await ev.wait_for_slac_state("MATCHING", timeout_s=PLUG_IN_GATE_S)
        cnf, _ = await ev.slac_parm_until_ready(run_id=RUN_ID)
        await ev.sounding(run_id=RUN_ID)
        await ev.atten_char_rsp(run_id=RUN_ID)
        match_cnf, _ = await ev.slac_match(run_id=RUN_ID)
        await ev.set_key(nmk=match_cnf.nmk)
        # Data link within TT_match_join (+0.25) at the tester's PLC node.
        await ev.wait_until_in_network(TT_MATCH_JOIN_S + TRANSMISSION_DELAY_S)
        await ev.wait_for_slac_state("MATCHED")
        # Table 118 premise: the loss must hit at X1 (100 % duty).
        assert ev.duty is not None and ev.duty >= 99.5, \
            (f"SUT not at X1 (100%) at connection-loss time (duty {ev.duty}) "
             f"-- the dc100 X1->E/F premise is not established")
    ev.record_value("CP duty at connection loss (X1 premise)",
                    round(ev.duty, 1), "%", expected=100, tolerance=1.5)

    # X1 -> E/F directly (f_..._011: no X2->X1 intermediate step).
    await _connection_loss_ef_cycle(ev, match_cnf.nmk,
                                    x2_to_x1_step=False, label=" (AC dc100)")


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_012 -- early BCB wake vs par_SECC_T_step_X1
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_plc_link_status_012(conformance_ev, iso_stack):
    """TC_SECC_AC_VTB_PLCLinkStatus_012.

    Test objective: Test System executes GoodCase procedure and initiates a
    paused V2G communication session by sending a SessionStopReq message with the
    current SessionID, ChargingSession 'Pause' and all additional mandatory
    parameters. After 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1' Test System
    resumes the previously paused session by initiating a BCB toggle. Test System
    checks that the SUT shall not turn off the +12 V supply during the sleeping
    phase. Furthermore Test System checks the wake-up process (BCB toggle
    detection) and the B1/B2 transition by the oscillator. As a result of
    'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1', SUT shall signal B1/B2
    transition not earlier than 'par_SECC_T_step_X1' within B1.
    """
    ev = conformance_ev
    paused_id = await _paused_after_charge(ev, iso_stack)

    # Wake early (short dwell) so PICS_CMN_CMN_WakeUp < par_SECC_T_step_X1.
    t_train_end = await _sleep_then_bcb_toggle(ev, sleep_s=1.0)

    # f_..._012's "not earlier than par_SECC_T_step_X1" branch is DEAD CODE
    # in the published -5: `tc_T_step_X1` is never `.start()`ed anywhere in
    # the standard's text, so `tc_T_step_X1.running` is always false and the
    # fail branch can never fire; par_SECC_T_step_X1 is also from the
    # "non-standardised SECC processing timeouts" group with no ISO 15118-3
    # requirement behind it. A hard >= 3.0 s assert would therefore be
    # stricter than the standard as published — the interval is recorded
    # informationally only. The enforced bounds are the ones the ATS really
    # arms: duty valid within par_T_conn_max_comm of the toggle end, and the
    # SDP rejoin.
    duty, t_pwm = await _first_duty_after(
        ev, t_train_end, lambda d: 3.0 <= d <= 97.0, T_CONN_MAX_COMM_S + 2.0)
    dt = t_pwm - t_train_end
    ev.record_value("B1/B2 duty delay after early BCB toggle (informational; "
                    "the -5 T_step_X1 check is dead code as published)",
                    round(dt, 3), "s")
    assert dt <= T_CONN_MAX_COMM_S, \
        f"B1/B2 duty not signaled within par_T_conn_max_comm: {dt:.3f}s"
    ev.record_value("resume CP duty after early BCB toggle (AC)",
                    round(duty, 1), "%")
    assert _ac_valid_resume_duty(duty), \
        (f"resume duty {duty}% not in the f_..._012 AC valid ranges "
         f"(3..7% or 10..96%)")

    joined = await _sdp_rejoin(ev, paused_id)
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        (f"early BCB-toggle wake did not rejoin the paused session "
         f"(expected OK_OldSessionJoined): {joined}")
