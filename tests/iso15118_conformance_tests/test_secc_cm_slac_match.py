# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.4 -- CmSlacMatch.
"""

import asyncio
import os

import pytest

from everest.testing.core_utils.common import Requirement

from harness.slac_messages import Defs, CmSlacMatchCnf, derive_nid_from_nmk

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
SIL_TIMING_MARGIN_S = 0.8
TT_MATCH_RESPONSE_S = Defs.TT_MATCH_RESPONSE_MS / 1000.0

# CM_VALIDATE.CNF result codes (ISO 15118-3): 0x01 in-progress, 0x02 success,
# 0x03 failure (cannot BCB-toggle), 0x04 validation not required. This SUT
# (EvseSlac) answers 0x03 (no BCB-toggle validation support), see CmValidate_010.
CM_VALIDATE_CNF_RESULT_FAILURE = 0x03


async def _good_case_with_validation(ev, run_id):
    """GoodCase up to atten_char followed by the "with SLAC validation process"
    precondition (f_SECC_CMN_PR_CmValidate_001): send a CM_VALIDATE.REQ and
    observe the SUT's CM_VALIDATE.CNF. EvseSlac has no BCB-toggle validation
    support and answers result=0x03 (failure) per ISO 15118-3; we record that and
    then proceed to CM_SLAC_MATCH exactly as the no-validation twin does. If the
    validation exchange did NOT complete (no CNF), the caller's assertions below
    still hold because the SUT never entered a validation sub-state."""
    await ev.good_case(up_to="atten_char", run_id=run_id)
    cnf, _ = await ev.cm_validate(
        timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert cnf is not None, "no CM_VALIDATE.CNF received for the validation step"
    ev.record_value("CM_VALIDATE.CNF result (no BCB-toggle support)",
                    cnf.result, "", expected=CM_VALIDATE_CNF_RESULT_FAILURE)


def _assert_valid_match_cnf(ev, cnf, ev_mac, evse_mac, run_id):
    assert cnf is not None, "no CM_SLAC_MATCH.CNF received"
    assert cnf.run_id == run_id, \
        f"run_id mismatch: cnf={cnf.run_id.hex()} req={run_id.hex()}"
    assert cnf.application_type == Defs.COMMON_APPLICATION_TYPE
    assert cnf.security_type == Defs.COMMON_SECURITY_TYPE
    ev.record_value("CM_SLAC_MATCH.CNF mvf_length", cnf.mvf_length, "",
                    expected=Defs.CM_SLAC_MATCH_CNF_MVF_LENGTH)
    assert cnf.mvf_length == Defs.CM_SLAC_MATCH_CNF_MVF_LENGTH
    assert cnf.pev_mac == ev_mac, \
        f"pev_mac mismatch: {cnf.pev_mac.hex()} != {ev_mac.hex()}"
    assert cnf.evse_mac == evse_mac, \
        f"evse_mac mismatch: {cnf.evse_mac.hex()} != {evse_mac.hex()}"
    # NMK: 16 bytes, non-zero.
    ev.record_value("CM_SLAC_MATCH.CNF NMK length", len(cnf.nmk), "",
                    expected=Defs.NMK_LEN)
    assert len(cnf.nmk) == Defs.NMK_LEN
    assert cnf.nmk != b"\x00" * Defs.NMK_LEN, "NMK must be non-zero"
    # NID: 7 bytes, consistent with the NMK (SHA-256 x5 derivation).
    ev.record_value("CM_SLAC_MATCH.CNF NID length", len(cnf.nid), "",
                    expected=Defs.NID_LEN)
    assert len(cnf.nid) == Defs.NID_LEN
    assert cnf.nid == derive_nid_from_nmk(cnf.nmk), \
        f"NID {cnf.nid.hex()} not consistent with NMK {cnf.nmk.hex()}"


async def test_tc_secc_cmn_vtb_cm_slac_match_001(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_001.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process, sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters and waits for
    CM_SLAC_MATCH.CNF message. Test System then checks that a CM_SLAC_MATCH.CNF
    message with the current runID, valid NID and NMK, EV MAC, EVSE MAC and all
    additional valid parameter is sent by the SUT.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_AttenuationCharacterization_001: state B,
    # CM_SLAC_PARM exchange, sounding and CM_ATTEN_CHAR.RSP.
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    cnf, latency = await ev.slac_match(
        run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)

    _assert_valid_match_cnf(ev, cnf, ev.mac, ev.link.evse_mac, RUN_ID)
    assert latency <= TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S

    # Program the EV-side modem with the matched NMK so the simulated HPGP link
    # comes up (link_status_detection is enabled): the SECC only leaves
    # WaitForLinkState for MATCHED once the link is reported up.
    await ev.set_key(nmk=cnf.nmk)

    # After a successful match the SECC SLAC state must be MATCHED.
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)


async def test_tc_secc_cmn_vtb_cm_slac_match_003(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_003.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process, sends a CM_SLAC_MATCH.REQ (current runID, EV MAC, EVSE
    MAC) and ignores the received CM_SLAC_MATCH.CNF. After 'TT_match_response'
    timeout, Test System sends another CM_SLAC_MATCH.REQ and waits for the
    repetition of a valid CM_SLAC_MATCH.CNF. Test System then checks that a
    CM_SLAC_MATCH.CNF with the current runID, valid NID and NMK, EV MAC, EVSE
    MAC and all additional valid parameters is retransmitted by the SUT.

    Requires ``link_status_detection: true`` in the SUT config: only then does
    the SECC park in WaitForLinkState after the first CNF (the HPGP link is not
    yet up because the EV has deliberately not programmed its modem) and
    retransmit CM_SLAC_MATCH.CNF on the repeated REQ. We must therefore NOT
    call set_key before re-sending the REQ.
    """
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # First REQ -> receive and ignore the CNF. Do NOT set_key: the SECC stays in
    # WaitForLinkState (link down) so it can answer a repeated MATCH.REQ.
    cnf1, _ = await ev.slac_match(
        run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert cnf1 is not None

    # Wait past TT_match_response, then re-send the REQ and expect a retransmit.
    await asyncio.sleep(TT_MATCH_RESPONSE_S + 0.1)
    cnf2, _ = await ev.slac_match(
        run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    _assert_valid_match_cnf(ev, cnf2, ev.mac, ev.link.evse_mac, RUN_ID)

    # Completion (optional): now bring the link up and confirm the SECC reaches
    # MATCHED, exercising the WaitForLinkState -> MatchedState transition.
    await ev.set_key(nmk=cnf2.nmk)
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)


async def test_tc_secc_cmn_vtb_cm_slac_match_005(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_005.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.
    """
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Let the TT_EVSE_match_session timer (10 s) expire before matching.
    await asyncio.sleep(Defs.TT_EVSE_MATCH_SESSION_MS / 1000.0 + 1.0)
    ev.link.drain()

    await ev.slac_match(run_id=RUN_ID, wait=False)
    # No CM_SLAC_MATCH.CNF must be produced (the session has timed out).
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


# ---------------------------------------------------------------------------
# Even-numbered TCs: "with SLAC validation process" variants.
# Precondition f_SECC_CMN_PR_CmValidate_001 runs a CM_VALIDATE exchange before
# the match. EvseSlac has no BCB-toggle validation support and answers
# CM_VALIDATE.REQ with result=0x03 (failure) per ISO 15118-3 (see
# CmValidate_010), which does NOT block matching. Rather than skip these as
# NOT APPLICABLE, each RUNS the CM_VALIDATE step (recording the 0x03 result via
# _good_case_with_validation) and then asserts exactly the same SUT behaviour as
# its no-validation odd twin (they pass on this SUT).
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_cm_slac_match_002(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_002.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process, sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters and waits for
    CM_SLAC_MATCH.CNF message. Test System then checks that a CM_SLAC_MATCH.CNF
    message with the current runID, valid NID and NMK, EV MAC, EVSE MAC, and all
    additional valid parameter is sent by the SUT.

    "With SLAC validation process" twin of _001: a CM_VALIDATE exchange precedes
    the match. EvseSlac answers CM_VALIDATE.REQ with result=0x03 (no BCB-toggle
    support) and then matches identically to the no-validation path.
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    cnf, latency = await ev.slac_match(
        run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    _assert_valid_match_cnf(ev, cnf, ev.mac, ev.link.evse_mac, RUN_ID)
    assert latency <= TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S
    await ev.set_key(nmk=cnf.nmk)
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)


async def test_tc_secc_cmn_vtb_cm_slac_match_004(conformance_ev):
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

    "With SLAC validation process" twin of _003 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    cnf1, _ = await ev.slac_match(
        run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert cnf1 is not None
    await asyncio.sleep(TT_MATCH_RESPONSE_S + 0.1)
    cnf2, _ = await ev.slac_match(
        run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    _assert_valid_match_cnf(ev, cnf2, ev.mac, ev.link.evse_mac, RUN_ID)
    await ev.set_key(nmk=cnf2.nmk)
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)


async def test_tc_secc_cmn_vtb_cm_slac_match_006(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_006.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.

    "With SLAC validation process" twin of _005 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    await asyncio.sleep(Defs.TT_EVSE_MATCH_SESSION_MS / 1000.0 + 1.0)
    ev.link.drain()
    await ev.slac_match(run_id=RUN_ID, wait=False)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_007(conformance_ev):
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
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Invalid applicationType = 0xFF: the SUT must not answer with a CNF.
    await ev.slac_match(run_id=RUN_ID, wait=False, application_type=0xFF)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_008(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_008.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'applicationType' equals to 'FF'H
    was sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.

    "With SLAC validation process" twin of _007 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    await ev.slac_match(run_id=RUN_ID, wait=False, application_type=0xFF)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_009(conformance_ev):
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
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Invalid securityType = 0xFF: the SUT must not answer with a CNF.
    await ev.slac_match(run_id=RUN_ID, wait=False, security_type=0xFF)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_010(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_010.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'securityType' equals to 'FF'H was
    sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.

    "With SLAC validation process" twin of _009 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    await ev.slac_match(run_id=RUN_ID, wait=False, security_type=0xFF)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_011(conformance_ev):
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
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Invalid mvf_length = 0x0000 (valid REQ value is 0x003E): no CNF expected.
    await ev.slac_match(run_id=RUN_ID, wait=False, mvf_length=0x0000)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_012(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_012.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'mfvLength' equals to '0000'H was
    sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.

    "With SLAC validation process" twin of _011 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    await ev.slac_match(run_id=RUN_ID, wait=False, mvf_length=0x0000)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_013(conformance_ev):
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
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Invalid evID (pev_id): 17-byte field, all zero except the final byte 0x01.
    await ev.slac_match(run_id=RUN_ID, wait=False,
                        pev_id=b"\x00" * 16 + b"\x01")
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_014(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_014.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evID' equals to
    '00000000000000000000000000000001'H was sent before timeout was triggered.
    Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT
    until the TT_match_response timer has expired.

    "With SLAC validation process" twin of _013 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    await ev.slac_match(run_id=RUN_ID, wait=False,
                        pev_id=b"\x00" * 16 + b"\x01")
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_015(conformance_ev):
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
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Invalid evMac (pev_mac): 6 zero bytes.
    await ev.slac_match(run_id=RUN_ID, wait=False, pev_mac=b"\x00" * 6)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_016(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_016.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evMac' equals to '000000000000'H
    was sent before timeout was triggered. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.

    "With SLAC validation process" twin of _015 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    await ev.slac_match(run_id=RUN_ID, wait=False, pev_mac=b"\x00" * 6)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_017(conformance_ev):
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
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Invalid evseID (evse_id): 17-byte field, all zero except the final 0x01.
    await ev.slac_match(run_id=RUN_ID, wait=False,
                        evse_id=b"\x00" * 16 + b"\x01")
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_018(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_018.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evseID' equals to
    '000000000000000000000000000000001'H was sent before timeout was triggered.
    Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT
    until the TT_match_response timer has expired.

    "With SLAC validation process" twin of _017 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    await ev.slac_match(run_id=RUN_ID, wait=False,
                        evse_id=b"\x00" * 16 + b"\x01")
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_019(conformance_ev):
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
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Invalid evseMac (evse_mac): 6 zero bytes. Passing it explicitly overrides
    # the learned SUT MAC that slac_match() would otherwise use.
    await ev.slac_match(run_id=RUN_ID, wait=False, evse_mac=b"\x00" * 6)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_020(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_020.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'evseMac' equals to
    '000000000000'H was sent before timeout was triggered. Test System then
    checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the
    TT_match_response timer has expired.

    "With SLAC validation process" twin of _019 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    await ev.slac_match(run_id=RUN_ID, wait=False, evse_mac=b"\x00" * 6)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_021(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_021.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'runID' was sent before timeout
    was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is
    sent by the SUT until the TT_match_response timer has expired.
    """
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Random 8-byte runID that differs from the session runID (mirrors the
    # Annex 'inconc' guard: verdict is inconclusive if it collides).
    bad_run_id = os.urandom(Defs.RUN_ID_LEN)
    assert bad_run_id != RUN_ID, "random runID collided with the session runID"
    await ev.slac_match(run_id=bad_run_id, wait=False)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_022(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_022.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Furthermore an additional
    CM_SLAC_MATCH.REQ message with an invalid 'runID' was sent before timeout
    was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is
    sent by the SUT until the TT_match_response timer has expired.

    "With SLAC validation process" twin of _021 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    bad_run_id = os.urandom(Defs.RUN_ID_LEN)
    assert bad_run_id != RUN_ID, "random runID collided with the session runID"
    await ev.slac_match(run_id=bad_run_id, wait=False)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_023(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_023.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process, indicates CP State A and sends a CM_SLAC_MATCH.REQ
    message with the current runID, EV MAC, EVSE MAC and all additional valid
    parameters. Test system then checks that no CM_SLAC_MATCH.CNF message is
    sent by the SUT until the TT_match_response timer has expired.
    """
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Drop the control pilot to State A: the SUT must abort SLAC and not answer
    # even a valid CM_SLAC_MATCH.REQ.
    await ev.set_cp_state("A")
    await asyncio.sleep(0.3)
    ev.link.drain()

    await ev.slac_match(run_id=RUN_ID, wait=False)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_slac_match_024(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_024.

    Test objective: Test System executes GoodCase procedure with SLAC
    validation process, indicates CP State A and sends a CM_SLAC_MATCH.REQ
    message with the current runID, EV MAC, EVSE MAC and all additional valid
    parameters. Test system then checks that no CM_SLAC_MATCH.CNF message is
    sent by the SUT until the TT_match_response timer has expired.

    "With SLAC validation process" twin of _023 (see _good_case_with_validation).
    """
    ev = conformance_ev
    await _good_case_with_validation(ev, RUN_ID)

    await ev.set_cp_state("A")
    await asyncio.sleep(0.3)
    ev.link.drain()
    await ev.slac_match(run_id=RUN_ID, wait=False)
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
