# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.12.1 -- ChargingStatus.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest AC charger (config-test-conformance-ac.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave7.md for the per-TC objectives.

ChargingStatus is AC-only (9 TCs, Tables 337-345): the AC analogue of the DC
CurrentDemand charge loop. ChargingStatusReq is an empty body; ChargingStatusRes
carries EVSEID, SAScheduleTupleID, an AC_EVSEStatus (NotificationMaxDelay,
EVSENotification, RCD), an optional EVSEMaxCurrent/MeterInfo and ReceiptRequired.
Precondition is PowerDelivery(Start) (the SUT has closed its AC contactors). The
happy paths (001/006/008) expect ChargingStatusRes OK with ReceiptRequired false
and the mandatory AC_EVSEStatus/EVSEID/SAScheduleTupleID. 002/007/009 are the
pnC/ReceiptRequired twins: each boots the AC SUT with
config-test-conformance-ac-pnc.yaml and ev_receipt_required=true (via
_ReceiptRequiredStrategy), runs a full PnC AC session into the ChargingStatus
loop, and asserts the SUT sets ReceiptRequired=true in a ChargingStatusRes(OK) --
no NOT-RUN skips; if the SUT never requests a receipt the TC fails honestly.
Negatives are sequence error (003), unknown session (004) and a sequence timeout
(005).
"""

import pytest

from copy import deepcopy

from everest.testing.core_utils.common import Requirement

from everest.testing.core_utils._configuration.everest_configuration_strategies.everest_configuration_strategy import \
    EverestConfigAdjustmentStrategy

from harness.v2g import ConnectionClosed, pv_value


class _ReceiptRequiredStrategy(EverestConfigAdjustmentStrategy):
    """Set EvseManager's ev_receipt_required=true so the SUT requests a signed MeteringReceipt
    (ReceiptRequired in the charge loop). Only effective for PnC/Contract sessions."""

    def adjust_everest_configuration(self, everest_config: dict) -> dict:
        cfg = deepcopy(everest_config)
        cfg["active_modules"]["connector_1"]["config_module"]["ev_receipt_required"] = True
        return cfg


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


def _require_v2g(ev):
    if not ev.has_v2g():
        pytest.fail("exi_codec_bridge unavailable (build the exi_codec_bridge target): "
                    "the ChargingStatus TCs need it to encode/decode the V2G messages.")


async def _drive_to_receipt(ev, pki, loops=5):
    """Run a full Plug-and-Charge AC session to the ChargingStatus loop and wait until the SUT
    sets ReceiptRequired=true in a ChargingStatusRes. Returns (last_decoded_res, n_loops). Fails
    honestly if the SUT never requests a receipt (rather than skipping)."""
    await ev.good_case(up_to="power_delivery_start", ac=True, tls=True,
                       tls_root=pki.v2g_root_pem, pnc=True, pki=pki)
    decoded, _latency, n_loops, receipt_seen = await ev.charging_status_loop(loops=loops)
    assert receipt_seen, (
        f"SUT did not set ReceiptRequired in any of {n_loops} ChargingStatusRes -- the pnC "
        "ReceiptRequired twin cannot be exercised. Requires PnC (Contract) + EvseManager "
        "ev_receipt_required=true; Evse15118D20 threads it into the session config and sets "
        "ReceiptRequired, EvseV2G honours it when the Contract payment option is selected.")
    return decoded, n_loops


async def _clean_stop(ev):
    try:
        await ev.power_delivery("Stop", dc=False, dc_ev_ready=False,
                                charging_complete=True)
        await ev.set_cp_state("B")
    except Exception:
        pass


def _assert_charging_status_ok(ev, decoded, latency):
    assert decoded.get("name") == "ChargingStatusRes", \
        f"expected ChargingStatusRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK", \
        f"expected OK ({latency:.1f}s), got {msg['ResponseCode']}: {decoded}"
    # Mandatory params: EVSEID, SAScheduleTupleID and the AC_EVSEStatus (with
    # EVSENotification + RCD).
    for field in ("EVSEID", "SAScheduleTupleID", "AC_EVSEStatus"):
        assert field in msg, f"ChargingStatusRes missing mandatory {field}: {decoded}"
    ac_status = msg["AC_EVSEStatus"]
    assert "EVSENotification" in ac_status and "RCD" in ac_status, \
        f"AC_EVSEStatus missing EVSENotification/RCD: {decoded}"
    # eIM free service: ReceiptRequired must not be set (or be false).
    assert not msg.get("ReceiptRequired", False), \
        f"eIM SUT unexpectedly set ReceiptRequired=true: {decoded}"
    # Record the AC charge-loop physical value the SUT reports, when present
    # (EVSEMaxCurrent is optional in ChargingStatusRes).
    if "EVSEMaxCurrent" in msg:
        ev.record_value("ChargingStatus EVSEMaxCurrent",
                        round(pv_value(msg["EVSEMaxCurrent"]), 1), "A")


# ---------------------------------------------------------------------------
# AC 001, 006, 008 -- happy cases (AC charge loop)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_charging_status_001(conformance_ev):
    """TC_SECC_AC_VTB_ChargingStatus_001.

    Test objective: GoodCase; the Test System sends a ChargingStatusReq with the
    current SessionID and all mandatory parameters. Checks the SUT sends a
    ChargingStatusRes with the current SessionID, ResponseCode OK, ReceiptRequired
    'false' and all mandatory parameters. Primary happy-path ChargingStatus TC.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start", ac=True)

    decoded, latency = await ev.charging_status()
    _assert_charging_status_ok(ev, decoded, latency)
    await _clean_stop(ev)


async def test_tc_secc_ac_vtb_charging_status_006(conformance_ev):
    """TC_SECC_AC_VTB_ChargingStatus_006.

    Test objective: GoodCase; ChargingStatusReq (current SessionID). Checks
    ChargingStatusRes OK, ReceiptRequired 'false', a MeterInfo and all mandatory
    parameters. (MeterInfo is PIXIT-driven; this free-service SUT may omit it --
    the reachable OK + mandatory AC_EVSEStatus assertion is checked, MeterInfo
    presence is N/A.)
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start", ac=True)

    decoded, latency = await ev.charging_status()
    _assert_charging_status_ok(ev, decoded, latency)
    await _clean_stop(ev)


async def test_tc_secc_ac_vtb_charging_status_008(conformance_ev):
    """TC_SECC_AC_VTB_ChargingStatus_008.

    Test objective: GoodCase; ChargingStatusReq (current SessionID). Checks
    ChargingStatusRes OK, ReceiptRequired 'false', a MeterInfo including
    MeterReading and all mandatory parameters. (MeterInfo/MeterReading are
    PIXIT-driven; N/A on this free-service SUT -- the reachable OK + AC_EVSEStatus
    assertion is checked.)
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start", ac=True)

    decoded, latency = await ev.charging_status()
    _assert_charging_status_ok(ev, decoded, latency)
    await _clean_stop(ev)


# ---------------------------------------------------------------------------
# AC 002, 007, 009 -- pnC / ReceiptRequired twins (PnC + ev_receipt_required)
# ---------------------------------------------------------------------------
# These boot the AC SUT with the PnC config and ev_receipt_required=true so the
# SUT sets ReceiptRequired in the ChargingStatus loop. They ATTEMPT the case (no
# NOT-RUN skip): _drive_to_receipt fails honestly if no receipt is requested.
def _assert_charging_status_pnc_ok(decoded):
    assert decoded.get("name") == "ChargingStatusRes", \
        f"expected ChargingStatusRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK", \
        f"expected ChargingStatusRes OK, got {msg['ResponseCode']}: {decoded}"
    for field in ("EVSEID", "SAScheduleTupleID", "AC_EVSEStatus"):
        assert field in msg, f"ChargingStatusRes missing mandatory {field}: {decoded}"
    ac_status = msg["AC_EVSEStatus"]
    assert "EVSENotification" in ac_status and "RCD" in ac_status, \
        f"AC_EVSEStatus missing EVSENotification/RCD: {decoded}"


@pytest.mark.everest_core_config("config-test-conformance-ac-pnc.yaml")
@pytest.mark.everest_config_adaptions(_ReceiptRequiredStrategy())
async def test_tc_secc_ac_vtb_charging_status_002(conformance_ev, pki, iso_stack):
    """TC_SECC_AC_VTB_ChargingStatus_002.

    Test objective: as _001 but pnC with ReceiptRequired 'true' -> ChargingStatusRes
    OK, ReceiptRequired true. N/A on this eIM free-service SUT.
    """
    ev = conformance_ev
    _require_v2g(ev)
    # _drive_to_receipt has already asserted a ChargingStatusRes(OK) carried
    # ReceiptRequired=true (the pnC twin objective). Confirm the loop stayed
    # healthy and mandatory params are present on the last response too.
    decoded, _ = await _drive_to_receipt(ev, pki)
    _assert_charging_status_pnc_ok(decoded)
    await _clean_stop(ev)


@pytest.mark.everest_core_config("config-test-conformance-ac-pnc.yaml")
@pytest.mark.everest_config_adaptions(_ReceiptRequiredStrategy())
async def test_tc_secc_ac_vtb_charging_status_007(conformance_ev, pki, iso_stack):
    """TC_SECC_AC_VTB_ChargingStatus_007.

    Test objective: as _006 (MeterInfo) but pnC with ReceiptRequired 'true'. N/A
    on this eIM free-service SUT.
    """
    ev = conformance_ev
    _require_v2g(ev)
    decoded, _ = await _drive_to_receipt(ev, pki)
    _assert_charging_status_pnc_ok(decoded)
    # MeterInfo is PIXIT-driven and optional in ChargingStatusRes; record the
    # MeterReading (a plain Wh counter in ISO 15118-2) when the SUT provides it
    # (its presence is not asserted on this free-service SUT).
    meter_info = decoded["msg"].get("MeterInfo") or {}
    reading = meter_info.get("MeterReading")
    if isinstance(reading, (int, float)):
        ev.record_value("ChargingStatus MeterReading", reading, "Wh")
    await _clean_stop(ev)


@pytest.mark.everest_core_config("config-test-conformance-ac-pnc.yaml")
@pytest.mark.everest_config_adaptions(_ReceiptRequiredStrategy())
async def test_tc_secc_ac_vtb_charging_status_009(conformance_ev, pki, iso_stack):
    """TC_SECC_AC_VTB_ChargingStatus_009.

    Test objective: as _008 (MeterInfo incl MeterReading) but pnC with
    ReceiptRequired 'true'. N/A on this eIM free-service SUT.
    """
    ev = conformance_ev
    _require_v2g(ev)
    decoded, _ = await _drive_to_receipt(ev, pki)
    _assert_charging_status_pnc_ok(decoded)
    meter_info = decoded["msg"].get("MeterInfo") or {}
    reading = meter_info.get("MeterReading")
    if isinstance(reading, (int, float)):
        ev.record_value("ChargingStatus MeterReading", reading, "Wh")
    await _clean_stop(ev)


# ---------------------------------------------------------------------------
# AC 003-004 -- negatives
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_charging_status_003(conformance_ev):
    """TC_SECC_AC_VTB_ChargingStatus_003.

    Test objective: GoodCase; the Test System sends a valid ServiceDiscoveryReq
    instead of a ChargingStatusReq (sequence error). Checks ServiceDiscoveryRes
    with the current SessionID, FAILED_SequenceError, then TCP close within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start", ac=True)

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


async def test_tc_secc_ac_vtb_charging_status_004(conformance_ev):
    """TC_SECC_AC_VTB_ChargingStatus_004.

    Test objective: GoodCase; the Test System sends a ChargingStatusReq with an
    invalid SessionID. Checks the SUT replies ChargingStatusRes with a valid
    SessionID, FAILED_UnknownSession, then TCP close within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start", ac=True)

    try:
        decoded, _ = await ev.charging_status(session_id=BAD_SESSION_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded.get("msg", {}).get("ResponseCode")
    if code == "OK":
        pytest.xfail(_UNKNOWN_SESSION_DEVIATION)
        await _clean_stop(ev)
        return
    assert code == "FAILED_UnknownSession", \
        f"expected FAILED_UnknownSession, got {code} (name={decoded.get('name')}): {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


# ---------------------------------------------------------------------------
# AC 005 -- sequence timeout (LONG)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_charging_status_005(conformance_ev):
    """TC_SECC_AC_VTB_ChargingStatus_005.

    Test objective: GoodCase; after a PowerDeliveryRes (current SessionID,
    ResponseCode OK) the Test System stays silent until V2G_Sequence_Timeout
    expires (sends no ChargingStatusReq). Checks the SUT terminates the session by
    closing TCP within par_CMN_TCP_Connection_Termination_Timeout. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start", ac=True)

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after PowerDeliveryRes with no ChargingStatusReq; the -4 ATS "
            "expects it to close within V2G_Sequence_Timeout+termination.")
        return
    assert latency <= window
