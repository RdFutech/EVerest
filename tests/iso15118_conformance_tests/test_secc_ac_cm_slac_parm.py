# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.1.2 -- AC-specific CmSlacParm.

Test System is the pytest process; the SUT is a full EVerest AC charger
(config-test-conformance-ac.yaml: EvseManager charge_mode AC, ac_hlc_enabled +
ac_hlc_use_5percent, EvseSlac ac_mode_five_percent=true). See conftest.py for
the environment / probe / PLC-link fixtures.

These TCs observe the SUT-driven AC control pilot (5% / nominal / X1 / E-F,
T_step_EF) via the CP-history APIs on the ConformanceTestEv (cp_history,
clear_cp_history, duty_periods, wait_for_duty, wait_for_nominal_duty,
wait_for_cp_event). CP-wire semantics (cb_tandem_sim bsp_bridge):
  duty==100 -> X1 (oscillator off);  duty~=5 -> X2 5% HLC;
  10<=duty<=96 -> X2 nominal PWM (the ATS validity range);  duty==0 -> CP
  State E/F step (only F additionally emits a bsp_event "F").

Timing policy (ISO 15118-5 Annex A): asserted bounds are the pure ISO 15118-3
timer values. Acceptance windows get ONLY par_CMN_Transmission_Delay (0.25 s)
folded on top -- the single latency allowance the ATS itself applies -- and
minimum-duration bounds get NO subtracted margin: T_step_EF is asserted at
exactly [4.0, 8.0] s, TT_EVSE_SLAC_init lower bounds at exactly 20.0 s. If
MQTT CP-measurement jitter makes an exact bound flake, that is honest
information about the rig, not a reason to widen the bound.

Applicability (ISO 15118-5 Annex B.1.1 AC control part / Table 12):
  * AC_CmSlacParm_001 : dc5 & eIM & EIMDone=afterPlugin -- afterPlugin is the
    only EIM timing the shared AC config supports natively (DummyTokenProvider
    publishes the token on SessionStarted). IMPLEMENTED; xfail strict=True
    (genuine deviation, see marker).
  * AC_CmSlacParm_002 : dc5 & eIM -- 5%-fallback retry limit + oscillator
    shutdown ([V2G3-M06-07]). IMPLEMENTED; xfail strict=True (see marker).
  * AC_CmSlacParm_003 : dc100 & eIM & afterPlugin -- runs against the dedicated
    dc100 SUT config (config-test-conformance-ac-dc100.yaml, a legitimate
    Table 12 configuration: PIXIT_SECC_AC_InitialDutyCyle := dc100).
    IMPLEMENTED; xfail strict=True (see marker).
  * AC_CmSlacParm_004 : eIM & EIMDone=beforePlugin -- IMPLEMENTED via the
    DummyTokenProviderManual inject topic (ManualTokenProviderStrategy config
    adaption + inject_eim_token before plug-in).
"""

import asyncio
import logging
import time

import pytest

from everest.testing.core_utils.common import Requirement

from harness.pics import Timers, pics_for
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

RUN_ID = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88])

# Pure ISO 15118-3 Annex A budgets (seconds). Asserted EXACTLY: no margin is
# subtracted from the minima and none is added to the maxima.
T_STEP_EF_MIN_S = Timers.T_STEP_EF_MIN_MS / 1000.0                   # 4.0 s
T_STEP_EF_MAX_S = Timers.T_STEP_EF_MAX_MS / 1000.0                   # 8.0 s
TT_EVSE_SLAC_INIT_MIN_S = Timers.TT_EVSE_SLAC_INIT_MIN_MS / 1000.0   # 20.0 s
TT_EVSE_SLAC_INIT_MAX_S = Timers.TT_EVSE_SLAC_INIT_MAX_MS / 1000.0   # 50.0 s

# par_T_conn_max_comm (ISO 15118-5 Annex A): the window the ATS's
# f_SECC_confirmDutyCycle allows for an expected duty-cycle change to be
# confirmed (nominal duty after E/F, 5% resume after a fallback E/F, the
# final X1 confirmation of AC_002, the plug-in-to-nominal bound of AC_004).
T_CONN_MAX_COMM_S = 8.0

# par_CMN_Transmission_Delay (0.25 s): the ONLY latency allowance the -5 ATS
# folds on top of the -3 timers. Applied to acceptance-window deadlines only;
# NEVER subtracted from minimum bounds.
ATS_SLACK_S = Defs.TRANSMISSION_DELAY_MS / 1000.0

# ATS nominal-duty validity range: f_SECC_AC_TB_VTB_CmSlacParm_001/_003 arm
# f_SECC_changeValidDutyCycleRange(10,96) -- NOT the wider IEC 61851 8..97 %.
NOMINAL_DUTY_MIN_PCT = 10.0
NOMINAL_DUTY_MAX_PCT = 96.0

# Window for the EIM-triggered E/F step to APPEAR (AC_001/_003). EIM
# completion timing is SUT/operator-driven; the ATS allows
# par_SECC_waitForEIMAuthorization (10 s) + par_CMN_HAL_Timeout (2 s) for the
# authorization and the subsequent E/F detection (both "non-standardised"
# Annex A processing allowances, not -3 timers). 12 s is also safely below
# the SUT's SLAC-init timeout (20 s), so the unrelated init-timeout error
# routine cannot be mistaken for the EIM fallback.
EIM_EF_WINDOW_S = 12.0

# The SUT's pinned SLAC-init timeout (slac_init_timeout_ms: 20000 in
# config-test-conformance-ac.yaml) = the ISO 15118-3 TT_EVSE_SLAC_init
# minimum. AC_002's final oscillator-shutdown window is anchored to this
# pinned value + 2 s instead of dwelling the ATS's par_TT_EVSE_SLAC_init_max
# (50 s). Strict-side deviation: with the SUT timer pinned to 20 s the dwell
# guarantees the timer has expired when the X1 check starts, so it cannot
# hide a violation; it could only false-fail a SUT configured with a longer
# (but still <= 50 s) timer, which this configuration excludes.
SUT_SLAC_INIT_S = 20.0
SUT_SLAC_INIT_DWELL_S = SUT_SLAC_INIT_S + 2.0


# ---------------------------------------------------------------------------
# CP duty-period helpers (over ConformanceTestEv.duty_periods())
# ---------------------------------------------------------------------------
def _duty_period_after(ev, value, after_t, tol=0.5):
    """First (value, t_start, t_end) CP duty period matching ``value`` (+-tol)
    that STARTED strictly after monotonic time ``after_t``, or None."""
    for (v, t0, t1) in ev.duty_periods():
        if abs(v - value) <= tol and t0 > after_t:
            return (v, t0, t1)
    return None


async def _wait_duty_period_after(ev, value, after_t, deadline, tol=0.5,
                                  what=None):
    """Poll duty_periods() until a ~``value``% period starting after
    ``after_t`` appears; raise TimeoutError once ``deadline`` (monotonic)
    passes."""
    what = what or f"CP duty ~{value:g}% period"
    while True:
        p = _duty_period_after(ev, value, after_t, tol=tol)
        if p is not None:
            return p
        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"{what} not observed before the window closed "
                f"(last duty={ev.duty})")
        await asyncio.sleep(0.05)


async def _wait_period_end(ev, t_start, deadline):
    """Wait until the duty period that started at ``t_start`` is closed by the
    next duty change; return its end time, or None if still open when
    ``deadline`` (monotonic) passes."""
    while True:
        for (_v, t0, t1) in ev.duty_periods():
            if t0 == t_start and t1 is not None:
                return t1
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(0.05)


async def _observe_step_ef(ev, after_t, appear_deadline, name):
    """Wait for a CP E/F step (duty 0) starting after ``after_t``, wait for it
    to end, and assert its duration is within T_step_EF = [4.0, 8.0] s
    EXACTLY ([V2G3-M07-08]/[V2G3-M06-09]: minimum bound with no subtracted
    margin, maximum per par_T_step_EF_max). Returns (t_start, t_end)."""
    _v, t_ef, _t1 = await _wait_duty_period_after(
        ev, 0.0, after_t, appear_deadline, what="CP E/F (duty 0) step")
    t_end = await _wait_period_end(
        ev, t_ef, t_ef + T_STEP_EF_MAX_S + ATS_SLACK_S)
    assert t_end is not None, (
        f"CP E/F step still ongoing after T_step_EF max "
        f"({T_STEP_EF_MAX_S:.1f}s + {ATS_SLACK_S:.2f}s transmission delay)")
    dur = t_end - t_ef
    ev.record_measurement(name, dur, budget_name=None)
    assert T_STEP_EF_MIN_S <= dur <= T_STEP_EF_MAX_S, (
        f"CP E/F step {dur:.3f}s outside the T_step_EF window "
        f"[{T_STEP_EF_MIN_S:.1f},{T_STEP_EF_MAX_S:.1f}]s (exact, no margins)")
    return t_ef, t_end


async def _ac_state_b_precondition(ev, initial_duty, tol=1.5):
    """f_SECC_CMN_PR_StateB_001 (AC): enable the EV BSP, apply CP State B and
    confirm the initial duty cycle (5 % for the dc5 profile, 100 % for
    dc100). Precondition-phase readiness absorbs SUT boot; any failure here
    maps to INCONCLUSIVE (the ATS invokes precondition functions with the
    `inconc` verdict), never PASS or FAIL. No white-box gating on the SUT's
    internal SLAC state."""
    with ev.precondition(
            f"f_SECC_CMN_PR_StateB_001 (CP B + {initial_duty:g}% duty)"):
        await ev.probe.call_command(ev._ev_bsp, "enable", {"value": True})
        await ev.set_cp_state("B")
        await ev.wait_for_duty(initial_duty, tol=tol, timeout_s=30.0)


async def _successful_matching_chain(ev, slac_impl, run_id=RUN_ID):
    """The "successful SLAC matching process ... afterwards" tail shared by
    Tables 42/44/45 (TC_SECC_AC_VTB_CmSlacParm_001/_003/_004): the full
    expected-behavior chain
      f_SECC_CMN_TB_VTB_CmSlacParm_001
      -> f_SECC_CMN_TB_VTB_AttenuationCharacterization_001
      -> [f_SECC_CMN_TB_VTB_CmValidate_001
          iff PIXIT_SECC_CMN_CmValidate == cmValidate (Annex C guard)]
      -> f_SECC_CMN_TB_VTB_CmSlacMatch_001
      -> f_SECC_CMN_TB_VTB_CmSetKey_001
    with every CNF/IND checked against its full Annex F receive template (the
    harness predicates inside ev.slac_parm/sounding/slac_match) and the ATS
    retry procedures / TT_matching_repetition / TT_EV_atten_results windows
    applied inside the ev.* helpers. The final
    f_SECC_CMN_TB_VTB_PLCLinkStatus_001 step has no wire-level observable on
    this rig (no CM_NW_STATS / vendor LINK_STATUS reader, review H-7);
    programming the EV modem via CM_SET_KEY (the CmSetKey step) is what
    brings the simulated HPGP link up."""
    cnf, _ = await ev.slac_parm_until_ready(run_id=run_id)
    assert cnf is not None and bytes(cnf.run_id) == bytes(run_id)

    atten, _ = await ev.sounding(run_id=run_id)
    assert atten is not None
    await ev.atten_char_rsp(run_id=run_id)

    if pics_for(slac_impl)["cm_validate"] == "cmValidate":
        # Annex C guard `if(PIXIT_SECC_CMN_CmValidate == cmValidate)`:
        # f_SECC_CMN_TB_VTB_CmValidate_001 -- step-1 CM_VALIDATE exchange
        # (pilotTimer '00'H); a cmValidate-declaring SUT answers result 0x01
        # (validation in progress).
        vcnf, _ = await ev.cm_validate(timer=0x00)
        ev.record_value("CM_VALIDATE.CNF step1 result (matching chain)",
                        vcnf.result, "", expected=0x01)
        assert vcnf.result == 0x01, (
            f"CM_VALIDATE.CNF step1 result {vcnf.result:#04x} != 0x01 (in "
            f"progress) required for a cmValidate-declaring SUT")

    match_cnf, _ = await ev.slac_match(run_id=run_id)
    assert match_cnf is not None
    await ev.set_key(nmk=match_cnf.nmk)
    return match_cnf


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_CmSlacParm_001
# ---------------------------------------------------------------------------
# XFAIL strict=True (genuine SUT deviation): after the successful EIM
# (afterPlugin) while the 5% HLC duty is running, the EVerest AC EvseManager
# keeps the 5% duty on instead of performing the ISO 15118-3
# 5% -> E/F (T_step_EF) -> nominal-duty fallback the TC requires
# ([V2G3-M06-05]: matching not started, change 5% -> nominal via E/F;
# [V2G3-M06-08]: after positive EIM with no matching process running, E/F for
# T_step_EF then nominal). Verified with BOTH ac_enforce_hlc settings: the
# E/F + nominal transition only occurs on a dlink error in EVerest.
# strict=True: an unexpected pass (fixed SUT) must surface loudly so the
# marker is removed.
@pytest.mark.xfail(
    reason="deviation from ISO 15118-3 [V2G3-M06-05]/[V2G3-M06-08]: after the "
           "successful EIM (afterPlugin) the SUT keeps the 5% duty cycle "
           "running instead of stepping CP E/F for T_step_EF and falling back "
           "to a nominal duty cycle (verified with ac_enforce_hlc true AND "
           "false; EVerest drives CP E/F only on a dlink error).",
    strict=True)
async def test_tc_secc_ac_vtb_cm_slac_parm_001(conformance_ev, slac_impl):
    """TC_SECC_AC_VTB_CmSlacParm_001.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B, waits for 5 % duty cycle and executes successful EIM
    process. Test System then checks that a nominal duty cycle can be detected
    after SUT changes CP State to E or F for T_step_EF. Furthermore a
    successful SLAC matching process shall be performed afterwards.
    """
    ev = conformance_ev
    ev.clear_cp_history()
    # Plug in, CP State B; the SUT applies the 5% initial duty (dc5). EIM
    # completes afterPlugin (DummyTokenProvider publishes on SessionStarted).
    await _ac_state_b_precondition(ev, initial_duty=5.0)
    first = _duty_period_after(ev, 5.0, 0.0, tol=1.5)
    ev.record_value("initial CP duty cycle (dc5)",
                    first[0] if first else (ev.duty or 0.0), "%",
                    expected=5, tolerance=1.5)
    assert first is not None, f"expected 5% initial duty, got {ev.duty}"

    # After the successful EIM the SUT shall step CP to E or F for exactly
    # T_step_EF = [4.0, 8.0] s (no margins on either side).
    t_ef, _t_ef_end = await _observe_step_ef(
        ev, after_t=0.0, appear_deadline=time.monotonic() + EIM_EF_WINDOW_S,
        name="T_step_EF after EIM (AC dc5)")

    # ... then a nominal duty cycle in the ATS validity range 10..96 %
    # (f_SECC_changeValidDutyCycleRange(10,96)), confirmed within
    # par_T_conn_max_comm of the E/F end (f_SECC_confirmDutyCycle).
    nominal = await ev.wait_for_nominal_duty(
        lo=NOMINAL_DUTY_MIN_PCT, hi=NOMINAL_DUTY_MAX_PCT,
        timeout_s=T_CONN_MAX_COMM_S + ATS_SLACK_S)
    # The ATS listener arms the 10..96 % valid range right after T_step_EF
    # min: any return to the 5% HLC duty after the E/F step is a FAIL.
    relapse = _duty_period_after(ev, 5.0, t_ef, tol=1.5)
    assert relapse is None, (
        f"5% duty period observed {relapse[1] - t_ef:.3f}s after the E/F step "
        f"started; the ATS valid duty range after E/F is 10..96 %")
    ev.record_value("nominal CP duty cycle after E/F", round(nominal, 1), "%",
                    target_min=NOMINAL_DUTY_MIN_PCT,
                    target_max=NOMINAL_DUTY_MAX_PCT)
    logger.info("AC_CmSlacParm_001: nominal duty %.1f%% after E/F", nominal)

    # "a successful SLAC matching process shall be performed afterwards":
    # the FULL Table 42 expected-behavior chain, not a PARM-only check.
    await _successful_matching_chain(ev, slac_impl)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_CmSlacParm_002
# ---------------------------------------------------------------------------
# Mirrors f_SECC_AC_TB_VTB_CmSlacParm_002:
#   (a) the FIRST 5%-fallback E/F may occur only once TT_EVSE_SLAC_init has
#       expired, i.e. within [20.0, 50.0] s after the 5% duty started (the
#       ATS watches the first par_TT_EVSE_SLAC_init_min with the 5%-only
#       listener armed: an earlier E/F = FAIL, [V2G3-A09-11]);
#   (b) exactly C_sequ_retry = 2 fallback sequences (each: E/F for exactly
#       T_step_EF = [4,8] s, back to 5% within par_T_conn_max_comm, then a
#       full TT_EVSE_SLAC_init dwell before the next E/F);
#   (c) after the LAST retry the SUT resets TT_EVSE_SLAC_init once more; at
#       its expiry, "without any reaction, the EVSE shall go to state X1"
#       ([V2G3-M06-07]). The test waits out one further TT_EVSE_SLAC_init
#       window (the SUT's pinned 20 s + 2 s, see SUT_SLAC_INIT_DWELL_S for
#       the strict-side anchoring note) and ONLY THEN requires the oscillator
#       shutdown -- the ATS arms f_SECC_changeValidDutyCycleRange(100,100)
#       in that following window and confirms the duty within
#       par_T_conn_max_comm after its loop.
#
# XFAIL strict=True (genuine SUT deviation): EVerest neither limits the
# fallback to 2 retries nor initiates the oscillator shutdown -- each SLAC
# init timeout runs the error routine (CP E/F for T_step_EF, 5% again) and
# restarts matching indefinitely, so a third fallback / a 5% duty is observed
# where [V2G3-M06-07] requires X1 (duty 100%).
@pytest.mark.xfail(
    reason="deviation from ISO 15118-3 [V2G3-M06-07]: the SUT does not limit "
           "the 5%-fallback sequence (E/F for T_step_EF, back to 5%) to "
           "C_sequ_retry = 2 retries and never initiates the oscillator "
           "shutdown (X1, duty 100%) afterwards -- it restarts matching "
           "indefinitely.",
    strict=True)
async def test_tc_secc_ac_vtb_cm_slac_parm_002(conformance_ev):
    """TC_SECC_AC_VTB_CmSlacParm_002.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B transition and waits for 5 % duty cycle fallback if the
    TT_EVSE_SLAC_init timer has expired and no CM_SLAC_PARM.REQ messages was
    sent before. Test System then counts the number of fallback sequences.
    Test System then checks that a 5 % duty cycle can be detected after SUT
    changes CP State to E or F for T_step_EF and whether this sequence is
    limited to 2 retries by the SUT. When the repetition limit is reached, the
    Test System checks if the SUT is initiating a oscillator shutdown.
    """
    ev = conformance_ev
    ev.clear_cp_history()
    await _ac_state_b_precondition(ev, initial_duty=5.0)
    first = _duty_period_after(ev, 5.0, 0.0, tol=1.5)
    ev.record_value("initial CP duty cycle (dc5)",
                    first[0] if first else (ev.duty or 0.0), "%",
                    expected=5, tolerance=1.5)
    assert first is not None, f"expected 5% initial duty, got {ev.duty}"

    # The whole fallback observation is a CP-only phase: the ATS keeps the
    # SLAC-port catch-all armed throughout (a_SECC_EFDetection alts), so any
    # A.9-set frame from the SUT while we watch the CP fails the TC. The
    # background silence monitor mirrors that (raises at block exit).
    with ev.link.silence_monitor():
        # Send NO CM_SLAC_PARM.REQ at all; observe the SUT-driven fallbacks.
        # Anchor each TT_EVSE_SLAC_init at the start of the corresponding 5%
        # duty period (initial resp. the fallback resume).
        prev_resume_t = first[1]
        for cycle in (1, 2):
            # E/F fallback #cycle: only within [TT_EVSE_SLAC_init_min,
            # TT_EVSE_SLAC_init_max] = [20, 50] s after the 5% duty (re)started.
            t_ef, t_ef_end = await _observe_step_ef(
                ev, after_t=prev_resume_t,
                appear_deadline=prev_resume_t + TT_EVSE_SLAC_INIT_MAX_S
                + ATS_SLACK_S,
                name=f"T_step_EF (5% fallback #{cycle})")
            delay = t_ef - prev_resume_t
            ev.record_value(
                f"5%-fallback #{cycle} E/F after 5% start (TT_EVSE_SLAC_init)",
                round(delay, 2), "s",
                target_min=TT_EVSE_SLAC_INIT_MIN_S,
                target_max=TT_EVSE_SLAC_INIT_MAX_S)
            assert delay >= TT_EVSE_SLAC_INIT_MIN_S, (
                f"fallback E/F #{cycle} started {delay:.2f}s after the 5% duty, "
                f"before TT_EVSE_SLAC_init min ({TT_EVSE_SLAC_INIT_MIN_S:.0f}s): "
                f"premature fallback ([V2G3-A09-11]/[V2G3-M06-07])")

            # ... then back to the 5% duty, confirmed within par_T_conn_max_comm
            # of the E/F end (f_SECC_confirmDutyCycle) -- completing fallback
            # sequence #cycle and resetting TT_EVSE_SLAC_init.
            _v5, t5, _ = await _wait_duty_period_after(
                ev, 5.0, t_ef, t_ef_end + T_CONN_MAX_COMM_S + ATS_SLACK_S,
                tol=1.5, what=f"5% duty resume after fallback #{cycle}")
            prev_resume_t = t5

        # (c) One further TT_EVSE_SLAC_init window after the LAST retry, and only
        # then the oscillator shutdown. Dwell the SUT's pinned 20 s + 2 s (strict
        # -side anchoring, see SUT_SLAC_INIT_DWELL_S), then sample the duty across
        # the following window (the ATS arms valid duty 100..100 there):
        #   * duty 100 (X1) confirmed within par_T_conn_max_comm;
        #   * a transitional CP E/F (duty 0) into X1 is tolerated (the ATS keeps
        #     an a_SECC_EFDetection branch open in that window);
        #   * ANY ~5% duty still present after the window opens = still
        #     oscillating / matching restarted = the [V2G3-M06-07] deviation.
        window_open = prev_resume_t + SUT_SLAC_INIT_DWELL_S
        await asyncio.sleep(max(0.0, window_open - time.monotonic()))

        # The 5% duty must also have persisted across the full (pinned)
        # TT_EVSE_SLAC_init window after the last retry: the ATS keeps the
        # 5%-only listener armed during its dwell, so an early shutdown or an
        # early third E/F before the timer expiry is a FAIL as well.
        resume2_end = next((t1 for (_v, t0, t1) in ev.duty_periods()
                            if t0 == prev_resume_t), None)
        if resume2_end is not None:
            held = resume2_end - prev_resume_t
            assert held >= TT_EVSE_SLAC_INIT_MIN_S, (
                f"5% duty left after {held:.2f}s < TT_EVSE_SLAC_init min "
                f"({TT_EVSE_SLAC_INIT_MIN_S:.0f}s) following the last fallback "
                f"retry (timer not reset per [V2G3-M06-07])")

        try:
            final_duty = await ev.wait_for_duty(
                100.0, timeout_s=T_CONN_MAX_COMM_S + ATS_SLACK_S)
        except TimeoutError:
            final_duty = ev.duty
        still_oscillating = [
            (v, t0, t1) for (v, t0, t1) in ev.duty_periods()
            if abs(v - 5.0) <= 1.5 and (t1 is None or t1 > window_open)]
        ev.record_value("final CP duty after 2 fallback retries "
                        "(oscillator shutdown = X1)",
                        final_duty if final_duty is not None else 0.0, "%",
                        expected=100, tolerance=1.5)
        assert (final_duty is not None
                and abs(final_duty - 100.0) <= 1.5
                and not still_oscillating), (
            f"[V2G3-M06-07] deviation: after C_sequ_retry = 2 fallback sequences "
            f"and one further TT_EVSE_SLAC_init window the SUT shall go to state "
            f"X1 (oscillator shutdown, duty 100%); observed duty {final_duty} "
            f"with {len(still_oscillating)} 5%-duty period(s) present after the "
            f"window opened (still oscillating / matching restarted)")


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_CmSlacParm_003 -- dc100 profile
# ---------------------------------------------------------------------------
# Runs against the dedicated dc100 SUT config (config-test-conformance-ac-
# dc100.yaml: EvseManager ac_hlc_use_5percent=false => 100% initial duty,
# PIXIT_SECC_AC_InitialDutyCyle := dc100 -- a legitimate Table 12
# configuration) bound via the per-test everest_core_config marker, which
# overrides the module-level config. The dc5 TCs (_001/_002/_004) keep the
# module config and are unaffected.
#
# XFAIL strict=True (genuine SUT deviation, verified on both stacks): with
# dc100 the SUT applies the 100% (X1) initial duty and, after the afterPlugin
# EIM completes, transitions DIRECTLY to a nominal PWM duty WITHOUT the
# intermediate CP E/F step for T_step_EF required by ISO 15118-3
# [V2G3-M06-08] ("After positive EIM, if no matching process is running, the
# EVSE shall signal control pilot state E/F for T_step_EF, then signal
# control pilot state X1/X2 (nominal)"). Same root cause as CmSlacParm_001 on
# dc5: EVerest drives CP E/F only on a dlink error.
@pytest.mark.everest_core_config("config-test-conformance-ac-dc100.yaml")
@pytest.mark.xfail(
    reason="deviation from ISO 15118-3 [V2G3-M06-08]: the dc100 SUT applies "
           "the 100% (X1) initial duty then transitions directly to a nominal "
           "PWM duty after EIM WITHOUT the intermediate CP E/F step for "
           "T_step_EF (verified X1(100%)->X2(nominal) with no duty-0 step on "
           "both stacks); EVerest drives CP E/F only on a dlink error.",
    strict=True)
async def test_tc_secc_ac_vtb_cm_slac_parm_003(conformance_ev, slac_impl):
    """TC_SECC_AC_VTB_CmSlacParm_003.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B waits for 100 % duty cycle and executes successful EIM
    process. Test System then checks that a nominal duty cycle can be detected
    after SUT changes CP State to E or F for T_step_EF. Furthermore a
    successful SLAC matching process shall be performed afterwards.
    """
    ev = conformance_ev
    ev.clear_cp_history()
    # Plug in, CP State B; the dc100 SUT applies the 100% (X1) initial duty
    # (never the 5% HLC signal). EIM completes afterPlugin.
    await _ac_state_b_precondition(ev, initial_duty=100.0)
    first = _duty_period_after(ev, 100.0, 0.0, tol=1.5)
    ev.record_value("initial CP duty cycle (dc100)",
                    first[0] if first else (ev.duty or 0.0), "%",
                    expected=100, tolerance=1.5)
    assert first is not None, f"expected 100% initial duty (dc100), got {ev.duty}"

    # After the successful EIM the SUT shall step CP to E or F for exactly
    # T_step_EF = [4.0, 8.0] s (no margins on either side).
    t_ef, _t_ef_end = await _observe_step_ef(
        ev, after_t=0.0, appear_deadline=time.monotonic() + EIM_EF_WINDOW_S,
        name="T_step_EF after EIM (AC dc100)")

    # ... then a nominal duty cycle in the ATS validity range 10..96 %,
    # confirmed within par_T_conn_max_comm of the E/F end.
    nominal = await ev.wait_for_nominal_duty(
        lo=NOMINAL_DUTY_MIN_PCT, hi=NOMINAL_DUTY_MAX_PCT,
        timeout_s=T_CONN_MAX_COMM_S + ATS_SLACK_S)
    relapse = _duty_period_after(ev, 5.0, t_ef, tol=1.5)
    assert relapse is None, (
        f"5% duty period observed {relapse[1] - t_ef:.3f}s after the E/F step "
        f"started; the ATS valid duty range after E/F is 10..96 %")
    ev.record_value("nominal CP duty cycle after E/F (dc100)",
                    round(nominal, 1), "%",
                    target_min=NOMINAL_DUTY_MIN_PCT,
                    target_max=NOMINAL_DUTY_MAX_PCT)
    logger.info("AC_CmSlacParm_003: nominal duty %.1f%% after E/F (dc100)",
                nominal)

    # "a successful SLAC matching process shall be performed afterwards":
    # the FULL Table 44 expected-behavior chain, not a PARM-only check.
    await _successful_matching_chain(ev, slac_impl)


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_CmSlacParm_004 -- EIMDone := beforePlugin
# ---------------------------------------------------------------------------
# Implemented via the DummyTokenProviderManual inject topic: the EIM token is
# posted BEFORE plug-in, so the session is already authorized when the EV
# applies CP State B. Mirrors f_SECC_AC_TB_VTB_CmSlacParm_003: the ATS arms
# the nominal-only valid duty range (10..96 %) BEFORE applying state B and
# confirms the nominal duty within par_T_conn_max_comm = 8.0 s -- a transient
# 5% HLC duty period in between is a FAIL (the armed listener would flag it).
@pytest.mark.everest_config_adaptions(ManualTokenProviderStrategy())
async def test_tc_secc_ac_vtb_cm_slac_parm_004(conformance_ev, slac_impl):
    """TC_SECC_AC_VTB_CmSlacParm_004.

    Test objective: Test System executes successful EIM process before plug-in,
    the GoodCase procedure and indicates the initial CP State B. Test System
    then checks that a nominal duty cycle can be detected. Furthermore a
    successful SLAC matching process shall be performed afterwards.
    """
    ev = conformance_ev

    # EIMDone := beforePlugin: post the ProvidedIdToken on the manual token
    # provider inject topic BEFORE the EV plugs in. Auth caches it
    # (connection_timeout=60) and applies it as soon as the connector reports
    # a car. Precondition phase: failures map to INCONCLUSIVE.
    with ev.precondition("EIM before plug-in (manual token inject)"):
        inject_eim_token()
        await asyncio.sleep(0.5)  # let Auth ingest+validate the token

    # GoodCase plug-in, CP State B. Anchor par_T_conn_max_comm at the state B
    # application (the ATS starts f_SECC_confirmDutyCycle right after
    # f_SECC_setState(B)).
    ev.clear_cp_history()
    await ev.probe.call_command(ev._ev_bsp, "enable", {"value": True})
    await ev.set_cp_state("B")
    t_b = time.monotonic()

    # A NOMINAL duty cycle (10..96 %) shall be confirmed within
    # par_T_conn_max_comm = 8.0 s of state B (hard assert via the wait
    # deadline; + the 0.25 s transmission-delay allowance only).
    nominal = await ev.wait_for_nominal_duty(
        lo=NOMINAL_DUTY_MIN_PCT, hi=NOMINAL_DUTY_MAX_PCT,
        timeout_s=T_CONN_MAX_COMM_S + ATS_SLACK_S)
    nom_t = next((t0 for (v, t0, _t1) in ev.duty_periods()
                  if NOMINAL_DUTY_MIN_PCT <= v <= NOMINAL_DUTY_MAX_PCT), None)
    latency = (nom_t - t_b) if nom_t is not None else None
    if latency is not None:
        ev.record_measurement(
            "nominal duty after plug-in (par_T_conn_max_comm, EIM "
            "beforePlugin)", latency, budget_name=None)
        assert latency <= T_CONN_MAX_COMM_S + ATS_SLACK_S, (
            f"nominal duty confirmed {latency:.3f}s after CP State B > "
            f"par_T_conn_max_comm ({T_CONN_MAX_COMM_S:.1f}s + "
            f"{ATS_SLACK_S:.2f}s transmission delay)")

    # The ATS listener valid range (10..96 %) is armed BEFORE state B: any
    # transient 5% HLC duty period between plug-in and nominal is a FAIL.
    stray_5 = [(v, t0, t1) for (v, t0, t1) in ev.duty_periods()
               if abs(v - 5.0) <= 1.5]
    assert not stray_5, (
        f"{len(stray_5)} transient 5% HLC duty period(s) observed between "
        f"plug-in and the nominal duty; with EIM done before plug-in the ATS "
        f"arms the nominal-only valid duty range (10..96 %) BEFORE CP "
        f"State B")

    # Informational: EVerest steps CP E/F before the nominal duty here
    # ([V2G3-M06-08] shape); AC_004's ATS function does not check it, so it
    # is recorded but not asserted.
    ef = _duty_period_after(ev, 0.0, 0.0)
    if ef is not None and ef[2] is not None:
        logger.info("AC_CmSlacParm_004: CP E/F step of %.3fs before nominal",
                    ef[2] - ef[1])
    ev.record_value("nominal CP duty cycle (EIM beforePlugin)",
                    round(nominal, 1), "%",
                    target_min=NOMINAL_DUTY_MIN_PCT,
                    target_max=NOMINAL_DUTY_MAX_PCT)
    logger.info("AC_CmSlacParm_004: nominal duty %.1f%% after EIM "
                "beforePlugin", nominal)

    # "a successful SLAC matching process shall be performed afterwards":
    # the FULL Table 45 expected-behavior chain, not a PARM-only check.
    await _successful_matching_chain(ev, slac_impl)
