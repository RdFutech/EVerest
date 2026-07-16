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

import logging
import os

import pytest

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# SUT PICS/PIXIT declaration (§7.3 Tables; values pinned PER SLAC VARIANT)
# ---------------------------------------------------------------------------
# The suite parametrizes the SUT over two SLAC module implementations
# (conftest.py SLAC_IMPLS) whose declared capabilities DIFFER. ISO 15118-5
# selects test cases per declared PICS/PIXIT configuration (Annex B control
# part, Tables 12-15), so the declaration must be per-variant — a single
# static record cannot honestly describe both.
#
# Common entries (identical for both variants):
_COMMON_PICS = {
    # PICS_CMN_CMN_ChargingMode: describes the DC config
    # (config-test-conformance-dc.yaml). The dedicated AC test files run
    # against config-test-conformance-ac.yaml via their own
    # pytest.mark.everest_core_config marker and do not consult this gate.
    "charging_mode": "DC",
    # PICS_CMN_CMN_IdentificationMode: external identification (eIM).
    "identification_mode": "eIM",
    # PIXIT_SECC_AC_ConnectionLossHandling (ISO 15118-3 [V2G3-M07-05..12]):
    # both variants implement Option A (X1 -> E/F -> restart), not Option B.
    "connection_loss_handling": "optionA",
    # PICS_CMN_CMN_WakeUp / self-initiated wake timer: neither variant
    # implements an SUT-initiated wake after pause (the EV must wake it), so
    # the "SUT resumes by initiating ..." TCs (AC_PLCLinkStatus_003,
    # DC_PLCLinkStatus_002) are deselected per Annex B
    # (PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp does not hold).
    "self_initiated_wakeup": False,
}

SUT_PICS_BY_VARIANT = {
    # Legacy libslac module: no BCB-toggle validation, no CM_AMP_MAP.
    "EvseSlac": dict(
        _COMMON_PICS,
        # PIXIT_SECC_CMN_CmValidate := none_ -> Annex B selects ONLY
        # CmValidate_010 and the odd (no-validation) CmSlacMatch TCs.
        cm_validate="none_",
        # PIXIT_CMN_CMN_CmAmpMap := false -> all §8.3.6 TCs deselected.
        cm_amp_map=False,
        initiate_cm_amp_map=False,
    ),
    # EvseSlacNeo: real BCB-toggle validation and CM_AMP_MAP support.
    "EvseSlacNeo": dict(
        _COMMON_PICS,
        # PIXIT_SECC_CMN_CmValidate := cmValidate -> CmValidate_001..009/013
        # and the even (with-validation) CmSlacMatch TCs are selected;
        # CmValidate_010 (none_-only) is deselected.
        cm_validate="cmValidate",
        # PIXIT_SECC_CMN_ArchitectureValidationNotRequired := false ->
        # CmValidate_011/012 stay deselected (Annex B requires true).
        architecture_validation_not_required=False,
        # PIXIT_CMN_CMN_CmAmpMap := true; the SUT also initiates the exchange
        # (conftest sets initiate_amp_map: true). NOTE: §8.3.6 splits the TCs
        # over PICS_CMN_CMN_InitiateCmAmpMap = true/false and the -5 text is
        # internally inconsistent for 007/008 (tables vs Annex B); this SUT
        # both initiates and responds, so the suite runs all eight and
        # documents the ambiguity rather than deselecting either half.
        cm_amp_map=True,
        initiate_cm_amp_map=True,
    ),
}

# Back-compat single record (EvseSlac view). Prefer pics_for(slac_impl).
SUT_PICS = SUT_PICS_BY_VARIANT["EvseSlac"]


# ---------------------------------------------------------------------------
# HW mode: the black-box DUT PICS/PIXIT profile ("dut" variant)
# ---------------------------------------------------------------------------
# In HW mode the suite runs one synthetic "dut" variant (conftest
# pytest_generate_tests) instead of the two SIL module variants. The Annex B
# selection gates (requires_pics / skip_unless_pics) are BYPASSED in HW mode
# — the tester cannot know a black-box DUT's PICS, so whatever the operator
# selects in the web UI runs. This record therefore does not deselect
# anything; it only supplies PIXIT parameter values (timers etc.) that TC
# bodies read via pics_for("dut"). --dut-pics-file can still override those
# values.
_DUT_DEFAULT_PICS = dict(
    _COMMON_PICS,
    # PIXIT_SECC_CMN_CmValidate := none_ -> only the no-validation CmSlacMatch
    # TCs and CmValidate_010 apply until the DUT declares cmValidate.
    cm_validate="none_",
    architecture_validation_not_required=False,
    # PIXIT_CMN_CMN_CmAmpMap := false -> §8.3.6 CM_AMP_MAP TCs deselected.
    cm_amp_map=False,
    initiate_cm_amp_map=False,
)


def register_dut_profile(record: dict = None):
    """Install the HW-mode DUT PICS/PIXIT profile as the "dut" variant.

    ``record`` (from --dut-pics-file, if any) overrides the conservative
    defaults key by key; unknown/omitted keys keep the default. Called from
    conftest.pytest_configure in HW mode so pics_for("dut") and the collection
    -time Annex B gate resolve for the single synthetic "dut" variant."""
    profile = dict(_DUT_DEFAULT_PICS)
    if record:
        profile.update(record)
    SUT_PICS_BY_VARIANT["dut"] = profile
    return profile


def pics_for(slac_impl: str) -> dict:
    """The PICS/PIXIT record declared for the given SLAC variant."""
    return SUT_PICS_BY_VARIANT[slac_impl]


def requires_pics(key: str, needed, annex_b: str = ""):
    """Collection-time Annex B gate (marker form of skip_unless_pics).

    Attach to a TC whose §8.3/Annex B selection depends on a PICS/PIXIT
    entry; conftest's pytest_collection_modifyitems turns it into a
    collection-time skip for every SLAC variant whose declared record does
    not match — fixture setup (the ~20 s EVerest boot) never runs for N/A
    variants. Keep the in-body skip_unless_pics call as the authoritative
    runtime gate (belt and braces; it also produces the same message if the
    marker is ever dropped). Stack several decorators for multi-condition
    selections (e.g. CmValidate_011/012)."""
    return pytest.mark.requires_pics(key, needed, annex_b)


def skip_unless_pics(slac_impl: str, key: str, needed, annex_b: str = ""):
    """Runtime Annex B gate: N/A-skip unless the variant's declared
    PICS/PIXIT entry equals ``needed``. ``annex_b`` cites the selection
    expression from the -5 control part for the report.

    HW mode: bypassed. The tester cannot know a black-box DUT's PICS, so the
    Annex B selection cannot deselect anything — a TC the operator selected
    in the web UI always runs (and may fail against a DUT that does not
    implement the feature). Mirrors the collection-time requires_pics gate
    in conftest.pytest_collection_modifyitems."""
    if os.environ.get("CONFORMANCE_MODE", "sil") == "hw":
        logger.info(
            "PICS gate %s==%r bypassed (HW mode: operator-selected TC "
            "always runs)", key, needed)
        return
    actual = pics_for(slac_impl).get(key)
    if actual != needed:
        expr = f" [Annex B: {annex_b}]" if annex_b else ""
        pytest.skip(
            f"NOT APPLICABLE: requires {key}={needed!r} "
            f"(SUT variant {slac_impl}: {actual!r}){expr}")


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
# CmSlacParm_004/005/006 TCs that dwell past this timer stay short. (This is
# on the strict side: the ATS dwells past par_TT_EVSE_SLAC_init_max = 50 s; a
# SUT declaring/configuring a longer timer would need the full dwell.)
SUT_TT_EVSE_SLAC_INIT_MS = 20000

# par_SECC_attenuationDeviation (PIXIT, dB): the minimum increase of the mean
# attenuation the SUT must resolve in AttenChar_020. The -5 verdict is
# ONE-SIDED: fail iff (mean2 - mean1) < this value (Annex E.1.2); there is no
# upper bound. The SIL rig raises the sim attenuation base by 10 dB, so a
# declared resolution of 5 dB gives honest headroom without inventing an
# upper limit the standard does not have.
SECC_ATTENUATION_DEVIATION_DB = 5

# par_testSystem_plc_node_mac: the MAC of the Test System's OWN PLC node.
# f_SECC_CMN_TB_VTB_PLCLinkStatus_008 sends CM_NW_STATS.REQ "to
# par_testSystem_plc_node_mac" to enumerate the stations sharing the tester
# node's logical network — the -5 observable for "the SUT's node has left".
# On this rig it is cb_tandem_sim's EV-side virtual modem
# (plc_modem.hpp ev_modem_mac); with real PLC chips in the loop it is the
# real EV-side modem's MAC. The observation model is identical either way —
# wire-level, no MQTT.
TEST_SYSTEM_PLC_NODE_MAC = bytes.fromhex("00b052000002")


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
# ISO 15118-4 PIXIT declarations (v2g family)
# ---------------------------------------------------------------------------
# PIXIT_SECC_CMN_ChargeParameterDiscoveryOngoing, ISO 15118-4:2018 Table 10:
#   "Indication for explicit testing of the repetition of the
#    ChargeParameterDiscovery message sequence until V2G_SECC_Ongoing_Timer
#    expires on SUT side. Choice: i) ongoing, ii) unknown"
# This SUT declares "unknown": the SECC computes its charge parameters
# synchronously and always answers EVSEProcessing 'Finished' — there is no
# operating condition in which it dwells in 'Ongoing'. Set to "ongoing" ONLY
# for an SUT that has such a condition (e.g. SA schedules delivered
# asynchronously by a backend); the *_014 TC bodies then need the ongoing
# repetition loop implemented (f_SECC_{AC|DC}_TB_VTB_ChargeParameterDiscovery_008).
PIXIT_SECC_CMN_CPD_ONGOING = "unknown"

# Detailed N/A rationale for TC_SECC_{AC|DC}_VTB_ChargeParameterDiscovery_014,
# rendered verbatim in the conformance report. The deselection follows the
# ATS's own selection rules — it is NOT a deviation.
CPD_ONGOING_NOT_APPLICABLE = (
    "NOT APPLICABLE — deselected by the ATS selection rules "
    "(PIXIT_SECC_CMN_ChargeParameterDiscoveryOngoing := unknown).\n"
    "\n"
    "This TC verifies the SECC-side give-up path of ChargeParameterDiscovery: "
    "the SUT repeatedly answers EVSEProcessing 'Ongoing' until its internal "
    "V2G_SECC_Ongoing_Timer expires, then terminates the V2G session by "
    "closing the TCP connection within "
    "par_CMN_TCP_Connection_Termination_Timeout (ISO 15118-4:2018, "
    "Table 241 / Table 116 test objective).\n"
    "\n"
    "Why this TC is not executed against this SUT:\n"
    "1. EVSEProcessing in ChargeParameterDiscoveryRes is SUT-internal state "
    "(readiness of the charge parameters / SA schedules). No content of a "
    "ChargeParameterDiscoveryReq can force the SECC into 'Ongoing' — the "
    "precondition cannot be established from the EV side or from outside a "
    "black-box SUT.\n"
    "2. ISO 15118-4 acknowledges this: the TC carries the PIXIT selection "
    "'PIXIT_SECC_CMN_ChargeParameterDiscoveryOngoing := ongoing' — a vendor "
    "DECLARATION that such an operating condition exists (Table 10). The ATS "
    "control part executes the TC only inside "
    "'if (PIXIT_SECC_CMN_ChargeParameterDiscoveryOngoing == ongoing)'; with "
    "the declaration 'unknown' the TC is deselected, not failed.\n"
    "3. The requirement-coverage annex states for the underlying requirement "
    "[V2G2-688]: 'Requirement is only testable if a corresponding PIXIT is "
    "considered. Internal timings cannot be tested explicitly in SECC black "
    "box configuration, so the requirement can only be tested partially.'\n"
    "\n"
    "This SUT computes its charge parameters synchronously and always answers "
    "EVSEProcessing 'Finished', so the declaration is 'unknown' and the TC is "
    "not applicable. (Note: even when executed, the ATS behavior function "
    "passes (DC) / sets inconc (AC) if the first response is already "
    "'Finished' — a FAIL verdict is not reachable without the declared "
    "operating condition.)")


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
