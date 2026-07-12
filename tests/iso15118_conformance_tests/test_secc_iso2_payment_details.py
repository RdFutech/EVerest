# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.5 -- PaymentDetails.

The entire PaymentDetails group is Plug-and-Charge (contract certificate chains,
EMAID, GenChallenge): PICS_CMN_CMN_IdentificationMode := pnC. This SUT is eIM, so
ALL TEN test cases are NOT APPLICABLE. They are recorded here (as proper NOT RUN
rows via the runtime identification-mode gate) for completeness and traceability;
the message itself (PaymentDetailsReq/Res) is nonetheless supported by the
exi_codec_bridge and the harness. See doc/tc_catalog_iso4_wave3.md.

Run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G).
"""

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics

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

_D20_PNC_XFAIL = ("PnC not yet implemented in the Evse15118D20/libiso15118 SECC "
                  "(part B); this happy-path PnC TC passes on EvseV2G.")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_details_001(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_PaymentDetails_001.

    Test objective: GoodCase; Test System sends PaymentDetailsReq with the current
    SessionID, a valid EMAID and contract certificate chain, and checks the SUT
    replies PaymentDetailsRes with the current SessionID, OK and a valid
    GenChallenge. PnC.

    Runs against the PnC SUT config over TLS: select Contract, then send a
    PaymentDetailsReq carrying the MO contract leaf + sub-CA chain and the eMAID
    (== leaf CN) -> PaymentDetailsRes(OK) with a 16-byte GenChallenge.
    """
    ev = conformance_ev
    _require_v2g(ev)
    if iso_stack == "d20":
        pytest.xfail(_D20_PNC_XFAIL)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)

    ps, _ = await ev.payment_service_selection(
        payment_option="Contract", selected_services=[{"ServiceID": 1}])
    assert ps["msg"]["ResponseCode"] == "OK", \
        f"PaymentServiceSelection(Contract) not OK: {ps}"

    decoded, _ = await ev.payment_details(
        emaid=pki.emaid, certificate=pki.leaf_der_hex,
        sub_certificates=pki.sub_ca_der_hex)
    assert decoded.get("name") == "PaymentDetailsRes", \
        f"expected PaymentDetailsRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected OK, got {decoded['msg']['ResponseCode']}: {decoded}"
    gen_challenge = decoded["msg"].get("GenChallenge", "")
    challenge_len = len(bytes.fromhex(gen_challenge)) if gen_challenge else 0
    assert challenge_len == 16, \
        f"expected 16-byte GenChallenge, got {challenge_len} bytes: {decoded}"
    ev.record_value("PaymentDetails GenChallenge length", challenge_len,
                    "bytes", expected=16)


async def test_tc_secc_cmn_vtb_payment_details_002():
    """TC_SECC_CMN_VTB_PaymentDetails_002.

    Test objective: as _001 but after a certificate installation provisioning. PnC.
    """
    pics.skip_unless("identification_mode", "pnC")


async def test_tc_secc_cmn_vtb_payment_details_003():
    """TC_SECC_CMN_VTB_PaymentDetails_003.

    Test objective: as _001 but after a certificate update provisioning. PnC.
    """
    pics.skip_unless("identification_mode", "pnC")


async def test_tc_secc_cmn_vtb_payment_details_004():
    """TC_SECC_CMN_VTB_PaymentDetails_004.

    Test objective: GoodCase; Test System sends a valid ServiceDiscoveryReq
    instead of PaymentDetailsReq -> ServiceDiscoveryRes, FAILED_SequenceError, TCP
    close. PnC (reachable only via the contract PaymentServiceSelection path).
    """
    pics.skip_unless("identification_mode", "pnC")


async def test_tc_secc_cmn_vtb_payment_details_005():
    """TC_SECC_CMN_VTB_PaymentDetails_005.

    Test objective: GoodCase; PaymentDetailsReq with an invalid SessionID ->
    FAILED_UnknownSession, TCP close. PnC.
    """
    pics.skip_unless("identification_mode", "pnC")


async def test_tc_secc_cmn_vtb_payment_details_006():
    """TC_SECC_CMN_VTB_PaymentDetails_006.

    Test objective: GoodCase; wait until V2G_Sequence_Timeout expires after a
    PaymentServiceSelectionRes (OK) -> SUT terminates the session. PnC.
    """
    pics.skip_unless("identification_mode", "pnC")


async def test_tc_secc_cmn_vtb_payment_details_007():
    """TC_SECC_CMN_VTB_PaymentDetails_007.

    Test objective: GoodCase; PaymentDetailsReq with a valid EMAID but an invalid
    (Expired) contract certificate chain -> FAILED_CertificateExpired, TCP close. PnC.
    """
    pics.skip_unless("identification_mode", "pnC")


async def test_tc_secc_cmn_vtb_payment_details_008():
    """TC_SECC_CMN_VTB_PaymentDetails_008.

    Test objective: GoodCase; invalid contract certificate chain (invalid content)
    -> one of FAILED / FAILED_NoCertificateAvailable /
    FAILED_CertificateNotAllowedAtThisEVSE, TCP close. PnC.
    """
    pics.skip_unless("identification_mode", "pnC")


async def test_tc_secc_cmn_vtb_payment_details_009():
    """TC_SECC_CMN_VTB_PaymentDetails_009.

    Test objective: GoodCase; invalid contract certificate chain (expired issuer
    Sub CA 1) -> one of FAILED / FAILED_NoCertificateAvailable /
    FAILED_CertificateNotAllowedAtThisEVSE, TCP close. PnC.
    """
    pics.skip_unless("identification_mode", "pnC")


async def test_tc_secc_cmn_vtb_payment_details_010():
    """TC_SECC_CMN_VTB_PaymentDetails_010.

    Test objective: GoodCase; invalid contract certificate chain (expired issuer
    Sub CA 2) -> one of FAILED / FAILED_NoCertificateAvailable /
    FAILED_CertificateNotAllowedAtThisEVSE, TCP close. PnC.
    """
    pics.skip_unless("identification_mode", "pnC")
