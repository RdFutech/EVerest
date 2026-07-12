# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
SUT PICS/PIXIT declaration and applicability gating for the ISO 15118-5 SECC
SLAC conformance suite.

The ISO 15118-5 test cases are conditional on the SUT's declared capabilities.
The §7.3 PICS/PIXIT tables (see doc/tc_catalog_plclinkstatus_cmampmap.md) list
the identifiers and their allowed values; this module pins them to what this
particular SUT (EVerest DC charger, config-test-conformance-dc.yaml, EvseSlac +
Evse15118D20/EvseV2G) actually implements, and provides tiny skip decorators so
each TC can declare "NOT APPLICABLE" / "NOT IMPLEMENTED" against that record.

Keep this module dependency-light (only pytest) so the TC files can import it
without pulling in the raw-socket harness.
"""

import pytest


# ---------------------------------------------------------------------------
# SUT PICS/PIXIT declaration (§7.3 Tables; values pinned to this SUT)
# ---------------------------------------------------------------------------
# Each entry cites the PICS/PIXIT identifier from the catalog's §7.3 table. The
# value is what THIS SUT declares (not the standard default). The `requires()`
# helper below gates conditional TCs against these entries.
SUT_PICS = {
    # PICS_CMN_CMN_ChargingMode: charging mode of the SUT. This SUT_PICS record
    # describes the DC config (config-test-conformance-dc.yaml); the OLD AC test
    # stubs in test_secc_cm_slac_parm.py / test_secc_plc_link_status.py stay
    # gated N/A against this "DC" value. The dedicated AC test files (added with
    # the AC groundwork) instead run against config-test-conformance-ac.yaml via
    # their own pytest.mark.everest_core_config(...) marker and do NOT consult
    # this charging_mode gate.
    "charging_mode": "DC",
    # PIXIT_SECC_CMN_CmValidate: SUT CM_VALIDATE handling. EvseSlac does NOT
    # implement CM_VALIDATE, so the value is "none_" (vs. "cmValidate").
    "cm_validate": "none_",
    # PIXIT_CMN_CMN_CmAmpMap: SUT supports the optional CM_AMP_MAP exchange.
    # EvseSlac does not implement CM_AMP_MAP -> False.
    "cm_amp_map": False,
    # par_SECC_waitForPlugin (Annex A): the "sleep until plugin" wait mode is
    # not supported by this SUT/rig, so wait-for-plugin TCs are N/A.
    "wait_for_plugin": False,
    # PICS_CMN_CMN_IdentificationMode: identification/authorization mode. This
    # SUT uses external identification (eIM), not Plug-and-Charge (pnC).
    "identification_mode": "eIM",
}


# ---------------------------------------------------------------------------
# Annex A timer values (seconds in the standard; exposed here in ms)
# ---------------------------------------------------------------------------
# The pure ISO 15118-3 Annex A timer values (see the catalog's "Timers (Annex A)"
# section). These are the standard budgets; tests fold their own SIL margin on
# top when asserting, but report the pure value. Values in milliseconds.
class Timers:
    # SLAC timeouts (module Timer_15118_3)
    TT_MATCH_RESPONSE_MS = 200        # par_TT_match_response = 0.2 s
    TP_MATCH_SEQUENCE_MS = 100        # par_TP_match_sequence = 0.1 s
    TP_EV_BATCH_MSG_INTERVAL_MS = 30  # par_TP_EV_batch_msg_interval = 0.03 s
    TT_EV_ATTEN_RESULTS_MS = 1200     # par_TT_EV_atten_results = 1.2 s
    TT_EVSE_SLAC_INIT_MIN_MS = 20000  # par_TT_EVSE_SLAC_init_min = 20.0 s
    TT_EVSE_SLAC_INIT_MAX_MS = 50000  # par_TT_EVSE_SLAC_init_max = 50.0 s
    TT_EVSE_MATCH_MNBC_MS = 600       # par_TT_EVSE_match_MNBC = 0.6 s
    TT_EVSE_MATCH_SESSION_MS = 10000  # par_TT_EVSE_match_session = 10.0 s
    TT_MATCH_SEQUENCE_MS = 400        # par_TT_match_sequence = 0.4 s
    TT_MATCH_JOIN_MS = 12000          # par_TT_match_join = 12.0 s
    TT_LINK_STATUS_RESPONSE_MS = 5000  # par_TT_link_status_response = 5.0 s
    TP_MATCH_LEAVE_MS = 1000          # par_TP_match_leave = 1.0 s
    T_STEP_EF_MIN_MS = 4000           # par_T_step_EF_min = 4.0 s
    T_STEP_EF_MAX_MS = 8000           # par_T_step_EF_max = 8.0 s
    T_CONN_RESUME_MS = 6000           # par_T_conn_resume = 6.0 s
    TT_AMP_MAP_EXCHANGE_MS = 200      # par_TT_amp_map_exchange = 0.2 s

    # Non-standardised SECC helpers (module Timer_15118)
    SECC_T_STEP_X1_MS = 3000          # par_SECC_T_step_X1 = 3.0 s
    SECC_WAIT_FOR_PLUGIN_MS = 600000  # par_SECC_waitForPlugin = 600.0 s


# The SLAC-init timeout the SUT is actually configured with. MUST match
# `slac_init_timeout_ms` in config/config-test-conformance-dc.yaml. ISO 15118-3
# requires >= TT_EVSE_SLAC_init_min (20 s); we use exactly the minimum so the
# CmSlacParm_004/005/006 TCs that dwell past this timer stay short.
SUT_TT_EVSE_SLAC_INIT_MS = 20000


# ---------------------------------------------------------------------------
# Applicability gating decorators / helpers
# ---------------------------------------------------------------------------
def not_applicable(reason: str):
    """Mark a TC as not applicable to this SUT (skips with a clear message)."""
    return pytest.mark.skip(reason=f"NOT APPLICABLE: {reason}")


def not_implemented_yet(reason: str):
    """Mark a TC that needs infrastructure not yet built (e.g. the future
    V2G-session test layer). Skips with a "NOT IMPLEMENTED" message."""
    return pytest.mark.skip(reason=f"NOT IMPLEMENTED: {reason}")


def requires(condition_name: str, needed):
    """Skip a TC unless SUT_PICS[condition_name] == needed.

    Emits "NOT APPLICABLE: requires <item>=<needed> (SUT: <actual>)". Use as a
    decorator, e.g. ``@requires("charging_mode", "AC")``.

    NOTE: decorator/marker skips happen BEFORE fixtures run, so the conformance
    report metadata (tc_id/objective) is NOT captured for such tests. For TCs
    that should still appear as proper per-TC rows in the report, prefer the
    runtime variants below as the first statement of the test body.
    """
    actual = SUT_PICS.get(condition_name)
    return pytest.mark.skipif(
        actual != needed,
        reason=(f"NOT APPLICABLE: requires {condition_name}={needed!r} "
                f"(SUT: {actual!r})"))


# ---------------------------------------------------------------------------
# Runtime variants -- use these INSIDE the test body (first statement).
# ---------------------------------------------------------------------------
# They skip after fixture setup, so the report-metadata autouse fixture still
# records tc_id/objective and the TC shows up as a proper NOT RUN row in the
# conformance report. N/A tests must not request the expensive conformance_ev
# fixture (no EVerest boot needed just to skip).
def skip_unless(condition_name: str, needed):
    """Runtime PICS/PIXIT gate: pytest.skip unless SUT_PICS[name] == needed."""
    actual = SUT_PICS.get(condition_name)
    if actual != needed:
        pytest.skip(f"NOT APPLICABLE: requires {condition_name}={needed!r} "
                    f"(SUT: {actual!r})")


def skip_not_applicable(reason: str):
    """Runtime unconditional N/A skip (keeps report metadata)."""
    pytest.skip(f"NOT APPLICABLE: {reason}")


def skip_not_implemented(reason: str):
    """Runtime skip for TCs needing not-yet-built infrastructure."""
    pytest.skip(f"NOT IMPLEMENTED: {reason}")


# ---------------------------------------------------------------------------
# Pause/resume: legacy-stack deviation gate
# ---------------------------------------------------------------------------
def xfail_if_pause_unsupported(iso_stack: str, session_stop_res: dict):
    """Known-deviation gate for the ISO 15118-2 pause/resume TCs.

    ISO 15118-2 pause/resume (SessionStopReq(ChargingSession=Pause) ->
    OK_OldSessionJoined on resume) is implemented on the Evse15118D20
    (libiso15118) SECC stack. The legacy EvseV2G stack does NOT implement it:
    it answers SessionStopReq(ChargingSession=Pause) with ResponseCode FAILED.

    Call this right after the pause SessionStopRes with the decoded response.
    On the v2g stack, when the SUT rejected the pause, it xfails the TC with a
    precise reason (so the pause/resume TC still records a per-TC row and passes
    on the compliant d20 stack). On the d20 stack it is a no-op.
    """
    if iso_stack != "v2g":
        return
    msg = (session_stop_res or {}).get("msg", {}) if session_stop_res else {}
    code = msg.get("ResponseCode")
    if code != "OK":
        pytest.xfail(
            "EvseV2G (legacy) does not implement ISO 15118-2 pause/resume: "
            f"SessionStopReq(ChargingSession=Pause) answered ResponseCode="
            f"{code!r} (expected OK). Pause/resume is implemented on the "
            "Evse15118D20 (libiso15118) SECC stack.")
