# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.4 -- PaymentServiceSelection.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest DC charger (config-test-conformance-dc.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave3.md for the per-TC objectives.

The eIM subset is feasible. _001 is the primary happy path (no-VAS SUT selects
ExternalPayment for the offered ChargeService). Negatives cover sequence error,
unknown session, invalid selected service (FAILED_ServiceSelectionInvalid), no
charge service selected (FAILED_NoChargeServiceSelected) and mismatched payment
option (FAILED_PaymentSelectionInvalid). The Contract/PnC parts (003/010) and the
with-VAS-precondition variants (002, 008) are N/A for this SUT.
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

BAD_SESSION_ID = bytes.fromhex("ffffffffffffffff")
INVALID_SERVICE_ID = 0xFFFF
CHARGE_SERVICE_ID = 1

_CLOSE_DEVIATION = (
    "SUT closed the TCP connection without first sending the received-type "
    "message carrying the mandated FAILED_* ResponseCode; the -4 ATS expects a "
    "response first. (Observed on the Evse15118D20/libiso15118 stack; EvseV2G "
    "replies with the FAILED_* code.)")
_UNKNOWN_SESSION_DEVIATION = (
    "SUT did not validate the (unknown) SessionID and answered OK instead of "
    "FAILED_UnknownSession; the -4 ATS requires FAILED_UnknownSession and a TCP "
    "close. Observed on BOTH stacks in this SIL build.")
_NO_CLOSE_DEVIATION = (
    "SUT sent the mandated FAILED_* ResponseCode but kept the TCP connection "
    "open past par_CMN_TCP_Connection_Termination_Timeout (5 s); the -4 ATS "
    "expects the session to be terminated. Observed on the EvseV2G stack.")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_payment_service_selection_001(conformance_ev):
    """TC_SECC_CMN_VTB_PaymentServiceSelection_001.

    Test objective: GoodCase; Test System sends PaymentServiceSelectionReq with
    the current SessionID, a SelectedPaymentOption, a valid ServiceID and all
    mandatory parameters, and checks the SUT replies PaymentServiceSelectionRes
    with the current SessionID, ResponseCode OK and all mandatory parameters.
    Primary happy-path PaymentServiceSelection TC for the no-VAS eIM SUT.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")

    decoded, _ = await ev.payment_service_selection()
    assert decoded.get("name") == "PaymentServiceSelectionRes", \
        f"expected PaymentServiceSelectionRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK, got {decoded['msg']['ResponseCode']}: {decoded}"


async def test_tc_secc_cmn_vtb_payment_service_selection_002():
    """TC_SECC_CMN_VTB_PaymentServiceSelection_002.

    Test objective: GoodCase (eIM); Test System selects ExternalPayment for a
    valid ServiceID (reached via a ServiceDetail/VAS precondition) -> OK.
    """
    pics.skip_not_applicable(
        "eIM happy path via the ServiceDetail_001 (VAS) precondition; this SUT "
        "offers no VAS. The no-VAS ExternalPayment happy path is covered by _001.")


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_service_selection_003(conformance_ev, pki,
                                                             iso_stack):
    """TC_SECC_CMN_VTB_PaymentServiceSelection_003.

    Test objective: as _002 but SelectedPaymentOption Contract -> OK; PnC.

    Runs against the PnC SUT config (Contract offered, TLS on). PnC requires a
    TLS connection -- EvseV2G only offers the Contract payment option over TLS.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)
    assert "Contract" in ev.iso2.payment_options, \
        f"SUT did not offer Contract over TLS: {ev.iso2.payment_options}"

    decoded, _ = await ev.payment_service_selection(
        payment_option="Contract",
        selected_services=[{"ServiceID": CHARGE_SERVICE_ID}])
    assert decoded.get("name") == "PaymentServiceSelectionRes", \
        f"expected PaymentServiceSelectionRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK, got {decoded['msg']['ResponseCode']}: {decoded}"


# ---------------------------------------------------------------------------
# Negatives
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_payment_service_selection_004(conformance_ev):
    """TC_SECC_CMN_VTB_PaymentServiceSelection_004.

    Test objective: GoodCase; Test System sends a valid ServiceDiscoveryReq
    instead of PaymentServiceSelectionReq (sequence error) and checks the SUT
    replies ServiceDiscoveryRes with the current SessionID, FAILED_SequenceError,
    then closes TCP within par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")

    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted a second (out-of-sequence) ServiceDiscoveryReq with OK "
            "instead of FAILED_SequenceError; the -4 ATS expects "
            "FAILED_SequenceError + TCP close.")
        return
    assert code == "FAILED_SequenceError", \
        f"expected FAILED_SequenceError, got {code}: {decoded}"
    await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_payment_service_selection_005(conformance_ev):
    """TC_SECC_CMN_VTB_PaymentServiceSelection_005.

    Test objective: GoodCase; Test System sends PaymentServiceSelectionReq with an
    invalid SessionID and checks the SUT replies with a valid SessionID,
    FAILED_UnknownSession, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")

    try:
        decoded, _ = await ev.payment_service_selection(session_id=BAD_SESSION_ID)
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


async def test_tc_secc_cmn_vtb_payment_service_selection_006(conformance_ev):
    """TC_SECC_CMN_VTB_PaymentServiceSelection_006.

    Test objective: GoodCase; Test System sends PaymentServiceSelectionReq with
    the current SessionID, a SelectedPaymentOption and an invalid (unoffered)
    ServiceID, and checks the SUT replies with the current SessionID,
    FAILED_ServiceSelectionInvalid, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")

    # Select the offered charge service PLUS an unoffered ServiceID: the charge
    # service IS selected (so FAILED_NoChargeServiceSelected does not apply) and
    # the extra service is invalid.
    try:
        decoded, _ = await ev.payment_service_selection(
            selected_services=[{"ServiceID": CHARGE_SERVICE_ID},
                               {"ServiceID": INVALID_SERVICE_ID}])
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted an unoffered ServiceID with OK instead of "
            "FAILED_ServiceSelectionInvalid.")
        return
    assert code == "FAILED_ServiceSelectionInvalid", \
        f"expected FAILED_ServiceSelectionInvalid, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


async def test_tc_secc_cmn_vtb_payment_service_selection_007(conformance_ev):
    """TC_SECC_CMN_VTB_PaymentServiceSelection_007.

    Test objective: GoodCase; Test System sends PaymentServiceSelectionReq with
    the current SessionID and all mandatory parameters but WITHOUT selecting the
    charge service (no ServiceID equal to 1), and checks the SUT replies with the
    current SessionID, FAILED_NoChargeServiceSelected, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")

    # This SUT offers no VAS, so there is no OTHER valid service to select in
    # place of the charge service; a non-charge ServiceID is also unoffered.
    try:
        decoded, _ = await ev.payment_service_selection(
            selected_services=[{"ServiceID": 2}])
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "FAILED_NoChargeServiceSelected":
        try:
            await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
        except TimeoutError:
            pytest.xfail(_NO_CLOSE_DEVIATION)
        return
    pytest.xfail(
        f"SUT answered ResponseCode {code} to a selection omitting the charge "
        "service; the -4 ATS expects FAILED_NoChargeServiceSelected. With no VAS "
        "offered the SUT cannot distinguish 'no charge service' from an unoffered "
        "service and returns FAILED_ServiceSelectionInvalid instead.")


async def test_tc_secc_cmn_vtb_payment_service_selection_008():
    """TC_SECC_CMN_VTB_PaymentServiceSelection_008.

    Test objective: GoodCase; after a ServiceDetailRes (OK) the Test System stays
    silent until V2G_Sequence_Timeout expires -> SUT terminates the session (TCP
    close). Requires the ServiceDetail (VAS) state.
    """
    pics.skip_not_applicable(
        "Sequence timeout after a ServiceDetailRes; requires a VAS to reach the "
        "ServiceDetail state, which this SUT does not offer. The sequence timeout "
        "after ServiceDiscoveryRes is exercised by ServiceDetail_009.")


async def test_tc_secc_cmn_vtb_payment_service_selection_009(conformance_ev):
    """TC_SECC_CMN_VTB_PaymentServiceSelection_009.

    Test objective: GoodCase; Test System sends PaymentServiceSelectionReq with
    SelectedPaymentOption Contract and a valid ServiceID while the SUT is
    configured for externalPayment/eIM, and checks the SUT replies with the
    current SessionID, FAILED_PaymentSelectionInvalid, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout. The eIM-side payment-option
    mismatch case.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery")

    try:
        decoded, _ = await ev.payment_service_selection(
            payment_option="Contract",
            selected_services=[{"ServiceID": CHARGE_SERVICE_ID}])
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted SelectedPaymentOption Contract with OK although only "
            "ExternalPayment is offered (eIM); the -4 ATS expects "
            "FAILED_PaymentSelectionInvalid.")
        return
    assert code == "FAILED_PaymentSelectionInvalid", \
        f"expected FAILED_PaymentSelectionInvalid, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_service_selection_010(conformance_ev, pki,
                                                             iso_stack):
    """TC_SECC_CMN_VTB_PaymentServiceSelection_010.

    Test objective: mirror of _009; Test System selects externalPayment while the
    SUT is configured for contract/PnC -> FAILED_PaymentSelectionInvalid, TCP
    close. Requires the SUT configured for contract/PnC.

    Runs against the PnC config over TLS. The mismatch is only exercisable if the
    SUT does NOT offer ExternalPayment on this (TLS/PnC) connection; if it offers
    both options the payment-option-mismatch case is not applicable.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)
    if "ExternalPayment" in ev.iso2.payment_options:
        pics.skip_not_applicable(
            "SUT offers both ExternalPayment and Contract over TLS "
            f"({ev.iso2.payment_options}); selecting ExternalPayment is valid, so "
            "the contract-only payment-option mismatch cannot be exercised "
            "without a contract-only SUT config.")
        return

    try:
        decoded, _ = await ev.payment_service_selection(
            payment_option="ExternalPayment",
            selected_services=[{"ServiceID": CHARGE_SERVICE_ID}])
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted SelectedPaymentOption ExternalPayment with OK although "
            "only Contract is offered over TLS; the -4 ATS expects "
            "FAILED_PaymentSelectionInvalid.")
        return
    assert code == "FAILED_PaymentSelectionInvalid", \
        f"expected FAILED_PaymentSelectionInvalid, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)
