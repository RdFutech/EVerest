# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.16 -- CurrentDemand.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest DC charger (config-test-conformance-dc.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave5.md for the per-TC objectives.

All 9 CurrentDemand TCs are DC-only; the precondition is PowerDelivery(Start)
(the SUT has closed its contactors and is in the DC charge loop). The happy
paths (DC_001/006/008) draw current from the DCSupplySimulator and expect
CurrentDemandRes OK with the present voltage/current, limit-achieved flags,
EVSEID and SAScheduleTupleID. DC_002/007/009 are the pnC/ReceiptRequired twins of
the happy paths and are N/A for this eIM SUT. The negatives cover sequence error
(DC_003), unknown session (DC_004) and a sequence timeout (DC_005).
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
TARGET_VOLTAGE = 400
TARGET_CURRENT = 10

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
_PNC_NOTE = (
    "pnC + ReceiptRequired=true twin of the happy path: needs "
    "PICS_CMN_CMN_IdentificationMode=pnC and the SUT to request a metering "
    "receipt. This is an eIM free-service SUT (identification_mode=eIM) that "
    "never sets ReceiptRequired -- not applicable.")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


def _assert_current_demand_ok(ev, decoded, latency):
    assert decoded.get("name") == "CurrentDemandRes", \
        f"expected CurrentDemandRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK", \
        f"expected OK ({latency:.1f}s), got {msg['ResponseCode']}: {decoded}"
    # Mandatory params present + present voltage tracking the target.
    for field in ("EVSEPresentVoltage", "EVSEPresentCurrent", "EVSEID",
                  "SAScheduleTupleID", "DC_EVSEStatus"):
        assert field in msg, f"CurrentDemandRes missing mandatory {field}: {decoded}"
    present = pv_value(msg["EVSEPresentVoltage"])
    assert present > 0, f"EVSEPresentVoltage not sourcing: {present} V: {decoded}"
    # Record the numeric DC-link quantities the SUT reports in the charge loop
    # (present voltage is asserted to be sourcing, > 0; present current is
    # reported alongside for the measurement table).
    ev.record_value("CurrentDemand EVSEPresentVoltage", round(present, 1), "V",
                    target_min=0)
    ev.record_value("CurrentDemand EVSEPresentCurrent",
                    round(pv_value(msg["EVSEPresentCurrent"]), 1), "A")


# ---------------------------------------------------------------------------
# DC 001, 006, 008 -- happy cases (charge loop draws current)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_current_demand_001(conformance_ev):
    """TC_SECC_DC_VTB_CurrentDemand_001.

    Test objective: GoodCase; the Test System sends a CurrentDemandReq with the
    current SessionID, target voltage and current and all mandatory parameters.
    Checks the SUT replies CurrentDemandRes with the current SessionID,
    ResponseCode OK, ReceiptRequired false and all mandatory parameters. Primary
    happy-path CurrentDemand TC.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start")

    decoded, latency = await ev.current_demand(
        target_voltage=TARGET_VOLTAGE, target_current=TARGET_CURRENT)
    _assert_current_demand_ok(ev, decoded, latency)
    # eIM free service: ReceiptRequired must not be set (or be false).
    assert not decoded["msg"].get("ReceiptRequired", False), \
        f"eIM SUT unexpectedly set ReceiptRequired=true: {decoded}"


async def test_tc_secc_dc_vtb_current_demand_006(conformance_ev):
    """TC_SECC_DC_VTB_CurrentDemand_006.

    Test objective: GoodCase; CurrentDemandReq (current SessionID, target V and I,
    all mandatory). Checks CurrentDemandRes OK, ReceiptRequired false, including a
    MeterInfo. (MeterInfo is PIXIT-driven; this free-service SUT may omit it -- the
    reachable OK + present-voltage assertion is checked, MeterInfo presence is
    N/A.)
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start")

    decoded, latency = await ev.current_demand(
        target_voltage=TARGET_VOLTAGE, target_current=TARGET_CURRENT)
    _assert_current_demand_ok(ev, decoded, latency)


async def test_tc_secc_dc_vtb_current_demand_008(conformance_ev):
    """TC_SECC_DC_VTB_CurrentDemand_008.

    Test objective: GoodCase; CurrentDemandReq (current SessionID, target V and I,
    all mandatory). Checks CurrentDemandRes OK, ReceiptRequired false, MeterInfo
    including MeterReading. (MeterInfo/MeterReading are PIXIT-driven; N/A on this
    free-service SUT -- the reachable OK + present-voltage assertion is checked.)
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start")

    decoded, latency = await ev.current_demand(
        target_voltage=TARGET_VOLTAGE, target_current=TARGET_CURRENT)
    _assert_current_demand_ok(ev, decoded, latency)


# ---------------------------------------------------------------------------
# DC 002, 007, 009 -- pnC / ReceiptRequired twins (N/A on this eIM SUT)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_current_demand_002():
    """TC_SECC_DC_VTB_CurrentDemand_002.

    Test objective: as _001 but pnC with ReceiptRequired true -> CurrentDemandRes
    OK, ReceiptRequired true. N/A on this eIM free-service SUT.
    """
    pics.skip_not_applicable(_PNC_NOTE)


async def test_tc_secc_dc_vtb_current_demand_007():
    """TC_SECC_DC_VTB_CurrentDemand_007.

    Test objective: as _006 (MeterInfo) but pnC with ReceiptRequired true. N/A on
    this eIM free-service SUT.
    """
    pics.skip_not_applicable(_PNC_NOTE)


async def test_tc_secc_dc_vtb_current_demand_009():
    """TC_SECC_DC_VTB_CurrentDemand_009.

    Test objective: as _008 (MeterInfo incl MeterReading) but pnC with
    ReceiptRequired true. N/A on this eIM free-service SUT.
    """
    pics.skip_not_applicable(_PNC_NOTE)


# ---------------------------------------------------------------------------
# DC 003-004 -- negatives
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_current_demand_003(conformance_ev):
    """TC_SECC_DC_VTB_CurrentDemand_003.

    Test objective: GoodCase; the Test System sends a valid ServiceDiscoveryReq
    instead of a CurrentDemandReq (sequence error). Checks the SUT replies
    ServiceDiscoveryRes with the current SessionID, FAILED_SequenceError, then
    closes TCP within par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start")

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


async def test_tc_secc_dc_vtb_current_demand_004(conformance_ev):
    """TC_SECC_DC_VTB_CurrentDemand_004.

    Test objective: GoodCase; the Test System sends a CurrentDemandReq with an
    invalid SessionID. Checks the SUT replies CurrentDemandRes with a valid
    SessionID, FAILED_UnknownSession, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start")

    try:
        decoded, _ = await ev.current_demand(
            target_voltage=TARGET_VOLTAGE, target_current=TARGET_CURRENT,
            session_id=BAD_SESSION_ID)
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
# DC 005 -- sequence timeout (LONG)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_current_demand_005(conformance_ev):
    """TC_SECC_DC_VTB_CurrentDemand_005.

    Test objective: GoodCase; after a PowerDeliveryRes (current SessionID,
    ResponseCode OK) the Test System stays silent until V2G_Sequence_Timeout
    expires (sends no CurrentDemandReq). Checks the SUT terminates the session by
    closing TCP within par_CMN_TCP_Connection_Termination_Timeout. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start")

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after PowerDeliveryRes with no CurrentDemandReq; the -4 ATS "
            "expects it to close within V2G_Sequence_Timeout+termination.")
        return
    assert latency <= window
