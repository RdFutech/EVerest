# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.2 -- AttenuationCharacterization.
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness.slac_messages import Defs, CmAttenCharInd
from harness.test_ev import set_sim_attenuation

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

RUN_ID = bytes([0xA1, 0xB2, 0xC3, 0xD4, 0xE5, 0xF6, 0x07, 0x18])
# A second, distinct runID used for the new-retry PARM.REQ in _002.
NEW_RUN_ID = bytes([0x21, 0x32, 0x43, 0x54, 0x65, 0x76, 0x87, 0x98])
# A runID guaranteed different from RUN_ID, used as the invalid runID in the
# CM_ATTEN_CHAR.RSP (_008) and the CM_START_ATTEN_CHAR.IND (_018).
MISMATCH_RUN_ID = bytes([0xDE, 0xAD, 0xBE, 0xEF, 0xDE, 0xAD, 0xBE, 0xEF])
# An invalid 17-byte station id (STATION_ID_LEN) ending in 0x01, used for the
# invalid sourceID (_009) / respID (_010) in the CM_ATTEN_CHAR.RSP. The catalog
# quotes a 16-hex-byte value ...0001; the wire field is 17 bytes, so we use a
# 17-byte value whose last byte is 0x01 (any non-zero id triggers the reject).
INVALID_STATION_ID = b"\x00" * (Defs.STATION_ID_LEN - 1) + b"\x01"

# Deterministic sim: virtual modem synthesizes CM_ATTEN_PROFILE.IND with
# aag[i] = 25 dB base for each of the 10 sounds; the SECC averages
# (25*10)/10 = 25 and adds EvseSlac sounding_attenuation_adjustment (default 0).
EXPECTED_AAG_DB = 25

# CM_ATTEN_CHAR.IND arrives after all sounds are captured; TT_EV_atten_results
# is 1200 ms. Allow SIL margin.
ATTEN_CHAR_BUDGET_S = Defs.TT_EV_ATTEN_RESULTS_MS / 1000.0 + 1.5

SIL_TIMING_MARGIN_S = 0.8
TT_MATCH_RESPONSE_S = Defs.TT_MATCH_RESPONSE_MS / 1000.0
# Negative "no CM_ATTEN_CHAR.IND" window: until TT_EV_atten_results has expired.
NO_IND_WINDOW_S = Defs.TT_EV_ATTEN_RESULTS_MS / 1000.0 + SIL_TIMING_MARGIN_S
# When one sound is missing the SECC falls back after TT_EVSE_match_MNBC (600 ms)
# and only then emits CM_ATTEN_CHAR.IND (_003). Allow the sounding send time too.
MNBC_FALLBACK_BUDGET_S = Defs.TT_EVSE_MATCH_MNBC_MS / 1000.0 + 1.5

# AttenChar_020: run 1 at 25 dB, run 2 at 35 dB -> the SUT's reported mean
# attenuation should rise by ~10 dB (par_SECC_attenuationDeviation).
EXPECTED_ATTEN_DELTA_DB = 10
ATTEN_DELTA_TOL_DB = 2


async def _count_atten_char_ind_retries(ev, run_id, on_ind=None):
    """Count CM_ATTEN_CHAR.IND retransmissions following the initial IND.

    Each retry fires ~TT_match_response after the previous IND. If ``on_ind`` is
    given it is awaited after each counted IND (used to reply an invalid
    CM_ATTEN_CHAR.RSP the SUT must ignore). Returns the retry count. Shared by
    AttenChar_004 (no reply) and _005.._011 (invalid reply after each IND).
    """
    retries = 0
    per_retry_timeout = Defs.TT_MATCH_RESPONSE_MS / 1000.0 + 0.6
    while True:
        try:
            await ev._expect(CmAttenCharInd.MMTYPE, per_retry_timeout,
                             predicate=lambda f: f.decode().run_id == run_id)
        except TimeoutError:
            break
        retries += 1
        if on_ind is not None:
            await on_ind()
        if retries > Defs.C_EV_MATCH_RETRY + 1:
            break
    return retries


async def _run_invalid_rsp_retry_tc(ev, rsp_run_id=RUN_ID, **rsp_overrides):
    """Shared body for AttenChar_005.._011: good case + full sounding, then
    reply CM_ATTEN_CHAR.RSP with ONE invalid field after every CM_ATTEN_CHAR.IND
    and assert the SUT ignores it and limits the IND retransmission to
    C_EV_match_retry (2)."""
    await ev.good_case(up_to="slac_parm", run_id=RUN_ID)
    atten, _ = await ev.sounding(run_id=RUN_ID,
                                 atten_char_timeout_s=ATTEN_CHAR_BUDGET_S)
    assert atten is not None and atten.run_id == RUN_ID

    async def _bad_rsp():
        await ev.atten_char_rsp(run_id=rsp_run_id, **rsp_overrides)

    # Reply to the initial IND, then to every retransmission.
    await _bad_rsp()
    retries = await _count_atten_char_ind_retries(ev, RUN_ID, on_ind=_bad_rsp)
    ev.record_value("CM_ATTEN_CHAR.IND retransmission count", retries, "",
                    expected=Defs.C_EV_MATCH_RETRY)
    assert retries == Defs.C_EV_MATCH_RETRY, \
        f"expected {Defs.C_EV_MATCH_RETRY} CM_ATTEN_CHAR.IND retries, got {retries}"


async def _emit_sounding(ev, run_id=RUN_ID, *,
                         n_start=Defs.C_EV_START_ATTEN_CHAR_INDS,
                         n_sounds=Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS,
                         announced=Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS,
                         sound_run_id=None, **start_kwargs):
    """Emit n_start CM_START_ATTEN_CHAR.IND + n_sounds CM_MNBC_SOUND.IND
    (decrementing counter) WITHOUT waiting for CM_ATTEN_CHAR.IND -- the stimulus
    half of ConformanceTestEv.sounding, for the negative sounding TCs.

    ``announced`` is the sound total used for the decrementing countdown
    (remaining = announced-1-i) and the default CM_START_ATTEN_CHAR num_sounds;
    ``n_sounds`` is how many CM_MNBC_SOUND.IND are actually sent. Extra
    ``start_kwargs`` (application_type / security_type / num_sounds / timeout /
    resp_type / run_id) are passed to start_atten_char to inject one invalid
    START field. ``sound_run_id`` overrides the runID on the sounds only (so the
    STARTs can carry a mismatched runID while the sounds keep the session one).
    """
    sound_run_id = run_id if sound_run_id is None else sound_run_id
    start_kwargs.setdefault("run_id", run_id)
    start_kwargs.setdefault("num_sounds", announced)
    interval = Defs.TP_EV_BATCH_MSG_INTERVAL_MS / 1000.0
    for _ in range(n_start):
        await ev.start_atten_char(**start_kwargs)
        await asyncio.sleep(interval)
    for i in range(n_sounds):
        remaining = max(announced - 1 - i, 0)
        await ev.mnbc_sound(run_id=sound_run_id, remaining_sound_count=remaining)
        await asyncio.sleep(interval)


async def _run_no_ind_tc(ev, pre=None, **emit_kwargs):
    """Shared body for AttenChar_012.._019: good case up to slac_parm, an
    optional ``pre`` step (dwell / drop CP), emit the (possibly invalid)
    sounding, then assert NO CM_ATTEN_CHAR.IND arrives within TT_EV_atten_results."""
    await ev.good_case(up_to="slac_parm", run_id=RUN_ID)
    if pre is not None:
        await pre()
    await _emit_sounding(ev, **emit_kwargs)
    assert await asyncio.to_thread(
        ev.link.expect_none, CmAttenCharInd.MMTYPE, NO_IND_WINDOW_S), \
        "unexpected CM_ATTEN_CHAR.IND"


async def test_tc_secc_cmn_vtb_attenuation_characterization_001(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_001.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID,
    a decrementing counter and all additional valid parameters, so that the SUT
    can measure the individual attenuation values. Test System then waits for
    the CM_ATTEN_CHAR.IND message. Test System then checks that a
    CM_ATTEN_CHAR.IND message with the current runID, EV MAC, 58 attenuation
    entries and all additional valid parameters is sent by the SUT.
    """
    ev = conformance_ev
    await ev.good_case(up_to="slac_parm", run_id=RUN_ID)

    atten, latency = await ev.sounding(
        run_id=RUN_ID,
        n_start_atten=Defs.C_EV_START_ATTEN_CHAR_INDS,
        n_sounds=Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS,
        atten_char_timeout_s=ATTEN_CHAR_BUDGET_S)

    assert atten is not None, "no CM_ATTEN_CHAR.IND received"
    assert atten.run_id == RUN_ID
    assert atten.source_address == ev.mac, \
        f"CM_ATTEN_CHAR.IND source_address must be EV MAC, got {atten.source_address.hex()}"
    ev.record_value("CM_ATTEN_CHAR.IND num_sounds", atten.num_sounds, "",
                    expected=Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS)
    assert atten.num_sounds == Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS, \
        f"expected num_sounds=10, got {atten.num_sounds}"
    ev.record_value("CM_ATTEN_CHAR.IND num_groups", atten.num_groups, "",
                    expected=Defs.AAG_LIST_LEN)
    assert atten.num_groups == Defs.AAG_LIST_LEN
    assert len(atten.aag) == Defs.AAG_LIST_LEN
    # With 10 x 25 dB profiles the averaged attenuation is deterministic.
    mean_aag = sum(atten.aag) / len(atten.aag)
    ev.record_value("CM_ATTEN_CHAR.IND mean attenuation", round(mean_aag, 1),
                    "dB", expected=EXPECTED_AAG_DB)
    assert all(a == EXPECTED_AAG_DB for a in atten.aag), \
        f"unexpected aag values (first 8): {list(atten.aag[:8])}"
    assert latency <= ATTEN_CHAR_BUDGET_S

    # Finish the sequence cleanly so the SUT does not retry.
    await ev.atten_char_rsp(run_id=RUN_ID)


async def test_tc_secc_cmn_vtb_attenuation_characterization_004(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_004.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND and 10 CM_MNBC_SOUND.IND messages (current runID,
    decrementing counter) so the SUT measures the attenuation values, then
    counts the number of CM_ATTEN_CHAR.IND repetitions (current runID, EV MAC,
    58 attenuation entries) WITHOUT sending a CM_ATTEN_CHAR.RSP until the
    TT_match_response timer has expired. Test System checks that the
    CM_ATTEN_CHAR.IND retransmission is limited to 2 retries (C_EV_match_retry)
    by the SUT.
    """
    ev = conformance_ev
    await ev.good_case(up_to="slac_parm", run_id=RUN_ID)

    # Initial CM_ATTEN_CHAR.IND (do NOT send the RSP).
    atten, _ = await ev.sounding(run_id=RUN_ID,
                                 atten_char_timeout_s=ATTEN_CHAR_BUDGET_S)
    assert atten is not None and atten.run_id == RUN_ID

    # Count retransmissions (each retry fires after TT_match_response, 200 ms)
    # without ever sending a CM_ATTEN_CHAR.RSP.
    retries = await _count_atten_char_ind_retries(ev, RUN_ID)
    ev.record_value("CM_ATTEN_CHAR.IND retransmission count", retries, "",
                    expected=Defs.C_EV_MATCH_RETRY)
    assert retries == Defs.C_EV_MATCH_RETRY, \
        f"expected {Defs.C_EV_MATCH_RETRY} CM_ATTEN_CHAR.IND retries, got {retries}"


async def test_tc_secc_cmn_vtb_attenuation_characterization_002(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_002.

    Test objective: Test System executes GoodCase procedure and sends a new
    CM_SLAC_PARM.REQ message with a new runID and all additional valid
    parameters after receiving a valid CM_ATTEN_CHAR.IND message with the
    current runID, 58 attenuation entries, EV MAC and all additional valid
    parameters. Test System then waits for the confirmation of a new SLAC
    process, receiving a CM_SLAC_PARM.CNF message because it shall be considered
    as a new retry by the EV. Test System then checks that a CM_SLAC_PARM.CNF
    message with current runID, EV MAC and all additional valid parameters is
    sent by the SUT.
    """
    ev = conformance_ev
    # GoodCase through CM_ATTEN_CHAR.IND + CM_ATTEN_CHAR.RSP (up_to="atten_char").
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # A new CM_SLAC_PARM.REQ with a NEW runID -> the SUT treats it as a new SLAC
    # retry and answers CM_SLAC_PARM.CNF with the new runID.
    cnf, latency = await ev.slac_parm(
        run_id=NEW_RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert cnf is not None, "no CM_SLAC_PARM.CNF for the new (retry) runID"
    assert cnf.run_id == NEW_RUN_ID, \
        f"CNF runID {cnf.run_id.hex()} != new runID {NEW_RUN_ID.hex()}"
    assert cnf.forwarding_sta == ev.mac, \
        f"forwarding_sta must be EV MAC, got {cnf.forwarding_sta.hex()}"
    assert latency <= TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S


async def test_tc_secc_cmn_vtb_attenuation_characterization_003(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_003.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 9 CM_MNBC_SOUND.IND messages with the current runID, a
    decrementing counter and all additional valid parameters, so that the SUT
    can measure the individual attenuation values. Test System then waits for
    the CM_ATTEN_CHAR.IND message. Test System then checks that a
    CM_ATTEN_CHAR.IND message with the current runID, EV MAC, 58 attenuation
    entries and all additional valid parameters is sent by the SUT if the
    anticipated number of CM_ATTEN_PROFILE.IND messages is not achieved
    (n := 9 soundings).
    """
    ev = conformance_ev
    await ev.good_case(up_to="slac_parm", run_id=RUN_ID)

    # 3 START_ATTEN_CHAR announcing 10 sounds, but only 9 MNBC_SOUND sent (the
    # countdown never reaches 0); the SECC falls back after TT_EVSE_match_MNBC.
    await _emit_sounding(ev, n_sounds=9, announced=10)
    frame, latency = await ev._expect(
        CmAttenCharInd.MMTYPE, MNBC_FALLBACK_BUDGET_S,
        predicate=lambda f: f.decode().run_id == RUN_ID)
    atten = frame.decode()
    assert atten.source_address == ev.mac, \
        f"CM_ATTEN_CHAR.IND source_address must be EV MAC, got {atten.source_address.hex()}"
    ev.record_value("CM_ATTEN_CHAR.IND num_groups", atten.num_groups, "",
                    expected=Defs.AAG_LIST_LEN)
    assert atten.num_groups == Defs.AAG_LIST_LEN
    assert len(atten.aag) == Defs.AAG_LIST_LEN
    ev.record_value("CM_ATTEN_CHAR.IND num_sounds (9 announced, fallback)",
                    atten.num_sounds, "", expected=9)
    assert atten.num_sounds == 9, \
        f"expected num_sounds=9 counted, got {atten.num_sounds}"

    # Finish cleanly so the SUT does not retry.
    await ev.atten_char_rsp(run_id=RUN_ID)


async def test_tc_secc_cmn_vtb_attenuation_characterization_005(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_005.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a
    decrementing counter and all additional valid parameters, so that the SUT
    can measure the individual attenuation values. Test System then counts the
    number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC,
    58 attenuation entries and all additional valid parameters after sending an
    invalid 'applicationType' equals to 'FF'H in CM_ATTEN_CHAR.RSP after each
    CM_ATTEN_CHAR.IND message. Test System then checks the repetition of
    CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the
    SUT.
    """
    await _run_invalid_rsp_retry_tc(conformance_ev, application_type=0xFF)


async def test_tc_secc_cmn_vtb_attenuation_characterization_006(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_006.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a
    decrementing counter and all additional valid parameters, so that the SUT
    can measure the individual attenuation values. Test System then counts the
    number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC,
    58 attenuation entries and all additional valid parameters after sending an
    invalid 'securityType' equals to 'FF'H in CM_ATTEN_CHAR.RSP after each
    CM_ATTEN_CHAR.IND message. Test System then checks the repetition of
    CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the
    SUT.
    """
    await _run_invalid_rsp_retry_tc(conformance_ev, security_type=0xFF)


async def test_tc_secc_cmn_vtb_attenuation_characterization_007(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_007.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a
    decrementing counter and all additional valid parameters, so that the SUT
    can measure the individual attenuation values. Test System then counts the
    number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC,
    58 attenuation entries and all additional valid parameters after sending an
    invalid 'sourceAddress' equals to '000000000000'H in CM_ATTEN_CHAR.RSP after
    each CM_ATTEN_CHAR.IND message. Test System then checks the repetition of
    CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the
    SUT.
    """
    await _run_invalid_rsp_retry_tc(conformance_ev, source_address=b"\x00" * 6)


async def test_tc_secc_cmn_vtb_attenuation_characterization_008(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_008.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a
    decrementing counter and all additional valid parameters, so that the SUT
    can measure the individual attenuation values. Test System then counts the
    number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC,
    58 attenuation entries and all additional valid parameters after sending an
    invalid 'runID' in CM_ATTEN_CHAR.RSP after each CM_ATTEN_CHAR.IND message.
    Test System then checks the repetition of CM_ATTEN_CHAR.IND messages and
    whether it is limited to 2 retries by the SUT.
    """
    await _run_invalid_rsp_retry_tc(conformance_ev, rsp_run_id=MISMATCH_RUN_ID)


async def test_tc_secc_cmn_vtb_attenuation_characterization_009(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_009.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a
    decrementing counter and all additional valid parameters, so that the SUT
    can measure the individual attenuation values. Test System then counts the
    number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC,
    58 attenuation entries and all additional valid parameters after sending an
    invalid 'sourceID' equals to '00000000000000000000000000000001'H in
    CM_ATTEN_CHAR.RSP after each CM_ATTEN_CHAR.IND message. Test System then
    checks the repetition of CM_ATTEN_CHAR.IND messages and whether it is
    limited to 2 retries by the SUT.
    """
    await _run_invalid_rsp_retry_tc(conformance_ev, source_id=INVALID_STATION_ID)


async def test_tc_secc_cmn_vtb_attenuation_characterization_010(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_010.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a
    decrementing counter and all additional valid parameters, so that the SUT
    can measure the individual attenuation values. Test System then counts the
    number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC,
    58 attenuation entries and all additional valid parameters after sending an
    invalid 'respID' equals to '00000000000000000000000000000001'H in
    CM_ATTEN_CHAR.RSP after each CM_ATTEN_CHAR.IND message. Test System then
    checks the repetition of CM_ATTEN_CHAR.IND messages and whether it is
    limited to 2 retries by the SUT.
    """
    await _run_invalid_rsp_retry_tc(conformance_ev, resp_id=INVALID_STATION_ID)


async def test_tc_secc_cmn_vtb_attenuation_characterization_011(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_011.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a
    decrementing counter and all additional valid parameters, so that the SUT
    can measure the individual attenuation values. Test System then counts the
    number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC,
    58 attenuation entries and all additional valid parameters after sending an
    invalid 'result' equals to 'FF'H in CM_ATTEN_CHAR.RSP after each
    CM_ATTEN_CHAR.IND message. Test System then checks the repetition of
    CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the
    SUT.
    """
    await _run_invalid_rsp_retry_tc(conformance_ev, result=0xFF)


async def test_tc_secc_cmn_vtb_attenuation_characterization_012(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_012.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a
    decrementing counter and all additional valid parameters after the
    TT_match_sequence timer has expired. Test System then checks that no
    CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_match_sequence
    timer has expired.
    """
    async def _wait_match_sequence():
        await asyncio.sleep(Defs.TT_MATCH_SEQUENCE_MS / 1000.0 + SIL_TIMING_MARGIN_S)

    await _run_no_ind_tc(conformance_ev, pre=_wait_match_sequence)


async def test_tc_secc_cmn_vtb_attenuation_characterization_013(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_013.

    Test objective: Test System executes GoodCase procedure, sends an invalid
    'applicationType' equals to 'FF'H in the 3 CM_START_ATTEN_CHAR.IND messages
    and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing
    counter and all additional valid parameter. Test System then checks that no
    CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results
    timer has expired.
    """
    await _run_no_ind_tc(conformance_ev, application_type=0xFF)


async def test_tc_secc_cmn_vtb_attenuation_characterization_014(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_014.

    Test objective: Test System executes GoodCase procedure, sends an invalid
    'securityType' equals to 'FF'H in the 3 CM_START_ATTEN_CHAR.IND messages and
    10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter
    and all additional valid parameter. Test System then checks that no
    CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results
    timer has expired.
    """
    await _run_no_ind_tc(conformance_ev, security_type=0xFF)


async def test_tc_secc_cmn_vtb_attenuation_characterization_015(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_015.

    Test objective: Test System executes GoodCase procedure, sends an invalid
    'numSounds' equals to '00'H in the 3 CM_START_ATTEN_CHAR.IND messages and 10
    CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter
    and all additional valid parameter. Test System then checks that no
    CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results
    timer has expired.
    """
    # START num_sounds field = 0 (invalid); the 10 MNBC sounds stay valid
    # (countdown from announced=10 -> 9..0).
    await _run_no_ind_tc(conformance_ev, num_sounds=0)


async def test_tc_secc_cmn_vtb_attenuation_characterization_016(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_016.

    Test objective: Test System executes GoodCase procedure, sends an invalid
    'timeOut' equals to '00'H in the 3 CM_START_ATTEN_CHAR.IND messages and 10
    CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter
    and all additional valid parameter. Test System then checks that no
    CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results
    timer has expired.
    """
    await _run_no_ind_tc(conformance_ev, timeout=0)


async def test_tc_secc_cmn_vtb_attenuation_characterization_017(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_017.

    Test objective: Test System executes GoodCase procedure, sends an invalid
    'respType' equals to '00'H in the 3 CM_START_ATTEN_CHAR.IND messages and 10
    CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter
    and all additional valid parameter. Test System then checks that no
    CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results
    timer has expired.
    """
    await _run_no_ind_tc(conformance_ev, resp_type=0)


async def test_tc_secc_cmn_vtb_attenuation_characterization_018(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_018.

    Test objective: Test System executes GoodCase procedure, sends an invalid
    'runID' in the 3 CM_START_ATTEN_CHAR.IND messages and 10 CM_MNBC_SOUND.IND
    messages with the current runID, a decrementing counter and all additional
    valid parameters. Test System then checks that no CM_ATTEN_CHAR.IND message
    is sent by the SUT until the TT_EV_atten_results timer has expired.
    """
    # STARTs carry a mismatched runID; the 10 sounds keep the session runID.
    await _run_no_ind_tc(conformance_ev, run_id=MISMATCH_RUN_ID,
                         sound_run_id=RUN_ID)


async def test_tc_secc_cmn_vtb_attenuation_characterization_019(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_019.

    Test objective: Test System executes GoodCase procedure, indicates CP State
    A and sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and
    all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the
    current runID, a decrementing counter and all additional valid parameters.
    Test System then checks that no CM_ATTEN_CHAR.IND message is sent by the SUT
    until the TT_EV_atten_results timer has expired.
    """
    ev = conformance_ev

    async def _drop_to_cp_a():
        await ev.set_cp_state("A")
        await asyncio.sleep(0.3)

    await _run_no_ind_tc(ev, pre=_drop_to_cp_a)


async def test_tc_secc_cmn_vtb_attenuation_characterization_020(conformance_ev):
    """TC_SECC_CMN_VTB_AttenuationCharacterization_020.

    Test objective: Test System executes GoodCase procedure, sends 3
    CM_START_ATTEN_CHAR.IND messages with the current runID and all additional
    valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a
    decrementing counter and all additional valid parameters, so that the SUT
    can measure the individual attenuation values. Test System then waits for
    the CM_ATTEN_CHAR.IND message. Test System then checks that a
    CM_ATTEN_CHAR.IND message with the current runID, EV MAC, 58 attenuation
    entries and all additional valid parameters is sent by the SUT. Furthermore
    Test System executes a plug-out, injects an 10 dB attenuator on the control
    pilot and repeats the SLAC attenuation process by initiating a plug-in
    again. Test System then checks that SUT has sent the measured attenuation
    values by comparing both processes. (The mean of the attenuation values of
    test run 1 should be 'par_SECC_attenuationDeviation' smaller than the mean
    of the attenuation values of test run 2).

    SIL-only: the "10 dB attenuator on the control pilot" is emulated by raising
    the cb_tandem_sim virtual-modem attenuation base from 25 dB (run 1) to 35 dB
    (run 2) via set_sim_attenuation(); on a HIL rig a real RF attenuator would be
    inserted between the two runs instead.
    """
    ev = conformance_ev
    # NOTE: requires the rebuilt cb_tandem_sim exposing the ctl/attenuation_db
    # topic (restart pending). Against an old sim set_sim_attenuation() is a
    # no-op, so run 2 stays at 25 dB and the test fails cleanly on the changed-
    # attenuation assertion below (mean delta ~0 instead of ~10 dB).
    try:
        # -- Run 1 at the sim default 25 dB --
        set_sim_attenuation(25)
        await ev.good_case(up_to="slac_parm", run_id=RUN_ID)
        atten1, _ = await ev.sounding(run_id=RUN_ID,
                                      atten_char_timeout_s=ATTEN_CHAR_BUDGET_S)
        await ev.atten_char_rsp(run_id=RUN_ID)
        assert atten1 is not None and atten1.num_groups == Defs.AAG_LIST_LEN
        mean1 = sum(atten1.aag) / len(atten1.aag)
        ev.record_value("Run 1 mean attenuation (25 dB base)",
                        round(mean1, 1), "dB",
                        expected=EXPECTED_AAG_DB, tolerance=ATTEN_DELTA_TOL_DB)

        # -- Plug out, inject the (emulated) 10 dB attenuator, plug in, run 2 --
        await ev.unplug()
        await asyncio.sleep(1.0)
        set_sim_attenuation(25 + EXPECTED_ATTEN_DELTA_DB)  # 35 dB
        await ev.good_case(up_to="slac_parm", run_id=NEW_RUN_ID)
        atten2, _ = await ev.sounding(run_id=NEW_RUN_ID,
                                      atten_char_timeout_s=ATTEN_CHAR_BUDGET_S)
        await ev.atten_char_rsp(run_id=NEW_RUN_ID)
        assert atten2 is not None and atten2.num_groups == Defs.AAG_LIST_LEN
        mean2 = sum(atten2.aag) / len(atten2.aag)
        ev.record_value("Run 2 mean attenuation (35 dB base, +10 dB attenuator)",
                        round(mean2, 1), "dB",
                        expected=EXPECTED_AAG_DB + EXPECTED_ATTEN_DELTA_DB,
                        tolerance=ATTEN_DELTA_TOL_DB)

        # mean(run 1) must be par_SECC_attenuationDeviation smaller than
        # mean(run 2): the reported attenuation rises by ~10 dB.
        delta = mean2 - mean1
        ev.record_value("Attenuation increase (run 2 - run 1)",
                        round(delta, 1), "dB",
                        expected=EXPECTED_ATTEN_DELTA_DB,
                        tolerance=ATTEN_DELTA_TOL_DB)
        assert abs(delta - EXPECTED_ATTEN_DELTA_DB) <= ATTEN_DELTA_TOL_DB, \
            (f"attenuation mean delta {delta:.1f} dB (run1={mean1:.1f}, "
             f"run2={mean2:.1f}) != expected ~{EXPECTED_ATTEN_DELTA_DB} dB")
    finally:
        # Always restore the sim attenuation base for subsequent tests.
        set_sim_attenuation(25)
