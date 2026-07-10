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


async def test_tc_secc_cmn_vtb_payment_details_001():
    """TC_SECC_CMN_VTB_PaymentDetails_001.

    Test objective: GoodCase; Test System sends PaymentDetailsReq with the current
    SessionID, a valid EMAID and contract certificate chain, and checks the SUT
    replies PaymentDetailsRes with the current SessionID, OK and a valid
    GenChallenge. PnC.
    """
    pics.skip_unless("identification_mode", "pnC")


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
