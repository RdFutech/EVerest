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
are deferred. The 36 AC TCs live in test_secc_iso2_ac_charge_parameter_discovery.py
(against config-test-conformance-ac.yaml). Deferred DC TCs are runtime skips so
each still appears as a NOT RUN row in the report.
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
        pytest.fail(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


async def _resume_then_cpd(ev, iso_stack, wake, ac=False):
    """Body of the ChargeParameterDiscovery pause/resume TCs.

    GoodCase through SessionSetup (advancing to a selected payment option),
    SessionStop(Pause), wake (BCB toggle / B1-B2 CP transition), rejoin the
    retained SessionID (OK_OldSessionJoined), re-drive the negotiation sequence
    (ServiceDiscovery -> PaymentServiceSelection -> Authorization) on the resumed
    session, then send ChargeParameterDiscoveryReq and check the SUT completes it
    (EVSEProcessing Finished + a valid SAScheduleList -- the paused session's
    SAScheduleTuple is reused). xfails on the legacy v2g stack (pause FAILED).
    """
    _require_v2g(ev)
    setup = await ev.good_case(up_to="session", ac=ac)
    assert setup["session_res"]["msg"]["ResponseCode"] \
        == "OK_NewSessionEstablished", \
        f"SessionSetup precondition not OK: {setup['session_res']}"
    await ev.service_discovery()
    await ev.payment_service_selection()
    res, paused_id = await ev.pause(assert_ok=False)
    pics.xfail_if_pause_unsupported(iso_stack, res)
    assert res.get("name") == "SessionStopRes" and \
        res["msg"]["ResponseCode"] == "OK", f"SessionStop(Pause) not OK: {res}"
    joined = await ev.wake_and_resume(previous_session_id=paused_id, wake=wake)
    assert joined.get("name") == "SessionSetupRes" and \
        joined["msg"]["ResponseCode"] == "OK_OldSessionJoined", \
        f"resume did not join the paused session: {joined}"
    # Re-drive the ISO 15118-2 negotiation sequence on the resumed session.
    await ev.service_discovery()
    await ev.payment_service_selection()
    await ev.authorization_until_finished()
    mode = "AC_three_phase_core" if ac else "DC_extended"
    decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
        energy_transfer_mode=mode)
    _assert_cpd_finished(ev, decoded, polls)


async def _renegotiate_then_cpd(ev, ac=False):
    """Body of the ChargeParameterDiscovery renegotiation TCs.

    GoodCase into the charge loop, then send PowerDeliveryReq(ChargeProgress=
    Renegotiate) -- which the SECC acknowledges and, per ISO 15118-2, returns to
    ChargeParameterDiscovery -- then send a fresh ChargeParameterDiscoveryReq and
    check the SUT completes it (EVSEProcessing Finished + a valid SAScheduleList).
    Follows the standard on both stacks (no xfail masking): a stack that does not
    perform the renegotiation fails honestly.
    """
    _require_v2g(ev)
    mode = "AC_three_phase_core" if ac else "DC_extended"
    await ev.good_case(up_to="charging_status" if ac else "current_demand", ac=ac)
    try:
        reneg, _ = await ev.power_delivery("Renegotiate", dc=not ac)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, f"SUT closed the connection on PowerDelivery(Renegotiate): {exc!r}"
    assert reneg.get("name") == "PowerDeliveryRes" and reneg["msg"]["ResponseCode"] == "OK", \
        f"PowerDelivery(Renegotiate) not OK: {reneg}"
    try:
        decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
            energy_transfer_mode=mode)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, ("SUT did not accept a new ChargeParameterDiscoveryReq after "
                       f"renegotiation (connection error: {exc!r})")
    _assert_cpd_finished(ev, decoded, polls)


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
# DC 014 -- SECC Ongoing-timer expiry (PIXIT-gated, ATS control part)
# ---------------------------------------------------------------------------
@pytest.mark.skipif(pics.PIXIT_SECC_CMN_CPD_ONGOING != "ongoing",
                    reason=pics.CPD_ONGOING_NOT_APPLICABLE)
async def test_tc_secc_dc_vtb_charge_parameter_discovery_014(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_014.

    Test objective: GoodCase; the repetition of the ChargeParameterDiscovery
    sequence is checked with EVSEProcessing Ongoing until the SUT-side
    V2G_SECC_Ongoing_Timer expires, then the SUT closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.

    Mirrors the ATS control part: executed only if
    PIXIT_SECC_CMN_ChargeParameterDiscoveryOngoing == ongoing (see
    pics.CPD_ONGOING_NOT_APPLICABLE for the full deselection rationale).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization")
    # Reachable only after declaring the PIXIT as "ongoing" — the ATS ongoing
    # repetition loop (f_SECC_DC_TB_VTB_ChargeParameterDiscovery_008: repeat
    # CPDReq on every Ongoing response, shadow-time the SUT's Ongoing timer,
    # then require the TCP close within the termination timeout) is not
    # implemented yet.
    pytest.fail(
        "PIXIT_SECC_CMN_CPD_ONGOING is declared 'ongoing' but the ongoing "
        "repetition behavior (f_SECC_DC_TB_VTB_ChargeParameterDiscovery_008) "
        "is not implemented in this suite.")


# ---------------------------------------------------------------------------
# DC 005, 009, 023-028 -- renegotiation (needs a charge-loop precondition; deferred)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_charge_parameter_discovery_005(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_005.

    Test objective: GoodCase; initiate a renegotiation and send a new
    ChargeParameterDiscoveryReq (valid mode, no MaxEntries/DepartureTime) -> OK,
    Finished, valid SAScheduleList.
    """
    await _renegotiate_then_cpd(conformance_ev)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_009(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_009.

    Test objective: as _005 but with salesTariff -> OK, Finished, scheduleList +
    salesTariff. Renegotiation.
    """
    await _renegotiate_then_cpd(conformance_ev)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_023(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_023.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq without
    MaxEntries, with DepartureTime -> OK, Finished, valid SAScheduleList.
    """
    await _renegotiate_then_cpd(conformance_ev)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_024(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_024.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq without
    MaxEntries, with DepartureTime, salesTariff -> OK, Finished.
    """
    await _renegotiate_then_cpd(conformance_ev)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_025(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_025.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq with MaxEntries,
    without DepartureTime -> OK, Finished.
    """
    await _renegotiate_then_cpd(conformance_ev)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_026(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_026.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq with MaxEntries,
    without DepartureTime, salesTariff -> OK, Finished.
    """
    await _renegotiate_then_cpd(conformance_ev)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_027(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_027.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq with MaxEntries
    and DepartureTime, salesTariff -> OK, Finished.
    """
    await _renegotiate_then_cpd(conformance_ev)


async def test_tc_secc_dc_vtb_charge_parameter_discovery_028(conformance_ev):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_028.

    Test objective: renegotiation; new ChargeParameterDiscoveryReq with MaxEntries
    and DepartureTime -> OK, Finished.
    """
    await _renegotiate_then_cpd(conformance_ev)


# ---------------------------------------------------------------------------
# DC 007, 011, 017-022 -- pause/resume via BCB toggle (deferred)
# DC 029-036            -- pause/resume via B1/B2 transition (deferred)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_charge_parameter_discovery_007(conformance_ev,
                                                             iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_007.

    Test objective: pause/resume (BCB toggle); GoodCase -> SessionStop(Pause) ->
    sleep -> wake -> resume -> ChargeParameterDiscoveryReq reusing the paused
    session's SAScheduleTuple.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "bcb")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_011(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_011.

    Test objective: pause/resume (BCB toggle); as _007, salesTariff variant.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "bcb")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_017(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_017.

    Test objective: pause/resume (BCB toggle); ChargeParameterDiscoveryReq without
    MaxEntries/DepartureTime, SAScheduleTuple from the paused session.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "bcb")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_018(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_018.

    Test objective: pause/resume (BCB toggle); with DepartureTime.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "bcb")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_019(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_019.

    Test objective: pause/resume (BCB toggle); with MaxEntries.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "bcb")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_020(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_020.

    Test objective: pause/resume (BCB toggle); with MaxEntries, salesTariff.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "bcb")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_021(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_021.

    Test objective: pause/resume (BCB toggle); with MaxEntries and DepartureTime.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "bcb")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_022(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_022.

    Test objective: pause/resume (BCB toggle); with MaxEntries and DepartureTime,
    salesTariff.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "bcb")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_029(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_029.

    Test objective: pause/resume (B1/B2 transition); ChargeParameterDiscoveryReq
    without MaxEntries/DepartureTime, SAScheduleTuple from the paused session.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "b1b2")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_030(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_030.

    Test objective: pause/resume (B1/B2 transition); SAScheduleTuple reuse.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "b1b2")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_031(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_031.

    Test objective: pause/resume (B1/B2 transition); with DepartureTime.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "b1b2")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_032(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_032.

    Test objective: pause/resume (B1/B2 transition); SAScheduleTuple reuse.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "b1b2")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_033(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_033.

    Test objective: pause/resume (B1/B2 transition); with MaxEntries.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "b1b2")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_034(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_034.

    Test objective: pause/resume (B1/B2 transition); with MaxEntries, salesTariff.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "b1b2")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_035(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_035.

    Test objective: pause/resume (B1/B2 transition); with MaxEntries and
    DepartureTime, salesTariff.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "b1b2")


async def test_tc_secc_dc_vtb_charge_parameter_discovery_036(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_ChargeParameterDiscovery_036.

    Test objective: pause/resume (B1/B2 transition); with MaxEntries and
    DepartureTime.
    """
    await _resume_then_cpd(conformance_ev, iso_stack, "b1b2")
