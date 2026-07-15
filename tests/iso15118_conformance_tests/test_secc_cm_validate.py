# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.3 -- CmValidate.

Annex B selection (verified against the -5 control part):
  * TCs 001-009 and 013 run iff PIXIT_SECC_CMN_CmValidate == cmValidate
    (EvseSlacNeo); NOT APPLICABLE on the none_ variant (EvseSlac).
  * TCs 011/012 additionally require
    PIXIT_SECC_CMN_ArchitectureValidationNotRequired == true, which neither
    variant declares -> NOT APPLICABLE on both (bodies document what a future
    SUT declaring it must pass).
  * TC 010 runs iff PIXIT_SECC_CMN_CmValidate == none_ (EvseSlac); NOT
    APPLICABLE on EvseSlacNeo.

The per-variant PICS/PIXIT record lives in harness/pics.py; each TC gates
itself at runtime (first statement) so the conformance report still gets the
per-TC metadata row.

Timers (ISO 15118-3 Table A.1 / -5 Annex A): TT_match_response = 0.2 s,
TT_match_sequence = 0.4 s, TP_EV_vald_toggle = 2.0 s,
TP_EV_vald_state_duration = 0.3 s, C_vald_nb_toggles = 2, C_EV_match_retry
= 2. The only latency allowance folded on top of a -3 timer is the ATS's
par_CMN_Transmission_Delay = 0.25 s.
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.slac_messages import (
    Defs, CmValidateReq, CmValidateCnf, derive_nid_from_nmk,
)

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

# Acceptance windows: the pure -3 timer + the ATS's transmission-delay
# allowance (par_CMN_Transmission_Delay = 0.25 s) where the Annex E function
# folds it in (tc_TT_match_sequence.start(par_TT_match_sequence +
# par_CMN_Transmission_Delay)); the per-attempt REQ->CNF window is
# TT_match_response + 0.25 s (the harness retry-procedure default).
RESPONSE_WINDOW_S = (Defs.TT_MATCH_RESPONSE_MS
                     + Defs.TRANSMISSION_DELAY_MS) / 1000.0
SEQUENCE_WINDOW_S = (Defs.TT_MATCH_SEQUENCE_MS
                     + Defs.TRANSMISSION_DELAY_MS) / 1000.0

# Step-2 pilotTimer encoding (Annex C testcases / E.1.3):
# int(par_TP_EV_vald_toggle * 10.0) - 1 = 19 (100 ms units), i.e. the timer
# value covering the whole BCB toggle sequence. Matches
# validation_step2_with_toggles()'s own encoding.
STEP2_PILOT_TIMER = int((Defs.TP_EV_VALD_TOGGLE_MS / 1000.0) * 10.0) - 1

ANNEX_B_CMVALIDATE = "PIXIT_SECC_CMN_CmValidate == cmValidate"
ANNEX_B_NONE = "PIXIT_SECC_CMN_CmValidate == none_"
ANNEX_B_ARCH = ("PIXIT_SECC_CMN_CmValidate == cmValidate and "
                "PIXIT_SECC_CMN_ArchitectureValidationNotRequired")


def _gate_cm_validate(slac_impl):
    """Annex B guard for TCs 001-009/013."""
    pics.skip_unless_pics(slac_impl, "cm_validate", "cmValidate",
                          annex_b=ANNEX_B_CMVALIDATE)


def _gate_arch_validation_not_required(slac_impl):
    """Annex B guard for TCs 011/012 (currently N/A on BOTH variants:
    EvseSlac declares cm_validate=none_, EvseSlacNeo declares
    architecture_validation_not_required=False)."""
    pics.skip_unless_pics(slac_impl, "cm_validate", "cmValidate",
                          annex_b=ANNEX_B_ARCH)
    pics.skip_unless_pics(slac_impl, "architecture_validation_not_required",
                          True, annex_b=ANNEX_B_ARCH)


def _assert_step1_cnf_template(ev, cnf, expected_result, label="step 1"):
    """Annex F md_CMN_CMN_CmValidateCnf_001: the step-1 CNF template pins
    signalType == '00'H and toggleNum == '00'H; the result byte is the TC's
    expected value."""
    assert cnf is not None, f"no CM_VALIDATE.CNF ({label}) received"
    ev.record_value(f"CM_VALIDATE.CNF {label} result", cnf.result, "",
                    expected=expected_result)
    assert cnf.signal_type == Defs.CM_VALIDATE_REQ_SIGNAL_TYPE, (
        f"CM_VALIDATE.CNF {label} signalType {cnf.signal_type:#04x} != 0x00 "
        f"(md_CMN_CMN_CmValidateCnf_001 pins it)")
    assert cnf.toggle_num == 0x00, (
        f"CM_VALIDATE.CNF {label} toggleNum {cnf.toggle_num:#04x} != 0x00 "
        f"(md_CMN_CMN_CmValidateCnf_001 pins it)")
    assert cnf.result == expected_result, (
        f"CM_VALIDATE.CNF {label} result {cnf.result:#04x} != "
        f"{expected_result:#04x} required by ISO 15118-5 for this TC")


async def _step1_exchange(ev, expected_result, session=None):
    """CM_VALIDATE.REQ (step 1, pilotTimer '00'H) exchange per the ATS
    procedure (initial REQ + C_EV_match_retry retries, each with a
    TT_match_response + 0.25 s window; exhaustion == matching FAILED), then
    the full step-1 CNF template check. When the TC expects 'ready' (0x01),
    a notReady (0x00) answer is re-polled after 0.5 s per
    f_checkResultFieldStep1 (bounded) before the assert. Returns the CNF."""
    re_polls = (3 if expected_result == Defs.CM_VALIDATE_REQ_RESULT_READY
                else 0)
    if session is not None:
        cnf, latency = await session.cm_validate(timer=0x00,
                                                 re_poll_not_ready=re_polls)
    else:
        cnf, latency = await ev.cm_validate(timer=0x00,
                                            re_poll_not_ready=re_polls)
    ev.record_measurement("CM_VALIDATE.CNF (step 1) response time", latency,
                          "TT_match_response")
    _assert_step1_cnf_template(ev, cnf, expected_result)
    return cnf


async def _step2_success(ev, session=None):
    """Step 2 + BCB toggles + step-2 CNF (Annex E f_SECC_CMN_TB_VTB_
    CmValidate_007 / the step-2 half of f_..._001): assert result == '02'H
    (success) and toggleNum == C_vald_nb_toggles. Returns the CNF."""
    cnf, _ = await ev.validation_step2_with_toggles(session=session)
    assert cnf is not None, "no CM_VALIDATE.CNF (step 2) received"
    ev.record_value("CM_VALIDATE.CNF step-2 result", cnf.result, "",
                    expected=Defs.CM_VALIDATE_RESULT_SUCCESS)
    ev.record_value("CM_VALIDATE.CNF step-2 toggle_num", cnf.toggle_num, "",
                    expected=Defs.C_VALD_NB_TOGGLES)
    assert cnf.result == Defs.CM_VALIDATE_RESULT_SUCCESS, (
        f"CM_VALIDATE.CNF step-2 result {cnf.result:#04x} != 0x02 (success)")
    assert cnf.toggle_num == Defs.C_VALD_NB_TOGGLES, (
        f"CM_VALIDATE.CNF step-2 toggleNum {cnf.toggle_num} != "
        f"C_vald_nb_toggles ({Defs.C_VALD_NB_TOGGLES}): the number of "
        f"detected BCB toggles is not correct")
    return cnf


async def _step2_toggles_expect_no_cnf(ev):
    """The failed-validation tail of f_..._003/_004: after the step-1 CNF
    retry limit, send a VALID step-2 REQ + the BCB toggle sequence anyway;
    the SUT considers the matching process FAILED and must NOT answer with a
    step-2 CNF within TT_match_response (+0.25 s). Any other A.9-set frame in
    the window is the alt's catch-all (strict expect inside the helper)."""
    with pytest.raises(TimeoutError):
        await ev.validation_step2_with_toggles()


async def _count_step1_repetitions(ev, on_each_cnf=None):
    """f_..._003/_004 repetition counting: after the first step-1 CNF the SUT
    must repeat it within TT_match_sequence + 0.25 s of the previous one,
    limited to C_EV_match_retry = 2 repetitions; after the limit no further
    CNF may arrive for another TT_match_sequence + 0.25 s window.

    ``on_each_cnf`` (optional) is called after the first CNF and after each
    repetition (f_..._004 sends its invalid step-2 REQ there)."""
    # Single step-1 REQ (the counting requires exactly one stimulus: no
    # retry procedure here, per f_..._003/_004), first CNF within
    # TT_match_response + the transmission-delay allowance.
    cnf, latency = await ev.cm_validate(timer=0x00, retries=0)
    ev.record_measurement("CM_VALIDATE.CNF (step 1) response time", latency,
                          "TT_match_response")
    _assert_step1_cnf_template(ev, cnf, Defs.CM_VALIDATE_REQ_RESULT_READY)
    if on_each_cnf is not None:
        on_each_cnf()
    repetitions = 0
    for _ in range(Defs.C_EV_MATCH_RETRY):
        # The outer alt of f_..._003/_004 carries the catch-all -> strict
        # window; late CM_ATTEN_CHAR.IND retransmissions are the function's
        # explicit tolerated `repeat` branch.
        frame, _ = await ev._expect(
            CmValidateCnf.MMTYPE, SEQUENCE_WINDOW_S,
            predicate=lambda f: f.decode().signal_type
            == Defs.CM_VALIDATE_REQ_SIGNAL_TYPE,
            strict=True, ignore=(Defs.MMTYPE_CM_ATTEN_CHAR,))
        repetitions += 1
        _assert_step1_cnf_template(ev, frame.decode(),
                                   Defs.CM_VALIDATE_REQ_RESULT_READY,
                                   label=f"step-1 repetition #{repetitions}")
        if on_each_cnf is not None:
            on_each_cnf()
    ev.record_value("CM_VALIDATE.CNF step-1 repetitions", repetitions, "",
                    expected=Defs.C_EV_MATCH_RETRY)
    # Beyond the limit: no further step-1 CNF until TT_match_sequence (+0.25)
    # has expired. The post-limit alt of f_..._003/_004 has NO catch-all
    # branch (only the CNF-> fail / timeout -> pass pair), so per TTCN
    # semantics only a CM_VALIDATE.CNF fails here -> expect_none.
    await asyncio.to_thread(ev.link.expect_none, CmValidateCnf.MMTYPE,
                            SEQUENCE_WINDOW_S)


async def _atten_char_precondition(ev):
    """f_SECC_CMN_PR_AttenuationCharacterization_001 (GoodCase up to the
    answered CM_ATTEN_CHAR exchange). Failures here are INCONCLUSIVE, not
    FAIL (the ATS invokes precondition chains with the inconc verdict)."""
    with ev.precondition("f_SECC_CMN_PR_AttenuationCharacterization_001"):
        await ev.good_case(up_to="atten_char", run_id=RUN_ID)


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_CMVALIDATE)
async def test_tc_secc_cmn_vtb_cm_validate_001(conformance_ev, slac_impl):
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
    _gate_cm_validate(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)
    # f_SECC_CMN_TB_VTB_CmValidate_001: step-1 exchange (CNF template:
    # signalType 0, toggleNum 0, result '01'H), ...
    await _step1_exchange(ev, Defs.CM_VALIDATE_REQ_RESULT_READY)
    # ... then step 2 (pilotTimer 19) + C_vald_nb_toggles B-C-B toggles at
    # 0.3 s/state, dwell to TP_EV_vald_toggle, step-2 CNF: result '02'H and
    # toggleNum == C_vald_nb_toggles.
    await _step2_success(ev)


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_CMVALIDATE)
async def test_tc_secc_cmn_vtb_cm_validate_002(conformance_ev, slac_impl):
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
    _gate_cm_validate(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)
    # f_SECC_CMN_TB_VTB_CmValidate_002: step-1 exchange ...
    await _step1_exchange(ev, Defs.CM_VALIDATE_REQ_RESULT_READY)
    # ... then, WITHOUT step 2, another step-1 REQ (pilotTimer '00'H): the
    # step-1 CNF must be repeated within TT_match_response (+0.25 s); the
    # function's second alt is single-shot (no retries).
    cnf, latency = await ev.cm_validate(timer=0x00, retries=0)
    ev.record_measurement("repeated CM_VALIDATE.CNF (step 1) response time",
                          latency, "TT_match_response")
    _assert_step1_cnf_template(ev, cnf, Defs.CM_VALIDATE_REQ_RESULT_READY,
                               label="step-1 repetition")


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_CMVALIDATE)
async def test_tc_secc_cmn_vtb_cm_validate_003(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmValidate_003.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1). Test System then counts the number of CM_VALIDATE.CNF (step 1)
    repetitions including 'result' equals to '01'H and all additional valid
    parameters without sending a CM_VALIDATE.REQ message (step 2) message until
    the TT_match_sequence timer has expired. Test System then checks the
    repetition of CM_VALIDATE.CNF messages (step 1) and whether it is limited
    to 2 retries by the SUT.
    """
    _gate_cm_validate(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)
    # f_SECC_CMN_TB_VTB_CmValidate_003: single step-1 REQ, then count the
    # SUT's step-1 CNF repetitions (each within TT_match_sequence + 0.25 s of
    # the previous CNF, exactly C_EV_match_retry = 2, then silence) WITHOUT
    # ever sending a step-2 REQ.
    await _count_step1_repetitions(ev)
    # Tail of f_..._003: after the retry limit the validation is FAILED; a
    # valid step-2 REQ + BCB toggle sequence must NOT be answered.
    await _step2_toggles_expect_no_cnf(ev)


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_CMVALIDATE)
async def test_tc_secc_cmn_vtb_cm_validate_004(conformance_ev, slac_impl):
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
    _gate_cm_validate(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)

    # md_CMN_CMN_CmValidateReq_004('FF'H, v_pilotTimer, '01'H): invalid
    # signalType, valid pilotTimer (19) and result 'ready'.
    def send_invalid_step2():
        ev._send(CmValidateReq(signal_type=0xFF, timer=STEP2_PILOT_TIMER,
                               result=Defs.CM_VALIDATE_REQ_RESULT_READY))

    # f_SECC_CMN_TB_VTB_CmValidate_004: single step-1 REQ; after EACH step-1
    # CNF send the invalid step-2 REQ; the SUT must keep repeating the step-1
    # CNF, limited to 2 retries, then stay silent.
    await _count_step1_repetitions(ev, on_each_cnf=send_invalid_step2)
    # Tail of f_..._004: matching FAILED -- a valid step-2 REQ + BCB toggles
    # must not be answered.
    await _step2_toggles_expect_no_cnf(ev)


async def _step2_result_byte_terminates(ev, result_byte):
    """Shared body of TCs 005-008 (f_SECC_CMN_TB_VTB_CmValidate_005 with
    md_CMN_CMN_CmValidateReq_004('00'H, v_pilotTimer, result)): step-1
    exchange, then a step-2 REQ whose result byte is ``result_byte`` (valid
    signalType '00'H and pilotTimer 19), NO BCB toggles; the SUT terminates
    the matching process and must send NOTHING until TT_match_sequence
    (+0.25 s) has expired ([V2G3-A09-84]). The window is strict: the
    function's alt carries the any-message catch-all."""
    await _step1_exchange(ev, Defs.CM_VALIDATE_REQ_RESULT_READY)
    ev._send(CmValidateReq(signal_type=Defs.CM_VALIDATE_REQ_SIGNAL_TYPE,
                           timer=STEP2_PILOT_TIMER, result=result_byte))
    await asyncio.to_thread(ev.link.expect_silence, SEQUENCE_WINDOW_S)


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_CMVALIDATE)
async def test_tc_secc_cmn_vtb_cm_validate_005(conformance_ev, slac_impl):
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
    _gate_cm_validate(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)
    await _step2_result_byte_terminates(ev, Defs.CM_VALIDATE_RESULT_NOT_READY)


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_CMVALIDATE)
async def test_tc_secc_cmn_vtb_cm_validate_006(conformance_ev, slac_impl):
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
    _gate_cm_validate(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)
    await _step2_result_byte_terminates(ev, Defs.CM_VALIDATE_RESULT_SUCCESS)


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_CMVALIDATE)
async def test_tc_secc_cmn_vtb_cm_validate_007(conformance_ev, slac_impl):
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
    _gate_cm_validate(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)
    await _step2_result_byte_terminates(ev,
                                        Defs.CM_VALIDATE_REQ_RESULT_FAILURE)


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_CMVALIDATE)
async def test_tc_secc_cmn_vtb_cm_validate_008(conformance_ev, slac_impl):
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
    _gate_cm_validate(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)
    await _step2_result_byte_terminates(ev,
                                        Defs.CM_VALIDATE_RESULT_NOT_REQUIRED)


# Second instance's spoofed identity (distinct EV MAC + runID) sharing the one
# virtual PLC wire -- this is the "multi-tester" v_SLAC_Tester2 of the ATS.
_INSTANCE2_MAC = bytes([0x02, 0x00, 0x5E, 0x00, 0x00, 0x29])
_INSTANCE2_RUN_ID = bytes([0x91, 0x82, 0x73, 0x64, 0x55, 0x46, 0x37, 0x28])


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_CMVALIDATE)
async def test_tc_secc_cmn_vtb_cm_validate_009(conformance_ev, slac_impl):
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

    The "multi-tester rig" (v_SLAC_Tester2) is realised on the single-TAP SIL
    by a second, independent SLAC identity (own EV MAC + runID) on the same
    virtual PLC wire. Expected behavior per Table 74: f_..._006 (instance-1
    step-1 -> result '01'H), then f_..._009 (instance-2 step-1 -> result
    '00'H notReady, blocked by instance 1) concurrently with f_..._007
    (instance 1 proceeds step 2 + BCB toggles -> result '02'H success with
    toggleNum == C_vald_nb_toggles). Both outcomes are asserted hard.
    """
    _gate_cm_validate(slac_impl)
    ev = conformance_ev

    # Preconditions: instance 1 GoodCase up to atten_char
    # (f_SECC_CMN_PR_AttenuationCharacterization_001), then instance 2's own
    # GoodCase (f_SECC_CMN_TB_VTB_CmValidatePreCondition_001) on the same
    # wire while instance 1 is waiting for validation.
    await _atten_char_precondition(ev)
    inst2 = ev.session(mac=_INSTANCE2_MAC, run_id=_INSTANCE2_RUN_ID)
    with ev.precondition("f_SECC_CMN_TB_VTB_CmValidatePreCondition_001 "
                         "(instance-2 GoodCase)"):
        parm, _ = await inst2.slac_parm()
        assert parm is not None, "no CM_SLAC_PARM.CNF for the second instance"
        await inst2.sounding()
        await inst2.atten_char_rsp()

    # f_..._006: instance 1 enters the validation process (step 1, result
    # '01'H ready).
    await _step1_exchange(ev, Defs.CM_VALIDATE_REQ_RESULT_READY)

    # In parallel (ATS: v_SLAC_Tester2.start(f_..._009) then the main tester
    # runs f_..._007): instance 2 sends its own step-1 REQ while instance 1
    # proceeds the validation (step 2 + BCB toggles). Note the demux: the
    # SECC answers each CM_VALIDATE.REQ to its requester's source MAC;
    # instance 2's CNF is demuxed by its spoofed MAC, and instance 1's step-2
    # CNF only becomes due after the TP_EV_vald_toggle dwell, well after
    # instance 2's exchange completed.
    async def _inst2_step1():
        cnf, _ = await inst2.cm_validate(timer=0x00)
        return cnf

    cnf_inst2, cnf_step2 = await asyncio.gather(_inst2_step1(),
                                                _step2_success(ev))

    # Instance 2 must be told notReady ('00'H: processing blocked by the
    # first instance), with the step-1 CNF template's fixed fields.
    _assert_step1_cnf_template(ev, cnf_inst2, Defs.CM_VALIDATE_RESULT_NOT_READY,
                               label="instance-2 step 1")
    # Instance 1's successful completion (success + toggle count) was
    # asserted inside _step2_success.
    assert cnf_step2 is not None


@pics.requires_pics("cm_validate", "none_", ANNEX_B_NONE)
async def test_tc_secc_cmn_vtb_cm_validate_010(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmValidate_010.

    Test objective: Test System executes GoodCase procedure, sends the
    CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all
    additional valid parameters and waits for the CM_VALIDATE.CNF message (step
    1) if the SUT is not able to perform any BCB-Toggle. Test System then checks
    that a CM_VALIDATE.CNF message with 'result' equals to '03'H and all
    additional valid parameters is sent by the SUT.

    The only CmValidate TC selected for PIXIT_SECC_CMN_CmValidate := none_
    (EvseSlac): a SUT that cannot BCB-toggle must still answer every
    CM_VALIDATE.REQ with CM_VALIDATE.CNF result '03'H (failure,
    [V2G3-A09-80]) -- libslac does exactly that. Deselected (N/A) on
    EvseSlacNeo, whose PIXIT is cmValidate.
    """
    pics.skip_unless_pics(slac_impl, "cm_validate", "none_",
                          annex_b=ANNEX_B_NONE)
    ev = conformance_ev
    await _atten_char_precondition(ev)
    # f_SECC_CMN_TB_VTB_CmValidate_008(par_cmValidate_result_failure): the
    # step-1 REQ retry procedure; the CNF must match the full
    # md_CMN_CMN_CmValidateCnf_001 template with result '03'H.
    await _step1_exchange(ev, Defs.CM_VALIDATE_REQ_RESULT_FAILURE)


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_ARCH)
@pics.requires_pics("architecture_validation_not_required",
                    True, ANNEX_B_ARCH)
async def test_tc_secc_cmn_vtb_cm_validate_011(conformance_ev, slac_impl):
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

    Selected only for PIXIT_SECC_CMN_CmValidate := cmValidate AND
    PIXIT_SECC_CMN_ArchitectureValidationNotRequired := true. Neither SUT
    variant declares the latter (EvseSlacNeo always performs the validation
    and answers step 1 with '01'H), so this TC is NOT APPLICABLE on both; the
    body documents what a future SUT declaring it must pass.
    """
    _gate_arch_validation_not_required(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)
    # f_SECC_CMN_TB_VTB_CmValidate_008(par_cmValidate_result_notRequired):
    # step-1 exchange, CNF result '04'H (validation not required) ...
    await _step1_exchange(ev, Defs.CM_VALIDATE_RESULT_NOT_REQUIRED)
    # ... then f_..._007: the validation process can still be FINISHED if the
    # EVCC continues with step 2 + BCB toggles -> success '02'H with the
    # correct toggle count.
    await _step2_success(ev)


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_ARCH)
@pics.requires_pics("architecture_validation_not_required",
                    True, ANNEX_B_ARCH)
async def test_tc_secc_cmn_vtb_cm_validate_012(conformance_ev, slac_impl):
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

    Selected only for PIXIT_SECC_CMN_CmValidate := cmValidate AND
    PIXIT_SECC_CMN_ArchitectureValidationNotRequired := true -> NOT
    APPLICABLE on both current variants (see TC_011); the body documents what
    a future SUT declaring it must pass.
    """
    _gate_arch_validation_not_required(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)
    # Step-1 exchange, CNF result '04'H (validation not required) ...
    await _step1_exchange(ev, Defs.CM_VALIDATE_RESULT_NOT_REQUIRED)
    # ... then SKIP the validation process: f_SECC_CMN_TB_VTB_CmSlacMatch_001
    # -- a valid CM_SLAC_MATCH.REQ must be answered with a CNF matching the
    # full Annex F template (current runID, EV MAC, EVSE MAC, zero station
    # ids/reserved) with a valid NID and NMK.
    cnf, latency = await ev.slac_match(run_id=RUN_ID)
    ev.record_measurement("CM_SLAC_MATCH.CNF response time", latency,
                          "TT_match_response")
    assert bytes(cnf.nmk) != b"\x00" * 16, "CM_SLAC_MATCH.CNF NMK is all-zero"
    assert bytes(cnf.nid) == derive_nid_from_nmk(cnf.nmk), (
        "CM_SLAC_MATCH.CNF NID is not derived from the NMK "
        "(HPGP NID derivation)")


@pics.requires_pics("cm_validate", "cmValidate", ANNEX_B_CMVALIDATE)
async def test_tc_secc_cmn_vtb_cm_validate_013(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmValidate_013.

    Test objective: Test System executes GoodCase procedure, indicates CP State
    A and sends a CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to
    '00'H and all additional valid parameters. Test System then checks that no
    CM_VALIDATE.CNF message (step 1) is sent by the SUT until the
    TT_match_response timer has expired.

    Negative check ([V2G3-A09-126]): with the control pilot dropped to State A
    the SUT aborts SLAC and must not answer CM_VALIDATE.REQ.
    """
    _gate_cm_validate(slac_impl)
    ev = conformance_ev
    await _atten_char_precondition(ev)

    # f_SECC_CMN_TB_VTB_CmValidate_010: CP State A, then the step-1 REQ
    # IMMEDIATELY (the race is the point: no settle, no drain), then nothing
    # may arrive until TT_match_response (+0.25 s) has expired. The alt's
    # catch-all makes the window strict; a late CM_ATTEN_CHAR.IND
    # retransmission is the function's explicit tolerated branch.
    await ev.set_cp_state("A")
    await ev.cm_validate(timer=0x00, wait=False)
    await asyncio.to_thread(ev.link.expect_silence, RESPONSE_WINDOW_S,
                            None, (Defs.MMTYPE_CM_ATTEN_CHAR,))
