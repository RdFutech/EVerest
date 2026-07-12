# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.1.2 -- AC-specific CmSlacParm.

Test System is the pytest process; the SUT is a full EVerest AC charger
(config-test-conformance-ac.yaml: EvseManager charge_mode AC, ac_hlc_enabled +
ac_hlc_use_5percent, EvseSlac ac_mode_five_percent=true). See conftest.py for the
environment / probe / PLC-link fixtures.

These TCs observe the SUT-driven AC control pilot (5% / nominal / X1 / E-F,
T_step_EF) via the CP-history APIs on the ConformanceTestEv (cp_history,
clear_cp_history, duty_periods, wait_for_duty, wait_for_nominal_duty,
wait_for_cp_event). CP-wire semantics (cb_tandem_sim bsp_bridge):
  duty==100 -> X1 (oscillator off);  duty~=5 -> X2 5% HLC;
  8<=duty<=97 -> X2 nominal PWM;  duty==0 -> CP State E/F step (only F emits a
  bsp_event "F").

Applicability (ISO 15118-5 Annex B.1.1 AC control part):
  * AC_CmSlacParm_001 : dc5 & eIM & EIMDone=afterPlugin  -- afterPlugin is the
    only EIM timing this SUT natively supports (DummyTokenProvider publishes on
    SessionStarted). IMPLEMENTED; see xfail note (ac_enforce_hlc deviation).
  * AC_CmSlacParm_002 : dc5 & eIM  -- 5%-fallback / oscillator-shutdown timeout
    TC. IMPLEMENTED; see xfail note (no 2-retry limit / no oscillator shutdown).
  * AC_CmSlacParm_003 : dc100 & eIM & afterPlugin  -- NOT APPLICABLE: this SUT is
    a dc5 profile (ac_hlc_use_5percent=true); it never applies a 100% initial
    duty cycle.
  * AC_CmSlacParm_004 : eIM & EIMDone=beforePlugin  -- IMPLEMENTED and PASSES via
    the DummyTokenProviderManual inject topic (ManualTokenProviderStrategy config
    adaption + inject_eim_token before plug-in): with EIM already done at plug-in
    the SUT applies a nominal (basic-charging) duty and answers CM_SLAC_PARM.
"""

import logging
import time

import pytest

from everest.testing.core_utils.common import Requirement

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

RUN_ID = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88])

# Pure ISO 15118-3 Annex A budgets (seconds).
T_STEP_EF_MIN_S = Timers.T_STEP_EF_MIN_MS / 1000.0   # 4.0 s
T_STEP_EF_MAX_S = Timers.T_STEP_EF_MAX_MS / 1000.0   # 8.0 s

# SIL margin: the E/F step and duty transitions propagate through the EVerest
# stack (SLAC -> EvseManager Charger FSM -> ev_bsp -> cb_tandem_sim CP wire ->
# MQTT), each hop adding latency on top of the pure wire timing. Applied only to
# the assertion windows; the pure measured value is recorded via
# record_measurement (budget_name=None for T_step_EF -- not in _BUDGET_MS).
SIL_TIMING_MARGIN_S = 1.0

# EIM-triggered fallback must be observed BEFORE the SLAC-init timeout (20 s)
# fires, otherwise we would mis-attribute the unrelated init-timeout error
# routine as the EIM one. Keep this window well under slac_init_timeout_ms.
EIM_FALLBACK_WINDOW_S = 15.0

# The SUT's configured SLAC-init timeout (slac_init_timeout_ms in
# config-test-conformance-ac.yaml). Each 5%-fallback cycle takes roughly this
# plus T_step_EF + the brief X1 pause.
SLAC_INIT_S = 20.0


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_CmSlacParm_001
# ---------------------------------------------------------------------------
# XFAIL (genuine SUT deviation): config-test-conformance-ac.yaml sets
# ac_enforce_hlc=true. In that (non-ISO-15118-3) mode the EvseManager keeps the
# 5% duty cycle running after a successful EIM authorization instead of stepping
# CP to E/F for T_step_EF and falling back to a nominal duty cycle (see
# EvseManager Charger.cpp EIM handling: "AC mode, HLC enabled(ac_enforce_hlc),
# keeping 5 percent on until a dlink error is signalled"). The E/F + nominal
# transition this TC requires only occurs on a dlink error, not after EIM. Set
# Verified with BOTH ac_enforce_hlc settings: the SUT keeps 5% after EIM
# (afterPlugin) either way and never falls back to nominal basic charging.
@pytest.mark.xfail(
    reason="known deviation: SUT keeps 5% duty after EIM authorization instead "
           "of stepping CP E/F for T_step_EF and falling back to nominal duty "
           "(verified with ac_enforce_hlc true AND false); the ISO 15118-3 "
           "E/F+nominal transition only occurs on a dlink error in EVerest.",
    strict=False)
async def test_tc_secc_ac_vtb_cm_slac_parm_001(conformance_ev):
    """TC_SECC_AC_VTB_CmSlacParm_001.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B, waits for 5 % duty cycle and executes successful EIM
    process. Test System then checks that a nominal duty cycle can be detected
    after SUT changes CP State to E or F for T_step_EF. Furthermore a successful
    SLAC matching process shall be performed afterwards.
    """
    ev = conformance_ev
    ev.clear_cp_history()
    # Plug in, CP State B; the SUT applies the 5% initial duty (dc5) and SLAC
    # enters MATCHING. EIM completes afterPlugin (DummyTokenProvider publishes
    # the token on SessionStarted).
    await ev.plug_in(cp_state="B")
    ev.record_value("initial CP duty cycle (dc5)",
                    ev.duty if ev.duty is not None else 0.0, "%",
                    expected=5, tolerance=1.5)
    assert abs((ev.duty or 0) - 5.0) <= 1.5, f"expected 5% initial duty, got {ev.duty}"

    # After the successful EIM the SUT shall step CP to E or F for T_step_EF and
    # then apply a nominal duty cycle. Observe WITHIN the SLAC-init window so the
    # unrelated init-timeout error routine is not mistaken for the EIM one.
    t0 = time.monotonic()
    await ev.wait_for_duty(0.0, timeout_s=EIM_FALLBACK_WINDOW_S)
    ef_periods = [t1 - t_start for (v, t_start, t1) in ev.duty_periods()
                  if abs(v) < 0.5 and t1 is not None]
    assert ef_periods, "no CP E/F (duty 0) step observed after EIM"
    ev.record_measurement("T_step_EF after EIM (AC)", ef_periods[0],
                          budget_name=None)
    assert T_STEP_EF_MIN_S - SIL_TIMING_MARGIN_S <= ef_periods[0] \
        <= T_STEP_EF_MAX_S + SIL_TIMING_MARGIN_S, \
        (f"CP E/F step {ef_periods[0]:.3f}s outside T_step_EF window "
         f"[{T_STEP_EF_MIN_S},{T_STEP_EF_MAX_S}]s (+SIL margin)")

    nominal = await ev.wait_for_nominal_duty(
        timeout_s=EIM_FALLBACK_WINDOW_S - (time.monotonic() - t0))
    ev.record_value("nominal CP duty cycle after E/F", round(nominal, 1), "%",
                    target_min=8.0, target_max=97.0)
    logger.info("AC_CmSlacParm_001: nominal duty %.1f%% after E/F", nominal)

    # A successful SLAC matching process shall be performed afterwards.
    cnf, _ = await ev.slac_parm(run_id=RUN_ID)
    assert cnf is not None and cnf.run_id == RUN_ID


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_CmSlacParm_002
# ---------------------------------------------------------------------------
# XFAIL (genuine SUT deviation): the EVerest EvseSlac + EvseManager AC 5%
# fallback routine does NOT implement the ISO 15118-3 retry limit (2) nor the
# subsequent oscillator shutdown. On each SLAC-init timeout the SLAC FSM goes
# FAILED -> signals the error routine (EvseManager drives CP F for T_step_EF then
# 5% again) -> signal_slac_reset restarts matching from scratch, indefinitely
# (slac FailedState + EvseManager Charger::request_error_sequence). The
# conformant part (CP E/F for T_step_EF, then 5% detected again) IS asserted and
# passes; the 2-retry-limit + oscillator-shutdown check is what fails.
@pytest.mark.xfail(
    reason="SUT does not limit the AC 5%-fallback to 2 retries nor perform an "
           "oscillator shutdown after the limit: it runs the error routine (CP F "
           "for T_step_EF, then 5%) and restarts matching indefinitely.",
    strict=False)
async def test_tc_secc_ac_vtb_cm_slac_parm_002(conformance_ev):
    """TC_SECC_AC_VTB_CmSlacParm_002.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B transition and waits for 5 % duty cycle fallback if the
    TT_EVSE_SLAC_init timer has expired and no CM_SLAC_PARM.REQ messages was sent
    before. Test System then counts the number of fallback sequences. Test System
    then checks that a 5 % duty cycle can be detected after SUT changes CP State
    to E or F for T_step_EF and whether this sequence is limited to 2 retries by
    the SUT. When the repetition limit is reached, the Test System checks if the
    SUT is initiating a oscillator shutdown.
    """
    ev = conformance_ev
    await ev.plug_in(cp_state="B")
    ev.record_value("initial CP duty cycle (dc5)",
                    ev.duty if ev.duty is not None else 0.0, "%",
                    expected=5, tolerance=1.5)
    assert abs((ev.duty or 0) - 5.0) <= 1.5, f"expected 5% initial duty, got {ev.duty}"
    # Send NO CM_SLAC_PARM.REQ; let TT_EVSE_SLAC_init expire repeatedly and
    # observe the SUT-driven 5%-fallback sequences. Fresh window from here on.
    ev.clear_cp_history()

    # Observe up to two SLAC-init timeout cycles (each ~= slac_init + T_step_EF +
    # X1 pause). Each fallback emits a CP bsp_event "F" then returns to 5%.
    ef_count = 0
    # Two full cycles + generous per-cycle wait for the E/F event.
    per_cycle_s = SLAC_INIT_S + T_STEP_EF_MAX_S + 6.0
    while ef_count < 2:
        try:
            await ev.wait_for_cp_event("F", timeout_s=per_cycle_s)
        except TimeoutError:
            break
        ef_count += 1
        # After the E/F step the SUT returns to the 5% duty (fallback), NOT an
        # oscillator shutdown -- this is the conformant, detectable part.
        await ev.wait_for_duty(
            5.0, timeout_s=T_STEP_EF_MAX_S + 2.0 + SIL_TIMING_MARGIN_S)

    # Conformant sub-behaviour: at least one 5%->E/F(T_step_EF)->5% fallback.
    zero_periods = [t1 - t0 for (v, t0, t1) in ev.duty_periods()
                    if abs(v) < 0.5 and t1 is not None]
    assert zero_periods, "no CP E/F (duty 0) fallback step observed"
    for dur in zero_periods:
        assert T_STEP_EF_MIN_S - SIL_TIMING_MARGIN_S <= dur \
            <= T_STEP_EF_MAX_S + SIL_TIMING_MARGIN_S, \
            (f"CP E/F fallback step {dur:.3f}s outside T_step_EF window "
             f"[{T_STEP_EF_MIN_S},{T_STEP_EF_MAX_S}]s (+SIL margin)")
    ev.record_measurement("T_step_EF (AC 5% fallback)", zero_periods[0],
                          budget_name=None)

    # TC core expectation: the fallback is limited to exactly 2 retries and the
    # SUT then shuts down the oscillator (final CP X1/off, duty 100 or 0). The
    # SUT instead returns to a 5% duty and restarts matching -> this fails.
    final_duty = ev.duty
    ev.record_value("5% duty-fallback E/F retry count", ef_count, "",
                    expected=2)
    assert ef_count == 2 and final_duty in (100.0, 0.0), \
        (f"expected the 5% fallback limited to 2 retries then oscillator "
         f"shutdown; observed {ef_count} E/F fallback(s), final duty "
         f"{final_duty} (5% => still oscillating, no shutdown)")


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_CmSlacParm_003 -- dc100 profile
# ---------------------------------------------------------------------------
# Runs against the dedicated dc100 SUT config (config-test-conformance-ac-dc100
# .yaml: EvseManager ac_hlc_use_5percent=false => "start with X1", i.e. a 100%
# initial duty cycle) bound via the per-test everest_core_config marker, which
# overrides the module-level config-test-conformance-ac.yaml. Everything else is
# identical, so the two dc5 CmSlacParm TCs (_001/_002) are UNAFFECTED (they keep
# the module config).
#
# XFAIL (genuine SUT deviation, verified on BOTH stacks): with dc100 the SUT
# applies the 100% (X1) initial duty and, after the afterPlugin EIM authorization
# completes, transitions DIRECTLY to a nominal (basic-charging) PWM duty (~27%)
# WITHOUT the intermediate CP E/F step for T_step_EF that the ATS requires. The
# 100% initial duty and the nominal transition ARE observed and recorded (so the
# TC runs end to end); only the mandatory X1->E/F->nominal step is absent (the
# EVerest AC EvseManager only drives CP E/F on a dlink error, not after EIM --
# same root cause as CmSlacParm_001 on the dc5 profile).
@pytest.mark.everest_core_config("config-test-conformance-ac-dc100.yaml")
@pytest.mark.xfail(
    reason="dc100 SUT applies the 100% (X1) initial duty then transitions "
           "directly to a nominal PWM duty after EIM WITHOUT the intermediate "
           "CP E/F step for T_step_EF (verified X1(100%)->X2(nominal ~27%) with "
           "no duty-0 step on both stacks); EVerest only drives CP E/F on a "
           "dlink error, not after EIM (cf. CmSlacParm_001 on dc5).",
    strict=False)
async def test_tc_secc_ac_vtb_cm_slac_parm_003(conformance_ev):
    """TC_SECC_AC_VTB_CmSlacParm_003.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B waits for 100 % duty cycle and executes successful EIM
    process. Test System then checks that a nominal duty cycle can be detected
    after SUT changes CP State to E or F for T_step_EF. Furthermore a successful
    SLAC matching process shall be performed afterwards.
    """
    ev = conformance_ev
    ev.clear_cp_history()
    # Plug in, CP State B; the dc100 SUT applies the 100% (X1) initial duty (it
    # never shows the 5% HLC signal, so do NOT gate on 5%). EIM completes
    # afterPlugin (DummyTokenProvider publishes the token on SessionStarted).
    await ev.plug_in(cp_state="B", wait_five_percent=False)
    await ev.wait_for_duty(100.0, timeout_s=EIM_FALLBACK_WINDOW_S)
    ev.record_value("initial CP duty cycle (dc100)",
                    ev.duty if ev.duty is not None else 0.0, "%",
                    expected=100, tolerance=1.5)
    assert abs((ev.duty or 0) - 100.0) <= 1.5, \
        f"expected 100% initial duty (dc100), got {ev.duty}"

    # After the successful EIM the SUT shall step CP to E or F for T_step_EF and
    # then apply a nominal duty cycle. Observe WITHIN the SLAC-init window so the
    # unrelated init-timeout error routine is not mistaken for the EIM one.
    t0 = time.monotonic()
    await ev.wait_for_duty(0.0, timeout_s=EIM_FALLBACK_WINDOW_S)
    ef_periods = [t1 - t_start for (v, t_start, t1) in ev.duty_periods()
                  if abs(v) < 0.5 and t1 is not None]
    assert ef_periods, "no CP E/F (duty 0) step observed after EIM"
    ev.record_measurement("T_step_EF after EIM (AC dc100)", ef_periods[0],
                          budget_name=None)
    assert T_STEP_EF_MIN_S - SIL_TIMING_MARGIN_S <= ef_periods[0] \
        <= T_STEP_EF_MAX_S + SIL_TIMING_MARGIN_S, \
        (f"CP E/F step {ef_periods[0]:.3f}s outside T_step_EF window "
         f"[{T_STEP_EF_MIN_S},{T_STEP_EF_MAX_S}]s (+SIL margin)")

    nominal = await ev.wait_for_nominal_duty(
        timeout_s=EIM_FALLBACK_WINDOW_S - (time.monotonic() - t0))
    ev.record_value("nominal CP duty cycle after E/F (dc100)", round(nominal, 1),
                    "%", target_min=8.0, target_max=97.0)
    logger.info("AC_CmSlacParm_003: nominal duty %.1f%% after E/F (dc100)",
                nominal)

    # A successful SLAC matching process shall be performed afterwards.
    cnf, _ = await ev.slac_parm(run_id=RUN_ID)
    assert cnf is not None and cnf.run_id == RUN_ID


# ---------------------------------------------------------------------------
# TC_SECC_AC_VTB_CmSlacParm_004 -- EIMDone := beforePlugin
# ---------------------------------------------------------------------------
# Implemented via the DummyTokenProviderManual inject topic: the EIM token is
# posted BEFORE plug-in, so the session is already authorized when the EV applies
# CP State B. With the authorization already present the EVerest AC SUT does NOT
# run the 5% HLC cycle -- it steps CP E/F for T_step_EF and applies a nominal
# (basic-charging) duty cycle, exactly as this TC requires. (Contrast _001, where
# EIM completes afterPlugin while the 5% HLC cycle is already running and
# ac_enforce_hlc then keeps 5%.)
@pytest.mark.everest_config_adaptions(ManualTokenProviderStrategy())
async def test_tc_secc_ac_vtb_cm_slac_parm_004(conformance_ev):
    """TC_SECC_AC_VTB_CmSlacParm_004.

    Test objective: Test System executes successful EIM process before plug-in,
    the GoodCase procedure and indicates the initial CP State B. Test System then
    checks that a nominal duty cycle can be detected. Furthermore a successful
    SLAC matching process shall be performed afterwards.
    """
    ev = conformance_ev
    ev.clear_cp_history()

    # EIMDone := beforePlugin: post the ProvidedIdToken on the manual token
    # provider inject topic BEFORE the EV plugs in. Auth caches it (connection
    # _timeout=60) and applies it as soon as the connector reports a car, so the
    # session is already authorized when the CP goes to State B.
    inject_eim_token()
    time.sleep(0.5)  # let Auth ingest+validate the token before plug-in

    # GoodCase: plug in, CP State B. Do NOT gate on the 5% HLC duty: because EIM
    # is already done, the SUT steps CP E/F straight to a nominal duty.
    await ev.plug_in(cp_state="B", wait_five_percent=False)

    # The SUT steps CP to E or F for T_step_EF before applying the nominal duty
    # (the sim signals CP F as a bsp_event; CP E only as a duty==0 period).
    # Best-effort: record it if seen -- the ATS core check is the nominal duty.
    try:
        await ev.wait_for_cp_event("F", timeout_s=EIM_FALLBACK_WINDOW_S)
        ev.record_value("CP E/F step before nominal (EIM beforePlugin)", 1, "")
    except TimeoutError:
        logger.info("AC_CmSlacParm_004: no CP F bsp_event before nominal")

    # A NOMINAL duty cycle shall be detectable (basic charging).
    nominal = await ev.wait_for_nominal_duty(timeout_s=EIM_FALLBACK_WINDOW_S)
    ev.record_value("nominal CP duty cycle (EIM beforePlugin)",
                    round(nominal, 1), "%", target_min=8.0, target_max=97.0)
    logger.info("AC_CmSlacParm_004: nominal duty %.1f%% after EIM beforePlugin",
                nominal)

    # A successful SLAC matching process shall be performed afterwards.
    cnf, _ = await ev.slac_parm(run_id=RUN_ID)
    assert cnf is not None and cnf.run_id == RUN_ID
