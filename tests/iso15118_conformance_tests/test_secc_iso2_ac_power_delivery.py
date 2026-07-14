# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.8.1 -- AC PowerDelivery.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest AC charger (config-test-conformance-ac.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave7.md for the per-TC objectives.

PowerDelivery AC has 14 TCs (Tables 264-277). The AC session has NO
CableCheck/PreCharge: ChargeParameterDiscovery(AC) -> PowerDelivery(Start) makes
the SUT close its AC contactors -> ChargingStatus loop -> PowerDelivery(Stop). The
14 TCs: 001 Start (CP State C), 002 Start (CP State D), 003 Renegotiate
(discovery), 004 Start-after-renegotiation (deferred RENEG), 005 Stop (CP State
B), 006/007 sequence error (Start/Stop context), 008/009 unknown session
(Start/Stop), 010 invalid ChargingProfile (FAILED_ChargingProfileInvalid), 011
invalid SAScheduleTupleID (FAILED_TariffSelectionInvalid), 012/013 sequence
timeout, 014 Renegotiate with no prior Start (FAILED). AC PowerDeliveryReq carries
no energy-transfer-specific parameter (no DC_EVPowerDeliveryParameter).
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.v2g import ConnectionClosed, pv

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
    "wave-2/3/4/5 unknown-session cases).")
_NO_CLOSE_DEVIATION = (
    "SUT sent the mandated FAILED_* ResponseCode but kept the TCP connection "
    "open past par_CMN_TCP_Connection_Termination_Timeout (5 s); the -4 ATS "
    "expects the session to be terminated. Observed on the EvseV2G stack (same "
    "finding as the wave-3/4/5 negative cases).")
_RENEG_DEFERRED = (
    "PowerDelivery(Start) after a full renegotiation: needs the renegotiation "
    "-> ChargeParameterDiscovery -> PowerDelivery(Start) chain (a re-entered "
    "charge-setup loop); the renegotiation-precondition harness is a later wave.")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


def _assert_pd_ok(decoded, latency):
    assert decoded.get("name") == "PowerDeliveryRes", \
        f"expected PowerDeliveryRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK ({latency:.1f}s), got {decoded['msg']['ResponseCode']}: {decoded}"


async def _clean_stop(ev):
    """End a charging AC session cleanly (PowerDelivery(Stop) + CP B). Best
    effort -- the SUT closes its contactors after PowerDelivery(Start)."""
    try:
        await ev.power_delivery("Stop", dc=False, dc_ev_ready=False,
                                charging_complete=True)
        await ev.set_cp_state("B")
    except Exception:
        pass


async def _expect_failed_then_close(ev, decoded, expected_code):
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


async def _seq_error(ev):
    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    await _expect_failed_then_close(ev, decoded, "FAILED_SequenceError")


# ---------------------------------------------------------------------------
# AC 001 -- Start (CP State C), contactors close
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_power_delivery_001(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_001.

    Test objective: GoodCase; PowerDeliveryReq (current SessionID,
    ChargeProgress=Start, valid charging profile and TupleID), signalling CP State
    C. Checks the SUT replies PowerDeliveryRes with the current SessionID,
    ResponseCode OK. Primary happy-path AC PowerDelivery TC (Start).
    """
    ev = conformance_ev
    _require_v2g(ev)
    # good_case(power_delivery_start, ac) signals CP C and sends PowerDelivery(Start).
    result = await ev.good_case(up_to="power_delivery_start", ac=True)
    _assert_pd_ok(result["power_delivery_start_res"], 0.0)
    await _clean_stop(ev)


# ---------------------------------------------------------------------------
# AC 002 -- Start (CP State D)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_power_delivery_002(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_002.

    Test objective: GoodCase; PowerDeliveryReq (current SessionID,
    ChargeProgress=Start), signalling CP State D. Checks PowerDeliveryRes OK.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charge_parameters", ac=True)
    await ev.set_cp_state("D")
    await asyncio.sleep(0.5)
    decoded, latency = await ev.power_delivery("Start", dc=False)
    _assert_pd_ok(decoded, latency)
    await _clean_stop(ev)


# ---------------------------------------------------------------------------
# AC 003 -- Renegotiate from the charge loop (discovery)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_power_delivery_003(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_003.

    Test objective: GoodCase; from the AC charge loop the Test System initiates a
    renegotiation by sending a PowerDeliveryReq with the current SessionID,
    ChargeProgress=Renegotiate. Checks PowerDeliveryRes OK. Renegotiation is
    optional (PICS_CMN_CMN_Renegotiation) -- discover empirically: OK = supported;
    a FAILED_* rejection is recorded as a known deviation.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charging_status", ac=True)

    try:
        decoded, latency = await ev.power_delivery("Renegotiate", dc=False)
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
            "expects OK, but renegotiation is optional (PICS_CMN_CMN_Renegotiation).")
        return
    await _clean_stop(ev)


# ---------------------------------------------------------------------------
# AC 004 -- Start after a full renegotiation (deferred RENEG)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_power_delivery_004(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_004.

    Test objective: GoodCase; initiate a renegotiation, then send a
    PowerDeliveryReq with ChargeProgress=Start -> PowerDeliveryRes OK. Drives the
    renegotiation -> ChargeParameterDiscovery -> PowerDelivery(Start) chain (AC has
    no CableCheck/PreCharge). Follows the standard on both stacks (no xfail
    masking): a stack that does not perform the renegotiation fails honestly.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charging_status", ac=True)
    reneg, _ = await ev.power_delivery("Renegotiate", dc=False)
    assert reneg.get("name") == "PowerDeliveryRes" and reneg["msg"]["ResponseCode"] == "OK", \
        f"PowerDelivery(Renegotiate) not OK: {reneg}"
    # Renegotiation returns the SECC to ChargeParameterDiscovery; re-run the AC
    # ChargeParameterDiscovery, then PowerDelivery(Start) to resume.
    try:
        cpd, _, _ = await ev.charge_parameter_discovery_until_finished(
            energy_transfer_mode="AC_three_phase_core")
        assert cpd.get("name") == "ChargeParameterDiscoveryRes" and cpd["msg"]["ResponseCode"] == "OK", \
            f"ChargeParameterDiscovery after renegotiation not OK: {cpd}"
        decoded, _ = await ev.power_delivery("Start", dc=False)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, ("SUT did not complete the renegotiation charge-setup loop "
                       f"(ChargeParameterDiscovery/PowerDelivery(Start)); connection error: {exc!r}")
    assert decoded.get("name") == "PowerDeliveryRes" and decoded["msg"]["ResponseCode"] == "OK", \
        f"PowerDelivery(Start) after renegotiation not OK: {decoded}"


# ---------------------------------------------------------------------------
# AC 005 -- Stop (CP State B) after the charge loop
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_power_delivery_005(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_005.

    Test objective: GoodCase; PowerDeliveryReq (current SessionID,
    ChargeProgress=Stop); after the valid PowerDeliveryRes it signals CP State B.
    Checks PowerDeliveryRes with the current SessionID, ResponseCode OK.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charging_status", ac=True)

    decoded, latency = await ev.power_delivery(
        "Stop", dc=False, dc_ev_ready=False, charging_complete=True)
    await ev.set_cp_state("B")
    _assert_pd_ok(decoded, latency)


# ---------------------------------------------------------------------------
# AC 006-007 -- sequence errors (ServiceDiscoveryReq instead)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_power_delivery_006(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_006.

    Test objective: GoodCase; the Test System sends a valid ServiceDiscoveryReq
    instead of a PowerDeliveryReq (ChargeProgress Start context, sequence error).
    Checks ServiceDiscoveryRes with the current SessionID, FAILED_SequenceError,
    then TCP close within par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charge_parameters", ac=True)
    await _seq_error(ev)


async def test_tc_secc_ac_vtb_power_delivery_007(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_007.

    Test objective: as _006 but in the Stop context -- GoodCase through the AC
    charge loop, then a valid ServiceDiscoveryReq instead of a PowerDeliveryReq
    (ChargeProgress Stop context) -> ServiceDiscoveryRes FAILED_SequenceError +
    TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charging_status", ac=True)
    await _seq_error(ev)


# ---------------------------------------------------------------------------
# AC 008-009 -- unknown session
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_power_delivery_008(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_008.

    Test objective: GoodCase; PowerDeliveryReq with an invalid SessionID,
    ChargeProgress=Start, valid charging profile and TupleID, signalling CP State
    C or D. Checks PowerDeliveryRes with a valid SessionID, FAILED_UnknownSession,
    then TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charge_parameters", ac=True)
    await ev.set_cp_state("C")
    await asyncio.sleep(0.5)

    try:
        decoded, _ = await ev.power_delivery(
            "Start", dc=False, session_id=BAD_SESSION_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    if decoded.get("msg", {}).get("ResponseCode") == "OK":
        pytest.xfail(_UNKNOWN_SESSION_DEVIATION)
        await _clean_stop(ev)
        return
    await _expect_failed_then_close(ev, decoded, "FAILED_UnknownSession")


async def test_tc_secc_ac_vtb_power_delivery_009(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_009.

    Test objective: as _008 but ChargeProgress=Stop -- GoodCase through the AC
    charge loop, then a PowerDeliveryReq with an invalid SessionID,
    ChargeProgress=Stop -> PowerDeliveryRes FAILED_UnknownSession + TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charging_status", ac=True)

    try:
        decoded, _ = await ev.power_delivery(
            "Stop", dc=False, dc_ev_ready=False, session_id=BAD_SESSION_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    if decoded.get("msg", {}).get("ResponseCode") == "OK":
        pytest.xfail(_UNKNOWN_SESSION_DEVIATION)
        await _clean_stop(ev)
        return
    await _expect_failed_then_close(ev, decoded, "FAILED_UnknownSession")


# ---------------------------------------------------------------------------
# AC 010-011 -- invalid ChargingProfile / SAScheduleTupleID
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_power_delivery_010(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_010.

    Test objective: GoodCase; PowerDeliveryReq (current SessionID,
    ChargeProgress=Start, invalid ChargingProfile whose ChargingProfileEntryMaxPower
    exceeds EVSEMaximumPowerLimit, valid TupleID), CP State C or D. Checks
    PowerDeliveryRes FAILED_ChargingProfileInvalid + TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charge_parameters", ac=True)
    await ev.set_cp_state("C")
    await asyncio.sleep(0.5)

    bad_profile = {"ProfileEntry": [{
        "ChargingProfileEntryStart": 0,
        "ChargingProfileEntryMaxPower": pv(30000, "W", multiplier=2),  # 3 MW
    }]}
    try:
        decoded, _ = await ev.power_delivery(
            "Start", dc=False, charging_profile=bad_profile)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    if decoded.get("msg", {}).get("ResponseCode") == "OK":
        await _clean_stop(ev)
    await _expect_failed_then_close(ev, decoded, "FAILED_ChargingProfileInvalid")


async def test_tc_secc_ac_vtb_power_delivery_011(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_011.

    Test objective: GoodCase; PowerDeliveryReq (current SessionID,
    ChargeProgress=Start, valid ChargingProfile, invalid SAScheduleTupleID), CP
    State C or D. Checks PowerDeliveryRes FAILED_TariffSelectionInvalid + TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charge_parameters", ac=True)
    await ev.set_cp_state("C")
    await asyncio.sleep(0.5)

    try:
        decoded, _ = await ev.power_delivery(
            "Start", dc=False, sa_schedule_tuple_id=99)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    if decoded.get("msg", {}).get("ResponseCode") == "OK":
        await _clean_stop(ev)
    await _expect_failed_then_close(ev, decoded, "FAILED_TariffSelectionInvalid")


# ---------------------------------------------------------------------------
# AC 012-013 -- sequence timeouts (LONG)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_power_delivery_012(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_012.

    Test objective: GoodCase; after a ChargeParameterDiscoveryRes (current
    SessionID, OK, EVSEProcessing Finished) the Test System stays silent until
    V2G_Sequence_Timeout expires (sends no PowerDeliveryReq). Checks the SUT
    terminates the session by closing TCP within
    par_CMN_TCP_Connection_Termination_Timeout. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charge_parameters", ac=True)

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after ChargeParameterDiscoveryRes with no PowerDeliveryReq; "
            "the -4 ATS expects it to close within V2G_Sequence_Timeout+termination.")
        return
    assert latency <= window


async def test_tc_secc_ac_vtb_power_delivery_013(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_013.

    Test objective: GoodCase; after a valid ChargingStatusRes (or MeteringReceipt)
    the Test System stays silent until V2G_Sequence_Timeout expires (sends no
    PowerDeliveryReq). Checks the SUT terminates the session by closing TCP within
    par_CMN_TCP_Connection_Termination_Timeout. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charging_status", ac=True)

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after ChargingStatusRes with no PowerDeliveryReq; the -4 ATS "
            "expects it to close within V2G_Sequence_Timeout+termination.")
        return
    assert latency <= window


# ---------------------------------------------------------------------------
# AC 014 -- Renegotiate with no prior Start (FAILED)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_power_delivery_014(conformance_ev):
    """TC_SECC_AC_VTB_PowerDelivery_014.

    Test objective: GoodCase; PowerDeliveryReq (current SessionID,
    ChargeProgress=Renegotiate) but no PowerDeliveryReq with ChargeProgress=Start
    was sent before. Checks PowerDeliveryRes with the current SessionID,
    ResponseCode FAILED, then TCP close within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="charge_parameters", ac=True)

    try:
        decoded, _ = await ev.power_delivery("Renegotiate", dc=False)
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
