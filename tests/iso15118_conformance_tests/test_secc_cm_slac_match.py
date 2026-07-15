# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.4 -- CmSlacMatch.

24 TCs (Tables 79-102), odd/even twins over the PIXIT_SECC_CMN_CmValidate
declaration. The Annex B control part guards every TC:

  * odd TCs (001..023): ``if (PIXIT_SECC_CMN_CmValidate == none_)`` ->
    precondition f_SECC_CMN_PR_AttenuationCharacterization_001. Selected for
    EvseSlac (declares none_), NOT APPLICABLE for EvseSlacNeo.
  * even TCs (002..024): ``if (PIXIT_SECC_CMN_CmValidate == cmValidate)`` ->
    precondition f_SECC_CMN_PR_CmValidate_001 (Annex D): the AttenChar
    precondition followed by the FULL f_SECC_CMN_TB_VTB_CmValidate_001
    behavior run with the `inconc` verdict -- step-1 CM_VALIDATE result '01'H,
    then a REAL BCB-toggle step 2 answered '02'H with the correct toggleNum.
    Selected for EvseSlacNeo (declares cmValidate), N/A for EvseSlac.

Both twins then run the same Annex E.1.4 expected-behavior function
(f_SECC_CMN_TB_VTB_CmSlacMatch_001..005), shared below as _tb_* coroutines.
The session timer of f_..._003/_004 is PIXIT-dependent: TT_match_sequence
(400 ms) when cmValidate, TT_EVSE_match_session (10 s) when none_, each plus
par_CMN_Transmission_Delay.
"""

import asyncio
import os

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.slac_messages import Defs, derive_nid_from_nmk
from harness.test_ev import PreconditionInconclusive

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

RUN_ID = bytes([0x0F, 0x1E, 0x2D, 0x3C, 0x4B, 0x5A, 0x69, 0x78])
TT_MATCH_RESPONSE_S = Defs.TT_MATCH_RESPONSE_MS / 1000.0
TRANSMISSION_DELAY_S = Defs.TRANSMISSION_DELAY_MS / 1000.0
# Negative-observation window after a (re)sent CM_SLAC_MATCH.REQ: the Annex E
# functions arm par_TT_match_response and PASS on its expiry; the ATS's only
# latency allowance (par_CMN_Transmission_Delay) is folded in to cover the
# Test System's own REQ transmission.
RESPONSE_SILENCE_S = TT_MATCH_RESPONSE_S + TRANSMISSION_DELAY_S
# f_checkResultFieldStep1 'not ready' ('00'H) branch: sleep 0.5 s and resend
# the step-1 REQ. The ATS loop is unbounded (only tc_TT_matching_repetition
# logs); bound it at 10 s worth of resends, then INCONCLUSIVE.
STEP1_NOT_READY_RETRIES = 20


# ---------------------------------------------------------------------------
# Annex B applicability gate (call as the FIRST statement of every TC)
# ---------------------------------------------------------------------------
def _annex_b_gate(slac_impl, with_validation):
    """Annex B control part guard of each CmSlacMatch TC."""
    needed = "cmValidate" if with_validation else "none_"
    pics.skip_unless_pics(
        slac_impl, "cm_validate", needed,
        annex_b=f"PIXIT_SECC_CMN_CmValidate == {needed}")


# ---------------------------------------------------------------------------
# Preconditions
# ---------------------------------------------------------------------------
async def _cm_validate_001_behavior(ev):
    """f_SECC_CMN_TB_VTB_CmValidate_001 (Annex E.1.3), as invoked from the
    precondition chain f_SECC_CMN_PR_CmValidate_001 (Annex D):

    - step-1 CM_VALIDATE.REQ (pilotTimer '00'H) via the ATS retry procedure;
      on result '00'H (not ready) sleep 0.5 s and resend
      (f_checkResultFieldStep1); anything but '01'H (ready) ends the
      precondition;
    - step-2 CM_VALIDATE.REQ with the toggle-covering pilotTimer, a real
      C_vald_nb_toggles B-C-B toggle sequence, then the step-2 CNF must carry
      result '02'H (success) and toggleNum == C_vald_nb_toggles.
    """
    cnf1 = None
    for _ in range(STEP1_NOT_READY_RETRIES + 1):
        cnf1, _ = await ev.cm_validate(timer=0x00)
        if cnf1.result != Defs.CM_VALIDATE_RESULT_NOT_READY:
            break
        await asyncio.sleep(0.5)
    ev.record_value("CM_VALIDATE.CNF step1 result", cnf1.result, "",
                    expected=Defs.CM_VALIDATE_REQ_RESULT_READY)
    assert cnf1.result == Defs.CM_VALIDATE_REQ_RESULT_READY, (
        f"CM_VALIDATE.CNF step1 result {cnf1.result:#04x} != 0x01 (ready)")
    cnf2, _ = await ev.validation_step2_with_toggles()
    ev.record_value("CM_VALIDATE.CNF step2 result", cnf2.result, "",
                    expected=Defs.CM_VALIDATE_RESULT_SUCCESS)
    assert cnf2.result == Defs.CM_VALIDATE_RESULT_SUCCESS, (
        f"CM_VALIDATE.CNF step2 result {cnf2.result:#04x} != 0x02 (success)")
    ev.record_value("CM_VALIDATE.CNF step2 toggleNum", cnf2.toggle_num, "",
                    expected=Defs.C_VALD_NB_TOGGLES)
    assert cnf2.toggle_num == Defs.C_VALD_NB_TOGGLES, (
        f"toggleNum {cnf2.toggle_num} != C_vald_nb_toggles "
        f"({Defs.C_VALD_NB_TOGGLES})")


async def _precondition(ev, with_validation):
    """The TC's precondition chain; any failure inside it is INCONCLUSIVE
    (the ATS invokes precondition behavior functions with verdict `inconc`).

    without validation: f_SECC_CMN_PR_AttenuationCharacterization_001
    with validation:    f_SECC_CMN_PR_CmValidate_001 (AttenChar precondition
                        + the full CmValidate_001 behavior).
    """
    if with_validation:
        with ev.precondition("f_SECC_CMN_PR_CmValidate_001"):
            await ev.good_case(up_to="atten_char", run_id=RUN_ID)
            await _cm_validate_001_behavior(ev)
    else:
        with ev.precondition("f_SECC_CMN_PR_AttenuationCharacterization_001"):
            await ev.good_case(up_to="atten_char", run_id=RUN_ID)


# ---------------------------------------------------------------------------
# Shared expected-behavior bodies (Annex E.1.4)
# ---------------------------------------------------------------------------
def _session_window_s(with_validation):
    """f_..._003/_004 session timer, PIXIT-dependent: TT_match_sequence
    (400 ms) when PIXIT_SECC_CMN_CmValidate == cmValidate, else
    TT_EVSE_match_session (10 s); + par_CMN_Transmission_Delay."""
    ms = (Defs.TT_MATCH_SEQUENCE_MS if with_validation
          else Defs.TT_EVSE_MATCH_SESSION_MS)
    return (ms + Defs.TRANSMISSION_DELAY_MS) / 1000.0


def _assert_valid_match_cnf(ev, cnf, run_id):
    """md_CMN_CMN_CmSlacMatchCnf_001 (full Annex F template, incl. the zero
    pevid/evseid/res0/res1 it pins) plus the TC objective's "valid NID and
    NMK": non-zero NMK and NID consistent with it (SHA-256 x5 derivation)."""
    assert cnf is not None, "no CM_SLAC_MATCH.CNF received"
    assert ev.match_cnf_matches(cnf, run_id, ev.mac, ev.link.evse_mac), (
        "CM_SLAC_MATCH.CNF failed the md_CMN_CMN_CmSlacMatchCnf_001 template")
    ev.record_value("CM_SLAC_MATCH.CNF NMK length", len(cnf.nmk), "",
                    expected=Defs.NMK_LEN)
    assert len(cnf.nmk) == Defs.NMK_LEN
    assert cnf.nmk != b"\x00" * Defs.NMK_LEN, "NMK must be non-zero"
    ev.record_value("CM_SLAC_MATCH.CNF NID length", len(cnf.nid), "",
                    expected=Defs.NID_LEN)
    assert len(cnf.nid) == Defs.NID_LEN
    assert cnf.nid == derive_nid_from_nmk(cnf.nmk), (
        f"NID {cnf.nid.hex()} not consistent with NMK {cnf.nmk.hex()}")


async def _tb_cm_slac_match_001(ev):
    """f_SECC_CMN_TB_VTB_CmSlacMatch_001: CM_SLAC_MATCH.REQ -> CNF per the
    ATS retry procedure (slac_match: initial REQ + C_EV_match_retry
    retransmissions, each awaited TT_match_response + transmission delay with
    the strict catch-all and the full Annex F CNF template; exhaustion =
    matching FAILED), then the objective's "valid NID and NMK" checks.
    Completion (beyond the ATS): program the EV modem with the NMK and
    require the SECC to reach MATCHED."""
    cnf, _ = await ev.slac_match(run_id=RUN_ID)
    _assert_valid_match_cnf(ev, cnf, RUN_ID)
    await ev.set_key(nmk=cnf.nmk)
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)


async def _tb_cm_slac_match_002(ev):
    """f_SECC_CMN_TB_VTB_CmSlacMatch_002 ([V2G3-A09-97]): one REQ (no
    retries), full-template CNF; the TT_match_response timer keeps running
    from the FIRST send (the CNF branch only repeats), and on its expiry a
    second REQ is sent whose answer must again match the full template.

    Requires ``link_status_detection: true`` in the SUT config: only then
    does the SECC park in WaitForLinkState after the first CNF (the EV
    deliberately does NOT program its modem) and answer the repeated REQ.
    Completion (beyond the ATS): set_key and reach MATCHED."""
    cnf1, lat1 = await ev.slac_match(run_id=RUN_ID, retries=0)
    assert ev.match_cnf_matches(cnf1, RUN_ID, ev.mac, ev.link.evse_mac), (
        "first CM_SLAC_MATCH.CNF failed the md_CMN_CMN_CmSlacMatchCnf_001 "
        "template")
    # Dwell out the remainder of the TT_match_response armed at the first
    # REQ send, then retransmit (the ATS resends exactly on that expiry).
    await asyncio.sleep(max(0.0, TT_MATCH_RESPONSE_S - lat1))
    cnf2, _ = await ev.slac_match(run_id=RUN_ID, retries=0)
    _assert_valid_match_cnf(ev, cnf2, RUN_ID)
    await ev.set_key(nmk=cnf2.nmk)
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)


async def _tb_cm_slac_match_003(ev, with_validation):
    """f_SECC_CMN_TB_VTB_CmSlacMatch_003: dwell the whole session window
    (PIXIT-dependent timer + transmission delay); the session-wait alt has NO
    tolerated-message branch, so ANY A.9 frame there is a failure. After
    expiry send a fully valid CM_SLAC_MATCH.REQ; nothing but late
    CM_ATTEN_CHAR.IND (which the post-REQ alt answers and repeats on) may
    arrive until TT_match_response expires."""
    await asyncio.to_thread(ev.link.expect_silence,
                            _session_window_s(with_validation))
    await ev.slac_match(run_id=RUN_ID, wait=False)
    await asyncio.to_thread(ev.link.expect_silence, RESPONSE_SILENCE_S,
                            ignore=(Defs.MMTYPE_CM_ATTEN_CHAR,))


async def _tb_cm_slac_match_004(ev, with_validation, *, run_id=RUN_ID,
                                **invalid_fields):
    """f_SECC_CMN_TB_VTB_CmSlacMatch_004: (1) send the TC's invalid
    CM_SLAC_MATCH.REQ immediately; (2) over the whole session window
    (PIXIT-dependent timer + transmission delay) any CM_SLAC_MATCH.CNF or
    other A.9 frame is a FAIL -- late CM_ATTEN_CHAR.IND has an explicit
    tolerating branch; (3) after expiry send a fully VALID REQ; (4) pass only
    if nothing (but CM_ATTEN_CHAR.IND, explicitly ignored) follows until
    TT_match_response expires ([V2G3-A09-96])."""
    await ev.slac_match(run_id=run_id, wait=False, **invalid_fields)
    await asyncio.to_thread(ev.link.expect_silence,
                            _session_window_s(with_validation),
                            ignore=(Defs.MMTYPE_CM_ATTEN_CHAR,))
    await ev.slac_match(run_id=RUN_ID, wait=False)
    await asyncio.to_thread(ev.link.expect_silence, RESPONSE_SILENCE_S,
                            ignore=(Defs.MMTYPE_CM_ATTEN_CHAR,))


async def _tb_cm_slac_match_005(ev):
    """f_SECC_CMN_TB_VTB_CmSlacMatch_005: indicate CP State A, then
    immediately send a fully valid CM_SLAC_MATCH.REQ; no CM_SLAC_MATCH.CNF
    (or any other A.9 frame; CM_ATTEN_CHAR.IND has an explicit
    answer-and-repeat branch) until TT_match_response expires."""
    await ev.set_cp_state("A")
    await ev.slac_match(run_id=RUN_ID, wait=False)
    await asyncio.to_thread(ev.link.expect_silence, RESPONSE_SILENCE_S,
                            ignore=(Defs.MMTYPE_CM_ATTEN_CHAR,))


def _random_nonsession_run_id():
    """Random invalid runID for _021/_022; the ATS sets `inconc` if the
    random value collides with the session runID."""
    bad_run_id = os.urandom(Defs.RUN_ID_LEN)
    if bad_run_id == RUN_ID:
        raise PreconditionInconclusive(
            "INCONCLUSIVE: Invalid runID is equal to current runID.")
    return bad_run_id


# ---------------------------------------------------------------------------
# TCs 001/002 -- GoodCase match (Tables 79/80)
# ---------------------------------------------------------------------------
@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_001(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_001.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process, sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters and waits for
    CM_SLAC_MATCH.CNF message. Test System then checks that a CM_SLAC_MATCH.CNF
    message with the current runID, valid NID and NMK, EV MAC, EVSE MAC and all
    additional valid parameter is sent by the SUT.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    await _tb_cm_slac_match_001(ev)


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_002(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_002.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process, sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters and waits for
    CM_SLAC_MATCH.CNF message. Test System then checks that a CM_SLAC_MATCH.CNF
    message with the current runID, valid NID and NMK, EV MAC, EVSE MAC, and all
    additional valid parameter is sent by the SUT.

    PIXIT := cmValidate twin of _001: precondition f_SECC_CMN_PR_CmValidate_001
    (real BCB-toggle validation, failures INCONCLUSIVE).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_001(ev)


# ---------------------------------------------------------------------------
# TCs 003/004 -- CNF retransmission (Tables 81/82)
# ---------------------------------------------------------------------------
@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_003(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_003.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process, sends a CM_SLAC_MATCH.REQ (current runID, EV MAC, EVSE
    MAC) and ignores the received CM_SLAC_MATCH.CNF. After 'TT_match_response'
    timeout, Test System sends another CM_SLAC_MATCH.REQ and waits for the
    repetition of a valid CM_SLAC_MATCH.CNF. Test System then checks that a
    CM_SLAC_MATCH.CNF with the current runID, valid NID and NMK, EV MAC, EVSE
    MAC and all additional valid parameters is retransmitted by the SUT.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    await _tb_cm_slac_match_002(ev)


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_004(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_004.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process, sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters and ignores the
    received CM_SLAC_MATCH.CNF message. After 'TT_match_response' timeout, Test
    System sends another CM_SLAC_MATCH.REQ message with the current runID, EV
    MAC, EVSE MAC and all additional valid parameters and waits for the
    repetition of a valid CM_SLAC_MATCH.CNF message. Test System then checks
    that a CM_SLAC_MATCH.CNF message with the current runID, valid NID and NMK,
    EV MAC, EVSE MAC, and all additional valid parameters is retransmitted by
    the SUT.

    PIXIT := cmValidate twin of _003 (precondition f_SECC_CMN_PR_CmValidate_001).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_002(ev)


# ---------------------------------------------------------------------------
# TCs 005/006 -- REQ after session-timer expiry (Tables 83/84)
# ---------------------------------------------------------------------------
@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_005(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_005.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    await _tb_cm_slac_match_003(ev, with_validation=False)


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_006(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_006.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.

    PIXIT := cmValidate twin of _005; per f_SECC_CMN_TB_VTB_CmSlacMatch_003
    the session timer is TT_match_sequence (400 ms) in this variant.
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_003(ev, with_validation=True)


# ---------------------------------------------------------------------------
# TCs 007..022 -- invalid REQ before session expiry, then valid REQ after
# (Tables 85..100, behavior f_SECC_CMN_TB_VTB_CmSlacMatch_004)
# ---------------------------------------------------------------------------
@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_007(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_007.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'applicationType' equals to 'FF'H
    was sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    # m_CMN_CMN_SlacPayloadHeaderInvalid_001: applicationType 'FF'H.
    await _tb_cm_slac_match_004(ev, False, application_type=0xFF)


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_008(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_008.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'applicationType' equals to 'FF'H
    was sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.

    PIXIT := cmValidate twin of _007 (session timer TT_match_sequence).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_004(ev, True, application_type=0xFF)


@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_009(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_009.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'securityType' equals to 'FF'H was
    sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    # m_CMN_CMN_SlacPayloadHeaderInvalid_002: securityType 'FF'H.
    await _tb_cm_slac_match_004(ev, False, security_type=0xFF)


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_010(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_010.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'securityType' equals to 'FF'H was
    sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.

    PIXIT := cmValidate twin of _009 (session timer TT_match_sequence).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_004(ev, True, security_type=0xFF)


@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_011(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_011.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'mfvLength' equals to '0000'H was
    sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    # Invalid mvf_length = 0x0000 (valid REQ value is 0x003E).
    await _tb_cm_slac_match_004(ev, False, mvf_length=0x0000)


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_012(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_012.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'mfvLength' equals to '0000'H was
    sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.

    PIXIT := cmValidate twin of _011 (session timer TT_match_sequence).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_004(ev, True, mvf_length=0x0000)


@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_013(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_013.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evID' equals to
    '00000000000000000000000000000001'H was sent before timeout was triggered.
    Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT
    until the TT_match_response timer has expired.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    # Invalid evID (pev_id): 17-byte field, all zero except the final 0x01.
    await _tb_cm_slac_match_004(ev, False, pev_id=b"\x00" * 16 + b"\x01")


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_014(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_014.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evID' equals to
    '00000000000000000000000000000001'H was sent before timeout was triggered.
    Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT
    until the TT_match_response timer has expired.

    PIXIT := cmValidate twin of _013 (session timer TT_match_sequence).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_004(ev, True, pev_id=b"\x00" * 16 + b"\x01")


@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_015(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_015.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evMac' equals to '000000000000'H
    was sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    # Invalid evMac (pev_mac): 6 zero bytes.
    await _tb_cm_slac_match_004(ev, False, pev_mac=b"\x00" * 6)


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_016(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_016.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evMac' equals to '000000000000'H
    was sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.

    PIXIT := cmValidate twin of _015 (session timer TT_match_sequence).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_004(ev, True, pev_mac=b"\x00" * 6)


@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_017(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_017.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evseID' equals to
    '000000000000000000000000000000001'H was sent before timeout was triggered.
    Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT
    until the TT_match_response timer has expired.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    # Invalid evseID (evse_id): 17-byte field, all zero except the final 0x01.
    await _tb_cm_slac_match_004(ev, False, evse_id=b"\x00" * 16 + b"\x01")


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_018(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_018.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evseID' equals to
    '000000000000000000000000000000001'H was sent before timeout was triggered.
    Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT
    until the TT_match_response timer has expired.

    PIXIT := cmValidate twin of _017 (session timer TT_match_sequence).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_004(ev, True, evse_id=b"\x00" * 16 + b"\x01")


@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_019(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_019.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evseMac' equals to
    '000000000000'H was sent before timeout was triggered. Test System then
    checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the
    TT_match_response timer has expired.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    # Invalid evseMac: 6 zero bytes (overrides the learned SUT MAC).
    await _tb_cm_slac_match_004(ev, False, evse_mac=b"\x00" * 6)


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_020(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_020.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evseMac' equals to
    '000000000000'H was sent before timeout was triggered. Test System then
    checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the
    TT_match_response timer has expired.

    PIXIT := cmValidate twin of _019 (session timer TT_match_sequence).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_004(ev, True, evse_mac=b"\x00" * 6)


@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_021(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_021.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'runID' was sent before timeout
    was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is
    sent by the SUT until the TT_match_response timer has expired.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    await _tb_cm_slac_match_004(ev, False,
                                run_id=_random_nonsession_run_id())


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_022(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_022.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'runID' was sent before timeout
    was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is
    sent by the SUT until the TT_match_response timer has expired.

    PIXIT := cmValidate twin of _021 (session timer TT_match_sequence).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_004(ev, True,
                                run_id=_random_nonsession_run_id())


# ---------------------------------------------------------------------------
# TCs 023/024 -- CP State A before the REQ (Tables 101/102)
# ---------------------------------------------------------------------------
@pics.requires_pics("cm_validate", "none_",
                    "PIXIT_SECC_CMN_CmValidate == none_")
async def test_tc_secc_cmn_vtb_cm_slac_match_023(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_023.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process, indicates CP State A and sends a CM_SLAC_MATCH.REQ
    message with the current runID, EV MAC, EVSE MAC and all additional valid
    parameters. Test system then checks that no CM_SLAC_MATCH.CNF message is
    sent by the SUT until the TT_match_response timer has expired.
    """
    _annex_b_gate(slac_impl, with_validation=False)
    ev = conformance_ev
    await _precondition(ev, with_validation=False)
    await _tb_cm_slac_match_005(ev)


@pics.requires_pics("cm_validate", "cmValidate",
                    "PIXIT_SECC_CMN_CmValidate == cmValidate")
async def test_tc_secc_cmn_vtb_cm_slac_match_024(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmSlacMatch_024.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process, indicates CP State A and sends a CM_SLAC_MATCH.REQ
    message with the current runID, EV MAC, EVSE MAC and all additional valid
    parameters. Test system then checks that no CM_SLAC_MATCH.CNF message is
    sent by the SUT until the TT_match_response timer has expired.

    PIXIT := cmValidate twin of _023 (precondition f_SECC_CMN_PR_CmValidate_001).
    """
    _annex_b_gate(slac_impl, with_validation=True)
    ev = conformance_ev
    await _precondition(ev, with_validation=True)
    await _tb_cm_slac_match_005(ev)
