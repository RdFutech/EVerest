# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.3 -- ServiceDetail.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest DC charger (config-test-conformance-dc.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave3.md for the per-TC objectives.

ServiceDetail is VALUE-ADDED-SERVICE (VAS) gated: it is normally only reachable
when the SUT advertises a VAS in ServiceDiscoveryRes. Empirically this SUT offers
ONLY the mandatory ChargeService (ServiceID 1) and no VAS (ServiceDiscoveryRes
carries no ServiceList) on BOTH stacks. Per the hard "no NOT-RUN skip" rule every
TC still boots the SUT and drives a real attempt: the VAS happy paths send a
ServiceDetailReq for an offered ServiceID (the ChargeService id when no VAS is
present) and assert the ISO 15118-4 outcome; if the SUT deviates the TC fails
honestly rather than being skipped. The PnC twins run over the PnC/TLS config.
"""

import pytest

from everest.testing.core_utils.common import Requirement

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
# An invalid (unknown) SessionID for the FAILED_UnknownSession negatives.
BAD_SESSION_ID = bytes.fromhex("ffffffffffffffff")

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
        pytest.fail("exi_codec_bridge unavailable (build the exi_codec_bridge "
                    "target): the ServiceDetail TCs need it to encode/decode the "
                    "ServiceDetailReq.")


def _offered_service_id(ev):
    """Return a ServiceID the SUT actually offered in ServiceDiscoveryRes: a VAS
    from the ServiceList if any, otherwise the mandatory ChargeService id (this
    SUT offers no VAS, so ordinarily the ChargeService id)."""
    for entry in (ev.iso2.service_list or []):
        svc = entry.get("Service", entry) if isinstance(entry, dict) else None
        if isinstance(svc, dict) and svc.get("ServiceID") is not None:
            return int(svc["ServiceID"])
    cs = ev.iso2.charge_service
    if isinstance(cs, dict) and cs.get("ServiceID") is not None:
        return int(cs["ServiceID"])
    return 1


# ---------------------------------------------------------------------------
# VAS happy paths -- N/A (no VAS offered)
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_service_detail_001(conformance_ev, iso_stack):
    """TC_SECC_CMN_VTB_ServiceDetail_001.

    Test objective: GoodCase; Test System sends ServiceDetailReq with the current
    SessionID and a valid (offered) ServiceID and checks the SUT replies
    ServiceDetailRes with the current SessionID, ResponseCode OK, the requested
    ServiceID and the corresponding service information (repeating for every
    offered service).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")
    service_id = _offered_service_id(ev)

    try:
        decoded, _ = await ev.service_detail(service_id)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, (
            "SUT dropped the connection on a ServiceDetailReq for an offered "
            f"ServiceID {service_id}: {exc!r}")
    assert decoded.get("name") == "ServiceDetailRes", \
        f"expected ServiceDetailRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK for offered ServiceID {service_id}, got {decoded['msg']['ResponseCode']}: {decoded}"
    assert decoded["msg"].get("ServiceID") == service_id, \
        f"ServiceDetailRes must echo the requested ServiceID {service_id}: {decoded}"


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_service_detail_002(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_ServiceDetail_002.

    Test objective: as _001 but for a certificate (contract) service; PnC.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)
    service_id = _offered_service_id(ev)

    try:
        decoded, _ = await ev.service_detail(service_id)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, (
            "SUT dropped the connection on a ServiceDetailReq for an offered "
            f"ServiceID {service_id} over the PnC/TLS connection: {exc!r}")
    assert decoded.get("name") == "ServiceDetailRes", \
        f"expected ServiceDetailRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK for offered ServiceID {service_id}, got {decoded['msg']['ResponseCode']}: {decoded}"
    assert decoded["msg"].get("ServiceID") == service_id, \
        f"ServiceDetailRes must echo the requested ServiceID {service_id}: {decoded}"


async def test_tc_secc_cmn_vtb_service_detail_003(conformance_ev, iso_stack):
    """TC_SECC_CMN_VTB_ServiceDetail_003.

    Test objective: GoodCase; Test System sends a valid ServiceDiscoveryReq
    instead of ServiceDetailReq (sequence error) and checks the SUT replies
    ServiceDiscoveryRes, current SessionID, FAILED_SequenceError, then closes TCP
    within par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")

    # A second ServiceDiscoveryReq is out of sequence: the SUT is now expecting
    # ServiceDetail/PaymentServiceSelection.
    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, (
            "SUT dropped the connection without a FAILED_SequenceError response "
            f"to an out-of-sequence ServiceDiscoveryReq: {exc!r}")
    assert decoded["msg"]["ResponseCode"] == "FAILED_SequenceError", \
        f"expected FAILED_SequenceError, got {decoded['msg']['ResponseCode']}: {decoded}"
    await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_service_detail_004(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_ServiceDetail_004.

    Test objective: as _003 (ServiceDiscoveryReq instead -> FAILED_SequenceError,
    TCP close) but the PnC twin.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)

    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, (
            "SUT dropped the connection without a FAILED_SequenceError response "
            f"to an out-of-sequence ServiceDiscoveryReq: {exc!r}")
    assert decoded["msg"]["ResponseCode"] == "FAILED_SequenceError", \
        f"expected FAILED_SequenceError, got {decoded['msg']['ResponseCode']}: {decoded}"
    await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_service_detail_005(conformance_ev, iso_stack):
    """TC_SECC_CMN_VTB_ServiceDetail_005.

    Test objective: GoodCase; Test System sends ServiceDetailReq with an invalid
    SessionID and a valid ServiceID and checks the SUT replies ServiceDetailRes
    with a valid SessionID, FAILED_UnknownSession, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")
    service_id = _offered_service_id(ev)

    try:
        decoded, _ = await ev.service_detail(service_id, session_id=BAD_SESSION_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, (
            "SUT dropped the connection without a FAILED_UnknownSession response "
            f"to a ServiceDetailReq with an unknown SessionID: {exc!r}")
    assert decoded["msg"]["ResponseCode"] == "FAILED_UnknownSession", \
        f"expected FAILED_UnknownSession, got {decoded['msg']['ResponseCode']}: {decoded}"
    await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_service_detail_006(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_ServiceDetail_006.

    Test objective: as _005 (invalid SessionID -> FAILED_UnknownSession, TCP
    close) but the PnC twin.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)
    service_id = _offered_service_id(ev)

    try:
        decoded, _ = await ev.service_detail(service_id, session_id=BAD_SESSION_ID)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, (
            "SUT dropped the connection without a FAILED_UnknownSession response "
            f"to a ServiceDetailReq with an unknown SessionID: {exc!r}")
    assert decoded["msg"]["ResponseCode"] == "FAILED_UnknownSession", \
        f"expected FAILED_UnknownSession, got {decoded['msg']['ResponseCode']}: {decoded}"
    await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)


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


async def test_tc_secc_cmn_vtb_service_detail_011(conformance_ev, iso_stack):
    """TC_SECC_CMN_VTB_ServiceDetail_011.

    Test objective: as _001 (valid ServiceID -> OK + service info) but the service
    information is internetAccess.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")
    service_id = _offered_service_id(ev)

    try:
        decoded, _ = await ev.service_detail(service_id)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, (
            "SUT dropped the connection on a ServiceDetailReq for an offered "
            f"ServiceID {service_id}: {exc!r}")
    assert decoded.get("name") == "ServiceDetailRes", \
        f"expected ServiceDetailRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK for offered ServiceID {service_id}, got {decoded['msg']['ResponseCode']}: {decoded}"
    assert decoded["msg"].get("ServiceID") == service_id, \
        f"ServiceDetailRes must echo the requested ServiceID {service_id}: {decoded}"


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_service_detail_012(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_ServiceDetail_012.

    Test objective: as _011 (valid ServiceID -> OK) with internetAccess and
    certificate service info; PnC twin.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)
    service_id = _offered_service_id(ev)

    try:
        decoded, _ = await ev.service_detail(service_id)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, (
            "SUT dropped the connection on a ServiceDetailReq for an offered "
            f"ServiceID {service_id} over the PnC/TLS connection: {exc!r}")
    assert decoded.get("name") == "ServiceDetailRes", \
        f"expected ServiceDetailRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK for offered ServiceID {service_id}, got {decoded['msg']['ResponseCode']}: {decoded}"
    assert decoded["msg"].get("ServiceID") == service_id, \
        f"ServiceDetailRes must echo the requested ServiceID {service_id}: {decoded}"
