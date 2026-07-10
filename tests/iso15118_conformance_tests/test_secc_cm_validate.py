# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.3 -- CmValidate.
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness.pics import skip_unless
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

# CM_VALIDATE.CNF result codes (ISO 15118-3): 0x01 in-progress, 0x02 success,
# 0x03 failure (cannot BCB-toggle), 0x04 validation not required.
CM_VALIDATE_CNF_RESULT_FAILURE = 0x03


# ---------------------------------------------------------------------------
# TCs 001-009, 011-013: the "with SLAC validation process" CmValidate group.
# Every one of these exercises the optional CM_VALIDATE feature, in which the
# SECC answers CM_VALIDATE.REQ with CM_VALIDATE.CNF and counts BCB toggles.
# EvseSlac implements no CM_VALIDATE (PIXIT_SECC_CMN_CmValidate := "none_"), so
# they are NOT APPLICABLE to this SUT. The runtime skip_unless() gate keeps them
# as proper NOT RUN rows in the conformance report (no EVerest boot: they do not
# request the conformance_ev fixture).
# ---------------------------------------------------------------------------
async def test_tc_secc_cmn_vtb_cm_validate_001():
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
    skip_unless("cm_validate", "cmValidate")


async def test_tc_secc_cmn_vtb_cm_validate_002():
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
    skip_unless("cm_validate", "cmValidate")


async def test_tc_secc_cmn_vtb_cm_validate_003():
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
    skip_unless("cm_validate", "cmValidate")


async def test_tc_secc_cmn_vtb_cm_validate_004():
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
    skip_unless("cm_validate", "cmValidate")


async def test_tc_secc_cmn_vtb_cm_validate_005():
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
    skip_unless("cm_validate", "cmValidate")


async def test_tc_secc_cmn_vtb_cm_validate_006():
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
    skip_unless("cm_validate", "cmValidate")


async def test_tc_secc_cmn_vtb_cm_validate_007():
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
    skip_unless("cm_validate", "cmValidate")


async def test_tc_secc_cmn_vtb_cm_validate_008():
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
    skip_unless("cm_validate", "cmValidate")


async def test_tc_secc_cmn_vtb_cm_validate_009():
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

    Not applicable to this SUT: EvseSlac implements no CM_VALIDATE. This TC would
    additionally require a multi-tester (up to 5 parallel EV instances,
    f_SECC_CMN_PR_InitConfiguration_SLAC_002 with v_SLAC_Tester2..5) rig, which
    the current single-EV SIL rig does not provide.
    """
    skip_unless("cm_validate", "cmValidate")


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


async def test_tc_secc_cmn_vtb_cm_validate_011():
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
    skip_unless("cm_validate", "cmValidate")


async def test_tc_secc_cmn_vtb_cm_validate_012():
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
    skip_unless("cm_validate", "cmValidate")


async def test_tc_secc_cmn_vtb_cm_validate_013():
    """TC_SECC_CMN_VTB_CmValidate_013.

    Test objective: Test System executes GoodCase procedure, indicates CP State
    A and sends a CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to
    '00'H and all additional valid parameters. Test System then checks that no
    CM_VALIDATE.CNF message (step 1) is sent by the SUT until the
    TT_match_response timer has expired.
    """
    skip_unless("cm_validate", "cmValidate")
