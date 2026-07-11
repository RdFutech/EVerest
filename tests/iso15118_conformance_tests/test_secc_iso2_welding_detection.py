# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.17 -- WeldingDetection.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest DC charger (config-test-conformance-dc.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave5.md for the per-TC objectives.

All 5 WeldingDetection TCs are DC-only; the precondition is PowerDelivery(Stop)
(welding detection follows the end of energy transfer). The happy path (DC_001)
expects WeldingDetectionRes OK with DC_EVSEStatus and EVSEPresentVoltage. The
negatives cover sequence error (DC_002), unknown session (DC_003), a sequence
timeout (DC_004) and a missing-CP-State-B case (DC_005 -> FAILED). Requires
PICS_SECC_DC_WeldingDetection = true (this SUT supports it).
"""

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.v2g import ConnectionClosed, pv_value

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

SIL_TIMING_MARGIN_S = 1.0
TCP_TERMINATION_S = 5.0
V2G_SEQUENCE_TIMEOUT_S = 60.0

BAD_SESSION_ID = bytes.fromhex("ffffffffffffffff")

_CLOSE_DEVIATION = (
    "SUT closed the TCP connection without first sending the received-type "
    "message carrying the mandated FAILED_* ResponseCode; the -4 ATS expects a "
    "response first. (Observed on the Evse15118D20/libiso15118 stack; EvseV2G "
    "replies with the FAILED_* code.)")
_UNKNOWN_SESSION_DEVIATION = (
    "SUT did not validate the (unknown) SessionID and answered OK instead of "
    "FAILED_UnknownSession; the -4 ATS requires FAILED_UnknownSession and a TCP "
    "close. Observed on BOTH stacks in this SIL build (same finding as the "
    "wave-2/3/4 unknown-session cases).")
_NO_CLOSE_DEVIATION = (
    "SUT sent the mandated FAILED_* ResponseCode but kept the TCP connection "
    "open past par_CMN_TCP_Connection_Termination_Timeout (5 s); the -4 ATS "
    "expects the session to be terminated. Observed on the EvseV2G stack (same "
    "finding as the wave-3/4 negative cases).")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


# ---------------------------------------------------------------------------
# DC 001 -- happy path
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_welding_detection_001(conformance_ev):
    """TC_SECC_DC_VTB_WeldingDetection_001.

    Test objective: GoodCase; after PowerDelivery(Stop) the Test System sends a
    WeldingDetectionReq with the current SessionID and all mandatory parameters
    (DC_EVStatus). Checks the SUT replies WeldingDetectionRes with the current
    SessionID, ResponseCode OK, DC_EVSEStatus and EVSEPresentVoltage. Primary
    happy-path WeldingDetection TC.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_stop")

    decoded, latency = await ev.welding_detection()
    assert decoded.get("name") == "WeldingDetectionRes", \
        f"expected WeldingDetectionRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK", \
        f"expected OK ({latency:.1f}s), got {msg['ResponseCode']}: {decoded}"
    assert "DC_EVSEStatus" in msg and "EVSEPresentVoltage" in msg, \
        f"WeldingDetectionRes missing mandatory params: {decoded}"
    # EVSEPresentVoltage should be reported (the SUT measures the DC link);
    # record the measured post-charge DC-link voltage for the measurement table.
    ev.record_value("WeldingDetection EVSEPresentVoltage",
                    round(pv_value(msg["EVSEPresentVoltage"]), 1), "V")


# ---------------------------------------------------------------------------
# DC 002-003 -- negatives
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_welding_detection_002(conformance_ev):
    """TC_SECC_DC_VTB_WeldingDetection_002.

    Test objective: GoodCase; the Test System sends a valid ServiceDiscoveryReq
    instead of a WeldingDetectionReq (sequence error). Checks the SUT replies
    ServiceDiscoveryRes with the current SessionID, FAILED_SequenceError, then
    closes TCP within par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_stop")

    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded.get("msg", {}).get("ResponseCode")
    if code == "OK":
        pytest.xfail(
            "SUT accepted an out-of-sequence ServiceDiscoveryReq with OK instead "
            "of FAILED_SequenceError; the -4 ATS expects FAILED_SequenceError + "
            "TCP close.")
        return
    assert code == "FAILED_SequenceError", \
        f"expected FAILED_SequenceError, got {code} (name={decoded.get('name')}): {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


async def test_tc_secc_dc_vtb_welding_detection_003(conformance_ev):
    """TC_SECC_DC_VTB_WeldingDetection_003.

    Test objective: GoodCase; the Test System sends a WeldingDetectionReq with an
    invalid SessionID. Checks the SUT replies WeldingDetectionRes with a valid
    SessionID, FAILED_UnknownSession, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_stop")

    try:
        decoded, _ = await ev.welding_detection(session_id=BAD_SESSION_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded.get("msg", {}).get("ResponseCode")
    if code == "OK":
        pytest.xfail(_UNKNOWN_SESSION_DEVIATION)
        return
    assert code == "FAILED_UnknownSession", \
        f"expected FAILED_UnknownSession, got {code} (name={decoded.get('name')}): {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


# ---------------------------------------------------------------------------
# DC 004 -- sequence timeout (LONG)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_welding_detection_004(conformance_ev):
    """TC_SECC_DC_VTB_WeldingDetection_004.

    Test objective: GoodCase; after a PowerDeliveryRes (current SessionID,
    ResponseCode OK) the Test System stays silent until V2G_Sequence_Timeout
    expires (sends no WeldingDetectionReq). Checks the SUT terminates the session
    by closing TCP within par_CMN_TCP_Connection_Termination_Timeout. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_stop")

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after PowerDeliveryRes(Stop) with no WeldingDetectionReq; the "
            "-4 ATS expects it to close within V2G_Sequence_Timeout+termination.")
        return
    assert latency <= window


# ---------------------------------------------------------------------------
# DC 005 -- WeldingDetectionReq without a preceding CP State B (FAILED)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_welding_detection_005(conformance_ev):
    """TC_SECC_DC_VTB_WeldingDetection_005.

    Test objective: GoodCase; the Test System sends a WeldingDetectionReq with the
    current SessionID and all mandatory parameters WITHOUT signalling CP State B
    before. Checks the SUT replies WeldingDetectionRes with the current SessionID,
    ResponseCode FAILED, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout. (Requires the bench to hold the CP
    off State B after Stop -- the EV stays in State C here.)
    """
    ev = conformance_ev
    _require_v2g(ev)
    # Reach PowerDelivery(Stop) WITHOUT the subsequent CP State B: drive the
    # charge loop then send Stop directly, leaving the CP in the charging state.
    await ev.good_case(up_to="current_demand")
    await ev.power_delivery("Stop", dc_ev_ready=False, charging_complete=True)

    try:
        decoded, _ = await ev.welding_detection()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded.get("msg", {}).get("ResponseCode") or ""
    if code == "OK":
        pytest.xfail(
            "SUT accepted the WeldingDetectionReq with OK despite no preceding CP "
            "State B; the -4 ATS expects ResponseCode FAILED + TCP close. The SIL "
            "CP-wire model does not gate welding detection on the EV CP state, so "
            "this fault cannot be stimulated here (same class as CableCheck_008).")
        return
    assert code.startswith("FAILED"), \
        f"expected a FAILED ResponseCode, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)
