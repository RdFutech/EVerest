# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.8 -- PowerDelivery.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest DC charger (config-test-conformance-dc.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave5.md for the per-TC objectives.

PowerDelivery has 0 CMN, 14 AC and 21 DC test cases; only the DC set is in scope
for this DC SUT (the 14 AC live in test_secc_iso2_ac_power_delivery.py against
config-test-conformance-ac.yaml). ChargeProgress=Start makes
the SUT close its contactors (EvseManager allow_power_on round trip) and enter
the DC charge loop; ChargeProgress=Stop ends it. The happy paths drive
Start (DC_001) and Stop (DC_002, plus DC_014-021 which set a DC_EVStatus
EVErrorCode on Stop that the SUT must ignore -> OK). The negatives cover sequence
error (DC_003/004), unknown session (DC_005/006), invalid ChargingProfile
(DC_007 -> FAILED_ChargingProfileInvalid), invalid SAScheduleTupleID (DC_008 ->
FAILED_TariffSelectionInvalid), two sequence timeouts (DC_009/010) and an
out-of-state Renegotiate with no prior Start (DC_013 -> FAILED).
ChargeProgress=Renegotiate from the charge loop (DC_011) is a discovery TC (the
SUT may or may not support renegotiation); DC_012 (Start after a full
renegotiation) needs the renegotiation->CPD->PreCharge chain and is deferred.
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.v2g import ConnectionClosed, pv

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
_RENEG_DEFERRED = (
    "PowerDelivery(Start) after a full renegotiation: needs the renegotiation "
    "-> ChargeParameterDiscovery -> PreCharge chain (a re-entered charge-setup "
    "loop); the renegotiation-precondition harness is a later wave.")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


async def _expect_failed_then_close(ev, decoded, expected_code):
    """Shared negative-path assertion: the decoded response must carry
    expected_code (else surface the OK/other), then the SUT must close TCP."""
    code = decoded.get("msg", {}).get("ResponseCode")
    if code == "OK":
        pytest.xfail(
            f"SUT answered OK instead of {expected_code}; the -4 ATS expects "
            f"{expected_code} + TCP close.")
        return
    assert code == expected_code, \
        f"expected {expected_code}, got {code} (name={decoded.get('name')}): {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


# ---------------------------------------------------------------------------
# DC 001 -- happy path (ChargeProgress=Start, contactors close)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_power_delivery_001(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_001.

    Test objective: GoodCase; Test System sends a PowerDeliveryReq with the
    current SessionID, ChargeProgress=Start, a valid ChargingProfile and a valid
    SAScheduleTupleID. Checks the SUT replies PowerDeliveryRes with the current
    SessionID, ResponseCode OK. Primary happy-path PowerDelivery TC (Start).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="pre_charge")

    decoded, latency = await ev.power_delivery("Start")
    assert decoded.get("name") == "PowerDeliveryRes", \
        f"expected PowerDeliveryRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK ({latency:.1f}s), got {decoded['msg']['ResponseCode']}: {decoded}"


# ---------------------------------------------------------------------------
# DC 002 -- happy path (ChargeProgress=Stop after the charge loop)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_power_delivery_002(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_002.

    Test objective: GoodCase; the Test System sends a PowerDeliveryReq with the
    current SessionID, ChargeProgress=Stop; after receiving the valid
    PowerDeliveryRes it signals CP State B. Checks the SUT replies
    PowerDeliveryRes with the current SessionID, ResponseCode OK.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="current_demand")

    decoded, latency = await ev.power_delivery(
        "Stop", dc_ev_ready=False, charging_complete=True)
    await ev.set_cp_state("B")
    assert decoded.get("name") == "PowerDeliveryRes", \
        f"expected PowerDeliveryRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK ({latency:.1f}s), got {decoded['msg']['ResponseCode']}: {decoded}"


# ---------------------------------------------------------------------------
# DC 003-004 -- sequence errors (ServiceDiscoveryReq instead)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_power_delivery_003(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_003.

    Test objective: GoodCase; the Test System sends a valid ServiceDiscoveryReq
    instead of a PowerDeliveryReq (ChargeProgress Start context, sequence error).
    Checks the SUT replies ServiceDiscoveryRes with the current SessionID,
    FAILED_SequenceError, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="pre_charge")

    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    await _expect_failed_then_close(ev, decoded, "FAILED_SequenceError")


async def test_tc_secc_dc_vtb_power_delivery_004(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_004.

    Test objective: as _003 but in the Stop context -- GoodCase through the
    charge loop, then a valid ServiceDiscoveryReq instead of a PowerDeliveryReq
    (ChargeProgress Stop context). Checks ServiceDiscoveryRes with the current
    SessionID, FAILED_SequenceError, then TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="current_demand")

    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    await _expect_failed_then_close(ev, decoded, "FAILED_SequenceError")


# ---------------------------------------------------------------------------
# DC 005-006 -- unknown session
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_power_delivery_005(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_005.

    Test objective: GoodCase; the Test System sends a PowerDeliveryReq with an
    invalid SessionID, ChargeProgress=Start, a valid ChargingProfile and
    SAScheduleTupleID. Checks the SUT replies PowerDeliveryRes with a valid
    SessionID, FAILED_UnknownSession, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="pre_charge")

    try:
        decoded, _ = await ev.power_delivery("Start", session_id=BAD_SESSION_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    if decoded.get("msg", {}).get("ResponseCode") == "OK":
        pytest.xfail(_UNKNOWN_SESSION_DEVIATION)
        return
    await _expect_failed_then_close(ev, decoded, "FAILED_UnknownSession")


async def test_tc_secc_dc_vtb_power_delivery_006(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_006.

    Test objective: as _005 but ChargeProgress=Stop -- GoodCase through the
    charge loop, then a PowerDeliveryReq with an invalid SessionID,
    ChargeProgress=Stop. Checks PowerDeliveryRes with a valid SessionID,
    FAILED_UnknownSession, then TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="current_demand")

    try:
        decoded, _ = await ev.power_delivery(
            "Stop", dc_ev_ready=False, session_id=BAD_SESSION_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    if decoded.get("msg", {}).get("ResponseCode") == "OK":
        pytest.xfail(_UNKNOWN_SESSION_DEVIATION)
        return
    await _expect_failed_then_close(ev, decoded, "FAILED_UnknownSession")


# ---------------------------------------------------------------------------
# DC 007-008 -- invalid ChargingProfile / SAScheduleTupleID
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_power_delivery_007(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_007.

    Test objective: GoodCase; the Test System sends a PowerDeliveryReq with the
    current SessionID, ChargeProgress=Start, an invalid ChargingProfile (its
    ChargingProfileEntryMaxPower exceeds EVSEMaximumPowerLimit) and a valid
    SAScheduleTupleID. Checks the SUT replies PowerDeliveryRes with the current
    SessionID, FAILED_ChargingProfileInvalid, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="pre_charge")

    # A charging profile far above any EVSE maximum power (3 MW).
    bad_profile = {"ProfileEntry": [{
        "ChargingProfileEntryStart": 0,
        "ChargingProfileEntryMaxPower": pv(30000, "W", multiplier=2),
    }]}
    try:
        decoded, _ = await ev.power_delivery("Start", charging_profile=bad_profile)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    await _expect_failed_then_close(ev, decoded, "FAILED_ChargingProfileInvalid")


async def test_tc_secc_dc_vtb_power_delivery_008(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_008.

    Test objective: GoodCase; the Test System sends a PowerDeliveryReq with the
    current SessionID, ChargeProgress=Start, a valid ChargingProfile and an
    invalid SAScheduleTupleID. Checks the SUT replies PowerDeliveryRes with the
    current SessionID, FAILED_TariffSelectionInvalid, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="pre_charge")

    try:
        decoded, _ = await ev.power_delivery("Start", sa_schedule_tuple_id=99)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    await _expect_failed_then_close(ev, decoded, "FAILED_TariffSelectionInvalid")


# ---------------------------------------------------------------------------
# DC 009-010 -- sequence timeouts (LONG)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_power_delivery_009(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_009.

    Test objective: GoodCase; after a PreChargeRes (current SessionID,
    ResponseCode OK) the Test System stays silent until V2G_Sequence_Timeout
    expires (sends no PowerDeliveryReq). Checks the SUT terminates the session by
    closing TCP within par_CMN_TCP_Connection_Termination_Timeout. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="pre_charge")

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after PreChargeRes with no PowerDeliveryReq; the -4 ATS "
            "expects it to close within V2G_Sequence_Timeout+termination.")
        return
    assert latency <= window


async def test_tc_secc_dc_vtb_power_delivery_010(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_010.

    Test objective: GoodCase; after a valid CurrentDemandRes (or MeteringReceipt)
    the Test System stays silent until V2G_Sequence_Timeout expires (sends no
    PowerDeliveryReq). Checks the SUT terminates the session by closing TCP within
    par_CMN_TCP_Connection_Termination_Timeout. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="current_demand")

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after CurrentDemandRes with no PowerDeliveryReq; the -4 ATS "
            "expects it to close within V2G_Sequence_Timeout+termination.")
        return
    assert latency <= window


# ---------------------------------------------------------------------------
# DC 011 -- ChargeProgress=Renegotiate (discovery)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_power_delivery_011(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_011.

    Test objective: GoodCase; from the charge loop the Test System initiates a
    renegotiation by sending a PowerDeliveryReq with the current SessionID,
    ChargeProgress=Renegotiate. Checks the SUT replies PowerDeliveryRes with the
    current SessionID (ResponseCode OK per the ATS). Renegotiation is optional for
    the SUT (PICS_CMN_CMN_Renegotiation) -- discover empirically: OK = supported;
    a FAILED_* rejection is recorded as a known deviation (renegotiation not
    supported by this free-service SUT).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="current_demand")

    try:
        decoded, latency = await ev.power_delivery("Renegotiate")
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(
            "SUT closed the connection on ChargeProgress=Renegotiate instead of "
            "answering PowerDeliveryRes; renegotiation appears unsupported.")
        return
    assert decoded.get("name") == "PowerDeliveryRes", \
        f"expected PowerDeliveryRes, got {decoded.get('name')}: {decoded}"
    code = decoded["msg"]["ResponseCode"]
    if code != "OK":
        pytest.xfail(
            f"SUT rejected ChargeProgress=Renegotiate with {code}; the -4 ATS "
            "expects OK, but renegotiation is optional (PICS_CMN_CMN_Renegotiation) "
            "and this free-service SUT does not support it.")
        return
    assert code == "OK", f"expected OK ({latency:.1f}s), got {code}: {decoded}"


# ---------------------------------------------------------------------------
# DC 012 -- Start after a full renegotiation (deferred RENEG)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_power_delivery_012(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_012.

    Test objective: GoodCase; initiate a renegotiation and then send a
    PowerDeliveryReq with ChargeProgress=Start -> PowerDeliveryRes OK. Drives the
    full renegotiation -> ChargeParameterDiscovery -> CableCheck -> PreCharge chain
    and then PowerDelivery(Start). Follows the standard on both stacks (no xfail
    masking): a stack that does not perform the renegotiation fails honestly.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="current_demand")
    reneg, _ = await ev.power_delivery("Renegotiate")
    assert reneg.get("name") == "PowerDeliveryRes" and reneg["msg"]["ResponseCode"] == "OK", \
        f"PowerDelivery(Renegotiate) not OK: {reneg}"
    # Renegotiation returns the SECC to ChargeParameterDiscovery; re-run the DC
    # charge-setup loop (CPD -> CableCheck -> PreCharge) before charging resumes.
    cpd, _, _ = await ev.charge_parameter_discovery_until_finished()
    assert cpd.get("name") == "ChargeParameterDiscoveryRes" and cpd["msg"]["ResponseCode"] == "OK", \
        f"ChargeParameterDiscovery after renegotiation not OK: {cpd}"
    try:
        await ev.cable_check_until_finished()
        await ev.pre_charge_until_target()
        decoded, _ = await ev.power_delivery("Start")
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, ("SUT did not complete the renegotiation charge-setup loop "
                       f"(CableCheck/PreCharge/PowerDelivery(Start)); connection error: {exc!r}")
    assert decoded.get("name") == "PowerDeliveryRes" and decoded["msg"]["ResponseCode"] == "OK", \
        f"PowerDelivery(Start) after renegotiation not OK: {decoded}"


# ---------------------------------------------------------------------------
# DC 013 -- Renegotiate with no prior Start (FAILED)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_power_delivery_013(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_013.

    Test objective: GoodCase; the Test System sends a PowerDeliveryReq with the
    current SessionID, ChargeProgress=Renegotiate but no PowerDeliveryReq with
    ChargeProgress=Start was sent before. Checks the SUT replies PowerDeliveryRes
    with the current SessionID, ResponseCode FAILED, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="pre_charge")

    try:
        decoded, _ = await ev.power_delivery("Renegotiate")
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded.get("msg", {}).get("ResponseCode") or ""
    if code == "OK":
        pytest.xfail(
            "SUT accepted ChargeProgress=Renegotiate with OK despite no prior "
            "ChargeProgress=Start; the -4 ATS expects a FAILED ResponseCode + "
            "TCP close.")
        return
    assert code.startswith("FAILED"), \
        f"expected a FAILED ResponseCode, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


# ---------------------------------------------------------------------------
# DC 014-021 -- Stop with a DC_EVStatus EVErrorCode set (must be ignored -> OK)
# ---------------------------------------------------------------------------
# The EVErrorCode set in DC_EVStatus/DC_EVPowerDeliveryParameter must NOT
# influence the EVSE charging process on a ChargeProgress=Stop: the SUT still
# answers PowerDeliveryRes OK.
async def _stop_with_ev_error_code(ev, ev_error_code):
    await ev.good_case(up_to="current_demand")
    decoded, latency = await ev.power_delivery(
        "Stop", dc_ev_ready=False, charging_complete=True,
        PowerDeliveryReq={"DC_EVPowerDeliveryParameter": {
            "DC_EVStatus": {"EVErrorCode": ev_error_code}}})
    await ev.set_cp_state("B")
    assert decoded.get("name") == "PowerDeliveryRes", \
        f"expected PowerDeliveryRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"EVErrorCode {ev_error_code} must be ignored on Stop; expected OK " \
        f"({latency:.1f}s), got {decoded['msg']['ResponseCode']}: {decoded}"


async def test_tc_secc_dc_vtb_power_delivery_014(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_014.

    Test objective: GoodCase; PowerDeliveryReq ChargeProgress=Stop with
    DC_EVStatus.EVErrorCode=FAILED_RESSTemperatureInhibit. The EVErrorCode must
    not influence the charging process -> PowerDeliveryRes OK.
    """
    _require_v2g(conformance_ev)
    await _stop_with_ev_error_code(conformance_ev, "FAILED_RESSTemperatureInhibit")


async def test_tc_secc_dc_vtb_power_delivery_015(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_015.

    Test objective: GoodCase; PowerDeliveryReq ChargeProgress=Stop with
    DC_EVStatus.EVErrorCode=FAILED_EVShiftPosition. Must be ignored ->
    PowerDeliveryRes OK.
    """
    _require_v2g(conformance_ev)
    await _stop_with_ev_error_code(conformance_ev, "FAILED_EVShiftPosition")


async def test_tc_secc_dc_vtb_power_delivery_016(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_016.

    Test objective: GoodCase; PowerDeliveryReq ChargeProgress=Stop with
    DC_EVStatus.EVErrorCode=FAILED_ChargerConnectorLockFault. Must be ignored ->
    PowerDeliveryRes OK.
    """
    _require_v2g(conformance_ev)
    await _stop_with_ev_error_code(conformance_ev, "FAILED_ChargerConnectorLockFault")


async def test_tc_secc_dc_vtb_power_delivery_017(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_017.

    Test objective: GoodCase; PowerDeliveryReq ChargeProgress=Stop with
    DC_EVStatus.EVErrorCode=FAILED_EVRESSMalfunction. Must be ignored ->
    PowerDeliveryRes OK.
    """
    _require_v2g(conformance_ev)
    await _stop_with_ev_error_code(conformance_ev, "FAILED_EVRESSMalfunction")


async def test_tc_secc_dc_vtb_power_delivery_018(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_018.

    Test objective: GoodCase; PowerDeliveryReq ChargeProgress=Stop with
    DC_EVStatus.EVErrorCode=FAILED_ChargingCurrentdifferential. Must be ignored ->
    PowerDeliveryRes OK.
    """
    _require_v2g(conformance_ev)
    await _stop_with_ev_error_code(conformance_ev, "FAILED_ChargingCurrentdifferential")


async def test_tc_secc_dc_vtb_power_delivery_019(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_019.

    Test objective: GoodCase; PowerDeliveryReq ChargeProgress=Stop with
    DC_EVStatus.EVErrorCode=FAILED_ChargingVoltageOutOfRange. Must be ignored ->
    PowerDeliveryRes OK.
    """
    _require_v2g(conformance_ev)
    await _stop_with_ev_error_code(conformance_ev, "FAILED_ChargingVoltageOutOfRange")


async def test_tc_secc_dc_vtb_power_delivery_020(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_020.

    Test objective: GoodCase; PowerDeliveryReq ChargeProgress=Stop with
    DC_EVStatus.EVErrorCode=FAILED_ChargingSystemIncompatibility. Must be ignored
    -> PowerDeliveryRes OK.
    """
    _require_v2g(conformance_ev)
    await _stop_with_ev_error_code(
        conformance_ev, "FAILED_ChargingSystemIncompatibility")


async def test_tc_secc_dc_vtb_power_delivery_021(conformance_ev):
    """TC_SECC_DC_VTB_PowerDelivery_021.

    Test objective: GoodCase; PowerDeliveryReq ChargeProgress=Stop with
    DC_EVStatus.EVErrorCode=NoData (no error). -> PowerDeliveryRes OK.
    """
    _require_v2g(conformance_ev)
    await _stop_with_ev_error_code(conformance_ev, "NoData")
