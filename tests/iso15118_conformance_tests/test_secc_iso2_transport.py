# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, transport layer -- sections 8 (V2GTP) and 9
(SDP). Three TC groups, all TC_SECC_CMN_VTB_*:

  * V2GTPSessionSetup (5)  -- section 8.2, Annex C.1: the V2GTP 8-byte framing
    header applied to a V2G (SessionSetup) message over TCP. _001 is the valid
    header; _002.._005 tamper payloadLength / payloadType / protocolVersion /
    invProtocolVersion and the SUT must ignore the frame (V2G_Msg_Timeout).
  * V2GTPSDP (5)           -- section 8.2, Annex C.1: the same framing header
    applied to the SDP request over UDP. _001 valid; _002.._005 tamper the four
    header fields and the SUT must not answer.
  * SDP (7)                -- section 9.2, Annex D.1: SECC discovery-protocol
    semantics (security/transport option negotiation, comm-setup timeout).

Test System is the pytest process driving a scripted EV over the V2G wire; the
SUT is a full EVerest DC charger (config-test-conformance-dc.yaml), eIM, TLS
off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G) via the
iso_implementation parametrization. See conftest.py for the fixtures,
doc/tc_catalog_iso4_wave6.md for the per-TC extraction and findings.

The transport groups are independent of the -2 application flow: the SDP /
V2GTPSDP TCs only need a matched SLAC link (good_case up_to="matched"); the
V2GTPSessionSetup TCs need the SupportedAppProtocol GoodCase
(good_case up_to="app_proto").
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.v2g import (
    ConnectionClosed,
    SECURITY_TLS, SECURITY_NO_TRANSPORT, TRANSPORT_TCP,
    PT_SAP, PT_SDP_RESPONSE, V2GTP_VERSION, V2GTP_INVERSE_VERSION,
)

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
# V2G_SECC_CommunicationSetup_Timeout (20 s).
V2G_COMM_SETUP_TIMEOUT_S = 20.0
# Window used to confirm the SUT produced NO SDP response to a malformed /
# post-timeout request (a single retry so the negative case stays quick).
SDP_NO_RESPONSE_S = 2.0
# V2G_Msg_Timeout window (par_V2G_EVCC_Msg_Timeout_* ~2 s) plus a SIL margin: the
# V2GTPSessionSetup framing TCs assert no SessionSetupRes arrives within it.
NO_RESPONSE_WINDOW_S = 4.0

SDP_RESPONSE_PAYLOAD_LEN = 20  # 16-byte IPv6 + 2-byte port + security + transport


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


async def _assert_no_sdp_response(ev, **overrides):
    """Send an SDP request (optionally with tampered header/fields) and return
    True if the SUT correctly stayed silent, False if it answered anyway."""
    try:
        await ev.sdp_discover(retries=1, timeout_s=SDP_NO_RESPONSE_S, **overrides)
    except TimeoutError:
        return True   # no response -- conformant
    return False      # SUT answered


async def _assert_no_session_setup_res(ev):
    """After a malformed-V2GTP SessionSetupReq, confirm the SUT did not answer
    with a valid SessionSetupRes within the V2G_Msg_Timeout window. A timeout, a
    closed connection or undecodable bytes all count as "ignored"."""
    try:
        _v, _iv, _pt, payload, _rx = await ev.recv_v2gtp(
            timeout_s=NO_RESPONSE_WINDOW_S)
    except (TimeoutError, ConnectionClosed, ConnectionError, OSError):
        return  # ignored / connection closed -- SUT did not answer the frame
    try:
        decoded = ev.iso2.exi.decode("iso2", payload)
    except Exception:
        return  # undecodable -- not a valid response
    name = decoded.get("name")
    assert name != "SessionSetupRes", (
        f"SUT answered a malformed-V2GTP-header SessionSetupReq with a valid "
        f"SessionSetupRes; the -4 ATS requires it to ignore the frame. Got: "
        f"{decoded}")


# ===========================================================================
# Section 8.2 -- V2GTPSessionSetup (V2GTP framing over a V2G message, TCP)
# ===========================================================================
async def test_tc_secc_cmn_vtb_v2gtp_session_setup_001(conformance_ev):
    """TC_SECC_CMN_VTB_V2GTPSessionSetup_001.

    Test objective: GoodCase; the Test System sends a SessionSetupReq with the
    V2GTP header protocolVersion=0x01, invProtocolVersion=0xFE and
    payloadType=0x8001 (valid header for V2G message content), and checks the SUT
    answers a SessionSetupRes framed with protocolVersion=0x01,
    invProtocolVersion=0xFE and payloadType=0x8001.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="app_proto")

    await ev.send_session_setup_framed()  # valid header, send-only
    version, inverse, payload_type, payload, _ = await ev.recv_v2gtp(
        timeout_s=5.0)
    assert version == V2GTP_VERSION, \
        f"response protocolVersion must be 0x01, got 0x{version:02x}"
    assert inverse == V2GTP_INVERSE_VERSION, \
        f"response invProtocolVersion must be 0xFE, got 0x{inverse:02x}"
    assert payload_type == PT_SAP, \
        f"response payloadType must be 0x8001, got 0x{payload_type:04x}"
    decoded = ev.iso2.exi.decode("iso2", payload)
    assert decoded.get("name") == "SessionSetupRes", \
        f"expected SessionSetupRes in the framed response, got {decoded}"


async def test_tc_secc_cmn_vtb_v2gtp_session_setup_002(conformance_ev):
    """TC_SECC_CMN_VTB_V2GTPSessionSetup_002.

    Test objective: the Test System sends a SessionSetupReq whose V2GTP header
    carries an invalid payloadLength=0x00000000, and checks the SUT ignores the
    message (detected by the Test System as a V2G_Msg_Timeout -- no
    SessionSetupRes).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="app_proto")

    await ev.send_session_setup_framed(declared_length=0)
    await _assert_no_session_setup_res(ev)


async def test_tc_secc_cmn_vtb_v2gtp_session_setup_003(conformance_ev):
    """TC_SECC_CMN_VTB_V2GTPSessionSetup_003.

    Test objective: the Test System sends a SessionSetupReq whose V2GTP header
    carries an invalid payloadType=0x7001, and checks the SUT ignores the message
    (V2G_Msg_Timeout). Cross-reference libiso15118 finding F-001 (the SECC read
    path used to dispatch without validating payloadType); this asserts the fix
    holds at SIL level.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="app_proto")

    await ev.send_session_setup_framed(payload_type=0x7001)
    await _assert_no_session_setup_res(ev)


async def test_tc_secc_cmn_vtb_v2gtp_session_setup_004(conformance_ev):
    """TC_SECC_CMN_VTB_V2GTPSessionSetup_004.

    Test objective: the Test System sends a SessionSetupReq whose V2GTP header
    carries an invalid protocolVersion=0xFF, and checks the SUT ignores the
    message (V2G_Msg_Timeout).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="app_proto")

    await ev.send_session_setup_framed(version=0xFF)
    await _assert_no_session_setup_res(ev)


async def test_tc_secc_cmn_vtb_v2gtp_session_setup_005(conformance_ev):
    """TC_SECC_CMN_VTB_V2GTPSessionSetup_005.

    Test objective: the Test System sends a SessionSetupReq whose V2GTP header
    carries an invalid invProtocolVersion=0xFF, and checks the SUT ignores the
    message (V2G_Msg_Timeout).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="app_proto")

    await ev.send_session_setup_framed(inverse_version=0xFF)
    await _assert_no_session_setup_res(ev)


# ===========================================================================
# Section 8.2 -- V2GTPSDP (V2GTP framing over the SDP request, UDP)
# ===========================================================================
async def test_tc_secc_cmn_vtb_v2gtpsdp_001(conformance_ev):
    """TC_SECC_CMN_VTB_V2GTPSDP_001.

    Test objective: GoodCase; the Test System sends a valid SDP request with the
    V2GTP header protocolVersion=0x01, invProtocolVersion=0xFE and
    payloadType=0x9000, and checks the SUT answers an SDP response with
    protocolVersion=0x01, invProtocolVersion=0xFE, payloadType=0x9001 and
    payloadLength=0x00000014 (20).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    resp = await ev.sdp_discover(security=SECURITY_NO_TRANSPORT,
                                 transport=TRANSPORT_TCP)
    assert resp.version == V2GTP_VERSION, \
        f"SDP response protocolVersion must be 0x01, got 0x{resp.version:02x}"
    assert resp.inverse_version == V2GTP_INVERSE_VERSION, \
        f"SDP response invProtocolVersion must be 0xFE, got " \
        f"0x{resp.inverse_version:02x}"
    assert resp.payload_type == PT_SDP_RESPONSE, \
        f"SDP response payloadType must be 0x9001, got 0x{resp.payload_type:04x}"
    assert resp.payload_length == SDP_RESPONSE_PAYLOAD_LEN, \
        f"SDP response payloadLength must be 20, got {resp.payload_length}"
    ev.record_value("SDP response payloadLength", resp.payload_length, "byte",
                    expected=SDP_RESPONSE_PAYLOAD_LEN)
    ev.record_value("SDP advertised TCP port", resp.port)


async def test_tc_secc_cmn_vtb_v2gtpsdp_002(conformance_ev):
    """TC_SECC_CMN_VTB_V2GTPSDP_002.

    Test objective: the Test System sends an SDP request whose V2GTP header
    carries an invalid payloadLength=0x00000000, and checks the SUT ignores it
    (no SDP response, detected as an SDP message timeout).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    if not await _assert_no_sdp_response(ev, declared_length=0):
        pytest.xfail(
            "SUT answered an SDP request with an invalid payloadLength=0; the "
            "-4 ATS requires it to ignore the frame. (Wave-6 finding #2: the "
            "libiso15118/Evse15118D20 SDP server validates protocolVersion / "
            "invProtocolVersion / payloadType via V2GTP20_ReadHeader but NOT the "
            "payloadLength field, so it answers regardless; EvseV2G validates "
            "payloadLength==2 and correctly stays silent.)")


async def test_tc_secc_cmn_vtb_v2gtpsdp_003(conformance_ev):
    """TC_SECC_CMN_VTB_V2GTPSDP_003.

    Test objective: the Test System sends an SDP request whose V2GTP header
    carries an invalid payloadType=0x7000, and checks the SUT ignores it (SDP
    message timeout).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    assert await _assert_no_sdp_response(ev, payload_type=0x7000), \
        "SUT answered an SDP request with an invalid payloadType=0x7000"


async def test_tc_secc_cmn_vtb_v2gtpsdp_004(conformance_ev):
    """TC_SECC_CMN_VTB_V2GTPSDP_004.

    Test objective: the Test System sends an SDP request whose V2GTP header
    carries an invalid protocolVersion=0xFF, and checks the SUT ignores it (SDP
    message timeout).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    assert await _assert_no_sdp_response(ev, version=0xFF), \
        "SUT answered an SDP request with an invalid protocolVersion=0xFF"


async def test_tc_secc_cmn_vtb_v2gtpsdp_005(conformance_ev):
    """TC_SECC_CMN_VTB_V2GTPSDP_005.

    Test objective: the Test System sends an SDP request whose V2GTP header
    carries an invalid invProtocolVersion=0xFF, and checks the SUT ignores it
    (SDP message timeout).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    assert await _assert_no_sdp_response(ev, inverse_version=0xFF), \
        "SUT answered an SDP request with an invalid invProtocolVersion=0xFF"


# ===========================================================================
# Section 9.2 -- SDP (SECC discovery-protocol semantics)
# ===========================================================================
async def test_tc_secc_cmn_vtb_sdp_001(conformance_ev):
    """TC_SECC_CMN_VTB_SDP_001.

    Test objective: GoodCase (eIM / no-TLS); the Test System sends an SDP request
    with Security=0x10 (no transport security) and TransportProtocol=0x00 (TCP),
    and checks the SUT answers an SDP response with Security=0x10,
    TransportProtocol=0x00 and a valid port + IP address. Primary happy-path SDP
    TC for the eIM/TLS-off SUT.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    resp = await ev.sdp_discover(security=SECURITY_NO_TRANSPORT,
                                 transport=TRANSPORT_TCP)
    assert resp.security == SECURITY_NO_TRANSPORT, \
        f"expected Security=0x10 (no-TLS), got 0x{resp.security:02x}"
    assert resp.transport == TRANSPORT_TCP, \
        f"expected TransportProtocol=0x00 (TCP), got 0x{resp.transport:02x}"
    assert resp.port and resp.addr, \
        f"SDP response must carry a valid port + IP, got {resp}"
    ev.record_value("SDP advertised TCP port", resp.port)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_sdp_002(conformance_ev, iso_stack):
    """TC_SECC_CMN_VTB_SDP_002.

    Test objective: GoodCase; SDP request with Security=0x00 (TLS) and
    TransportProtocol=0x00, expecting an SDP response announcing Security=0x00
    (TLS). Requires PIXIT_SECC_CMN_TLS := true.

    Runs against the PnC/TLS SUT config: the SUT runs a TLS server, so a
    TLS-requesting SDP must be answered with Security=0x00 and the TLS port.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    resp = await ev.sdp_discover(security=SECURITY_TLS, transport=TRANSPORT_TCP)
    assert resp.transport == TRANSPORT_TCP, \
        f"expected TransportProtocol=0x00 (TCP), got 0x{resp.transport:02x}"
    assert resp.security == SECURITY_TLS, \
        f"expected Security=0x00 (TLS) from the TLS-configured SUT, got " \
        f"0x{resp.security:02x}: {resp}"
    assert resp.port and resp.addr, \
        f"SDP response must carry a valid port + IP, got {resp}"
    ev.record_value("SDP advertised TLS port", resp.port)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_sdp_003(conformance_ev, iso_stack):
    """TC_SECC_CMN_VTB_SDP_003.

    Test objective: GoodCase; SDP request with Security=0x00 (TLS) and
    TransportProtocol=0x00 under Plug-and-Charge (PICS IdentificationMode :=
    pnC), expecting an SDP response announcing Security=0x00 (TLS).

    Runs against the PnC/TLS SUT config (Contract + TLS): same TLS SDP
    advertisement as _002, under the Plug-and-Charge configuration.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    resp = await ev.sdp_discover(security=SECURITY_TLS, transport=TRANSPORT_TCP)
    assert resp.transport == TRANSPORT_TCP, \
        f"expected TransportProtocol=0x00 (TCP), got 0x{resp.transport:02x}"
    assert resp.security == SECURITY_TLS, \
        f"expected Security=0x00 (TLS) under PnC, got 0x{resp.security:02x}: {resp}"
    assert resp.port and resp.addr, \
        f"SDP response must carry a valid port + IP, got {resp}"


async def test_tc_secc_cmn_vtb_sdp_004(conformance_ev):
    """TC_SECC_CMN_VTB_SDP_004.

    Test objective: GoodCase; the Test System waits until
    V2G_SECC_CommunicationSetup_Timeout (20 s) has expired on the SUT side
    without opening a TCP connection, then sends a valid SDP request with
    Security=0x10 and TransportProtocol=0x00 and checks the SUT has stopped the
    SDP server and does not respond. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    # Do NOT open the TCP connection; let the comm-setup timer lapse.
    await asyncio.sleep(V2G_COMM_SETUP_TIMEOUT_S + SIL_TIMING_MARGIN_S)
    if not await _assert_no_sdp_response(ev, security=SECURITY_NO_TRANSPORT,
                                         transport=TRANSPORT_TCP):
        pytest.xfail(
            "SUT still answered SDP after V2G_SECC_CommunicationSetup_Timeout "
            "(20 s) elapsed with no TCP connection; the -4 ATS expects it to "
            "stop the SDP server. (Wave-6 finding #3: both stacks keep the SDP "
            "multicast server up for the whole module lifetime -- the "
            "comm-setup timeout is not enforced at the SDP layer.)")


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_sdp_005(conformance_ev, iso_stack):
    """TC_SECC_CMN_VTB_SDP_005.

    Test objective: as SDP_004 (comm-setup-timeout -> SDP server stops) but for
    the TLS-configured run (Security=0x00, PIXIT_SECC_CMN_TLS := true). LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    await asyncio.sleep(V2G_COMM_SETUP_TIMEOUT_S + SIL_TIMING_MARGIN_S)
    if not await _assert_no_sdp_response(ev, security=SECURITY_TLS,
                                         transport=TRANSPORT_TCP):
        pytest.xfail(
            "SUT still answered a TLS SDP request after "
            "V2G_SECC_CommunicationSetup_Timeout (20 s) elapsed with no TCP "
            "connection; the -4 ATS expects it to stop the SDP server. (Wave-6 "
            "finding #3: both stacks keep the SDP multicast server up for the "
            "whole module lifetime -- the comm-setup timeout is not enforced at "
            "the SDP layer.)")


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_sdp_006(conformance_ev, iso_stack):
    """TC_SECC_CMN_VTB_SDP_006.

    Test objective: as SDP_004 (comm-setup-timeout -> SDP server stops) but under
    Plug-and-Charge (PICS IdentificationMode := pnC). LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    await asyncio.sleep(V2G_COMM_SETUP_TIMEOUT_S + SIL_TIMING_MARGIN_S)
    if not await _assert_no_sdp_response(ev, security=SECURITY_TLS,
                                         transport=TRANSPORT_TCP):
        pytest.xfail(
            "SUT still answered a TLS SDP request under PnC after "
            "V2G_SECC_CommunicationSetup_Timeout (20 s) elapsed; the -4 ATS "
            "expects it to stop the SDP server. (Wave-6 finding #3: both stacks "
            "keep the SDP multicast server up for the whole module lifetime.)")


async def test_tc_secc_cmn_vtb_sdp_007(conformance_ev):
    """TC_SECC_CMN_VTB_SDP_007.

    Test objective: GoodCase (eIM / no-TLS); the Test System sends an SDP request
    with Security=0x00 (TLS requested) and TransportProtocol=0x00, and checks the
    SUT -- which offers only no-transport-security -- answers an SDP response
    announcing Security=0x10 (no TLS), TransportProtocol=0x00 and a valid port +
    IP. This is the transport-security-negotiation (mismatch) case that matters
    for the TCP-only SUT: a TLS-requesting EV must be told to fall back to plain
    TCP.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="matched")

    resp = await ev.sdp_discover(security=SECURITY_TLS, transport=TRANSPORT_TCP)
    assert resp.transport == TRANSPORT_TCP, \
        f"expected TransportProtocol=0x00 (TCP), got 0x{resp.transport:02x}"
    if resp.security == SECURITY_TLS:
        pytest.xfail(
            "SUT echoed the requested Security=0x00 (TLS) instead of announcing "
            "its actually-supported no-TLS option (0x10); a TLS-requesting EV "
            "would then attempt TLS to a plain-TCP endpoint. (Wave-6 finding #1: "
            "the libiso15118/Evse15118D20 SDP server copies the requested "
            "security byte verbatim into the response; EvseV2G correctly "
            "downgrades to Security=0x10 (NO-TLS).)")
    assert resp.security == SECURITY_NO_TRANSPORT, \
        f"expected Security=0x10 (no-TLS fallback), got 0x{resp.security:02x}"
    assert resp.port and resp.addr, \
        f"SDP response must carry a valid port + IP, got {resp}"
    ev.record_value("SDP advertised TCP port", resp.port)
