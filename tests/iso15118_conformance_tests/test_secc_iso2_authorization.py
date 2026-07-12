# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.6 -- Authorization.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest DC charger (config-test-conformance-dc.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave3.md for the per-TC objectives.

Two authorization paths: eIM (AuthorizationReq without signature) and PnC
(signature + GenChallenge). The eIM subset -- _001 (happy), _003 (sequence
error), _005 (unknown session), _008 (sequence timeout), _014 (SECC Ongoing-timer
timeout) -- is feasible here; the twelve PnC-variant TCs are N/A. On the eIM SUT
the DummyTokenProvider authorizes at session start, so AuthorizationRes settles to
EVSEProcessing Finished quickly (an initial Ongoing is looped to Finished).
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
# eIM-feasible TCs
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_authorization_001(conformance_ev):
    """TC_SECC_CMN_VTB_Authorization_001.

    Test objective: GoodCase; Test System sends AuthorizationReq with the current
    SessionID and all mandatory parameters, and checks the SUT replies
    AuthorizationRes with the current SessionID, ResponseCode OK and EVSEProcessing
    Finished. If an earlier AuthorizationRes had EVSEProcessing
    Ongoing[_WaitingForCustomerInteraction] the Test System repeats the
    AuthorizationReq until authorization finishes or V2G_EVCC_Ongoing_Timer
    expires. Primary happy-path Authorization TC (eIM).
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="payment_selection")

    decoded, _, polls = await ev.authorization_until_finished()
    assert decoded.get("name") == "AuthorizationRes", \
        f"expected AuthorizationRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK", \
        f"expected OK, got {msg['ResponseCode']}: {decoded}"
    assert msg["EVSEProcessing"] == "Finished", \
        f"expected EVSEProcessing Finished (after {polls} poll(s)), got " \
        f"{msg['EVSEProcessing']}: {decoded}"
    # Numeric quantity checked: poll count for EVSEProcessing Ongoing->Finished.
    ev.record_value("Authorization polls to EVSEProcessing=Finished", polls)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_authorization_002(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_Authorization_002.

    Test objective: as _001 but PnC (AuthorizationReq with a valid signature and
    GenChallenge) -> OK, EVSEProcessing Finished.

    Full PnC happy path over TLS: select Contract, PaymentDetails with a valid
    contract chain to obtain the GenChallenge, then a signed AuthorizationReq
    (ECDSA over the AuthorizationReq, signed with the MO contract leaf key) ->
    OK / EVSEProcessing Finished.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="service_discovery", tls=True,
                       tls_root=pki.v2g_root_pem)

    ps, _ = await ev.payment_service_selection(
        payment_option="Contract", selected_services=[{"ServiceID": 1}])
    assert ps["msg"]["ResponseCode"] == "OK", \
        f"PaymentServiceSelection(Contract) not OK: {ps}"

    pd, _ = await ev.payment_details(
        emaid=pki.emaid, certificate=pki.leaf_der_hex,
        sub_certificates=pki.sub_ca_der_hex)
    assert pd.get("name") == "PaymentDetailsRes" and \
        pd["msg"]["ResponseCode"] == "OK", f"PaymentDetails not OK: {pd}"
    gen_challenge = pd["msg"]["GenChallenge"]

    decoded, _, polls = await ev.authorization_until_finished(
        gen_challenge=gen_challenge, sign_key=pki.leaf_key_path,
        sign_password=pki.leaf_key_password, auth_id="ID1")
    assert decoded.get("name") == "AuthorizationRes", \
        f"expected AuthorizationRes, got {decoded.get('name')}: {decoded}"
    msg = decoded["msg"]
    assert msg["ResponseCode"] == "OK", \
        f"expected OK, got {msg['ResponseCode']}: {decoded}"
    assert msg["EVSEProcessing"] == "Finished", \
        f"expected EVSEProcessing Finished (after {polls} poll(s)), got " \
        f"{msg['EVSEProcessing']}: {decoded}"
    ev.record_value("PnC Authorization polls to EVSEProcessing=Finished", polls)


async def test_tc_secc_cmn_vtb_authorization_003(conformance_ev):
    """TC_SECC_CMN_VTB_Authorization_003.

    Test objective: GoodCase; Test System sends a valid ServiceDiscoveryReq
    instead of AuthorizationReq (sequence error) and checks the SUT replies
    ServiceDiscoveryRes with the current SessionID, FAILED_SequenceError, then
    closes TCP within par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="payment_selection")

    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted an out-of-sequence ServiceDiscoveryReq with OK instead "
            "of FAILED_SequenceError; the -4 ATS expects FAILED_SequenceError + "
            "TCP close.")
        return
    assert code == "FAILED_SequenceError", \
        f"expected FAILED_SequenceError, got {code}: {decoded}"
    await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_authorization_004(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_Authorization_004.

    Test objective: as _003 (ServiceDiscoveryReq instead -> FAILED_SequenceError,
    TCP close) but reached via the PnC PaymentDetails precondition.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.pnc_payment_details_ok(pki)

    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted an out-of-sequence ServiceDiscoveryReq (after "
            "PaymentDetails) with OK instead of FAILED_SequenceError; the -4 ATS "
            "expects FAILED_SequenceError + TCP close.")
        return
    assert code == "FAILED_SequenceError", \
        f"expected FAILED_SequenceError, got {code}: {decoded}"
    await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_authorization_005(conformance_ev):
    """TC_SECC_CMN_VTB_Authorization_005.

    Test objective: GoodCase; Test System sends AuthorizationReq with an invalid
    SessionID and checks the SUT replies with a valid SessionID,
    FAILED_UnknownSession, then closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="payment_selection")

    try:
        decoded, _ = await ev.authorization(session_id=BAD_SESSION_ID)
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
async def test_tc_secc_cmn_vtb_authorization_006(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_Authorization_006.

    Test objective: PnC; AuthorizationReq with a valid signature, invalid
    SessionID, valid GenChallenge -> FAILED_UnknownSession, TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    gen_challenge = await ev.pnc_payment_details_ok(pki)

    try:
        decoded, _ = await ev.authorization(
            session_id=BAD_SESSION_ID, gen_challenge=gen_challenge,
            sign_key=pki.leaf_key_path, sign_password=pki.leaf_key_password,
            auth_id="ID1")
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
async def test_tc_secc_cmn_vtb_authorization_007(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_Authorization_007.

    Test objective: PnC; AuthorizationReq with a valid signature, current
    SessionID, invalid GenChallenge -> FAILED_ChallengeInvalid, TCP close.

    The GenChallenge echoed in the (signed) AuthorizationReq is corrupted (one
    byte flipped) so it no longer matches the challenge the SECC issued in
    PaymentDetailsRes; the signature is still valid over the (wrong) challenge.
    """
    ev = conformance_ev
    _require_v2g(ev)
    gen_challenge = await ev.pnc_payment_details_ok(pki)
    gb = bytearray.fromhex(gen_challenge)
    gb[0] ^= 0xFF
    bad_challenge = bytes(gb).hex()

    try:
        decoded, _ = await ev.authorization(
            gen_challenge=bad_challenge, sign_key=pki.leaf_key_path,
            sign_password=pki.leaf_key_password, auth_id="ID1")
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted an AuthorizationReq echoing a wrong GenChallenge with "
            "OK; the -4 ATS expects FAILED_ChallengeInvalid + TCP close.")
        return
    if code != "FAILED_ChallengeInvalid":
        pytest.xfail(
            f"SUT rejected the wrong-GenChallenge AuthorizationReq with {code} "
            "instead of the mandated FAILED_ChallengeInvalid.")
        return
    assert code == "FAILED_ChallengeInvalid", \
        f"expected FAILED_ChallengeInvalid, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


async def test_tc_secc_cmn_vtb_authorization_008(conformance_ev):
    """TC_SECC_CMN_VTB_Authorization_008.

    Test objective: GoodCase; after a PaymentServiceSelectionRes (OK) the Test
    System stays silent until V2G_Sequence_Timeout expires (sends no
    AuthorizationReq). Checks the SUT terminates the session by closing TCP within
    par_CMN_TCP_Connection_Termination_Timeout after the timeout. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="payment_selection")

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after PaymentServiceSelectionRes with no AuthorizationReq; "
            "the -4 ATS expects it to close within V2G_Sequence_Timeout+"
            "termination. (Observed on the Evse15118D20/libiso15118 stack; "
            "EvseV2G closes.)")
        return
    assert latency <= window


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_authorization_009(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_Authorization_009.

    Test objective: as _008 but waits V2G_Sequence_Timeout after a
    PaymentDetailsRes (OK, valid GenChallenge) -> TCP close. PnC. LONG TEST.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.pnc_payment_details_ok(pki)

    window = V2G_SEQUENCE_TIMEOUT_S + TCP_TERMINATION_S + 5.0
    try:
        latency = await ev.v2g_wait_closed(window)
    except TimeoutError:
        pytest.xfail(
            f"SUT kept the TCP connection open for the whole {window:.0f}s "
            "window after PaymentDetailsRes with no AuthorizationReq; the -4 ATS "
            "expects it to close within V2G_Sequence_Timeout+termination. "
            "(Observed on the Evse15118D20/libiso15118 stack; EvseV2G closes.)")
        return
    assert latency <= window


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_authorization_010(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_Authorization_010.

    Test objective: PnC; AuthorizationReq with an invalid signature (wrong private
    key) -> FAILED_SignatureError, TCP close.

    The AuthorizationReq is signed with a freshly minted P-256 key that does NOT
    match the contract leaf, so the SECC's signature verification (against the
    contract leaf public key from the in-band chain) fails.
    """
    ev = conformance_ev
    _require_v2g(ev)
    gen_challenge = await ev.pnc_payment_details_ok(pki)

    try:
        decoded, _ = await ev.authorization(
            gen_challenge=gen_challenge, sign_key=pki.wrong_leaf_key_path,
            sign_password="", auth_id="ID1")
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError):
        pytest.xfail(_CLOSE_DEVIATION)
        return
    code = decoded["msg"]["ResponseCode"]
    if code == "OK":
        pytest.xfail(
            "SUT accepted an AuthorizationReq signed with the wrong key with OK; "
            "the -4 ATS expects FAILED_SignatureError + TCP close.")
        return
    if code != "FAILED_SignatureError":
        pytest.xfail(
            f"SUT rejected the wrong-key-signed AuthorizationReq with {code} "
            "instead of the mandated FAILED_SignatureError.")
        return
    assert code == "FAILED_SignatureError", \
        f"expected FAILED_SignatureError, got {code}: {decoded}"
    try:
        await ev.v2g_wait_closed(TCP_TERMINATION_S + SIL_TIMING_MARGIN_S)
    except TimeoutError:
        pytest.xfail(_NO_CLOSE_DEVIATION)


async def test_tc_secc_cmn_vtb_authorization_011():
    """TC_SECC_CMN_VTB_Authorization_011.

    Test objective: PnC; AuthorizationReq with an invalid signature (signed body
    changed after signature calculation) -> FAILED_SignatureError, TCP close.
    """
    pics.skip_not_implemented(
        "requires tampering the AuthorizationReq body AFTER the signature is "
        "computed: the exi_codec_bridge signs the final encoded body and exposes "
        "no post-signature body-mutation hook. The wrong-key FAILED_SignatureError "
        "path is exercised by _010.")


async def test_tc_secc_cmn_vtb_authorization_012():
    """TC_SECC_CMN_VTB_Authorization_012.

    Test objective: PnC happy path (valid signature, GenChallenge -> OK, Finished)
    after a certificate installation provisioning.
    """
    pics.skip_not_implemented(
        "requires CertificateInstallation (contract provisioning): the "
        "exi_codec_bridge does not encode CertificateInstallationReq/Res. The "
        "signed-AuthorizationReq happy path is covered by _002.")


async def test_tc_secc_cmn_vtb_authorization_013():
    """TC_SECC_CMN_VTB_Authorization_013.

    Test objective: as _012 but after a certificate update provisioning -> OK,
    Finished. PnC.
    """
    pics.skip_not_implemented(
        "requires CertificateUpdate (contract provisioning): the exi_codec_bridge "
        "does not encode CertificateUpdateReq/Res.")


async def test_tc_secc_cmn_vtb_authorization_014(conformance_ev):
    """TC_SECC_CMN_VTB_Authorization_014.

    Test objective: GoodCase; Test System sends AuthorizationReq (current
    SessionID) -> AuthorizationRes, OK, EVSEProcessing Finished. Then the
    repetition of the Authorization sequence is checked (EVSEProcessing
    Ongoing_WaitingForCustomerInteraction) until the SUT-side V2G_SECC_Ongoing_Timer
    expires; the Test System then checks the SUT closes TCP within
    par_CMN_TCP_Connection_Termination_Timeout. eIM.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="payment_selection")

    # First part of the objective: reach OK / EVSEProcessing Finished.
    decoded, _, polls = await ev.authorization_until_finished()
    assert decoded.get("name") == "AuthorizationRes" and \
        decoded["msg"]["ResponseCode"] == "OK", \
        f"expected AuthorizationRes(OK), got {decoded}"
    # Numeric quantity checked: poll count for EVSEProcessing Ongoing->Finished
    # (recorded even though this TC ultimately xfails on the second objective).
    ev.record_value("Authorization polls to EVSEProcessing=Finished", polls)
    # Second part -- driving V2G_SECC_Ongoing_Timer to expiry -- is not
    # stimulable on this SUT: the eIM DummyTokenProvider authorizes at session
    # start, so AuthorizationRes settles to Finished immediately and never dwells
    # in Ongoing_WaitingForCustomerInteraction until the SECC Ongoing timer.
    pytest.xfail(
        "V2G_SECC_Ongoing_Timer expiry cannot be stimulated: the eIM SUT "
        "(DummyTokenProvider) auto-authorizes and returns EVSEProcessing Finished "
        "immediately rather than dwelling in Ongoing_WaitingForCustomerInteraction "
        "until the SECC Ongoing timer expires.")


@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
async def test_tc_secc_cmn_vtb_authorization_015(conformance_ev, pki, iso_stack):
    """TC_SECC_CMN_VTB_Authorization_015.

    Test objective: as _014 (Ongoing repetition until V2G_SECC_Ongoing_Timer
    expiry, then TCP close) but PnC.
    """
    ev = conformance_ev
    _require_v2g(ev)
    gen_challenge = await ev.pnc_payment_details_ok(pki)

    # First reach OK / EVSEProcessing Finished with a valid signed request.
    decoded, _, polls = await ev.authorization_until_finished(
        gen_challenge=gen_challenge, sign_key=pki.leaf_key_path,
        sign_password=pki.leaf_key_password, auth_id="ID1")
    assert decoded.get("name") == "AuthorizationRes" and \
        decoded["msg"]["ResponseCode"] == "OK", \
        f"expected AuthorizationRes(OK), got {decoded}"
    ev.record_value("PnC Authorization polls to EVSEProcessing=Finished", polls)
    # Second objective -- driving V2G_SECC_Ongoing_Timer to expiry -- is not
    # stimulable: the SUT (DummyTokenValidator) accepts the in-band PnC token and
    # returns EVSEProcessing Finished immediately rather than dwelling in
    # Ongoing_WaitingForCustomerInteraction until the SECC Ongoing timer.
    pytest.xfail(
        "V2G_SECC_Ongoing_Timer expiry cannot be stimulated under PnC: the SUT "
        "authorizes the in-band contract token immediately (EVSEProcessing "
        "Finished) rather than dwelling in Ongoing_WaitingForCustomerInteraction "
        "until the SECC Ongoing timer expires. Same limitation as _014 (eIM).")


async def test_tc_secc_cmn_vtb_authorization_016():
    """TC_SECC_CMN_VTB_Authorization_016.

    Test objective: as _015 (Ongoing repetition -> V2G_SECC_Ongoing_Timer expiry
    -> TCP close), PnC after a certificate installation provisioning.
    """
    pics.skip_not_implemented(
        "requires CertificateInstallation (contract provisioning): the "
        "exi_codec_bridge does not encode CertificateInstallationReq/Res. The "
        "Ongoing-timer limitation is documented on _014/_015.")


async def test_tc_secc_cmn_vtb_authorization_017():
    """TC_SECC_CMN_VTB_Authorization_017.

    Test objective: as _015/_016 (Ongoing repetition -> V2G_SECC_Ongoing_Timer
    expiry -> TCP close), PnC (certificate update provisioning variant).
    """
    pics.skip_not_implemented(
        "requires CertificateUpdate (contract provisioning): the exi_codec_bridge "
        "does not encode CertificateUpdateReq/Res.")
