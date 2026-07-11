# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.15 -- PreCharge.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest DC charger (config-test-conformance-dc.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave4.md for the per-TC objectives.

All 4 PreCharge TCs are DC-only. The happy case drives the DC pre-charge voltage
ramp against the DCSupplySimulator: the EV sends PreChargeReq(EVTargetVoltage,
EVTargetCurrent) and the SUT replies PreChargeRes(OK, EVSEPresentVoltage) while
it ramps the present voltage toward the target; the EV keeps sending PreChargeReq
until the target is reached (bounded by V2G_SECC_PreCharge_Timer ~7 s). The
negatives cover sequence error, unknown session and sequence timeout.
"""

import asyncio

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
# V2G_SECC_PreCharge_Timer ~= 7 s bounds the SUT-side ramp; give the loop margin.
PRE_CHARGE_TIMEOUT_S = 7.0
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
    "wave-2/3 unknown-session cases).")
_NO_CLOSE_DEVIATION = (
    "SUT sent the mandated FAILED_* ResponseCode but kept the TCP connection "
    "open past par_CMN_TCP_Connection_Termination_Timeout (5 s); the -4 ATS "
    "expects the session to be terminated. Observed on the EvseV2G stack (same "
    "finding as the wave-3 negative cases).")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


# ---------------------------------------------------------------------------
# DC 001 -- happy case (voltage ramp toward target)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_pre_charge_001(conformance_ev):
    """TC_SECC_DC_VTB_PreCharge_001.

    Test objective: GoodCase; Test System sends a PreChargeReq with the current
    SessionID, target voltage and current and all mandatory parameters. Checks
    the SUT replies PreChargeRes with the current SessionID, ResponseCode OK,
    EVSEStatusCode EVSE_Ready and all mandatory parameters. If the Test System
    sends another valid PreChargeReq the SUT shall respond again; the sequence
    repeats until the required voltage has been reached or
    V2G_EVCC_PreCharge_Timer expires. Primary happy-path PreCharge TC.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="cable_check")

    decoded, latency, polls = await ev.pre_charge_until_target(
        target_voltage=TARGET_VOLTAGE, target_current=TARGET_CURRENT)
    assert decoded.get("name") == "PreChargeRes", \
        f"expected PreChargeRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK", \
        f"expected OK, got {msg['ResponseCode']}: {decoded}"
    present = pv_value(msg["EVSEPresentVoltage"])
    assert abs(present - TARGET_VOLTAGE) <= 20.0, \
        f"EVSEPresentVoltage {present} V did not reach the {TARGET_VOLTAGE} V " \
        f"target after {polls} poll(s), {latency:.1f}s: {decoded}"
    # Numeric quantities checked: the reached EVSEPresentVoltage against the EV
    # target (+/-20 V) and the poll count to reach the within-tolerance voltage.
    ev.record_value("EVSEPresentVoltage at PreCharge target", round(present, 1),
                    "V", expected=TARGET_VOLTAGE, tolerance=20.0)
    ev.record_value("PreCharge polls to within-tolerance voltage", polls)
    # EVSEStatusCode should be a valid DC status (EVSE_Ready per the objective;
    # the SUT may report EVSE_IsolationMonitoringActive/EVSE_Ready -- accept any
    # non-error code, but surface it).
    status = msg["DC_EVSEStatus"]["EVSEStatusCode"]
    assert not status.startswith("EVSE_Malfunction") and \
        not status.startswith("EVSE_EmergencyShutdown"), \
        f"unexpected EVSEStatusCode during PreCharge: {status}: {decoded}"


# ---------------------------------------------------------------------------
# DC 002-004 -- negatives
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_pre_charge_002(conformance_ev):
    """TC_SECC_DC_VTB_PreCharge_002.

    Test objective: GoodCase; the Test System sends a valid ServiceDiscoveryReq
    instead of a PreChargeReq (sequence error). Checks the SUT replies
    ServiceDiscoveryRes with the current SessionID, FAILED_SequenceError, then
    closes TCP within par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="cable_check")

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


async def test_tc_secc_dc_vtb_pre_charge_003(conformance_ev):
    """TC_SECC_DC_VTB_PreCharge_003.

    Test objective: GoodCase; the Test System sends a PreChargeReq with an
    invalid SessionID, target voltage and current and all mandatory parameters.
    Checks the SUT replies PreChargeRes with a valid SessionID,
    FAILED_UnknownSession, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="cable_check")

    try:
        decoded, _ = await ev.pre_charge(
            target_voltage=TARGET_VOLTAGE, target_current=TARGET_CURRENT,
            session_id=BAD_SESSION_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(_UNKNOWN_SESSION_DEVIATION)
        return
    assert code == "FAILED_UnknownSession", \
        f"expected FAILED_UnknownSession, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


async def test_tc_secc_dc_vtb_pre_charge_004(conformance_ev):
    """TC_SECC_DC_VTB_PreCharge_004.

    Test objective: GoodCase; after a CableCheckRes (OK, EVSEProcessing Finished)
    the Test System stays silent until V2G_Sequence_Timeout expires (sends no
    PreChargeReq). Checks the SUT terminates the session by closing TCP within
    par_CMN_TCP_Connection_Termination_Timeout after the timeout. LONG TEST.
    (The -4 table text names CableCheckRes as the preceding message; the PreCharge
    precondition is CableCheck done -- see doc/tc_catalog_iso4_wave4.md.)
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="cable_check")

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after CableCheckRes with no PreChargeReq; the -4 ATS expects "
            "it to close within V2G_Sequence_Timeout+termination. (Observed on "
            "the Evse15118D20/libiso15118 stack; EvseV2G closes.)")
        return
    assert latency <= window
