# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.5.2 -- AC-specific PLCLinkStatus.

Test System is the pytest process; the SUT is a full EVerest AC charger
(config-test-conformance-ac.yaml). See conftest.py for the environment / probe /
PLC-link fixtures.

These TCs observe the SUT-driven AC control pilot (5% / nominal / X1 / E-F,
T_step_EF) via the CP-history APIs on the ConformanceTestEv. CP-wire semantics
(cb_tandem_sim bsp_bridge): duty==100 -> X1 (oscillator off); duty~=5 -> X2 5%
HLC; 8<=duty<=97 -> X2 nominal PWM; duty==0 -> CP State E/F step (only F emits a
bsp_event "F").

Implementability on this rig (ISO 15118-5 Annex B.1.1 AC control part):
  * AC_PLCLinkStatus_005, _006 : connection-loss -> CP E/F cycle (Option A).
    IMPLEMENTED -- link-down is driven via a mismatching NMK (set_key) and the
    resulting CP E/F step is observed on the CP history.
  * AC_PLCLinkStatus_001 : EIMDone := duringSlac (dc5). IMPLEMENTED and PASSES
    via the DummyTokenProviderManual inject topic (ManualTokenProviderStrategy
    config adaption + inject_eim_token during the SLAC matching phase): the SUT
    steps X2(5%)->X1(100%)->X2(nominal) after the EIM.
  * AC_PLCLinkStatus_009 : EIMDone := duringSlac but dc100. IMPLEMENTED (runs the
    duringSlac injection) but XFAILs -- it assumes a dc100 initial duty; this SUT
    is a dc5 profile (ac_hlc_use_5percent) so the 100% initial duty precondition
    is never met (cf. _011, CmSlacParm_003).
  * AC_PLCLinkStatus_007 : ConnectionLossHandling := optionB. RUN -- drives a
    connection loss and asserts the Option-B observation (SUT stays in CP X2, no
    CP E/F step). This SUT implements Option A, so the assertion FAILS honestly.
  * AC_PLCLinkStatus_011 : dc100 profile. NOT APPLICABLE -- this SUT is a dc5
    profile (ac_hlc_use_5percent=true).
  * AC_PLCLinkStatus_002, _003, _010, _012 : RUN -- drive the V2G-layer pause ->
    wake (BCB toggle / B1-B2 CP transition) -> rejoin the retained SessionID and
    assert OK_OldSessionJoined. The +12 V-held and precise CP-state timing are not
    instrumented on this rig (documented in each TC's assert message).
  * AC_PLCLinkStatus_004 : RUN -- pause + a mismatching (new) logical-network key +
    wake, asserting the SUT does NOT rejoin (failed link detection). This SIL keeps
    the link MATCHED across a pause, so the assertion FAILS honestly.
  * AC_PLCLinkStatus_008 : RUN -- SessionStop(Terminate) -> SessionStopRes(OK) +
    TCP close, then assert the SECC leaves MATCHED (CM_NW_STATS not instrumented;
    slac-state leave is the proxy). FAILS honestly if the SUT stays MATCHED.
"""

import asyncio
import logging
import os
import time

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.slac_messages import Defs
from harness.pics import Timers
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

# Pure ISO 15118-3 Annex A budgets (seconds).
TT_MATCH_JOIN_S = Timers.TT_MATCH_JOIN_MS / 1000.0    # 12.0 s
T_STEP_EF_MIN_S = Timers.T_STEP_EF_MIN_MS / 1000.0    # 4.0 s
T_STEP_EF_MAX_S = Timers.T_STEP_EF_MAX_MS / 1000.0    # 8.0 s

# SIL margin: on-wire budgets plus MQTT/stack propagation (SLAC link-status poll
# -> EvseManager error routine -> CP wire). Applied to assertion windows only.
SIL_TIMING_MARGIN_S = 1.0
# The MatchedState link-status poll interval the SUT is configured with
# (EvseSlac link_status.poll_in_matched_state_ms default = 1000 ms): the SUT
# needs up to one poll to notice the link is down before starting the routine.
POLL_IN_MATCHED_S = 1.0
# Window to observe the SUT-driven CP E/F step after a connection loss: link-down
# detection (poll) + the error routine reaching the E/F step, plus SIL margin.
CONN_LOSS_EF_WINDOW_S = POLL_IN_MATCHED_S + 6.0 + SIL_TIMING_MARGIN_S

# TP_match_leave (1.0 s wire budget) + a clearly-labelled SIL propagation margin
# for the observable slac-state change (CP/link event -> ev_bsp -> EvseManager ->
# SLAC reset -> IdleState, each hop over MQTT). See test_secc_plc_link_status.py.
TP_MATCH_LEAVE_S = Timers.TP_MATCH_LEAVE_MS / 1000.0   # 1.0 s
LEAVE_WINDOW_S = TP_MATCH_LEAVE_S + POLL_IN_MATCHED_S + 5.0


def _require_v2g(ev):
    """The pause/resume and terminate PLCLinkStatus TCs drive the ISO 15118-4 V2G
    layer, which needs the exi_codec_bridge. Fail honestly (not skip) if absent."""
    if not ev.has_v2g():
        pytest.fail(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target): the "
            "V2G-layer PLCLinkStatus TCs need it to encode the pause/resume flow.")


async def _pause_then_resume(ev, iso_stack, wake, sleep_s=3.0):
    """Shared pause/resume body for the AC PLCLinkStatus V2G-layer TCs: run the AC
    GoodCase through SessionSetup + payment selection, SessionStop(Pause), wake the
    SUT (BCB toggle / B1-B2 CP transition), and rejoin the retained SessionID via a
    fresh SDP -> TCP -> SupportedAppProtocol -> SessionSetup. Returns the decoded
    resume SessionSetupRes (caller asserts OK_OldSessionJoined). The SLAC-family HLC
    is always Evse15118D20 (pause/resume supported); the legacy-stack gate is a
    no-op on d20 and kept only for provenance."""
    _require_v2g(ev)
    setup = await ev.good_case(up_to="session", ac=True)
    assert setup["session_res"]["msg"]["ResponseCode"] == "OK_NewSessionEstablished", \
        f"SessionSetup precondition not OK_NewSessionEstablished: {setup['session_res']}"
    await ev.service_discovery()
    await ev.payment_service_selection()
    res, paused_id = await ev.pause(assert_ok=False)
    pics.xfail_if_pause_unsupported(iso_stack, res)
    assert res.get("name") == "SessionStopRes" and res["msg"]["ResponseCode"] == "OK", \
        f"SessionStop(Pause) not OK: {res}"
    joined = await ev.wake_and_resume(previous_session_id=paused_id, wake=wake,
                                      sleep_s=sleep_s)
    return joined, paused_id


def _random_nmk(exclude: bytes) -> bytes:
    """A random 16-byte NMK distinct from ``exclude``."""
    while True:
        nmk = os.urandom(Defs.NMK_LEN)
        if nmk != bytes(exclude):
            return nmk


async def _wait_until_left_matched(ev, timeout_s):
    """Poll the SECC slac state until it is no longer MATCHED. Returns the
    elapsed seconds. Assumes the state is MATCHED when called."""
    t0 = time.monotonic()
    deadline = t0 + timeout_s
    while time.monotonic() < deadline:
        if ev.slac_state() != "MATCHED":
            return time.monotonic() - t0
        await asyncio.sleep(0.05)
    raise TimeoutError(
        f"SECC did not leave MATCHED within {timeout_s}s "
        f"(history {ev.slac_states})")


async def _connection_loss_ef_cycle(ev):
    """Shared body for AC_PLCLinkStatus_005/_006: bring up a matched AVLN, then
    force a connection loss by programming a mismatching NMK, and assert the SUT
    runs the AC error routine -- CP E/F step for T_step_EF, then back to X1/X2 --
    and leaves the logical network."""
    res = await ev.good_case(up_to="matched", run_id=RUN_ID)
    await ev.wait_for_slac_state(
        "MATCHED", timeout_s=TT_MATCH_JOIN_S + SIL_TIMING_MARGIN_S)
    matched_nmk = res["match_cnf"].nmk

    # Fresh CP-history window: only the connection-loss activity from here on.
    ev.clear_cp_history()

    # Initiate the connection loss: program a DIFFERENT random NMK on the EV
    # modem so the two modems no longer share the AVLN key -> the HPGP link
    # drops. The SUT's MatchedState link-status poll detects it and requests the
    # error routine.
    new_nmk = _random_nmk(exclude=matched_nmk)
    await ev.set_key(nmk=new_nmk)

    # The SUT applies CP State E or F for T_step_EF (observed as a duty==0 step,
    # F emitting a bsp_event) and then switches to X1 or X2 afterwards.
    await ev.wait_for_cp_event("F", timeout_s=CONN_LOSS_EF_WINDOW_S)
    left_s = await _wait_until_left_matched(
        ev, timeout_s=CONN_LOSS_EF_WINDOW_S)
    logger.info("SECC left MATCHED %.3fs after connection loss", left_s)

    # Wait for the E/F (duty 0) step to complete and the SUT to return to a CP
    # X1 (duty 100) or X2 (5%/nominal) duty afterwards -- i.e. any non-zero duty
    # observed AFTER the duty==0 step.
    return_deadline = time.monotonic() + \
        T_STEP_EF_MAX_S + POLL_IN_MATCHED_S + SIL_TIMING_MARGIN_S
    while time.monotonic() < return_deadline:
        if any(abs(v) < 0.5 and t1 is not None
               for (v, t0, t1) in ev.duty_periods()):
            break  # the duty==0 (E/F) step has ended and a later duty followed
        await asyncio.sleep(0.1)

    ef_periods = [t1 - t0 for (v, t0, t1) in ev.duty_periods()
                  if abs(v) < 0.5 and t1 is not None]
    assert ef_periods, "no CP E/F (duty 0) step observed after connection loss"
    ev.record_measurement("T_step_EF on connection loss (AC)", ef_periods[0],
                          budget_name=None)
    assert T_STEP_EF_MIN_S - SIL_TIMING_MARGIN_S <= ef_periods[0] \
        <= T_STEP_EF_MAX_S + SIL_TIMING_MARGIN_S, \
        (f"CP E/F step {ef_periods[0]:.3f}s outside T_step_EF window "
         f"[{T_STEP_EF_MIN_S},{T_STEP_EF_MAX_S}]s (+SIL margin)")
    final_duty = ev.duty
    ev.record_value("CP duty after E/F step (return to X1/X2)",
                    round(final_duty, 1) if final_duty is not None else 0.0,
                    "%", target_min=0.5)
    assert final_duty is not None and abs(final_duty) > 0.5, \
        f"SUT did not return to CP X1/X2 after the E/F step (duty {final_duty})"

    # Restore the previous (matched) NMK on the Test System side.
    await ev.set_key(nmk=matched_nmk)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_005 / _006 -- connection-loss CP E/F cycle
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
    await _connection_loss_ef_cycle(conformance_ev)


async def test_tc_secc_ac_vtb_plc_link_status_006(conformance_ev):
    """TC_SECC_AC_VTB_PLCLinkStatus_006.

    Test objective: Test System executes GoodCase procedure (Nominal duty
    cycle), indicates the key at the local PLC node and then checks that the data
    link connection is established within 'TT_match_join'. Afterwards Test System
    initiates a connection loss by setting a new key at the local node. Test
    System then checks that the SUT performs a CP State X2 to X1 to E/F
    transition. Furthermore Test System checks that the SUT applys CP State E or
    F for T_step_EF and will switch to CP State X1 or X2 afterwards (Option A).
    """
    await _connection_loss_ef_cycle(conformance_ev)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_001 / _009 -- EIMDone := duringSlac
# ---------------------------------------------------------------------------
# Window to observe the SUT-driven CP duty transition after the EIM authorization
# is injected during SLAC matching (before the SLAC-init timeout, so the unrelated
# init-timeout routine is not mis-attributed).
EIM_DURING_SLAC_WINDOW_S = 15.0


async def _eim_during_slac_matched(ev):
    """Shared body for AC_PLCLinkStatus_001/_009: run the GoodCase SLAC procedure
    and inject an EIM authorization WHILE matching is in progress (duringSlac),
    then drive the local key and confirm the SUT reaches MATCHED within
    TT_match_join. Leaves a fresh CP history (cleared at plug-in) so the caller
    can assert the SUT's initial-duty -> nominal transition."""
    ev.clear_cp_history()
    # GoodCase: plug in, CP State B; SUT applies its AC initial duty and SLAC
    # enters MATCHING.
    await ev.plug_in(cp_state="B")

    # EIMDone := duringSlac: post the ProvidedIdToken on the manual token provider
    # inject topic while SLAC is MATCHING (before match completes).
    assert ev.slac_state() == "MATCHING", \
        f"expected SLAC MATCHING when injecting EIM, got {ev.slac_state()}"
    inject_eim_token()

    # Complete the SLAC matching handshake and bring the HPGP link up.
    cnf, _ = await ev.slac_parm(run_id=RUN_ID)
    assert cnf is not None and cnf.run_id == RUN_ID
    await ev.sounding(run_id=RUN_ID)
    await ev.atten_char_rsp(run_id=RUN_ID)
    match_cnf, _ = await ev.slac_match(run_id=RUN_ID)
    assert match_cnf is not None and match_cnf.run_id == RUN_ID
    # Indicate the key at the local PLC node -> the data link comes up and the
    # SECC shall reach MATCHED within TT_match_join.
    await ev.set_key(nmk=match_cnf.nmk)
    await ev.wait_for_slac_state(
        "MATCHED", timeout_s=TT_MATCH_JOIN_S + SIL_TIMING_MARGIN_S)
    return match_cnf


# Implemented via the DummyTokenProviderManual inject topic: the EIM token is
# posted WHILE SLAC is MATCHING (duringSlac). With the 5% HLC cycle running the
# EVerest AC SUT completes the EIM authorization, matches, and then steps the CP
# from X2(5%) via X1(100%) to a nominal X2 duty -- exactly the transition this TC
# requires. (Contrast CmSlacParm_001, EIMDone afterPlugin, where ac_enforce_hlc
# keeps the 5% duty; a duringSlac EIM instead drives the nominal transition.)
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
    await _eim_during_slac_matched(ev)

    # Initial duty is the 5% (X2) HLC cycle (dc5 profile).
    ev.record_value("initial CP duty cycle (dc5)",
                    ev.duty if ev.duty is not None else 0.0, "%",
                    expected=5, tolerance=1.5)

    # X2(5%) -> X1(100%) -> X2(nominal) after the EIM during matching.
    await ev.wait_for_duty(100.0, timeout_s=EIM_DURING_SLAC_WINDOW_S)
    nominal = await ev.wait_for_nominal_duty(timeout_s=EIM_DURING_SLAC_WINDOW_S)
    ev.record_value("nominal CP duty cycle after EIM (duringSlac)",
                    round(nominal, 1), "%", target_min=8.0, target_max=97.0)
    logger.info("AC_PLCLinkStatus_001: nominal duty %.1f%% after EIM duringSlac",
                nominal)


# XFAIL (dc100 precondition not met): this TC assumes a dc100 initial duty cycle
# stepping X1(100%)->X2(nominal) after EIM during matching. This SUT is a dc5
# profile (ac_hlc_use_5percent=true): it applies the 5% HLC initial duty, never
# 100%, so the dc100 precondition is never satisfied (cf. _011, CmSlacParm_003,
# both skip_not_applicable for dc100). The duringSlac EIM mechanism itself works
# and the nominal transition IS driven (verified by _001 on the dc5 path); only
# the 100% initial-duty assertion fails -> xfail. Kept running (boots the SUT +
# injects the token duringSlac) rather than skipped, per the honest-result rule.
@pytest.mark.everest_config_adaptions(ManualTokenProviderStrategy())
@pytest.mark.xfail(
    reason="dc100 precondition not met: TC assumes a 100% initial duty cycle, "
           "but this SUT is a dc5 profile (ac_hlc_use_5percent) and applies the "
           "5% HLC initial duty, never 100% (cf. _011, CmSlacParm_003). The "
           "EIM-duringSlac mechanism and the nominal transition themselves work "
           "(see _001); only the 100% initial-duty assertion fails.",
    strict=False)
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
    await _eim_during_slac_matched(ev)

    # ATS expectation: a 100% (X1) initial duty stepping to a nominal (X2) duty
    # after the EIM during matching. (This dc5 SUT applies a 5% initial duty, not
    # 100% -- the dc100 precondition is not met; see the xfail note.)
    ev.record_value("initial CP duty cycle (expected dc100)",
                    ev.duty if ev.duty is not None else 0.0, "%",
                    expected=100, tolerance=1.5)
    assert abs((ev.duty or 0) - 100.0) <= 1.5, \
        f"expected 100% initial duty (dc100), got {ev.duty}"
    nominal = await ev.wait_for_nominal_duty(timeout_s=EIM_DURING_SLAC_WINDOW_S)
    ev.record_value("nominal CP duty cycle after EIM (duringSlac)",
                    round(nominal, 1), "%", target_min=8.0, target_max=97.0)
    logger.info("AC_PLCLinkStatus_009: nominal duty %.1f%% after EIM duringSlac",
                nominal)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_007 -- ConnectionLossHandling := optionB (N/A)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_plc_link_status_007(conformance_ev):
    """TC_SECC_AC_VTB_PLCLinkStatus_007.

    Test objective: Test System executes GoodCase procedure (Nominal duty
    cycle), indicates the key at the local PLC node and then checks that the data
    link connection is established within 'TT_match_join'. Afterwards Test System
    initiates a connection loss by setting a new key at the local node. Test
    System then checks that the SUT stays in CP State X2 and will process the
    start of a new matching process (Option B).

    Driven and asserted for Option B (ConnectionLossHandling := optionB): after a
    connection loss the SUT must STAY in CP State X2 (no CP E/F step) and restart
    matching. This SUT implements Option A (CP E/F step, see _005/_006), so the
    "no E/F step" assertion FAILS honestly here.
    """
    ev = conformance_ev
    res = await ev.good_case(up_to="matched", run_id=RUN_ID)
    await ev.wait_for_slac_state(
        "MATCHED", timeout_s=TT_MATCH_JOIN_S + SIL_TIMING_MARGIN_S)
    matched_nmk = res["match_cnf"].nmk

    # Fresh CP-history window, then initiate the connection loss (mismatching NMK).
    ev.clear_cp_history()
    new_nmk = _random_nmk(exclude=matched_nmk)
    await ev.set_key(nmk=new_nmk)

    # Option B: no CP E/F (duty 0) step must appear -- the SUT stays in X2 and
    # restarts matching. Dwell the connection-loss window then check the CP history.
    await asyncio.sleep(CONN_LOSS_EF_WINDOW_S)
    ef_periods = [t1 - t0 for (v, t0, t1) in ev.duty_periods()
                  if abs(v) < 0.5 and t1 is not None]
    ef_periods += [1.0 for (v, _t0, t1) in ev.duty_periods()
                   if abs(v) < 0.5 and t1 is None]
    await ev.set_key(nmk=matched_nmk)
    assert not ef_periods, \
        ("SUT drove a CP E/F (duty 0) step on connection loss -> Option A; "
         "Option B requires the SUT to stay in CP State X2 and restart matching "
         "(this SUT implements Option A, see _005/_006)")


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_011 -- dc100 profile
# ---------------------------------------------------------------------------
# Runs against the dedicated dc100 SUT config (config-test-conformance-ac-dc100
# .yaml: EvseManager ac_hlc_use_5percent=false => "start with X1", a 100% initial
# duty cycle) bound via the per-test everest_core_config marker, which overrides
# the module-level config-test-conformance-ac.yaml. Identical otherwise, so the
# dc5 AC PLCLinkStatus TCs are UNAFFECTED.
#
# The dc100 SUT applies the 100% (X1) initial duty, then (after the afterPlugin
# EIM) a nominal PWM duty during SLAC, reaching MATCHED at the nominal duty. The
# connection-loss error routine (CP E/F step for T_step_EF, then return to X1/X2)
# is duty-profile independent (proven by _005/_006), so this TC RUNS the full
# dc100 good-case (X1 initial duty recorded) + connection loss and asserts the
# E/F cycle. The ATS's "X1 to E/F" wording refers to the initial-duty profile;
# the SUT is at the nominal duty by MATCHED, but the observable E/F-for-T_step_EF
# + return behaviour is what is verified here (as in _006).
@pytest.mark.everest_core_config("config-test-conformance-ac-dc100.yaml")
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

    # dc100 GoodCase: plug in CP State B (do NOT gate on the 5% HLC duty -- the
    # dc100 SUT applies a 100% initial duty and only drops to a nominal PWM once
    # the afterPlugin EIM completes and SLAC enters MATCHING). Record the 100%
    # initial duty, then run the SLAC handshake to MATCHED.
    await ev.probe.call_command(ev._ev_bsp, "enable", {"value": True})
    await ev.probe.call_command(ev._ev_bsp, "set_cp_state", {"cp_state": "B"})
    await ev.wait_for_duty(100.0, timeout_s=EIM_DURING_SLAC_WINDOW_S)
    ev.record_value("initial CP duty cycle (dc100)",
                    ev.duty if ev.duty is not None else 0.0, "%",
                    expected=100, tolerance=1.5)
    await ev.wait_for_slac_state("MATCHING", timeout_s=EIM_DURING_SLAC_WINDOW_S)

    cnf, _ = await ev.slac_parm(run_id=RUN_ID)
    assert cnf is not None and cnf.run_id == RUN_ID
    await ev.sounding(run_id=RUN_ID)
    await ev.atten_char_rsp(run_id=RUN_ID)
    match_cnf, _ = await ev.slac_match(run_id=RUN_ID)
    assert match_cnf is not None and match_cnf.run_id == RUN_ID
    # Indicate the key at the local PLC node -> the data link comes up and the
    # SECC shall reach MATCHED within TT_match_join.
    await ev.set_key(nmk=match_cnf.nmk)
    await ev.wait_for_slac_state(
        "MATCHED", timeout_s=TT_MATCH_JOIN_S + SIL_TIMING_MARGIN_S)
    matched_nmk = match_cnf.nmk

    # Connection loss + CP E/F cycle (Option A), identical to _005/_006: program a
    # mismatching NMK and assert the SUT drives CP E/F for T_step_EF then returns
    # to a CP X1/X2 duty and leaves the logical network.
    ev.clear_cp_history()
    new_nmk = _random_nmk(exclude=matched_nmk)
    await ev.set_key(nmk=new_nmk)
    await ev.wait_for_cp_event("F", timeout_s=CONN_LOSS_EF_WINDOW_S)
    left_s = await _wait_until_left_matched(ev, timeout_s=CONN_LOSS_EF_WINDOW_S)
    logger.info("AC_PLCLinkStatus_011: SECC left MATCHED %.3fs after loss (dc100)",
                left_s)

    return_deadline = time.monotonic() + \
        T_STEP_EF_MAX_S + POLL_IN_MATCHED_S + SIL_TIMING_MARGIN_S
    while time.monotonic() < return_deadline:
        if any(abs(v) < 0.5 and t1 is not None
               for (v, t0, t1) in ev.duty_periods()):
            break
        await asyncio.sleep(0.1)

    ef_periods = [t1 - t0 for (v, t0, t1) in ev.duty_periods()
                  if abs(v) < 0.5 and t1 is not None]
    assert ef_periods, "no CP E/F (duty 0) step observed after connection loss"
    ev.record_measurement("T_step_EF on connection loss (AC dc100)",
                          ef_periods[0], budget_name=None)
    assert T_STEP_EF_MIN_S - SIL_TIMING_MARGIN_S <= ef_periods[0] \
        <= T_STEP_EF_MAX_S + SIL_TIMING_MARGIN_S, \
        (f"CP E/F step {ef_periods[0]:.3f}s outside T_step_EF window "
         f"[{T_STEP_EF_MIN_S},{T_STEP_EF_MAX_S}]s (+SIL margin)")
    final_duty = ev.duty
    ev.record_value("CP duty after E/F step (return to X1/X2, dc100)",
                    round(final_duty, 1) if final_duty is not None else 0.0,
                    "%", target_min=0.5)
    assert final_duty is not None and abs(final_duty) > 0.5, \
        f"SUT did not return to CP X1/X2 after the E/F step (duty {final_duty})"
    await ev.set_key(nmk=matched_nmk)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_PLCLinkStatus_002/_003/_004/_008/_010/_012 -- V2G-session layer
# ---------------------------------------------------------------------------
# These assert the SECC's logical-network behaviour around a paused/terminated
# V2G session. The ISO 15118-3 PHYSICAL signalling they also name (+12 V held
# during the sleep phase, precise CP E/F / B1-B2 vs par_SECC_T_step_X1 timing,
# CM_NW_STATS link-leave) is NOT instrumented on this raw-SLAC rig, but the
# observable V2G-layer outcome IS driven: SessionStop(Pause) -> wake (BCB toggle /
# B1-B2 CP transition) -> rejoin the retained SessionID (OK_OldSessionJoined), or
# SessionStop(Terminate) -> TCP close + logical-network leave. Where the SIL cannot
# reproduce the physical stimulus the assertion fails honestly (see per-TC notes).
_NO_PLUS12V_NOTE = ("(+12 V-held-during-sleep and precise CP-state timing are not "
                    "instrumented on this raw-SLAC rig; the V2G-layer resume is the "
                    "observable asserted here.)")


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
    joined, paused_id = await _pause_then_resume(conformance_ev, iso_stack,
                                                 wake="bcb")
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        (f"BCB-toggle wake did not re-establish the data link / rejoin the paused "
         f"session (expected OK_OldSessionJoined): {joined} {_NO_PLUS12V_NOTE}")


async def test_tc_secc_ac_vtb_plc_link_status_003(conformance_ev, iso_stack):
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
    joined, paused_id = await _pause_then_resume(conformance_ev, iso_stack,
                                                 wake="b1b2")
    # wake_and_resume drives the SDP -> TCP -> SessionSetup rejoin (the "SDP
    # procedure" / Binding readiness), so a successful OK_OldSessionJoined proves it.
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        (f"B1/B2 wake did not re-establish the data link / SDP rejoin the paused "
         f"session (expected OK_OldSessionJoined): {joined} {_NO_PLUS12V_NOTE}")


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
    ev = conformance_ev
    _require_v2g(ev)
    setup = await ev.good_case(up_to="session", ac=True)
    assert setup["session_res"]["msg"]["ResponseCode"] == "OK_NewSessionEstablished", \
        f"SessionSetup precondition not OK_NewSessionEstablished: {setup['session_res']}"
    await ev.service_discovery()
    await ev.payment_service_selection()
    res, paused_id = await ev.pause(assert_ok=False)
    pics.xfail_if_pause_unsupported(iso_stack, res)
    assert res.get("name") == "SessionStopRes" and res["msg"]["ResponseCode"] == "OK", \
        f"SessionStop(Pause) not OK: {res}"

    # "new logical network parameter was set from the Test System before": program
    # a mismatching NMK on the EV modem so link detection on resume MUST fail. ISO
    # then requires the SUT to NOT rejoin the old session (it applies CP E/F for
    # T_step_EF and starts a new matching). This SIL keeps the PLC link MATCHED
    # across a Pause and does not re-run link detection on the programmed NMK
    # (and the +12 V / CP E/F timing is not instrumented), so a rejoin is asserted
    # against the ISO-expected "not joined" outcome and FAILS honestly if it rejoins.
    await ev.set_key(nmk=_random_nmk(exclude=b"\x00" * Defs.NMK_LEN))
    joined = await ev.wake_and_resume(previous_session_id=paused_id, wake="bcb")
    assert joined.get("msg", {}).get("ResponseCode") != "OK_OldSessionJoined", \
        ("SUT rejoined the paused session despite a mismatching (new) logical "
         "network key -> failed link detection was NOT honoured. ISO 15118-3 "
         "requires CP E/F for T_step_EF + a new matching process instead. "
         f"{_NO_PLUS12V_NOTE}")


async def test_tc_secc_ac_vtb_plc_link_status_008(conformance_ev, iso_stack):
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
    await ev.good_case(up_to="power_delivery_start", ac=True)

    # Terminate the V2G session and require SessionStopRes(OK) + a TCP close.
    res, _ = await ev.session_stop("Terminate")
    assert res.get("name") == "SessionStopRes" and res["msg"]["ResponseCode"] == "OK", \
        f"SessionStop(Terminate) not OK: {res}"
    await ev.v2g_wait_closed(timeout_s=10.0)

    # SUT leaves the logical network after TP_match_leave. CM_NW_STATS is not
    # instrumented on this raw-SLAC rig; observe the SECC leaving MATCHED (probe
    # slac state) as the proxy. Fails honestly if the SUT stays MATCHED.
    left_s = await _wait_until_left_matched(ev, timeout_s=LEAVE_WINDOW_S)
    ev.record_measurement("left logical network after Terminate (AC)", left_s,
                          budget_name=None)
    logger.info("AC_PLCLinkStatus_008: SECC left MATCHED %.3fs after Terminate", left_s)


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
    joined, paused_id = await _pause_then_resume(conformance_ev, iso_stack,
                                                 wake="bcb")
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        (f"BCB-toggle wake did not re-establish the link / SDP rejoin the paused "
         f"session (expected OK_OldSessionJoined): {joined} {_NO_PLUS12V_NOTE}")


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
    transition earlier than 'par_SECC_T_step_X1' within B1.
    """
    # Wake early (short sleep_s) so PICS_CMN_CMN_WakeUp < par_SECC_T_step_X1 (3.0 s).
    # The precise B1/B2-vs-par_SECC_T_step_X1 oscillator timing is not instrumented
    # on this rig; the observable V2G-layer resume is asserted.
    joined, paused_id = await _pause_then_resume(conformance_ev, iso_stack,
                                                 wake="bcb", sleep_s=1.0)
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        (f"early BCB-toggle wake did not rejoin the paused session (expected "
         f"OK_OldSessionJoined): {joined} {_NO_PLUS12V_NOTE}")
