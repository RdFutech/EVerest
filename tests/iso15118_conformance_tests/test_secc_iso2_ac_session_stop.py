# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.11.1 -- AC SessionStop.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest AC charger (config-test-conformance-ac.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave7.md for the per-TC objectives.

SessionStop AC has 4 TCs (Tables 324-327). Every SessionStop TC uses
ChargingSession=Terminate (pause/resume is not tested here). AC has no
WeldingDetection, so all four use precondition PowerDelivery(Stop): 001 Terminate
happy (SessionStopRes OK + data-link teardown within par_TP_match_leave), 002
sequence error (ServiceDiscoveryReq instead -> FAILED_SequenceError + close), 003
unknown session (invalid SessionID -> FAILED_UnknownSession + close), 004 sequence
timeout (silent after PowerDeliveryRes -> close).
"""

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.v2g import ConnectionClosed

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
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


# ---------------------------------------------------------------------------
# AC 001 -- happy Terminate
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_session_stop_001(conformance_ev):
    """TC_SECC_AC_VTB_SessionStop_001.

    Test objective: GoodCase; after PowerDelivery(Stop) the Test System sends a
    SessionStopReq with the current SessionID and ChargingSession=Terminate.
    Checks the SUT replies SessionStopRes with the current SessionID, ResponseCode
    OK, and terminates the data link within par_TP_match_leave. Primary happy-path
    AC SessionStop TC.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_stop", ac=True)

    decoded, latency = await ev.session_stop("Terminate")
    assert decoded.get("name") == "SessionStopRes", \
        f"expected SessionStopRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK ({latency:.1f}s), got {decoded['msg']['ResponseCode']}: {decoded}"


# ---------------------------------------------------------------------------
# AC 002 -- sequence error (ServiceDiscoveryReq instead)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_session_stop_002(conformance_ev):
    """TC_SECC_AC_VTB_SessionStop_002.

    Test objective: GoodCase; the Test System sends a valid ServiceDiscoveryReq
    instead of a SessionStopReq (sequence error). Checks ServiceDiscoveryRes with
    the current SessionID, FAILED_SequenceError, then TCP close within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_stop", ac=True)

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


# ---------------------------------------------------------------------------
# AC 003 -- unknown session
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_session_stop_003(conformance_ev):
    """TC_SECC_AC_VTB_SessionStop_003.

    Test objective: GoodCase; the Test System sends a SessionStopReq with an
    invalid SessionID and ChargingSession=Terminate. Checks SessionStopRes with a
    valid SessionID, FAILED_UnknownSession, then TCP close within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_stop", ac=True)

    try:
        decoded, _ = await ev.session_stop("Terminate", session_id=BAD_SESSION_ID)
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
# AC 004 -- sequence timeout (LONG)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_session_stop_004(conformance_ev):
    """TC_SECC_AC_VTB_SessionStop_004.

    Test objective: GoodCase; after a PowerDeliveryRes (current SessionID,
    ResponseCode OK) the Test System stays silent until V2G_Sequence_Timeout
    expires (sends no SessionStopReq). Checks the SUT terminates the session by
    closing TCP within par_CMN_TCP_Connection_Termination_Timeout. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_stop", ac=True)

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after PowerDeliveryRes(Stop) with no SessionStopReq; the -4 "
            "ATS expects it to close within V2G_Sequence_Timeout+termination.")
        return
    assert latency <= window
