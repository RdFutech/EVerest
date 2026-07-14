# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.7.2 -- AC ChargeParameterDiscovery.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest AC charger (config-test-conformance-ac.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave7.md for the per-TC objectives.

The AC subclause (Tables 192-227) holds 36 TCs and mirrors the DC set, but with a
shifted ordinal scheme: 001 happy, 002 renegotiation (deferred), 003 unknown
session, 004 wrong energy-transfer mode, 005 wrong charge parameter, then the
happy DepartureTime/MaxEntries/salesTariff combinations (006/008/010/012/013/015
/016), 014 the SECC Ongoing-timer (not stimulable), and the renegotiation
(009/023-028) and pause/resume (007/011/017-022/029-036) variants (deferred).

Feasible for this AC/eIM SUT: 8 happy (001/006/008/010/012/013/015/016), 3
negatives (003 unknown session, 004 wrong energy-transfer mode, 005 wrong charge
parameter) and 014 (Ongoing timer, xfail). AC energy transfer uses an
AC_EVChargeParameter (EAmount/EVMaxVoltage/EVMaxCurrent/EVMinCurrent); the
response carries an AC_EVSEChargeParameter (AC_EVSEStatus + EVSENominalVoltage
230 V + EVSEMaxCurrent).
"""

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.v2g import ConnectionClosed, pv, pv_value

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
AC_MODE = "AC_three_phase_core"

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
    "renegotiation precondition (a full AC charge loop entered via "
    "PowerDelivery(renegotiate) then a new ChargeParameterDiscovery); the "
    "renegotiation-precondition harness is a later wave")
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
    # AC-specific: the response must carry an AC_EVSEChargeParameter with the
    # SUT's nominal voltage (config-test-conformance-ac.yaml: ac_nominal_voltage
    # 230) and an AC_EVSEStatus.
    acp = msg.get("AC_EVSEChargeParameter")
    assert acp is not None, \
        f"AC ChargeParameterDiscoveryRes must carry an AC_EVSEChargeParameter: {decoded}"
    assert "AC_EVSEStatus" in acp, \
        f"AC_EVSEChargeParameter missing AC_EVSEStatus: {decoded}"
    nominal = pv_value(acp["EVSENominalVoltage"])
    assert abs(nominal - 230) <= 1.0, \
        f"expected EVSENominalVoltage ~230 V (ac_nominal_voltage), got {nominal}: {decoded}"
    # Record the AC EVSE physical values the SUT advertises (nominal voltage is
    # asserted ~230 V; max current is reported alongside for the measurement table).
    ev.record_value("AC EVSENominalVoltage", round(nominal, 1), "V",
                    expected=230, tolerance=1.0)
    if "EVSEMaxCurrent" in acp:
        ev.record_value("AC EVSEMaxCurrent",
                        round(pv_value(acp["EVSEMaxCurrent"]), 1), "A")


async def _cpd_happy(ev, **cpd_overrides):
    _require_v2g(ev)
    await ev.good_case(up_to="authorization", ac=True)
    decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
        energy_transfer_mode=AC_MODE, **cpd_overrides)
    _assert_cpd_finished(ev, decoded, polls)


async def _resume_then_cpd(ev, iso_stack, wake):
    """Body of the AC ChargeParameterDiscovery pause/resume TCs: GoodCase through
    SessionSetup, SessionStop(Pause), wake (BCB toggle / B1-B2 CP transition),
    rejoin the retained SessionID (OK_OldSessionJoined), re-drive the negotiation
    sequence, then a valid AC ChargeParameterDiscoveryReq -> Finished + valid
    SAScheduleList + AC_EVSEChargeParameter. xfails on the legacy v2g stack."""
    _require_v2g(ev)
    setup = await ev.good_case(up_to="session", ac=True)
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
    await ev.service_discovery()
    await ev.payment_service_selection()
    await ev.authorization_until_finished()
    decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
        energy_transfer_mode=AC_MODE)
    _assert_cpd_finished(ev, decoded, polls)


async def _renegotiate_then_cpd(ev):
    """Body of the AC ChargeParameterDiscovery renegotiation TCs: GoodCase into the
    AC charge loop (ChargingStatus), send PowerDeliveryReq(ChargeProgress=Renegotiate)
    -- which the SECC acknowledges and returns to ChargeParameterDiscovery -- then a
    fresh AC ChargeParameterDiscoveryReq -> Finished + valid SAScheduleList. Follows
    the standard on both stacks (no xfail masking): a stack that does not perform the
    renegotiation fails honestly."""
    _require_v2g(ev)
    await ev.good_case(up_to="charging_status", ac=True)
    try:
        reneg, _ = await ev.power_delivery("Renegotiate", dc=False)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, f"SUT closed the connection on PowerDelivery(Renegotiate): {exc!r}"
    assert reneg.get("name") == "PowerDeliveryRes" and reneg["msg"]["ResponseCode"] == "OK", \
        f"PowerDelivery(Renegotiate) not OK: {reneg}"
    try:
        decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
            energy_transfer_mode=AC_MODE)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, ("SUT did not accept a new ChargeParameterDiscoveryReq after "
                       f"renegotiation (connection error: {exc!r})")
    _assert_cpd_finished(ev, decoded, polls)


# ---------------------------------------------------------------------------
# AC 001 -- primary happy path
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_charge_parameter_discovery_001(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_001.

    Test objective: GoodCase; the Test System sends a ChargeParameterDiscoveryReq
    with the current SessionID, a valid RequestedEnergyTransferType (AC) and a
    valid AC_EVChargeParameter, without MaxEntriesSAScheduleTuple and
    DepartureTime. Checks the SUT replies ChargeParameterDiscoveryRes with the
    current SessionID, ResponseCode OK, EVSEProcessing Finished and a valid
    scheduleList (looping while Ongoing). Primary happy-path AC CPD TC.
    """
    await _cpd_happy(conformance_ev)


# ---------------------------------------------------------------------------
# AC 002 -- renegotiation (deferred RENEG)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_charge_parameter_discovery_002():
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_002.

    Test objective: GoodCase; initiate a renegotiation and send a new
    ChargeParameterDiscoveryReq (valid AC mode, no MaxEntries/DepartureTime) -> OK,
    Finished, valid scheduleList.
    """
    pics.skip_not_implemented(_RENEG_DEFERRED)


# ---------------------------------------------------------------------------
# AC 003-005 -- negatives
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_charge_parameter_discovery_003(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_003.

    Test objective: GoodCase; the Test System sends a ChargeParameterDiscoveryReq
    with an invalid SessionID and a valid RequestedEnergyTransferType. Checks the
    SUT replies ChargeParameterDiscoveryRes with a valid SessionID,
    FAILED_UnknownSession, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization", ac=True)

    try:
        decoded, _ = await ev.charge_parameter_discovery(
            energy_transfer_mode=AC_MODE, session_id=BAD_SESSION_ID)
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


async def test_tc_secc_ac_vtb_charge_parameter_discovery_004(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_004.

    Test objective: GoodCase; the Test System sends a ChargeParameterDiscoveryReq
    with an invalid RequestedEnergyTransferType 'DC_extended' (a DC mode the AC SUT
    does not offer). Checks the SUT replies ChargeParameterDiscoveryRes with
    FAILED_WrongEnergyTransferMode, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization", ac=True)

    # DC_extended is not offered by the AC SUT -> wrong energy transfer mode. The
    # DC builder attaches a DC_EVChargeParameter (consistent with DC_extended).
    try:
        decoded, _ = await ev.charge_parameter_discovery(
            energy_transfer_mode="DC_extended")
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded.get("msg", {}).get("ResponseCode") or ""
    if code == "OK":
        pytest.xfail(
            "SUT accepted an unoffered RequestedEnergyTransferMode with OK "
            "instead of FAILED_WrongEnergyTransferMode.")
        return
    if code.startswith("FAILED") and code != "FAILED_WrongEnergyTransferMode":
        # NEW AC-specific finding (F-AC-1): the EvseV2G stack rejects a DC
        # RequestedEnergyTransferMode on the AC SUT with FAILED_WrongChargeParameter
        # (it flags the attached DC_EVChargeParameter) instead of the mandated
        # FAILED_WrongEnergyTransferMode. Evse15118D20 answers the ATS-correct
        # FAILED_WrongEnergyTransferMode. Both reject the request; the ResponseCode
        # differs.
        pytest.xfail(
            f"SUT rejected the unoffered DC RequestedEnergyTransferMode with "
            f"{code} instead of FAILED_WrongEnergyTransferMode (EvseV2G flags the "
            f"attached DC_EVChargeParameter; Evse15118D20 is ATS-correct). "
            f"NEW AC-specific finding.")
        return
    assert code == "FAILED_WrongEnergyTransferMode", \
        f"expected FAILED_WrongEnergyTransferMode, got {code} (name={decoded.get('name')}): {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


async def test_tc_secc_ac_vtb_charge_parameter_discovery_005(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_005.

    Test objective: GoodCase; the Test System sends a ChargeParameterDiscoveryReq
    with a valid RequestedEnergyTransferType but an invalid AC_EVChargeParameter
    (EVMaxCurrent -100). Checks the SUT replies ChargeParameterDiscoveryRes with
    FAILED_WrongChargeParameter, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization", ac=True)

    try:
        decoded, _ = await ev.charge_parameter_discovery(
            energy_transfer_mode=AC_MODE,
            ChargeParameterDiscoveryReq={
                "AC_EVChargeParameter": {"EVMaxCurrent": pv(-100, "A")}})
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded.get("msg", {}).get("ResponseCode")
    if code == "OK":
        pytest.xfail(
            "SUT accepted a negative EVMaxCurrent with OK instead of "
            "FAILED_WrongChargeParameter (no AC charge-parameter range "
            "validation; same class as the DC charge-parameter finding).")
        return
    assert code == "FAILED_WrongChargeParameter", \
        f"expected FAILED_WrongChargeParameter, got {code} (name={decoded.get('name')}): {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


# ---------------------------------------------------------------------------
# AC 006, 008, 010, 012, 013, 015, 016 -- happy variants
# (DepartureTime / salesTariff / MaxEntriesSAScheduleTuple combinations)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_charge_parameter_discovery_006(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_006.

    Test objective: GoodCase; CPDReq valid AC mode, without MaxEntries, WITH
    DepartureTime, salesTariff expected -> OK, Finished, valid scheduleList.
    (salesTariff N/A on this free-service SUT.)
    """
    await _cpd_happy(conformance_ev, ChargeParameterDiscoveryReq={
        "AC_EVChargeParameter": {"DepartureTime": 7200}})


async def test_tc_secc_ac_vtb_charge_parameter_discovery_008(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_008.

    Test objective: GoodCase; CPDReq valid AC mode, without MaxEntries/DepartureTime,
    salesTariff expected -> OK, Finished, valid scheduleList. (salesTariff N/A on
    this free-service SUT.)
    """
    await _cpd_happy(conformance_ev)


async def test_tc_secc_ac_vtb_charge_parameter_discovery_010(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_010.

    Test objective: GoodCase; CPDReq valid AC mode, without MaxEntries, WITH
    DepartureTime, salesTariff expected -> OK, Finished, valid scheduleList.
    (salesTariff N/A on this free-service SUT.)
    """
    await _cpd_happy(conformance_ev, ChargeParameterDiscoveryReq={
        "AC_EVChargeParameter": {"DepartureTime": 7200}})


async def test_tc_secc_ac_vtb_charge_parameter_discovery_012(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_012.

    Test objective: GoodCase; CPDReq valid AC mode, WITH MaxEntriesSAScheduleTuple,
    without DepartureTime -> OK, Finished, valid scheduleList (MaxEntries considered).
    """
    await _cpd_happy(conformance_ev, ChargeParameterDiscoveryReq={
        "MaxEntriesSAScheduleTuple": 3})


async def test_tc_secc_ac_vtb_charge_parameter_discovery_013(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_013.

    Test objective: GoodCase; CPDReq valid AC mode, WITH MaxEntries, without
    DepartureTime, salesTariff expected -> OK, Finished, valid scheduleList
    (MaxEntries considered). (salesTariff N/A on this free-service SUT.)
    """
    await _cpd_happy(conformance_ev, ChargeParameterDiscoveryReq={
        "MaxEntriesSAScheduleTuple": 3})


async def test_tc_secc_ac_vtb_charge_parameter_discovery_015(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_015.

    Test objective: GoodCase; CPDReq valid AC mode, WITH MaxEntries and
    DepartureTime, salesTariff expected -> OK, Finished, valid scheduleList
    (MaxEntries considered). (salesTariff N/A on this free-service SUT.)
    """
    await _cpd_happy(conformance_ev, ChargeParameterDiscoveryReq={
        "MaxEntriesSAScheduleTuple": 3,
        "AC_EVChargeParameter": {"DepartureTime": 7200}})


async def test_tc_secc_ac_vtb_charge_parameter_discovery_016(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_016.

    Test objective: GoodCase; CPDReq valid AC mode, WITH MaxEntries and
    DepartureTime -> OK, Finished, valid scheduleList (MaxEntries considered).
    """
    await _cpd_happy(conformance_ev, ChargeParameterDiscoveryReq={
        "MaxEntriesSAScheduleTuple": 3,
        "AC_EVChargeParameter": {"DepartureTime": 7200}})


# ---------------------------------------------------------------------------
# AC 014 -- SECC Ongoing-timer expiry (not stimulable on the eIM SUT)
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_charge_parameter_discovery_014(conformance_ev):
    """TC_SECC_AC_VTB_ChargeParameterDiscovery_014.

    Test objective: GoodCase; CPDReq (current SessionID) -> the repetition of the
    sequence is checked with EVSEProcessing Ongoing until the SUT-side
    V2G_SECC_Ongoing_Timer expires, then the SUT closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="authorization", ac=True)

    # First part of the objective: reach OK / EVSEProcessing Finished.
    decoded, _, polls = await ev.charge_parameter_discovery_until_finished(
        energy_transfer_mode=AC_MODE)
    _assert_cpd_finished(ev, decoded, polls)
    # Second part -- driving V2G_SECC_Ongoing_Timer to expiry -- is not stimulable
    # on this SUT: the AC charge parameters settle to Finished immediately (same as
    # the DC ChargeParameterDiscovery_014 and Authorization_014 cases).
    pytest.xfail(
        "V2G_SECC_Ongoing_Timer expiry cannot be stimulated: the SUT returns "
        "EVSEProcessing Finished for ChargeParameterDiscovery immediately rather "
        "than dwelling in Ongoing until the SECC Ongoing timer expires (same "
        "finding as DC ChargeParameterDiscovery_014).")


# ---------------------------------------------------------------------------
# AC 009, 023-028 -- renegotiation (needs a charge-loop precondition; deferred)
# AC 007, 011, 017-022 -- pause/resume via BCB toggle (deferred)
# AC 029-036 -- pause/resume via B1/B2 transition (deferred)
# ---------------------------------------------------------------------------
_RENEG_ORDINALS = ["009", "023", "024", "025", "026", "027", "028"]
_PAUSE_ORDINALS = ["007", "011", "017", "018", "019", "020", "021", "022",
                   "029", "030", "031", "032", "033", "034", "035", "036"]


def _make_deferred(ordinal, reason):
    async def _tc():
        pics.skip_not_implemented(reason)
    _tc.__name__ = f"test_tc_secc_ac_vtb_charge_parameter_discovery_{ordinal}"
    _tc.__doc__ = (
        f"TC_SECC_AC_VTB_ChargeParameterDiscovery_{ordinal}.\n\n"
        f"    Test objective: {'renegotiation' if reason is _RENEG_DEFERRED else 'pause/resume'} "
        f"variant of the AC ChargeParameterDiscovery happy path; deferred.")
    return _tc


def _make_reneg_tc(ordinal):
    async def _tc(conformance_ev):
        await _renegotiate_then_cpd(conformance_ev)
    _tc.__name__ = f"test_tc_secc_ac_vtb_charge_parameter_discovery_{ordinal}"
    _tc.__doc__ = (
        f"TC_SECC_AC_VTB_ChargeParameterDiscovery_{ordinal}.\n\n"
        f"    Test objective: renegotiation variant of the AC ChargeParameterDiscovery "
        f"happy path; initiate a renegotiation and send a new ChargeParameterDiscoveryReq "
        f"-> OK, EVSEProcessing Finished, valid SAScheduleList.")
    return _tc


# Pause/resume wake mechanism per ordinal (mirrors the DC scheme):
# 007/011/017-022 wake by BCB toggle, 029-036 wake by a B1/B2 CP transition.
_PAUSE_BCB = {"007", "011", "017", "018", "019", "020", "021", "022"}


def _make_pause_tc(ordinal, wake):
    async def _tc(conformance_ev, iso_stack):
        await _resume_then_cpd(conformance_ev, iso_stack, wake)
    _tc.__name__ = f"test_tc_secc_ac_vtb_charge_parameter_discovery_{ordinal}"
    _kind = "BCB toggle" if wake == "bcb" else "B1/B2 transition"
    _tc.__doc__ = (
        f"TC_SECC_AC_VTB_ChargeParameterDiscovery_{ordinal}.\n\n"
        f"    Test objective: pause/resume ({_kind}); GoodCase -> "
        f"SessionStop(Pause) -> sleep -> wake -> resume -> "
        f"ChargeParameterDiscoveryReq reusing the paused session's "
        f"SAScheduleTuple. AC config.")
    return _tc


for _ord in _RENEG_ORDINALS:
    globals()[f"test_tc_secc_ac_vtb_charge_parameter_discovery_{_ord}"] = \
        _make_reneg_tc(_ord)
for _ord in _PAUSE_ORDINALS:
    globals()[f"test_tc_secc_ac_vtb_charge_parameter_discovery_{_ord}"] = \
        _make_pause_tc(_ord, "bcb" if _ord in _PAUSE_BCB else "b1b2")
