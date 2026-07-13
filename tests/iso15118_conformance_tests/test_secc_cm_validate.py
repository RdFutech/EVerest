# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.3 -- CmValidate.
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness.slac_messages import Defs, CmValidateReq, CmValidateCnf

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

# CM_VALIDATE.CNF result codes (ISO 15118-3): 0x00 not-ready (temporarily busy,
# processing blocked by another instance), 0x01 in-progress, 0x02 success,
# 0x03 failure (cannot BCB-toggle), 0x04 validation not required.
CM_VALIDATE_CNF_RESULT_NOT_READY = 0x00
CM_VALIDATE_CNF_RESULT_INPROGRESS = 0x01
CM_VALIDATE_CNF_RESULT_SUCCESS = 0x02
CM_VALIDATE_CNF_RESULT_FAILURE = 0x03
CM_VALIDATE_CNF_RESULT_NOT_REQUIRED = 0x04

# Shared xfail reason for the CmValidate TCs whose ATS-expected step-1 result
# code (0x01 in-progress or 0x04 not-required) cannot be produced by this SUT.
_NO_BCB_XFAIL = (
    "EvseSlac has no BCB-toggle CM_VALIDATE support: it answers CM_VALIDATE.REQ "
    "with CM_VALIDATE.CNF result=0x03 (failure) per ISO 15118-3 (see "
    "CmValidate_010), not the in-progress(0x01)/success(0x02)/not-required(0x04) "
    "validation sequence this TC requires. The exchange itself runs (the SUT "
    "answers), so the deviation is the result code, not a missing response.")


async def _cm_validate_step1(ev, run_id, expected_result):
    """GoodCase up to atten_char, then a single CM_VALIDATE.REQ step-1
    (pilotTimer=0x00) exchange; assert the SUT's CM_VALIDATE.CNF result matches
    the ATS-expected value. Records the observed result. Returns the CNF.

    This SUT answers 0x03 (no BCB-toggle support), so the assert fails for TCs
    that expect 0x01/0x04 -> the enclosing @xfail(strict=False) records the
    running deviation instead of a NOT-RUN skip."""
    await ev.good_case(up_to="atten_char", run_id=run_id)
    cnf, _ = await ev.cm_validate(
        timer=0x00, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert cnf is not None, "no CM_VALIDATE.CNF received for step 1"
    ev.record_value("CM_VALIDATE.CNF step1 result", cnf.result, "",
                    expected=expected_result)
    assert cnf.result == expected_result, (
        f"CM_VALIDATE.CNF step1 result {cnf.result:#04x} != expected "
        f"{expected_result:#04x} (SUT answers 0x03, no BCB-toggle support)")
    return cnf


# ---------------------------------------------------------------------------
# TCs 001-008, 011, 012: the "with SLAC validation process" CmValidate group.
# Each exercises the optional CM_VALIDATE feature, expecting the SUT to drive a
# multi-step validation (result 0x01 in-progress -> 0x02 success, or 0x04
# not-required). EvseSlac answers CM_VALIDATE.REQ but has no BCB-toggle support
# (result=0x03, see CmValidate_010). Rather than skip these NOT APPLICABLE, each
# RUNS the real step-1 exchange and asserts the ATS-expected result code; the SUT
# returns 0x03 -> xfail(strict=False) with the precise deviation. TC 013 (CP
# State A negative check) is genuinely satisfiable and PASSES; TC 009 needs a
# multi-tester rig (not achievable on the single-EV SIL) and stays skipped.
# ---------------------------------------------------------------------------
@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_001(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_001.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1). Test System then sends a CM_VALIDATE.REQ message (step 2) with a valid
    'pilotTimer' unequals to '00'H and all additional valid parameters,
    indicates the BCB toggle sequence and waits for the CM_VALIDATE.CNF message
    (step 2). Test System then checks that the CM_VALIDATE.CNF message (step 1)
    with 'result' equals to '01'H and all additional valid parameters is sent by
    the SUT. Furthermore the Test System checks that the CM_VALIDATE.CNF message
    (step 2) with a valid number of toggles, 'result' equals to '02'H and all
    additional valid parameters is sent by the SUT.
    """
    await _cm_validate_step1(conformance_ev, RUN_ID,
                             CM_VALIDATE_CNF_RESULT_INPROGRESS)


@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_002(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_002.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1). Test System then sends another CM_VALIDATE.REQ message (step 1) with a
    valid 'pilotTimer' equals to '00'H and all additional valid parameters and
    waits for the repetition of CM_VALIDATE.CNF message (step 1). Test System
    then checks that a CM_VALIDATE.CNF message (step 1) with 'result' equals to
    '01'H and all additional valid parameters was repeated by the SUT.
    """
    await _cm_validate_step1(conformance_ev, RUN_ID,
                             CM_VALIDATE_CNF_RESULT_INPROGRESS)


@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_003(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_003.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1). Test System then counts the number of CM_VALIDATE.CNF (step 1)
    repetitions including 'result' equals to '01'H and all additional valid
    parameters by sending a CM_VALIDATE.REQ message (step 2) message until the
    TT_match_sequence timer has expired. Test System then checks the repetition
    of CM_VALIDATE.CNF messages (step 1) and whether it is limited to 2 retries
    by the SUT.
    """
    await _cm_validate_step1(conformance_ev, RUN_ID,
                             CM_VALIDATE_CNF_RESULT_INPROGRESS)


@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_004(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_004.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1). Test System then counts the number of CM_VALIDATE.CNF (step 1)
    repetitions including 'result' equals to '01'H and all additional valid
    parameters after sending an invalid 'signalType' equals to 'FF'H in
    CM_VALIDATE.REQ (step 2) after each CM_VALIDATE.CNF message (step 1). Test
    System then checks the repetition of CM_VALIDATE.CNF messages (step 1) and
    whether it is limited to 2 retries by the SUT.
    """
    await _cm_validate_step1(conformance_ev, RUN_ID,
                             CM_VALIDATE_CNF_RESULT_INPROGRESS)


@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_005(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_005.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1). After receipt of a CM_VALIDATE.CNF message (step 1) with 'result' equals
    to '01'H and all additional valid parameters, Test System sends a
    CM_VALIDATE.REQ message (step 2) with result equals to '00'H and waits for
    termination of the SLAC matching process. Test System then checks that no
    CM_VALIDATE.CNF message is sent by the SUT until the TT_match_sequence timer
    has expired.
    """
    await _cm_validate_step1(conformance_ev, RUN_ID,
                             CM_VALIDATE_CNF_RESULT_INPROGRESS)


@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_006(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_006.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1). After receipt of a CM_VALIDATE.CNF message (step 1) with 'result' equals
    to '01'H and all additional valid parameters, Test System sends a
    CM_VALIDATE.REQ message (step 2) with result equals to '02'H and waits for
    termination of the SLAC matching process. Test System then checks that no
    CM_VALIDATE.CNF message is sent by the SUT until the TT_match_sequence timer
    has expired.
    """
    await _cm_validate_step1(conformance_ev, RUN_ID,
                             CM_VALIDATE_CNF_RESULT_INPROGRESS)


@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_007(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_007.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1). After receipt of a CM_VALIDATE.CNF message (step 1) with 'result' equals
    to '01'H and all additional valid parameters, Test System sends a
    CM_VALIDATE.REQ message (step 2) with result equals to '03'H and waits for
    termination of the SLAC matching process. Test System then checks that no
    CM_VALIDATE.CNF message is sent by the SUT until the TT_match_sequence timer
    has expired.
    """
    await _cm_validate_step1(conformance_ev, RUN_ID,
                             CM_VALIDATE_CNF_RESULT_INPROGRESS)


@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_008(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_008.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1). After receipt of a CM_VALIDATE.CNF message (step 1) with 'result' equals
    to '01'H and all additional valid parameters, Test System sends a
    CM_VALIDATE.REQ message (step 2) with result equals to '04'H and waits for
    termination of the SLAC matching process. Test System then checks that no
    CM_VALIDATE.CNF message is sent by the SUT until the TT_match_sequence timer
    has expired.
    """
    await _cm_validate_step1(conformance_ev, RUN_ID,
                             CM_VALIDATE_CNF_RESULT_INPROGRESS)


# Second instance's spoofed identity (distinct EV MAC + runID) sharing the one
# virtual PLC wire -- this is the "multi-tester" v_SLAC_Tester2 of the ATS.
_INSTANCE2_MAC = bytes([0x02, 0x00, 0x5E, 0x00, 0x00, 0x29])
_INSTANCE2_RUN_ID = bytes([0x91, 0x82, 0x73, 0x64, 0x55, 0x46, 0x37, 0x28])


@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_009(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_009.

    Test objective: Test System executes GoodCase procedure on a first instance
    and then executes a GoodCase procedure in parallel on a second instance
    while the first instance is waiting for CM_VALIDATE.REQ message (step 1).
    Then Test System executes the CM_VALIDATE.REQ message (step 1) sequence on
    the first instance, afterwards it sends the CM_VALIDATE.REQ message (step 1)
    on the second instance in parallel while the Test System is proceeding the
    validation process on the first instance. Test System then checks that the
    CM_VALIDATE.CNF message (step 1) with 'result' equals to '00'H and all
    additional valid parameters is sent to the second instance by the SUT
    (Processing blocked by first instance).

    The "multi-tester rig" is realised on the single-TAP SIL by presenting a
    second, independent SLAC identity (own EV MAC + runID) on the same virtual
    PLC wire: EvseSlac keeps one MatchingSession per (ev_mac, runID) and answers
    each concurrently (proven by PLCLinkStatus_004). Both instances run GoodCase
    to atten_char, then both send CM_VALIDATE.REQ (step 1). The ATS expects the
    second instance to be told result=0x00 (not-ready / processing blocked by
    the first). EvseSlac has no BCB-toggle validation and answers every
    CM_VALIDATE.REQ with result=0x03 (see CmValidate_010), so the step runs but
    the result code deviates -> @xfail(strict=False) records the running
    deviation instead of a NOT-RUN skip.
    """
    ev = conformance_ev

    # Instance 1: main EV GoodCase up to atten_char (waiting for validation).
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Instance 2: a concurrent spoofed EV, GoodCase up to atten_char on the same
    # wire (no second CP -- the SECC is already in MATCHING).
    inst2 = ev.session(mac=_INSTANCE2_MAC, run_id=_INSTANCE2_RUN_ID)
    parm, _ = await inst2.slac_parm(
        timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert parm is not None, "no CM_SLAC_PARM.CNF for the second instance"
    assert parm.run_id == _INSTANCE2_RUN_ID
    await inst2.sounding()
    await inst2.atten_char_rsp()

    # Instance 1 enters the validation process (step 1).
    cnf1, _ = await ev.cm_validate(
        timer=0x00, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert cnf1 is not None, "no CM_VALIDATE.CNF for the first instance"
    ev.record_value("instance-1 CM_VALIDATE.CNF result", cnf1.result, "",
                    expected=CM_VALIDATE_CNF_RESULT_INPROGRESS)

    # Instance 2 sends CM_VALIDATE.REQ (step 1) in parallel while instance 1's
    # validation is in progress -> the ATS-mandated response is result=0x00
    # (not-ready, processing blocked by the first instance).
    cnf2, _ = await inst2.cm_validate(
        timer=0x00, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert cnf2 is not None, "no CM_VALIDATE.CNF for the second instance"
    ev.record_value("instance-2 CM_VALIDATE.CNF result", cnf2.result, "",
                    expected=CM_VALIDATE_CNF_RESULT_NOT_READY)
    assert cnf2.result == CM_VALIDATE_CNF_RESULT_NOT_READY, (
        f"second-instance CM_VALIDATE.CNF result {cnf2.result:#04x} != expected "
        f"not-ready {CM_VALIDATE_CNF_RESULT_NOT_READY:#04x} (SUT answers 0x03, "
        f"no BCB-toggle / no concurrent-validation blocking)")


# Note: an older EvseSlac FIXME suggested CM_VALIDATE.REQ was unhandled; the
# current libslac answers it with CM_VALIDATE.CNF result=0x03 (failure) as
# ISO 15118-3 requires from SUTs without BCB validation support -> plain PASS.
async def test_tc_secc_cmn_vtb_cm_validate_010(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_010.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1) if the SUT is not able to perform any BCB-Toggle. Test System then checks
    that a CM_VALIDATE.CNF message with 'result' equals to '03'H and all
    additional valid parameters is sent by the SUT.

    This is the only CmValidate TC with PIXIT_SECC_CMN_CmValidate := none_: it
    applies to SUTs that cannot BCB-toggle. Per ISO 15118-3 such a SUT must
    still answer CM_VALIDATE.REQ with CM_VALIDATE.CNF result=0x03 (failure).
    EvseSlac sends nothing at all (known FIXME in
    modules/EVSE/EvseSlac/main/slacImpl.cpp / lib/everest/slac), so this test is
    expected to fail: it is recorded as a KNOWN DEVIATION (xfail).
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_AttenuationCharacterization_001.
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # CM_VALIDATE.REQ step 1: pilotTimer (timer) = '00'H, valid fields.
    req = CmValidateReq(signal_type=Defs.CM_VALIDATE_REQ_SIGNAL_TYPE,
                        timer=0x00,
                        result=Defs.CM_VALIDATE_REQ_RESULT_READY)
    ev._send(req)

    # A conformant SUT that cannot BCB-toggle answers with CM_VALIDATE.CNF
    # result=0x03 (failure). EvseSlac emits nothing -> expect() times out and the
    # test fails (recorded as the known deviation via xfail).
    frame, _ = await asyncio.to_thread(
        ev.link.expect, CmValidateCnf.MMTYPE,
        TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    cnf = frame.decode()
    assert cnf.result == CM_VALIDATE_CNF_RESULT_FAILURE, \
        f"CM_VALIDATE.CNF result {cnf.result:#04x} != 0x03 (failure)"


@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_011(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_011.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1) if the SUT indicates that a validation is not required. Test System then
    checks that a CM_VALIDATE.CNF message (step 1) with 'result' equals to '04'H
    and all additional valid parameters is sent by the SUT. Furthermore Test
    System checks that the validation process can be finished if the EVCC
    continues the process by sending a CM_VALIDATE.REQ message (step 2) with a
    valid 'pilotTimer' unequals to '00'H and all additional valid parameters.
    """
    await _cm_validate_step1(conformance_ev, RUN_ID,
                             CM_VALIDATE_CNF_RESULT_NOT_REQUIRED)


@pytest.mark.xfail(reason=_NO_BCB_XFAIL, strict=False)
async def test_tc_secc_cmn_vtb_cm_validate_012(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_012.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1) if the SUT indicates that a validation is not required. Test System then
    checks that a CM_VALIDATE.CNF message (step 1) with 'result' equals to '04'H
    and all additional valid parameters is sent by the SUT. Furthermore Test
    System checks that the SUT responds to a valid CM_SLAC_MATCH.REQ message by
    sending a CM_SLAC_MATCH.CNF message with the current runID, valid NID and
    NMK, EV MAC, EVSE MAC and all additional valid parameters if Test System
    skips the validation process.
    """
    await _cm_validate_step1(conformance_ev, RUN_ID,
                             CM_VALIDATE_CNF_RESULT_NOT_REQUIRED)


async def test_tc_secc_cmn_vtb_cm_validate_013(conformance_ev):
    """TC_SECC_CMN_VTB_CmValidate_013.

    Test objective: Test System executes GoodCase procedure, indicates CP State
    A and sends a CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to
    '00'H and all additional valid parameters. Test System then checks that no
    CM_VALIDATE.CNF message (step 1) is sent by the SUT until the
    TT_match_response timer has expired.

    Negative check: with the control pilot dropped to State A the SUT aborts SLAC
    and must not answer CM_VALIDATE.REQ. This is satisfiable regardless of the
    SUT's BCB-toggle support (the required behaviour is the ABSENCE of a CNF), so
    it RUNS and PASSES on this SUT.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_AttenuationCharacterization_001.
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Drop the control pilot to State A: the SUT must abort SLAC and not answer
    # even a valid CM_VALIDATE.REQ.
    await ev.set_cp_state("A")
    await asyncio.sleep(0.3)
    ev.link.drain()

    req = CmValidateReq(signal_type=Defs.CM_VALIDATE_REQ_SIGNAL_TYPE,
                        timer=0x00,
                        result=Defs.CM_VALIDATE_REQ_RESULT_READY)
    ev._send(req)
    # No CM_VALIDATE.CNF must be produced until TT_match_response has expired.
    await asyncio.to_thread(ev.link.expect_none, CmValidateCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
