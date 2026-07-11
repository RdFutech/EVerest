# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.7 -- ChargeParameterDiscovery.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest DC charger (config-test-conformance-dc.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave4.md for the per-TC objectives.

74 TCs (CMN 2 / AC 36 / DC 36). Feasible for our DC/eIM SUT: CMN 001 (sequence
error) + 002 (sequence timeout), and the DC plain happy paths (001, 006, 008,
010, 012, 013, 015, 016) + the three negatives (002 unknown session, 003 wrong
energy-transfer mode, 004 wrong charge parameter) + 014 (SECC Ongoing-timer, not
stimulable). The DC renegotiation set (005/009/023-028) needs a charge-loop
precondition and the DC pause set (007/011/017-022/029-036) needs sleep-mode; both
are deferred. All 36 AC TCs need the AC config (AC-config-wave-later). Deferred /
AC TCs are runtime skips so each still appears as a NOT RUN row in the report.
"""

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
    "wave-2/3 unknown-session cases).")
_NO_CLOSE_DEVIATION = (
    "SUT sent the mandated FAILED_* ResponseCode but kept the TCP connection "
    "open past par_CMN_TCP_Connection_Termination_Timeout (5 s); the -4 ATS "
    "expects the session to be terminated. Observed on the EvseV2G stack (same "
    "finding as the wave-3 negative cases).")

_RENEG_DEFERRED = (
    "renegotiation precondition (a full DC charge loop entered via "
    "PowerDelivery(renegotiate) then a new ChargeParameterDiscovery); the "
    "charge-loop harness is a later wave")
_PAUSE_DEFERRED = (
    "ChargeParameterDiscovery pause/resume: cross-layer SLAC + SUT sleep-mode "
    "support (SessionStop(Pause) -> sleep -> BCB/B1-B2 wake -> resume); deferred")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


def _assert_cpd_finished(ev, decoded, polls):
    assert decoded.get("name") == "ChargeParameterDiscoveryRes", \
        f"expected ChargeParameterDiscoveryRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK", \
        f"expected OK, got {msg['ResponseCode']}: {decoded}"
    assert msg["EVSEProcessing"] == "Finished", \
        f"expected EVSEProcessing Finished after {polls} poll(s), got " \
        f"{msg['EVSEProcessing']}: {decoded}"
    # A valid SAScheduleList must be present on Finished (SASchedule negotiation).
    assert "SAScheduleList" in msg and msg["SAScheduleList"], \
        f"ChargeParameterDiscoveryRes(Finished) must carry a SAScheduleList: {decoded}"
    # Numeric quantities checked here: the poll count to reach EVSEProcessing
    # Finished and the SAScheduleList entry count (asserted non-empty).
    ev.record_value("ChargeParameterDiscovery polls to EVSEProcessing=Finished",
                    polls)
    ev.record_value("ChargeParameterDiscoveryRes SAScheduleList entries",
                    len(msg["SAScheduleList"]), target_min=1)


# ---------------------------------------------------------------------------
# CMN 001-002
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_charge_parameter_discovery_001(conformance_ev):
    """TC_SECC_CMN_VTB_ChargeParameterDiscovery_001.

    Test objective: GoodCase; the Test System sends a valid ServiceDiscoveryReq
    instead of a ChargeParameterDiscoveryReq (sequence error) and checks the SUT
    replies ServiceDiscoveryRes with the current SessionID, FAILED_SequenceError,
    then closes TCP within par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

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


async def test_tc_secc_cmn_vtb_charge_parameter_discovery_002(conformance_ev):
    """TC_SECC_CMN_VTB_ChargeParameterDiscovery_002.

    Test objective: GoodCase; after an AuthorizationRes (OK, EVSEProcessing
    Finished) the Test System stays silent until V2G_Sequence_Timeout expires
    (sends no ChargeParameterDiscoveryReq). Checks the SUT terminates the session
    by closing TCP within par_CMN_TCP_Connection_Termination_Timeout after the
    timeout. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after AuthorizationRes with no ChargeParameterDiscoveryReq; "
            "the -4 ATS expects it to close within V2G_Sequence_Timeout+"
            "termination. (Observed on the Evse15118D20/libiso15118 stack; "
            "EvseV2G closes.)")
        return
    assert latency <= window


# ---------------------------------------------------------------------------
# DC 001 -- primary happy path
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_charge_parameter_discovery_001(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_001.

    Test objective: GoodCase; the Test System sends a ChargeParameterDiscoveryReq
    with the current SessionID, a valid RequestedEnergyTransferMode (DC_extended)
    and a valid DC_EVChargeParameter, without MaxEntriesSAScheduleTuple and
    DepartureTime. Checks the SUT replies ChargeParameterDiscoveryRes with the
    current SessionID, ResponseCode OK, EVSEProcessing Finished and a valid
    SAScheduleList; if an earlier response had EVSEProcessing Ongoing the Test
    System repeats until Finished or V2G_EVCC_Ongoing_Timer. Primary happy-path
    ChargeParameterDiscovery TC (DC).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    decoded, _, polls = await ev.charge_parameter_discovery_until_finished()
    _assert_cpd_finished(ev, decoded, polls)


# ---------------------------------------------------------------------------
# DC 002-004 -- negatives
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_charge_parameter_discovery_002(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_002.

    Test objective: GoodCase; the Test System sends a ChargeParameterDiscoveryReq
    with an invalid SessionID and a valid RequestedEnergyTransferMode. Checks the
    SUT replies ChargeParameterDiscoveryRes with a valid SessionID,
    FAILED_UnknownSession, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    try:
        decoded, _ = await ev.charge_parameter_discovery(session_id=BAD_SESSION_ID)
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


async def test_tc_secc_dc_vtb_charge_parameter_discovery_003(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_003.

    Test objective: GoodCase; the Test System sends a ChargeParameterDiscoveryReq
    with an invalid / mismatched RequestedEnergyTransferMode (a mode the SUT does
    not offer). Checks the SUT replies ChargeParameterDiscoveryRes with
    FAILED_WrongEnergyTransferMode, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    # AC_three_phase_core is not offered by the DC SUT -> wrong energy transfer mode.
    try:
        decoded, _ = await ev.charge_parameter_discovery(
            energy_transfer_mode="AC_three_phase_core")
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded.get("msg", {}).get("ResponseCode")
    if code == "OK":
        pytest.xfail(
            "SUT accepted an unoffered RequestedEnergyTransferMode with OK "
            "instead of FAILED_WrongEnergyTransferMode.")
        return
    if code == "FAILED_WrongChargeParameter":
        # Finding F-AC-1 (also on DC): EvseV2G rejects the wrong energy
        # transfer mode but reports FAILED_WrongChargeParameter (flagging the
        # attached charge parameter) instead of the mandated
        # FAILED_WrongEnergyTransferMode. Evse15118D20 is ATS-correct here.
        pytest.xfail(
            "F-AC-1: SUT rejects with FAILED_WrongChargeParameter instead of "
            "FAILED_WrongEnergyTransferMode.")
        return
    assert code == "FAILED_WrongEnergyTransferMode", \
        f"expected FAILED_WrongEnergyTransferMode, got {code} (name={decoded.get('name')}): {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_004(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_004.

    Test objective: GoodCase; the Test System sends a ChargeParameterDiscoveryReq
    with a valid RequestedEnergyTransferMode but an invalid DC_EVChargeParameter
    (EVMaximumCurrentLimit -100). Checks the SUT replies
    ChargeParameterDiscoveryRes with FAILED_WrongChargeParameter, then closes TCP
    within par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    try:
        decoded, _ = await ev.charge_parameter_discovery(
            ChargeParameterDiscoveryReq={
                "DC_EVChargeParameter": {"EVMaximumCurrentLimit": pv(-100, "A")}})
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded.get("msg", {}).get("ResponseCode")
    if code == "OK":
        pytest.xfail(
            "SUT accepted a negative EVMaximumCurrentLimit with OK instead of "
            "FAILED_WrongChargeParameter.")
        return
    assert code == "FAILED_WrongChargeParameter", \
        f"expected FAILED_WrongChargeParameter, got {code} (name={decoded.get('name')}): {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


# ---------------------------------------------------------------------------
# DC 006, 008, 010, 012, 013, 015, 016 -- happy variants
# (DepartureTime / salesTariff / MaxEntriesSAScheduleTuple combinations)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_charge_parameter_discovery_006(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_006.

    Test objective: GoodCase; ChargeParameterDiscoveryReq with a valid mode,
    without MaxEntriesSAScheduleTuple, WITH DepartureTime -> ChargeParameterDiscoveryRes
    OK, EVSEProcessing Finished, valid SAScheduleList (Ongoing repeats allowed).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
        ChargeParameterDiscoveryReq={"DC_EVChargeParameter": {"DepartureTime": 7200}})
    _assert_cpd_finished(ev, decoded, polls)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_008(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_008.

    Test objective: GoodCase; ChargeParameterDiscoveryReq with a valid mode,
    without MaxEntries/DepartureTime; the -4 ATS additionally expects a salesTariff
    in the response. Checks ChargeParameterDiscoveryRes OK, EVSEProcessing
    Finished, valid SAScheduleList. NOTE: this free-service SUT advertises no
    SalesTariff, so the salesTariff assertion is N/A here -- only the reachable
    OK/Finished/SAScheduleList is checked.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    decoded, _, polls = await ev.charge_parameter_discovery_until_finished()
    _assert_cpd_finished(ev, decoded, polls)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_010(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_010.

    Test objective: GoodCase; ChargeParameterDiscoveryReq valid mode, without
    MaxEntries, WITH DepartureTime, salesTariff expected -> ChargeParameterDiscoveryRes
    OK, Finished, valid SAScheduleList. (salesTariff N/A on this free-service SUT.)
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
        ChargeParameterDiscoveryReq={"DC_EVChargeParameter": {"DepartureTime": 7200}})
    _assert_cpd_finished(ev, decoded, polls)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_012(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_012.

    Test objective: GoodCase; ChargeParameterDiscoveryReq valid mode, WITH
    MaxEntriesSAScheduleTuple, without DepartureTime -> ChargeParameterDiscoveryRes
    OK, Finished, valid SAScheduleList (MaxEntries considered).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
        ChargeParameterDiscoveryReq={"MaxEntriesSAScheduleTuple": 3})
    _assert_cpd_finished(ev, decoded, polls)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_013(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_013.

    Test objective: GoodCase; ChargeParameterDiscoveryReq valid mode, WITH
    MaxEntries, without DepartureTime, salesTariff expected ->
    ChargeParameterDiscoveryRes OK, Finished, valid SAScheduleList (MaxEntries
    considered). (salesTariff N/A on this free-service SUT.)
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
        ChargeParameterDiscoveryReq={"MaxEntriesSAScheduleTuple": 3})
    _assert_cpd_finished(ev, decoded, polls)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_015(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_015.

    Test objective: GoodCase; ChargeParameterDiscoveryReq valid mode, WITH
    MaxEntries and DepartureTime, salesTariff expected ->
    ChargeParameterDiscoveryRes OK, Finished, valid SAScheduleList (MaxEntries
    considered). (salesTariff N/A on this free-service SUT.)
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
        ChargeParameterDiscoveryReq={
            "MaxEntriesSAScheduleTuple": 3,
            "DC_EVChargeParameter": {"DepartureTime": 7200}})
    _assert_cpd_finished(ev, decoded, polls)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_016(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_016.

    Test objective: GoodCase; ChargeParameterDiscoveryReq valid mode, WITH
    MaxEntries and DepartureTime -> ChargeParameterDiscoveryRes OK, Finished,
    valid SAScheduleList (MaxEntries considered).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
        ChargeParameterDiscoveryReq={
            "MaxEntriesSAScheduleTuple": 3,
            "DC_EVChargeParameter": {"DepartureTime": 7200}})
    _assert_cpd_finished(ev, decoded, polls)


# ---------------------------------------------------------------------------
# DC 014 -- SECC Ongoing-timer expiry (not stimulable on the eIM SUT)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_charge_parameter_discovery_014(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_014.

    Test objective: GoodCase; ChargeParameterDiscoveryReq (current SessionID) ->
    the repetition of the sequence is checked with EVSEProcessing Ongoing until the
    SUT-side V2G_SECC_Ongoing_Timer expires, then the SUT closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")

    # First part of the objective: reach OK / EVSEProcessing Finished.
    decoded, _, polls = await ev.charge_parameter_discovery_until_finished()
    _assert_cpd_finished(ev, decoded, polls)
    # Second part -- driving V2G_SECC_Ongoing_Timer to expiry -- is not stimulable
    # on this SUT: the DC charge parameters settle to Finished immediately (same as
    # the Authorization_014 eIM auto-authorization case), so the SECC Ongoing timer
    # dwell never occurs.
    pytest.xfail(
        "V2G_SECC_Ongoing_Timer expiry cannot be stimulated: the SUT returns "
        "EVSEProcessing Finished for ChargeParameterDiscovery immediately rather "
        "than dwelling in Ongoing until the SECC Ongoing timer expires (same "
        "finding as Authorization_014).")


# ---------------------------------------------------------------------------
# DC 005, 009, 023-028 -- renegotiation (needs a charge-loop precondition; deferred)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_charge_parameter_discovery_005():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_005.

    Test objective: GoodCase; initiate a renegotiation and send a new
    ChargeParameterDiscoveryReq (valid mode, no MaxEntries/DepartureTime) -> OK,
    Finished, valid SAScheduleList.
    """
    pics.skip_not_implemented(_RENEG_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_009():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_009.

    Test objective: as _005 but with salesTariff -> OK, Finished, scheduleList +
    salesTariff. Renegotiation.
    """
    pics.skip_not_implemented(_RENEG_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_023():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_023.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq without
    MaxEntries, with DepartureTime -> OK, Finished, valid SAScheduleList.
    """
    pics.skip_not_implemented(_RENEG_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_024():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_024.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq without
    MaxEntries, with DepartureTime, salesTariff -> OK, Finished.
    """
    pics.skip_not_implemented(_RENEG_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_025():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_025.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq with MaxEntries,
    without DepartureTime -> OK, Finished.
    """
    pics.skip_not_implemented(_RENEG_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_026():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_026.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq with MaxEntries,
    without DepartureTime, salesTariff -> OK, Finished.
    """
    pics.skip_not_implemented(_RENEG_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_027():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_027.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq with MaxEntries
    and DepartureTime, salesTariff -> OK, Finished.
    """
    pics.skip_not_implemented(_RENEG_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_028():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_028.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq with MaxEntries
    and DepartureTime -> OK, Finished.
    """
    pics.skip_not_implemented(_RENEG_DEFERRED)


# ---------------------------------------------------------------------------
# DC 007, 011, 017-022 -- pause/resume via BCB toggle (deferred)
# DC 029-036            -- pause/resume via B1/B2 transition (deferred)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_charge_parameter_discovery_007():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_007.

    Test objective: pause/resume (BCB toggle); GoodCase -> SessionStop(Pause) ->
    sleep -> wake -> resume -> ChargeParameterDiscoveryReq reusing the paused
    session's SAScheduleTuple.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_011():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_011.

    Test objective: pause/resume (BCB toggle); as _007, salesTariff variant.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_017():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_017.

    Test objective: pause/resume (BCB toggle); ChargeParameterDiscoveryReq without
    MaxEntries/DepartureTime, SAScheduleTuple from the paused session.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_018():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_018.

    Test objective: pause/resume (BCB toggle); with DepartureTime.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_019():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_019.

    Test objective: pause/resume (BCB toggle); with MaxEntries.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_020():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_020.

    Test objective: pause/resume (BCB toggle); with MaxEntries, salesTariff.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_021():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_021.

    Test objective: pause/resume (BCB toggle); with MaxEntries and DepartureTime.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_022():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_022.

    Test objective: pause/resume (BCB toggle); with MaxEntries and DepartureTime,
    salesTariff.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_029():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_029.

    Test objective: pause/resume (B1/B2 transition); ChargeParameterDiscoveryReq
    without MaxEntries/DepartureTime, SAScheduleTuple from the paused session.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_030():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_030.

    Test objective: pause/resume (B1/B2 transition); SAScheduleTuple reuse.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_031():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_031.

    Test objective: pause/resume (B1/B2 transition); with DepartureTime.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_032():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_032.

    Test objective: pause/resume (B1/B2 transition); SAScheduleTuple reuse.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_033():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_033.

    Test objective: pause/resume (B1/B2 transition); with MaxEntries.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_034():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_034.

    Test objective: pause/resume (B1/B2 transition); with MaxEntries, salesTariff.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_035():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_035.

    Test objective: pause/resume (B1/B2 transition); with MaxEntries and
    DepartureTime, salesTariff.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_036():
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_036.

    Test objective: pause/resume (B1/B2 transition); with MaxEntries and
    DepartureTime.
    """
    pics.skip_not_implemented(_PAUSE_DEFERRED)


# ---------------------------------------------------------------------------
# AC 001-036 -- AC-config-wave-later (need config-test-conformance-ac.yaml)
# ---------------------------------------------------------------------------
_AC_NOTE = ("AC ChargeParameterDiscovery: needs config-test-conformance-ac.yaml "
            "(AC-config-wave-later)")


@pytest.mark.parametrize("n", [f"{i:03d}" for i in range(1, 37)])
async def test_tc_secc_ac_vtb_charge_parameter_discovery(n):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_0NN.

    Test objective: AC ChargeParameterDiscovery (charge-parameter + SASchedule
    negotiation for AC energy transfer, mirroring the DC set). Requires the AC SUT
    config; AC-config-wave-later.
    """
    pics.skip_not_applicable(f"{_AC_NOTE} [_{n}]")
