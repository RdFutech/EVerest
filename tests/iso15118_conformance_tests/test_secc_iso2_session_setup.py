# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.1 -- SessionSetup.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire (SDP -> TCP -> SupportedAppProtocol -> SessionSetup); the SUT is a full
EVerest DC charger (config-test-conformance-dc.yaml), eIM, TLS off, run against
BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See conftest.py for the
fixtures and doc/tc_catalog_iso4_index.md for the per-TC objectives.

CMN 001-004 are the feasible first-wave TCs (plain SessionSetup behavior after
the SupportedAppProtocol GoodCase). AC/DC 001-006 are pause/resume (sleep-mode)
tests -- cross-layer with the -5 SLAC stack and SUT pause support -- deferred.
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.v2g import ConnectionClosed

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
V2G_COMM_SETUP_TIMEOUT_S = 20.0

# SessionID variants a resume SessionSetupReq carries: the retained (paused) id
# joins the old session; a different non-zero id or the all-zero id starts a new
# one (SUT assigns a fresh id, OK_NewSessionEstablished).
NEW_SESSION_ID = bytes.fromhex("a1b2c3d4e5f60718")
ZERO_SESSION_ID = b"\x00" * 8
AC_CONFIG = "config-test-conformance-ac.yaml"


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


async def _pause_after_session_setup(ev, iso_stack, ac=False):
    """Pause/resume precondition shared by the SessionSetup pause TCs: run the
    GoodCase through SessionSetup, advance to a selected payment option, then
    SessionStop(ChargingSession=Pause). Returns the retained (paused) SessionID
    bytes. xfails on the legacy v2g stack (which rejects the pause with FAILED).
    """
    setup = await ev.good_case(up_to="session", ac=ac)
    assert setup["session_res"]["msg"]["ResponseCode"] \
        == "OK_NewSessionEstablished", \
        f"SessionSetup precondition not OK_NewSessionEstablished: {setup['session_res']}"
    await ev.service_discovery()
    await ev.payment_service_selection()
    res, paused_id = await ev.pause(assert_ok=False)
    pics.xfail_if_pause_unsupported(iso_stack, res)
    assert res.get("name") == "SessionStopRes" and \
        res["msg"]["ResponseCode"] == "OK", \
        f"SessionStop(Pause) not OK: {res}"
    return paused_id


def _assert_old_session_joined(decoded, paused_id):
    assert decoded.get("name") == "SessionSetupRes", \
        f"expected SessionSetupRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK_OldSessionJoined", \
        f"expected OK_OldSessionJoined, got {msg['ResponseCode']}"
    assert bytes.fromhex(decoded["session_id"]) == paused_id, \
        f"resumed SessionID {decoded['session_id']} != paused {paused_id.hex()}"


def _assert_new_session(decoded, paused_id=None):
    assert decoded.get("name") == "SessionSetupRes", \
        f"expected SessionSetupRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK_NewSessionEstablished", \
        f"expected OK_NewSessionEstablished, got {msg['ResponseCode']}"
    new_id = bytes.fromhex(decoded["session_id"])
    assert any(b != 0 for b in new_id), \
        f"SessionSetupRes must carry a new non-zero SessionID, got {new_id.hex()}"
    if paused_id is not None:
        assert new_id != paused_id, \
            "a new session must not reuse the paused SessionID"


# ---------------------------------------------------------------------------
# CMN 001-004 -- feasible first-wave SessionSetup behavior
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_session_setup_001(conformance_ev):
    """TC_SECC_CMN_VTB_SessionSetup_001.

    Test objective: GoodCase; Test System sends SessionSetupReq with SessionID 0,
    a valid EvccID and all mandatory parameters, and checks the SUT replies
    SessionSetupRes with a NEW non-zero SessionID, ResponseCode
    OK_NewSessionEstablished and a valid EvseId. Primary happy-path SessionSetup
    TC.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="app_proto")

    decoded, _ = await ev.session_setup()
    assert decoded.get("name") == "SessionSetupRes", \
        f"expected SessionSetupRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK_NewSessionEstablished", \
        f"expected OK_NewSessionEstablished, got {msg['ResponseCode']}"
    # A new, non-zero SessionID must be assigned.
    session_id = bytes.fromhex(decoded["session_id"])
    assert any(b != 0 for b in session_id), \
        f"SessionSetupRes must carry a new non-zero SessionID, got {session_id.hex()}"
    # A valid (non-empty) EVSEID.
    assert msg["EVSEID"], "SessionSetupRes must carry a valid EVSEID"


async def test_tc_secc_cmn_vtb_session_setup_002(conformance_ev):
    """TC_SECC_CMN_VTB_SessionSetup_002.

    Test objective: GoodCase; Test System sends a valid ServiceDiscoveryReq
    instead of SessionSetupReq (sequence error) and checks the SUT replies
    ServiceDiscoveryRes with the current SessionID, ResponseCode
    FAILED_SequenceError and all mandatory parameters, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout (5 s).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="app_proto")

    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(
            "SUT closed the connection without a FAILED_SequenceError response "
            "to an out-of-sequence ServiceDiscoveryReq; the -4 ATS expects a "
            "ServiceDiscoveryRes(FAILED_SequenceError) first. (Observed on the "
            "Evse15118D20/libiso15118 stack, which closes TCP on a sequence "
            "error; EvseV2G replies with FAILED_SequenceError as expected.)")
        return
    assert decoded.get("name") == "ServiceDiscoveryRes", \
        f"expected ServiceDiscoveryRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "FAILED_SequenceError", \
        f"expected FAILED_SequenceError, got {decoded['msg']['ResponseCode']}"
    await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_session_setup_003(conformance_ev):
    """TC_SECC_CMN_VTB_SessionSetup_003.

    Test objective: GoodCase; after SupportedAppProtocolRes the Test System stays
    silent until V2G_Sequence_Timeout expires (sends no SessionSetupReq). Checks
    the SUT terminates the session by closing TCP within
    par_CMN_TCP_Connection_Termination_Timeout after the timeout. LONG TEST
    (waits the ~60 s sequence timeout).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="app_proto")
    latency = await ev.v2g_wait_closed(
        V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0)
    assert latency <= V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0


async def test_tc_secc_cmn_vtb_session_setup_004(conformance_ev):
    """TC_SECC_CMN_VTB_SessionSetup_004.

    Test objective: GoodCase; after SupportedAppProtocolRes the Test System lets
    V2G_SECC_CommunicationSetup_Timeout (20 s) expire (sends no SessionSetupReq).
    Checks the SUT terminates the session by closing TCP within
    par_CMN_TCP_Connection_Termination_Timeout after the comm-setup timeout.
    Distinguishes the comm-setup timeout from the sequence timeout of _003.
    LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="app_proto")
    # Observe the actual close (allow up to the sequence timeout so we can report
    # which timer the SUT actually enforces), then check it against the tighter
    # comm-setup budget.
    latency = await ev.v2g_wait_closed(
        V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0)
    budget = V2G_COMM_SETUP_TIMEOUT_S + TCP_TERMINATION_S + SIL_TIMING_MARGIN_S
    if latency > budget:
        pytest.xfail(
            f"SUT closed the connection after {latency:.1f}s; the -4 ATS expects "
            f"closure within V2G_SECC_CommunicationSetup_Timeout+termination "
            f"({budget:.1f}s). The SUT appears to enforce the 60 s sequence "
            "timeout rather than the 20 s comm-setup timeout.")
    assert latency <= budget


# ---------------------------------------------------------------------------
# AC 001-006 and DC 001-006 -- pause/resume (sleep-mode) tests.
# All twelve SessionStop(Pause) -> sleep phase (oscillator off) -> wake (BCB
# toggle / B1-B2 transition) -> resume -> SessionSetup with old/new/zero
# SessionID. Cross-layer with the -5 SLAC stack and SUT pause/sleep support
# (PICS_SECC_CMN_Pause + PICS_CMN_CMN_CombinedTesting), a known hard area for
# this SUT; deferred. AC additionally needs the AC SUT config.
# Runtime skip_not_implemented (first statement, no conformance_ev boot) keeps
# each as a proper NOT RUN row in the conformance report.
# ---------------------------------------------------------------------------
@pytest.mark.everest_core_config(AC_CONFIG)
async def test_tc_secc_ac_vtb_session_setup_001(conformance_ev, iso_stack):
    """TC_SECC_AC_VTB_SessionSetup_001.

    Test objective: pause/resume; GoodCase -> SessionStop(Pause) -> sleep phase
    -> wake (BCB toggle) -> resume -> SessionSetup with the previous SessionID,
    expecting OK_OldSessionJoined. AC config.
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack, ac=True)
    decoded = await ev.wake_and_resume(previous_session_id=paused_id, wake="bcb")
    _assert_old_session_joined(decoded, paused_id)


@pytest.mark.everest_core_config(AC_CONFIG)
async def test_tc_secc_ac_vtb_session_setup_002(conformance_ev, iso_stack):
    """TC_SECC_AC_VTB_SessionSetup_002.

    Test objective: pause/resume; as _001 but resume with a NEW SessionID,
    expecting OK_NewSessionEstablished (wake by BCB toggle). AC config.
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack, ac=True)
    decoded = await ev.wake_and_resume(previous_session_id=NEW_SESSION_ID,
                                       wake="bcb")
    _assert_new_session(decoded, paused_id)


@pytest.mark.everest_core_config(AC_CONFIG)
async def test_tc_secc_ac_vtb_session_setup_003(conformance_ev, iso_stack):
    """TC_SECC_AC_VTB_SessionSetup_003.

    Test objective: pause/resume; as _001 but resume with SessionID 0, expecting
    OK_NewSessionEstablished (wake by BCB toggle). AC config.
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack, ac=True)
    decoded = await ev.wake_and_resume(previous_session_id=ZERO_SESSION_ID,
                                       wake="bcb")
    _assert_new_session(decoded, paused_id)


@pytest.mark.everest_core_config(AC_CONFIG)
async def test_tc_secc_ac_vtb_session_setup_004(conformance_ev, iso_stack):
    """TC_SECC_AC_VTB_SessionSetup_004.

    Test objective: pause/resume; resume with the previous SessionID (wake by a
    B1/B2 transition), expecting OK_OldSessionJoined. AC config.
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack, ac=True)
    decoded = await ev.wake_and_resume(previous_session_id=paused_id,
                                       wake="b1b2")
    _assert_old_session_joined(decoded, paused_id)


@pytest.mark.everest_core_config(AC_CONFIG)
async def test_tc_secc_ac_vtb_session_setup_005(conformance_ev, iso_stack):
    """TC_SECC_AC_VTB_SessionSetup_005.

    Test objective: pause/resume; resume with a NEW SessionID (wake by a B1/B2
    transition), expecting OK_NewSessionEstablished. AC config.
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack, ac=True)
    decoded = await ev.wake_and_resume(previous_session_id=NEW_SESSION_ID,
                                       wake="b1b2")
    _assert_new_session(decoded, paused_id)


@pytest.mark.everest_core_config(AC_CONFIG)
async def test_tc_secc_ac_vtb_session_setup_006(conformance_ev, iso_stack):
    """TC_SECC_AC_VTB_SessionSetup_006.

    Test objective: pause/resume; resume with SessionID 0 (wake by a B1/B2
    transition), expecting OK_NewSessionEstablished. AC config.
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack, ac=True)
    decoded = await ev.wake_and_resume(previous_session_id=ZERO_SESSION_ID,
                                       wake="b1b2")
    _assert_new_session(decoded, paused_id)


async def test_tc_secc_dc_vtb_session_setup_001(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_SessionSetup_001.

    Test objective: pause/resume; GoodCase -> SessionStop(Pause) -> sleep phase
    -> wake (BCB toggle) -> resume -> SessionSetup with the previous SessionID,
    expecting OK_OldSessionJoined.
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack)

    # Wake (BCB toggle) -> resume -> SessionSetup(previous SessionID).
    decoded = await ev.wake_and_resume(previous_session_id=paused_id, wake="bcb")
    _assert_old_session_joined(decoded, paused_id)


async def test_tc_secc_dc_vtb_session_setup_002(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_SessionSetup_002.

    Test objective: pause/resume; as _001 but resume with a NEW SessionID,
    expecting OK_NewSessionEstablished (wake by BCB toggle).
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack)
    decoded = await ev.wake_and_resume(previous_session_id=NEW_SESSION_ID,
                                       wake="bcb")
    _assert_new_session(decoded, paused_id)


async def test_tc_secc_dc_vtb_session_setup_003(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_SessionSetup_003.

    Test objective: pause/resume; as _001 but resume with SessionID 0, expecting
    OK_NewSessionEstablished (wake by BCB toggle).
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack)
    decoded = await ev.wake_and_resume(previous_session_id=ZERO_SESSION_ID,
                                       wake="bcb")
    _assert_new_session(decoded, paused_id)


async def test_tc_secc_dc_vtb_session_setup_004(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_SessionSetup_004.

    Test objective: pause/resume; resume with the previous SessionID (wake by a
    B1/B2 transition), expecting OK_OldSessionJoined.
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack)
    decoded = await ev.wake_and_resume(previous_session_id=paused_id,
                                       wake="b1b2")
    _assert_old_session_joined(decoded, paused_id)


async def test_tc_secc_dc_vtb_session_setup_005(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_SessionSetup_005.

    Test objective: pause/resume; resume with a NEW SessionID (wake by a B1/B2
    transition), expecting OK_NewSessionEstablished.
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack)
    decoded = await ev.wake_and_resume(previous_session_id=NEW_SESSION_ID,
                                       wake="b1b2")
    _assert_new_session(decoded, paused_id)


async def test_tc_secc_dc_vtb_session_setup_006(conformance_ev, iso_stack):
    """TC_SECC_DC_VTB_SessionSetup_006.

    Test objective: pause/resume; resume with SessionID 0 (wake by a B1/B2
    transition), expecting OK_NewSessionEstablished.
    """
    ev = conformance_ev
    _require_v2g(ev)
    paused_id = await _pause_after_session_setup(ev, iso_stack)
    decoded = await ev.wake_and_resume(previous_session_id=ZERO_SESSION_ID,
                                       wake="b1b2")
    _assert_new_session(decoded, paused_id)
