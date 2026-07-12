# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.1.1 -- SupportedAppProtocol (AC).

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest AC charger (config-test-conformance-ac.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
conftest.py for the environment / probe / PLC-link / exi_codec fixtures.

The SupportedAppProtocol handshake (SDP -> TCP -> SupportedAppProtocolReq) runs
before any AC/DC energy-transfer negotiation, so the message exchange mirrors the
CMN/DC happy path (test_secc_iso2_supported_app_protocol.py); the AC ordinal just
exercises it against the AC SUT config.
"""

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics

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

OK_CODES = ("OK_SuccessfulNegotiation",
            "OK_SuccessfulNegotiationWithMinorDeviation")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


def _response_code(decoded):
    assert decoded.get("name") == "supportedAppProtocolRes", \
        f"expected supportedAppProtocolRes, got {decoded.get('name')}: {decoded}"
    return decoded["msg"]["ResponseCode"]


async def test_tc_secc_ac_vtb_supported_app_protocol_001(conformance_ev):
    """TC_SECC_AC_VTB_SupportedAppProtocol_001.

    Test objective: GoodCase (eIM / no-TLS) against the AC SUT; Test System sends
    a valid SupportedAppProtocolReq including the ISO namespace
    urn:iso:15118:2:2013:MsgDef and all mandatory parameters, and checks the SUT
    replies SupportedAppProtocolRes with ResponseCode OK_SuccessfulNegotiation or
    OK_SuccessfulNegotiationWithMinorDeviation and a valid SchemaID. Primary
    happy-path handshake TC for the AC/eIM/TLS-off SUT.
    """
    ev = conformance_ev
    _require_v2g(ev)
    # The handshake completes before energy-transfer-mode selection, so this is
    # driven identically to the CMN/DC happy path -- only the SUT config differs.
    await ev.good_case(up_to="connected")

    decoded, latency = await ev.supported_app_protocol()
    code = _response_code(decoded)
    assert code in OK_CODES, \
        f"expected an OK_* negotiation code, got {code}: {decoded}"
    assert "SchemaID" in decoded["msg"], \
        f"SupportedAppProtocolRes must carry the negotiated SchemaID: {decoded}"
    # Numeric field checked: the negotiated SchemaID echoed by the SUT.
    ev.record_value("Negotiated SchemaID", decoded["msg"]["SchemaID"])
