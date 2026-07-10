# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.2 -- AttenuationCharacterization.
"""

import pytest

from everest.testing.core_utils.common import Requirement

from harness.slac_messages import Defs, CmAttenCharInd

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

# Deterministic sim: virtual modem synthesizes CM_ATTEN_PROFILE.IND with
# aag[i] = 25 dB base for each of the 10 sounds; the SECC averages
# (25*10)/10 = 25 and adds EvseSlac sounding_attenuation_adjustment (default 0).
EXPECTED_AAG_DB = 25

# CM_ATTEN_CHAR.IND arrives after all sounds are captured; TT_EV_atten_results
# is 1200 ms. Allow SIL margin.
ATTEN_CHAR_BUDGET_S = Defs.TT_EV_ATTEN_RESULTS_MS / 1000.0 + 1.5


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
    assert atten.num_sounds == Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS, \
        f"expected num_sounds=10, got {atten.num_sounds}"
    assert atten.num_groups == Defs.AAG_LIST_LEN
    assert len(atten.aag) == Defs.AAG_LIST_LEN
    # With 10 x 25 dB profiles the averaged attenuation is deterministic.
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

    # Count retransmissions. Each retry fires after TT_match_response (200 ms).
    retries = 0
    per_retry_timeout = Defs.TT_MATCH_RESPONSE_MS / 1000.0 + 0.6
    while True:
        try:
            frame, _ = await ev._expect(CmAttenCharInd.MMTYPE, per_retry_timeout,
                                        predicate=lambda f: f.decode().run_id == RUN_ID)
        except TimeoutError:
            break
        retries += 1
        if retries > Defs.C_EV_MATCH_RETRY + 1:
            break

    assert retries == Defs.C_EV_MATCH_RETRY, \
        f"expected {Defs.C_EV_MATCH_RETRY} CM_ATTEN_CHAR.IND retries, got {retries}"
