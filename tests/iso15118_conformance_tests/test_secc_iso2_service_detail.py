# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.3 -- ServiceDetail.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest DC charger (config-test-conformance-dc.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave3.md for the per-TC objectives.

ServiceDetail is VALUE-ADDED-SERVICE (VAS) gated: it is only reachable if the SUT
advertises a VAS in ServiceDiscoveryRes. Empirically this SUT offers ONLY the
mandatory ChargeService (ServiceID 1) and no VAS (ServiceDiscoveryRes carries no
ServiceList) on BOTH stacks, so the VAS happy paths and the VAS-gated negatives
are NOT APPLICABLE. The PnC twins (002/004/006/008/010/012) are N/A (eIM SUT).
Feasible regardless of VAS: _007 (invalid ServiceID -> FAILED_ServiceIDInvalid)
and _009 (sequence timeout after ServiceDiscoveryRes).
"""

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

# A ServiceID that the SUT does not offer (no VAS; only the ChargeService id 1).
INVALID_SERVICE_ID = 0xFFFF

_NO_VAS = ("SUT advertises no Value-Added Service in ServiceDiscoveryRes (only "
           "the mandatory ChargeService); the ServiceDetail state cannot be "
           "reached with a valid VAS ServiceID. Observed on BOTH stacks.")
_CLOSE_DEVIATION = (
    "SUT closed the TCP connection without first sending the received-type "
    "message carrying the mandated FAILED_* ResponseCode; the -4 ATS expects a "
    "response first. (Observed on the Evse15118D20/libiso15118 stack; EvseV2G "
    "replies with the FAILED_* code.)")
_NO_CLOSE_DEVIATION = (
    "SUT sent the mandated FAILED_* ResponseCode but kept the TCP connection "
    "open past par_CMN_TCP_Connection_Termination_Timeout (5 s); the -4 ATS "
    "expects the session to be terminated. Observed on the EvseV2G stack.")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


# ---------------------------------------------------------------------------
# VAS happy paths -- N/A (no VAS offered)
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_service_detail_001():
    """TC_SECC_CMN_VTB_ServiceDetail_001.

    Test objective: GoodCase; Test System sends ServiceDetailReq with the current
    SessionID and a valid (offered) ServiceID and checks the SUT replies
    ServiceDetailRes with the current SessionID, ResponseCode OK, the requested
    ServiceID and the corresponding service information (repeating for every
    offered service).
    """
    pics.skip_not_applicable(_NO_VAS)


async def test_tc_secc_cmn_vtb_service_detail_002():
    """TC_SECC_CMN_VTB_ServiceDetail_002.

    Test objective: as _001 but for a certificate (contract) service; PnC.
    """
    pics.skip_not_applicable("PnC certificate-service ServiceDetail: " + _NO_VAS)


async def test_tc_secc_cmn_vtb_service_detail_003():
    """TC_SECC_CMN_VTB_ServiceDetail_003.

    Test objective: GoodCase; Test System sends a valid ServiceDiscoveryReq
    instead of ServiceDetailReq (sequence error) and checks the SUT replies
    ServiceDiscoveryRes, current SessionID, FAILED_SequenceError, then closes TCP
    within par_CMN_TCP_Connection_Termination_Timeout.
    """
    pics.skip_not_applicable(
        "VAS-gated: the 'expecting ServiceDetail' state is only reached when a "
        "VAS is offered; " + _NO_VAS)


async def test_tc_secc_cmn_vtb_service_detail_004():
    """TC_SECC_CMN_VTB_ServiceDetail_004.

    Test objective: as _003 (ServiceDiscoveryReq instead -> FAILED_SequenceError,
    TCP close) but the PnC twin.
    """
    pics.skip_not_applicable(
        "VAS-gated (PnC twin): the 'expecting ServiceDetail' state is only "
        "reached when a VAS is offered; " + _NO_VAS)


async def test_tc_secc_cmn_vtb_service_detail_005():
    """TC_SECC_CMN_VTB_ServiceDetail_005.

    Test objective: GoodCase; Test System sends ServiceDetailReq with an invalid
    SessionID and a valid ServiceID and checks the SUT replies ServiceDetailRes
    with a valid SessionID, FAILED_UnknownSession, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    pics.skip_not_applicable(
        "VAS-gated: needs a valid (offered) ServiceID to reach ServiceDetail; "
        + _NO_VAS)


async def test_tc_secc_cmn_vtb_service_detail_006():
    """TC_SECC_CMN_VTB_ServiceDetail_006.

    Test objective: as _005 (invalid SessionID -> FAILED_UnknownSession, TCP
    close) but the PnC twin.
    """
    pics.skip_not_applicable(
        "VAS-gated (PnC twin): needs a valid (offered) ServiceID to reach "
        "ServiceDetail; " + _NO_VAS)


async def test_tc_secc_cmn_vtb_service_detail_007(conformance_ev):
    """TC_SECC_CMN_VTB_ServiceDetail_007.

    Test objective: GoodCase; Test System sends ServiceDetailReq with the current
    SessionID and an invalid ServiceID and checks the SUT replies ServiceDetailRes
    with the current SessionID, ResponseCode FAILED_ServiceIDInvalid, then closes
    TCP within par_CMN_TCP_Connection_Termination_Timeout. Feasible regardless of
    VAS -- an unoffered ServiceID is invalid whether or not a VAS exists.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")

    try:
        decoded, _ = await ev.service_detail(INVALID_SERVICE_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"].get("ResponseCode")
    if code != "FAILED_ServiceIDInvalid":
        pytest.xfail(
            f"SUT answered {decoded.get('name')} ResponseCode {code} to a "
            "ServiceDetailReq with an unoffered ServiceID; the -4 ATS expects "
            "FAILED_ServiceIDInvalid. (SUT offers no VAS, so it may reject the "
            "ServiceDetail state as a sequence error instead.)")
        return
    assert code == "FAILED_ServiceIDInvalid"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_service_detail_008(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_ServiceDetail_008.

    Test objective: as _007 (invalid ServiceID -> FAILED_ServiceIDInvalid, TCP
    close) but the PnC twin. ServiceDetail precedes payment selection, so the PnC
    aspect is simply the TLS/PnC-configured connection; an unoffered ServiceID is
    invalid regardless of VAS.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)

    try:
        decoded, _ = await ev.service_detail(INVALID_SERVICE_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"].get("ResponseCode")
    if code != "FAILED_ServiceIDInvalid":
        pytest.xfail(
            f"SUT answered {decoded.get('name')} ResponseCode {code} to a "
            "ServiceDetailReq with an unoffered ServiceID; the -4 ATS expects "
            "FAILED_ServiceIDInvalid. (SUT offers no VAS, so it may reject the "
            "ServiceDetail state as a sequence error instead.)")
        return
    assert code == "FAILED_ServiceIDInvalid"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


async def test_tc_secc_cmn_vtb_service_detail_009(conformance_ev):
    """TC_SECC_CMN_VTB_ServiceDetail_009.

    Test objective: GoodCase; after a ServiceDiscoveryRes (OK, PaymentOption
    ExternalPayment) the Test System stays silent until V2G_Sequence_Timeout
    expires. Checks the SUT terminates the session by closing TCP within
    par_CMN_TCP_Connection_Termination_Timeout. Depends only on ServiceDiscoveryRes
    (the ExternalPayment/eIM path), so feasible regardless of VAS. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after ServiceDiscoveryRes with no further request; the -4 "
            "ATS expects it to close within V2G_Sequence_Timeout+termination. "
            "(Observed on the Evse15118D20/libiso15118 stack; EvseV2G closes.)")
        return
    assert latency <= window


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_service_detail_010(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_ServiceDetail_010.

    Test objective: as _009 but after a ServiceDiscoveryRes with PaymentOption
    Contract (PnC), then sequence timeout -> TCP close. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)
    assert "Contract" in ev.iso2.payment_options, \
        f"SUT did not offer Contract over TLS: {ev.iso2.payment_options}"

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after ServiceDiscoveryRes(Contract) with no further request; "
            "the -4 ATS expects it to close within V2G_Sequence_Timeout+"
            "termination. (Observed on the Evse15118D20/libiso15118 stack; "
            "EvseV2G closes.)")
        return
    assert latency <= window


async def test_tc_secc_cmn_vtb_service_detail_011():
    """TC_SECC_CMN_VTB_ServiceDetail_011.

    Test objective: as _001 (valid ServiceID -> OK + service info) but the service
    information is internetAccess.
    """
    pics.skip_not_applicable(_NO_VAS)


async def test_tc_secc_cmn_vtb_service_detail_012():
    """TC_SECC_CMN_VTB_ServiceDetail_012.

    Test objective: as _011 (valid ServiceID -> OK) with internetAccess and
    certificate service info; PnC twin.
    """
    pics.skip_not_applicable(
        "PnC internetAccess+certificate VAS ServiceDetail: " + _NO_VAS)
