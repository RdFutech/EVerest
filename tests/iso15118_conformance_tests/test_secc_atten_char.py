# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.2 -- AttenuationCharacterization.

Mirrors Annex E.1.2 (TestBehavior_SECC_AttenuationCharacterization): every
acceptance window is the ATS timer value plus at most par_CMN_Transmission_Delay
(0.25 s); negative (silence) windows are the bare ATS timer values. All
behavior-phase receive windows apply the Annex E catch-all where the mirrored
alt block carries it.
"""

import asyncio
import time

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.plc_link import UnexpectedSlacMessage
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
# A second, distinct runID used for the new-retry PARM.REQ in _002 and run 2
# of _020 (the ATS regenerates vc_RunID with f_randomHexStringGen(16)).
NEW_RUN_ID = bytes([0x21, 0x32, 0x43, 0x54, 0x65, 0x76, 0x87, 0x98])
# A runID guaranteed different from RUN_ID, used as the invalid runID in the
# CM_ATTEN_CHAR.RSP (_008) and the CM_START_ATTEN_CHAR.IND (_018).
MISMATCH_RUN_ID = bytes([0xDE, 0xAD, 0xBE, 0xEF, 0xDE, 0xAD, 0xBE, 0xEF])
# Invalid station id for the CM_ATTEN_CHAR.RSP sourceID (_009) / respID (_010):
# the TC catalog literal '0000000000000000000000000000000001'H is 17 bytes
# (34 hex digits) -- 16 zero bytes followed by 0x01, byte-exact here.
INVALID_STATION_ID = b"\x00" * (Defs.STATION_ID_LEN - 1) + b"\x01"

# Deterministic sim: virtual modem synthesizes CM_ATTEN_PROFILE.IND with
# aag[i] = 25 dB base for each of the 10 sounds; the SECC averages
# (25*10)/10 = 25 and adds EvseSlac sounding_attenuation_adjustment (default 0).
EXPECTED_AAG_DB = 25

# ATS acceptance window for a CM_ATTEN_CHAR.IND: tc_TT_EV_atten_results is
# started immediately before the FIRST CM_START_ATTEN_CHAR.IND (Annex E.1.2,
# every f_..._00x); +par_CMN_Transmission_Delay is the only allowance.
ATTEN_RESULTS_WINDOW_S = (Defs.TT_EV_ATTEN_RESULTS_MS
                          + Defs.TRANSMISSION_DELAY_MS) / 1000.0
# ATS negative (no CM_ATTEN_CHAR.IND) window: the bare TT_EV_atten_results
# timer, same anchor -- the pass branch of f_..._006/007/008 is its timeout.
NO_IND_WINDOW_S = Defs.TT_EV_ATTEN_RESULTS_MS / 1000.0
# Per-retransmission gap: f_..._004/005 restart tc_TT_match_response with
# par_TT_match_response + par_CMN_Transmission_Delay at every received IND;
# its expiry with v_count <= C_EV_match_retry is FAIL ("was not repeated").
IND_GAP_WINDOW_S = (Defs.TT_MATCH_RESPONSE_MS
                    + Defs.TRANSMISSION_DELAY_MS) / 1000.0
# Post-retry matching-FAILED silence window (valid RSP + CM_SLAC_MATCH.REQ,
# then no CM_SLAC_MATCH.CNF). The ATS literal timer is the bare
# par_TT_match_response (grp2 extract, f_..._004 / f_..._005:
# `tc_TT_match_response.start(par_TT_match_response)` before the MATCH.REQ);
# the transmission-delay allowance is added for frames already in flight.
POST_RETRY_SILENCE_S = (Defs.TT_MATCH_RESPONSE_MS
                        + Defs.TRANSMISSION_DELAY_MS) / 1000.0

# Explicit `repeat` (ignore) branches of the E.1.2 sounding alt blocks:
# CM_SLAC_PARM.CNF and CM_ATTEN_PROFILE.IND "will be ignored!"; everything
# else falls to the catch-all.
SOUNDING_ALT_IGNORE = (Defs.MMTYPE_CM_SLAC_PARAM, Defs.MMTYPE_CM_ATTEN_PROFILE)

# AttenChar_020: run 1 at the 25 dB sim base, run 2 with an emulated +10 dB
# attenuator (the ATS inserts f_SECC_CMN_setTXPower(10) in f_SECC_CMN_Reset_001).
SIM_ATTEN_DELTA_DB = 10


def _ind_template(ev, run_id):
    """Full Annex F receive-template predicate for CM_ATTEN_CHAR.IND
    (mdw_SECC_CMN_CmAttenCharInd_001 with the current runID and EV MAC)."""
    return lambda f: ev.atten_char_ind_matches(f.decode(), run_id, ev.mac)


async def _expect_no_more_ind(ev, run_id):
    """f_..._004/005 nested alt after v_count > par_C_EV_match_retry: a further
    template-matching CM_ATTEN_CHAR.IND within TT_match_response (+ delay) is
    FAIL; the timer expiry is PASS. This alt has no catch-all -- other frames
    are left unmatched (TTCN queue semantics), so the wait is non-strict."""
    try:
        await ev._expect(CmAttenCharInd.MMTYPE, IND_GAP_WINDOW_S,
                         predicate=_ind_template(ev, run_id))
    except TimeoutError:
        return  # PASS: "The total number of retries is reached"
    raise AssertionError(
        "CM_ATTEN_CHAR.IND message was repeated, but v_count > "
        "par_C_EV_match_retry")


async def _matching_failed_tail(ev, run_id):
    """Mandatory post-retry verification (f_..._004/005): after the last retry
    window expired, send a valid CM_ATTEN_CHAR.RSP, then a valid
    CM_SLAC_MATCH.REQ; the SUT must NOT answer -- a CM_SLAC_MATCH.CNF (or any
    other A.9 frame, catch-all) within the window is FAIL. Late
    CM_ATTEN_CHAR.IND retransmissions are explicitly ignored (repeat branch).
    """
    await ev.atten_char_rsp(run_id=run_id)
    await ev.slac_match(run_id=run_id, wait=False)
    try:
        await asyncio.to_thread(ev.link.expect_silence, POST_RETRY_SILENCE_S,
                                None, (Defs.MMTYPE_CM_ATTEN_CHAR,))
    except UnexpectedSlacMessage as exc:
        raise AssertionError(
            "CM_SLAC_MATCH.CNF message was not expected. Repetition limit "
            f"was reached ({exc})") from exc


async def _run_retry_limit_tc(ev, on_ind=None):
    """Shared body for AttenChar_004..011 (f_..._004 / f_..._005):

    GoodCase up to CM_SLAC_PARM (precondition), full sounding (behavior; the
    initial CM_ATTEN_CHAR.IND is template-checked and bounded by
    TT_EV_atten_results from the first START). Then exactly C_EV_match_retry
    (2) retransmissions of the FULL IND template, each within TT_match_response
    + transmission delay of the previous IND (gap expiry with fewer retries =
    FAIL "message was not repeated"); after each IND ``on_ind`` (the invalid
    CM_ATTEN_CHAR.RSP for _005.._011) is sent. A third retransmission is FAIL.
    Finally the matching-FAILED tail: valid RSP + CM_SLAC_MATCH.REQ must stay
    unanswered.
    """
    with ev.precondition():
        await ev.good_case(up_to="slac_parm", run_id=RUN_ID)

    # Initial CM_ATTEN_CHAR.IND (v_count = 1).
    await ev.sounding(run_id=RUN_ID)
    if on_ind is not None:
        await on_ind()

    retries = 0
    for _ in range(Defs.C_EV_MATCH_RETRY):
        try:
            await ev._expect(CmAttenCharInd.MMTYPE, IND_GAP_WINDOW_S,
                             predicate=_ind_template(ev, RUN_ID),
                             strict=True, ignore=SOUNDING_ALT_IGNORE)
        except TimeoutError:
            break
        retries += 1
        if on_ind is not None:
            await on_ind()
    ev.record_value("CM_ATTEN_CHAR.IND retransmission count", retries, "",
                    expected=Defs.C_EV_MATCH_RETRY)
    assert retries == Defs.C_EV_MATCH_RETRY, (
        f"TT_match_response timeout: CM_ATTEN_CHAR.IND message was not "
        f"repeated (got {retries} of {Defs.C_EV_MATCH_RETRY} retransmissions)")

    # v_count > par_C_EV_match_retry: no further retransmission allowed.
    await _expect_no_more_ind(ev, RUN_ID)
    # "the Matching process shall be considered as FAILED":
    await _matching_failed_tail(ev, RUN_ID)


async def _run_invalid_rsp_retry_tc(ev, rsp_run_id=RUN_ID, **rsp_overrides):
    """AttenChar_005..011 (f_..._005): as _run_retry_limit_tc, replying a
    CM_ATTEN_CHAR.RSP with ONE invalid field after every CM_ATTEN_CHAR.IND."""
    async def _bad_rsp():
        await ev.atten_char_rsp(run_id=rsp_run_id, **rsp_overrides)

    await _run_retry_limit_tc(ev, on_ind=_bad_rsp)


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
    """Shared body for AttenChar_012..019 (f_..._006/007/008): GoodCase up to
    CM_SLAC_PARM (precondition), an optional ``pre`` step (TT_match_sequence
    dwell / CP A), emit the (possibly invalid) sounding, then require SILENCE
    until TT_EV_atten_results (anchored at the first START, exactly like the
    ATS timer) has expired: the mirrored alt blocks carry the any-message
    catch-all, tolerating only CM_SLAC_PARM.CNF and CM_ATTEN_PROFILE.IND."""
    with ev.precondition():
        await ev.good_case(up_to="slac_parm", run_id=RUN_ID)
    if pre is not None:
        await pre()
    t0 = time.monotonic()
    await _emit_sounding(ev, **emit_kwargs)
    remaining_s = max(0.0, NO_IND_WINDOW_S - (time.monotonic() - t0))
    await asyncio.to_thread(ev.link.expect_silence, remaining_s,
                            None, SOUNDING_ALT_IGNORE)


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
    with ev.precondition():
        await ev.good_case(up_to="slac_parm", run_id=RUN_ID)

    # sounding() asserts the full Annex F IND template (appheader, 17x00
    # SOURCE_ID/RESP_ID, num_groups '3A'H, runID, EV MAC) and the
    # TT_EV_atten_results (+ transmission delay) deadline from the FIRST START.
    atten, _ = await ev.sounding(run_id=RUN_ID)

    # num_sounds is a template wildcard ('?') in the -5 invocation: recorded
    # informationally, not asserted.
    ev.record_value("CM_ATTEN_CHAR.IND num_sounds (template wildcard)",
                    atten.num_sounds, "")
    ev.record_value("CM_ATTEN_CHAR.IND num_groups", atten.num_groups, "",
                    expected=Defs.AAG_LIST_LEN)
    # With 10 x 25 dB profiles the averaged attenuation is deterministic (SIL
    # rig determinism check, not an ATS template field).
    mean_aag = sum(atten.aag) / len(atten.aag)
    ev.record_value("CM_ATTEN_CHAR.IND mean attenuation", round(mean_aag, 1),
                    "dB", expected=EXPECTED_AAG_DB)
    assert all(a == EXPECTED_AAG_DB for a in atten.aag), \
        f"unexpected aag values (first 8): {list(atten.aag[:8])}"

    # f_..._001 answers the IND with a valid CM_ATTEN_CHAR.RSP.
    await ev.atten_char_rsp(run_id=RUN_ID)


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

    f_..._002 sends NO CM_ATTEN_CHAR.RSP: on IND receipt it immediately
    regenerates the runID and sends the new CM_SLAC_PARM.REQ -- the restart
    from the awaiting-RSP state ([V2G3-A09-16]) is what is under test.
    """
    ev = conformance_ev
    with ev.precondition():
        await ev.good_case(up_to="slac_parm", run_id=RUN_ID)

    # Behavior phase (verdict FAIL on template/deadline miss): full sounding,
    # IND template-checked; NO CM_ATTEN_CHAR.RSP is sent.
    await ev.sounding(run_id=RUN_ID)

    # Immediately (the ATS starts tc_TP_match_sequence and sends without any
    # dwell) send the new CM_SLAC_PARM.REQ with a NEW runID; slac_parm asserts
    # the full Annex F CNF template (incl. the new runID and EV MAC as
    # forwarding_sta) under the ATS strict window/retry procedure.
    cnf, latency = await ev.slac_parm(run_id=NEW_RUN_ID)
    assert cnf is not None, "no CM_SLAC_PARM.CNF for the new (retry) runID"
    ev.record_measurement("CM_SLAC_PARM.CNF (new runID) response time",
                          latency, "TT_match_response")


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
    with ev.precondition():
        await ev.good_case(up_to="slac_parm", run_id=RUN_ID)

    # f_..._003 starts tc_TT_EV_atten_results immediately BEFORE the first
    # CM_START_ATTEN_CHAR.IND -- the IND acceptance window is anchored there.
    t0 = time.monotonic()
    # 3 START_ATTEN_CHAR announcing 10 sounds, but only 9 MNBC_SOUND sent (the
    # countdown never reaches 0); the SECC falls back after TT_EVSE_match_MNBC
    # (600 ms), still inside TT_EV_atten_results.
    await _emit_sounding(ev, n_sounds=9, announced=10)
    remaining_s = max(0.0, ATTEN_RESULTS_WINDOW_S - (time.monotonic() - t0))
    frame, rx = await ev._expect(
        CmAttenCharInd.MMTYPE, remaining_s,
        predicate=_ind_template(ev, RUN_ID),
        strict=True, ignore=SOUNDING_ALT_IGNORE)
    atten = frame.decode()
    ev.record_measurement("CM_ATTEN_CHAR.IND after sounding (9 of 10)",
                          rx - t0, "TT_EV_atten_results")
    # num_sounds is a template wildcard ('?') in the -5 invocation: recorded
    # informationally (SIL determinism: 9 profiles counted), not asserted.
    ev.record_value("CM_ATTEN_CHAR.IND num_sounds (template wildcard)",
                    atten.num_sounds, "")

    # Post-verdict SIL hygiene (not part of f_..._003, which ends at the IND):
    # answer the IND so the SUT does not retransmit into the next test.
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
    by the SUT. After the last retry window has expired, a valid
    CM_ATTEN_CHAR.RSP and a valid CM_SLAC_MATCH.REQ are sent: the matching
    process is FAILED, so a CM_SLAC_MATCH.CNF must NOT be sent.
    """
    await _run_retry_limit_tc(conformance_ev)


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
    invalid 'sourceID' equals to '0000000000000000000000000000000001'H in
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
    invalid 'respID' equals to '0000000000000000000000000000000001'H in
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
    CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results
    timer has expired.

    f_..._006 waits exactly tc_TT_match_sequence (par_TT_match_sequence =
    400 ms) before the first CM_START_ATTEN_CHAR.IND -- no extra margin.
    """
    async def _wait_match_sequence():
        await asyncio.sleep(Defs.TT_MATCH_SEQUENCE_MS / 1000.0)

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
        # f_..._008 proceeds after TP_match_sequence (0.1 s) — no extra grace.
        await asyncio.sleep(pics.Timers.TP_MATCH_SEQUENCE_MS / 1000.0)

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

    Verdict per f_SECC_CMN_compareAttenuationValues_001: FAIL iff
    (mean2 - mean1) < par_SECC_attenuationDeviation, with the means computed
    as INTEGER means (f_SECC_CMN_calculateMeanOfAttenuationValues_001:
    sum / 58, integer division). ONE-SIDED -- the standard has no upper bound.
    par_SECC_attenuationDeviation is a declared PIXIT
    (pics.SECC_ATTENUATION_DEVIATION_DB = 5).

    SIL-only: the "10 dB attenuator on the control pilot" is emulated by raising
    the cb_tandem_sim virtual-modem attenuation base from 25 dB (run 1) to 35 dB
    (run 2) via set_sim_attenuation() -- equivalent in kind to the ATS's own
    TX-power emulation (f_SECC_CMN_setTXPower(10) in f_SECC_CMN_Reset_001); on a
    HIL rig a real RF attenuator would be inserted between the two runs instead.
    """
    ev = conformance_ev
    try:
        # -- Run 1 at the sim default 25 dB (f_..._001(fail)) --
        set_sim_attenuation(25)
        with ev.precondition():
            await ev.good_case(up_to="slac_parm", run_id=RUN_ID)
        atten1, _ = await ev.sounding(run_id=RUN_ID)
        await ev.atten_char_rsp(run_id=RUN_ID)
        # Integer mean, exactly like the ATS.
        mean1 = sum(atten1.aag) // len(atten1.aag)
        ev.record_value("Run 1 mean attenuation (integer mean, 25 dB base)",
                        mean1, "dB")

        # -- Plug out, inject the (emulated) 10 dB attenuator, plug in, run 2.
        # From here on the ATS runs f_SECC_CMN_Reset_001 +
        # f_SECC_CMN_TB_VTB_CmSlacParm_001(fail) + f_..._001(fail): behavior
        # phase, so failures are FAIL, not INCONCLUSIVE.
        await ev.unplug()
        await asyncio.sleep(1.0)
        set_sim_attenuation(25 + SIM_ATTEN_DELTA_DB)  # 35 dB
        await ev.good_case(up_to="slac_parm", run_id=NEW_RUN_ID)
        atten2, _ = await ev.sounding(run_id=NEW_RUN_ID)
        await ev.atten_char_rsp(run_id=NEW_RUN_ID)
        mean2 = sum(atten2.aag) // len(atten2.aag)
        ev.record_value("Run 2 mean attenuation (integer mean, 35 dB base)",
                        mean2, "dB")

        # ONE-SIDED verdict: mean(run 2) - mean(run 1) >=
        # par_SECC_attenuationDeviation; no upper bound.
        delta = mean2 - mean1
        ev.record_value("Attenuation increase (run 2 - run 1)", delta, "dB",
                        target_min=pics.SECC_ATTENUATION_DEVIATION_DB)
        assert delta >= pics.SECC_ATTENUATION_DEVIATION_DB, (
            f"Invalid attenuation values were detected. The deviation "
            f"({delta} dB; run1={mean1}, run2={mean2}) was smaller than "
            f"'par_SECC_attenuationDeviation' "
            f"({pics.SECC_ATTENUATION_DEVIATION_DB} dB)")
    finally:
        # Always restore the sim attenuation base for subsequent tests.
        set_sim_attenuation(25)
