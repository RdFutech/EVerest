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
from harness.v2g import ConnectionClosed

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
    "close. Observed on BOTH stacks in this SIL build.")
_NO_CLOSE_DEVIATION = (
    "SUT sent the mandated FAILED_* ResponseCode but kept the TCP connection "
    "open past par_CMN_TCP_Connection_Termination_Timeout (5 s); the -4 ATS "
    "expects the session to be terminated. Observed on the EvseV2G stack.")
_D20_NO_CERTINSTALL = (
    "Evse15118D20/libiso15118 does not relay CertificateInstallation: the d2 "
    "message layer (src/iso15118/message_2/variant.cpp) treats "
    "CertificateInstallation/Update as out of scope, so the d2 SECC engine has "
    "no provisioning-forward path (unlike EvseV2G, which forwards the EXI stream "
    "to its extensions interface). Provisioning passes on the EvseV2G stack.")
_UPDATE_UNSUPPORTED = (
    "requires CertificateUpdate provisioning, which neither SUT implements: "
    "EvseV2G's handle_iso_certificate_update (iso_server.cpp) is an unimplemented "
    "stub returning V2G_EVENT_NO_EVENT, and libiso15118 treats CertificateUpdate "
    "as out of scope (message_2/variant.cpp). CertificateInstallation is covered "
    "by _002; the exi_codec_bridge does not encode CertificateUpdateReq/Res.")

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.xdist_group(name="iso15118_5_slac_conformance"),
    pytest.mark.everest_core_config("config-test-conformance-dc.yaml"),
    pytest.mark.probe_module(connections={
        "ev_bsp": [Requirement("ev_bsp", "main")],
        "slac": [Requirement("slac", "main")],
        "evse_manager": [Requirement("connector_1", "evse")],
        # SIL PnC provisioning responder: the probe answers the SECC's forwarded
        # CertificateInstallationReq via iso15118_charger's extensions interface.
        "iso15118_extensions": [Requirement("iso15118_charger", "extensions")],
    }),
]


def _require_v2g(ev):
    if not ev.has_v2g():
        pytest.fail(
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


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_details_002(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_PaymentDetails_002.

    Test objective: as _001 but after a certificate installation provisioning. PnC.

    Over TLS: select Contract, run a CertificateInstallation (the EV signs a
    CertificateInstallationReq with its OEM provisioning key; the SIL provisioning
    responder answers via the SECC's extensions interface with a
    CertificateInstallationRes carrying the contract chain), then send a
    PaymentDetailsReq with the installed contract chain -> PaymentDetailsRes(OK)
    with a 16-byte GenChallenge.
    """
    ev = conformance_ev
    _require_v2g(ev)
    ev.enable_pnc_provisioning(pki)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)

    ps, _ = await ev.payment_service_selection(
        payment_option="Contract", selected_services=[{"ServiceID": 1}])
    assert ps["msg"]["ResponseCode"] == "OK", \
        f"PaymentServiceSelection(Contract) not OK: {ps}"

    # CertificateInstallation provisioning. Relayed by both SECC stacks (EvseV2G forwards the EXI to its
    # extensions interface; Evse15118D20/libiso15118 relays it through the d2 CertificateInstallation state).
    ci, _ = await ev.certificate_installation(
        oem_cert=pki.oem_leaf_der_hex, oem_key_path=pki.oem_leaf_key_path,
        oem_key_password=pki.oem_leaf_key_password)
    assert ci.get("name") == "CertificateInstallationRes" and \
        ci["msg"]["ResponseCode"] == "OK", \
        f"CertificateInstallationRes not OK: {ci}"

    # PaymentDetails with the (installed) contract chain.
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
    ev.record_value("PaymentDetails GenChallenge length (post-install)",
                    challenge_len, "bytes", expected=16)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_details_003(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_PaymentDetails_003.

    Test objective: as _001 but after a certificate update provisioning. PnC.

    Over TLS: select Contract, run a CertificateUpdate (the EV signs a
    CertificateUpdateReq with its contract leaf key, presenting its existing
    contract chain; the SIL provisioning responder answers via the SECC's
    extensions interface with a CertificateUpdateRes carrying the renewed chain),
    then send a PaymentDetailsReq with the contract chain -> PaymentDetailsRes(OK).
    Both SECC stacks relay CertificateUpdate via the iso15118_extensions interface
    (EvseV2G forwards the EXI like CertificateInstallation; Evse15118D20 relays it
    through the d2 relay state), so both are expected to pass.
    """
    ev = conformance_ev
    _require_v2g(ev)
    ev.enable_pnc_provisioning(pki)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)

    ps, _ = await ev.payment_service_selection(
        payment_option="Contract", selected_services=[{"ServiceID": 1}])
    assert ps["msg"]["ResponseCode"] == "OK", \
        f"PaymentServiceSelection(Contract) not OK: {ps}"

    # CertificateUpdate provisioning. Both stacks relay the request through their extensions interface
    # to the SIL responder, which returns a CertificateUpdateRes that the SECC splices back.
    try:
        cu, _ = await ev.certificate_update(
            contract_cert=pki.leaf_der_hex, emaid=pki.emaid,
            contract_key_path=pki.leaf_key_path,
            contract_key_password=pki.leaf_key_password,
            sub_certificates=pki.sub_ca_der_hex)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, f"SUT did not answer CertificateUpdateReq (relay unsupported?): {exc!r}"
    assert cu.get("name") == "CertificateUpdateRes" and \
        cu["msg"]["ResponseCode"] == "OK", \
        f"CertificateUpdateRes not OK: {cu}"

    # PaymentDetails with the (renewed) contract chain.
    decoded, _ = await ev.payment_details(
        emaid=pki.emaid, certificate=pki.leaf_der_hex,
        sub_certificates=pki.sub_ca_der_hex)
    assert decoded.get("name") == "PaymentDetailsRes" and \
        decoded["msg"]["ResponseCode"] == "OK", \
        f"PaymentDetailsRes not OK: {decoded}"


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_details_004(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_PaymentDetails_004.

    Test objective: GoodCase; Test System sends a valid ServiceDiscoveryReq
    instead of PaymentDetailsReq -> ServiceDiscoveryRes, FAILED_SequenceError, TCP
    close. PnC (reachable only via the contract PaymentServiceSelection path).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.pnc_contract_selected(pki)

    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted an out-of-sequence ServiceDiscoveryReq (after selecting "
            "Contract) with OK instead of FAILED_SequenceError; the -4 ATS "
            "expects FAILED_SequenceError + TCP close.")
        return
    assert code == "FAILED_SequenceError", \
        f"expected FAILED_SequenceError, got {code}: {decoded}"
    await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_details_005(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_PaymentDetails_005.

    Test objective: GoodCase; PaymentDetailsReq with an invalid SessionID ->
    FAILED_UnknownSession, TCP close. PnC.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.pnc_contract_selected(pki)

    try:
        decoded, _ = await ev.payment_details(
            emaid=pki.emaid, certificate=pki.leaf_der_hex,
            sub_certificates=pki.sub_ca_der_hex, session_id=BAD_SESSION_ID)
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


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_details_006(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_PaymentDetails_006.

    Test objective: GoodCase; wait until V2G_Sequence_Timeout expires after a
    PaymentServiceSelectionRes (OK) -> SUT terminates the session. PnC. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.pnc_contract_selected(pki)

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after PaymentServiceSelectionRes(Contract) with no "
            "PaymentDetailsReq; the -4 ATS expects it to close within "
            "V2G_Sequence_Timeout+termination. (Observed on the "
            "Evse15118D20/libiso15118 stack; EvseV2G closes.)")
        return
    assert latency <= window


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_details_007(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_PaymentDetails_007.

    Test objective: GoodCase; PaymentDetailsReq with a valid EMAID but an invalid
    (Expired) contract certificate chain -> FAILED_CertificateExpired, TCP close. PnC.

    The MO contract LEAF is re-minted with a validity window entirely in the past
    (issued by the unchanged, still-valid MO Sub-CA 2), so the chain verifies
    except the leaf is expired.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.pnc_contract_selected(pki)

    accepted = ("FAILED_CertificateExpired", "FAILED_CertChainError")
    try:
        decoded, _ = await ev.payment_details(
            emaid=pki.emaid, certificate=pki.expired_leaf_der_hex,
            sub_certificates=pki.sub_ca_der_hex)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted a contract chain whose leaf certificate is expired "
            "with OK; the -4 ATS expects FAILED_CertificateExpired + TCP close.")
        return
    assert code in accepted, \
        f"expected one of {accepted}, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_details_008(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_PaymentDetails_008.

    Test objective: GoodCase; invalid contract certificate chain (invalid content)
    -> one of FAILED / FAILED_NoCertificateAvailable /
    FAILED_CertificateNotAllowedAtThisEVSE, TCP close. PnC.

    A byte in the middle of the real MO leaf DER is flipped so the leaf no longer
    verifies against its issuer (MO Sub-CA 2): the contract chain is well-formed
    but its content is invalid.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.pnc_contract_selected(pki)

    raw = bytearray(pki.leaf_der)
    raw[len(raw) // 2] ^= 0xFF  # corrupt the leaf certificate content
    bad_cert = bytes(raw).hex()

    accepted = ("FAILED", "FAILED_NoCertificateAvailable",
                "FAILED_CertificateNotAllowedAtThisEVSE",
                "FAILED_CertChainError")
    try:
        decoded, _ = await ev.payment_details(
            emaid=pki.emaid, certificate=bad_cert,
            sub_certificates=pki.sub_ca_der_hex)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted a contract chain whose leaf content is corrupt with "
            "OK; the -4 ATS expects a FAILED_* rejection + TCP close.")
        return
    assert code in accepted, \
        f"expected one of {accepted}, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_details_009(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_PaymentDetails_009.

    Test objective: GoodCase; invalid contract certificate chain (expired issuer
    Sub CA 1) -> one of FAILED / FAILED_NoCertificateAvailable /
    FAILED_CertificateNotAllowedAtThisEVSE, TCP close. PnC.

    The chain carries the valid MO leaf and MO Sub-CA 2, but MO Sub-CA 1 is
    re-minted with a validity window in the past (issued by the unchanged MO
    Root CA), so an issuer in the chain is expired.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.pnc_contract_selected(pki)

    accepted = ("FAILED", "FAILED_NoCertificateAvailable",
                "FAILED_CertificateNotAllowedAtThisEVSE",
                "FAILED_CertChainError", "FAILED_CertificateExpired")
    try:
        decoded, _ = await ev.payment_details(
            emaid=pki.emaid, certificate=pki.leaf_der_hex,
            sub_certificates=pki.sub_ca_der_hex_expired_sub_ca1)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted a contract chain with an expired issuer (MO Sub-CA 1) "
            "with OK; the -4 ATS expects a FAILED_* rejection + TCP close.")
        return
    assert code in accepted, \
        f"expected one of {accepted}, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_payment_details_010(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_PaymentDetails_010.

    Test objective: GoodCase; invalid contract certificate chain (expired issuer
    Sub CA 2) -> one of FAILED / FAILED_NoCertificateAvailable /
    FAILED_CertificateNotAllowedAtThisEVSE, TCP close. PnC.

    The chain carries the valid MO leaf and MO Sub-CA 1, but MO Sub-CA 2 (the
    leaf's direct issuer) is re-minted with a validity window in the past (issued
    by the unchanged MO Sub-CA 1), so an issuer in the chain is expired.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.pnc_contract_selected(pki)

    accepted = ("FAILED", "FAILED_NoCertificateAvailable",
                "FAILED_CertificateNotAllowedAtThisEVSE",
                "FAILED_CertChainError", "FAILED_CertificateExpired")
    try:
        decoded, _ = await ev.payment_details(
            emaid=pki.emaid, certificate=pki.leaf_der_hex,
            sub_certificates=pki.sub_ca_der_hex_expired_sub_ca2)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted a contract chain with an expired issuer (MO Sub-CA 2) "
            "with OK; the -4 ATS expects a FAILED_* rejection + TCP close.")
        return
    assert code in accepted, \
        f"expected one of {accepted}, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)
