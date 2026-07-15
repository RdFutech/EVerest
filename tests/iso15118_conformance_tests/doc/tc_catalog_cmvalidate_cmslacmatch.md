# TC catalog — ISO 15118-5 SECC §8.3.3 CmValidate & §8.3.4 CmSlacMatch

Source standard: `sist-en-iso-15118-5-2019.pdf` (ISO 15118-5:2018(E)).
Description tables: §8.3.3 Tables 66–78 (printed pp.79–86) and §8.3.4 Tables 79–102
(printed pp.86–98). Formal TTCN-style specifications: Annex C.1.3 (printed pp.197–201)
and Annex C.1.4 (printed pp.202–209).

SUT = the EVerest charger with the SLAC module parametrized over TWO variants
(conftest.py `SLAC_IMPLS`): `EvseSlac` (`PIXIT_SECC_CMN_CmValidate := none_`, no BCB-toggle
validation) and `EvseSlacNeo` (`PIXIT := cmValidate`, real BCB-toggle validation). Test System
= scripted Python EV on the virtual PLC wire (`harness/test_ev.py`, `harness/slac_messages.py`).
Strict-review findings and deviations from the published -5 text are recorded in
`doc/review_vs_iso15118_5.md`.

## Scope / applicability note

Every CmValidate TC and every "with SLAC validation" CmSlacMatch TC exercises the
optional **CM_VALIDATE** feature, in which the SECC replies to `CM_VALIDATE.REQ` with
`CM_VALIDATE.CNF` and counts BCB toggles. Applicability is decided PER SLAC VARIANT by
the Annex B gates in `harness/pics.py` (runtime `skip_unless_pics` + collection-time
`@pics.requires_pics`):

- **CmValidate 001–009 and 013** are selected for `PIXIT_SECC_CMN_CmValidate := cmValidate`
  → RUN on `EvseSlacNeo` (real BCB-toggle validation), N/A on `EvseSlac`.
- **CmValidate 010** is the only CmValidate TC selected for `PIXIT := none_` → RUN on
  `EvseSlac` (libslac answers every REQ with result '03'H, [V2G3-A09-80]), N/A on
  `EvseSlacNeo`.
- **CmValidate 011/012** additionally require
  `PIXIT_SECC_CMN_ArchitectureValidationNotRequired := true`, which neither variant
  declares → N/A on BOTH (the implemented bodies document what a future SUT declaring
  it must pass).
- In **CmSlacMatch**, the odd-numbered TCs use `PIXIT_SECC_CMN_CmValidate := none_`
  ("without SLAC validation process", precondition `f_SECC_CMN_PR_AttenuationCharacterization_001`)
  → RUN on `EvseSlac`, N/A on `EvseSlacNeo`. The even-numbered TCs use
  `PIXIT := cmValidate` ("with SLAC validation process", precondition
  `f_SECC_CMN_PR_CmValidate_001`, a completed REAL CM_VALIDATE exchange) → RUN on
  `EvseSlacNeo`, N/A on `EvseSlac`.

### PIXIT / precondition / status quick reference

| Group        | none_ (no validation)                          | cmValidate (with validation)                    |
|--------------|------------------------------------------------|-------------------------------------------------|
| CmValidate   | **010 only**                                   | 001–009, 011, 012, 013                          |
| CmSlacMatch  | 001,003,005,007,009,011,013,015,017,019,021,023 | 002,004,006,008,010,012,014,016,018,020,022,024 |

All 13 CmValidate TCs (`test_secc_cm_validate.py`) and all 24 CmSlacMatch TCs
(`test_secc_cm_slac_match.py`) are implemented; each runs on the variant its PIXIT column
selects and reports an honest N/A on the other (CmValidate_011/012 are N/A on both).

### Shared items

- **Config Id**: `CF_05_001` for all TCs in both groups.
- **Precondition `f_SECC_CMN_PR_AttenuationCharacterization_001`**: runs the GoodCase up
  to and including attenuation characterization (CP→state B, `CM_SLAC_PARM`, sounding,
  `CM_ATTEN_CHAR`), leaving the SECC in MATCHING ready for the next message. Rig
  equivalent: `await ev.good_case(up_to="atten_char", run_id=RUN_ID)`. (Function body not
  extracted; only the testcase wrappers appear in Annex C.)
- **Precondition `f_SECC_CMN_PR_CmValidate_001`**: as above **plus** a full successful
  CM_VALIDATE exchange (step-1 result '01'H, then a REAL BCB-toggle step 2 answered '02'H
  with toggleNum == C_vald_nb_toggles; precondition failures map to INCONCLUSIVE).
  Satisfied on `EvseSlacNeo`; on `EvseSlac` the even TCs that need it are N/A anyway.
  (Body not extracted.)
- **Precondition `f_SECC_CMN_PR_CmSlacParm_001`**: GoodCase up to `CM_SLAC_PARM` only.
  (Body not extracted.)
- **Post conditions** (all TCs): `f_SECC_CMN_PO_InitialState_001`,
  `f_SECC_CMN_PO_ShutdownConfiguration_SLAC_001` (`_002` for the multi-tester TC009).
- **Timers**: `TT_EVSE_match_session` = **10 s** (rig `Defs.TT_EVSE_MATCH_SESSION_MS`);
  `TT_match_response` (rig `Defs.TT_MATCH_RESPONSE_MS`, measured to ~ms via `record_measurement`);
  `TT_match_sequence` (CM_VALIDATE retry window). Values not otherwise printed in the tables.
- CM_VALIDATE step-1 `CM_VALIDATE.REQ` always carries `pilotTimer = '00'H`; step-2 carries
  `pilotTimer := int2hex(float2int((par_TP_EV_vald_toggle * 10.0) - 1.0), 2)` (encodes the
  BCB-toggle count). EV-side step-2 `result` constants:
  `notReady='00'H`, `success='02'H`, `failure='03'H`, `notRequired='04'H`.
  SUT `CM_VALIDATE.CNF` `result`: `'01'H`=in-progress, `'02'H`=success, `'03'H`=failure
  (cannot BCB-toggle), `'04'H`=validation not required.
- The CmSlacMatch behavior functions `f_SECC_CMN_TB_VTB_CmSlacMatch_001..004` and the
  CmValidate behavior functions `f_SECC_CMN_TB_VTB_CmValidate_001..010` are referenced by
  the Annex testcase wrappers, but **their bodies are not printed** in Annex C.1.3/C.1.4
  (only the per-TC wrappers are). Where a TC below says "(behavior-fn body not extracted)"
  the concrete steps are taken from the description table + the field overrides visible in
  the Annex wrapper call.

---

# §8.3.3 — SECC test cases for CmValidate

## TC_SECC_CMN_VTB_CmValidate_001
- **Source**: Table 66, §8.3.3 (+ Annex C.1.3 `testcase TC_SECC_CMN_VTB_CmValidate_001`)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1). Test System then sends a CM_VALIDATE.REQ message (step 2) with a valid 'pilotTimer' unequals to '00'H and all additional valid parameters, indicates the BCB toggle sequence and waits for the CM_VALIDATE.CNF message (step 2). Test System then checks that the CM_VALIDATE.CNF message (step 1) with 'result' equals to '01'H and all additional valid parameters is sent by the SUT. Furthermore the Test System checks that the CM_VALIDATE.CNF message (step 2) with a valid number of toggles, 'result' equals to '02'H and all additional valid parameters is sent by the SUT."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001` — SUT driven through atten-char, ready in MATCHING.
- **Stimulus/steps**: 1) Send `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`. 2) Await `CM_VALIDATE.CNF` (step 1). 3) Send `CM_VALIDATE.REQ` (step 2) with valid `pilotTimer != '00'H` and perform the BCB toggle sequence (set_cp_state B↔C sequencing). 4) Await `CM_VALIDATE.CNF` (step 2). Annex: `f_SECC_CMN_TB_VTB_CmValidate_001(v_HAL_61851_Listener, fail)` (body not extracted).
- **Expected**: CNF step 1 `result = '01'H`; CNF step 2 `result = '02'H` with a valid toggle count; all other fields valid.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real BCB-toggle validation); N/A on `EvseSlac` (PIXIT := none_) per Annex B. Step-1 CNF checked against the full md_CMN_CMN_CmValidateCnf_001 template; step 2 with a real B-C-B toggle sequence, result '02'H and toggleNum == C_vald_nb_toggles asserted.
- **Status**: IMPLEMENTED (`test_secc_cm_validate.py`)

## TC_SECC_CMN_VTB_CmValidate_002
- **Source**: Table 67, §8.3.3 (+ Annex C.1.3)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1). Test System then sends another CM_VALIDATE.REQ message (step 1) with a valid 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the repetition of CM_VALIDATE.CNF message (step 1). Test System then checks that a CM_VALIDATE.CNF message (step 1) with 'result' equals to '01'H and all additional valid parameters was repeated by the SUT."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Send `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`; await CNF step 1. 2) Re-send an identical `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`; await a repeated CNF step 1. Annex: `f_SECC_CMN_TB_VTB_CmValidate_002()` (body not extracted).
- **Expected**: SUT repeats `CM_VALIDATE.CNF` (step 1) with `result = '01'H`.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED (`test_secc_cm_validate.py`)

## TC_SECC_CMN_VTB_CmValidate_003
- **Source**: Table 68, §8.3.3 (+ Annex C.1.3)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1). Test System then counts the number of CM_VALIDATE.CNF (step 1) repetitions including 'result' equals to '01'H and all additional valid parameters by sending a CM_VALIDATE.REQ message (step 2) message until the TT_match_sequence timer has expired. Test System then checks the repetition of CM_VALIDATE.CNF messages (step 1) and whether it is limited to 2 retries by the SUT."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Send `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`; await CNF step 1 (`result='01'H`). 2) Keep sending `CM_VALIDATE.REQ` (step 2) until `TT_match_sequence` expires, counting CNF (step 1) repetitions. Annex: `f_SECC_CMN_TB_VTB_CmValidate_003(v_HAL_61851_Listener)` (body not extracted).
- **Expected**: CNF (step 1, `result='01'H`) repetitions are **limited to 2 retries** by the SUT before `TT_match_sequence` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmValidate_004
- **Source**: Table 69, §8.3.3 (+ Annex C.1.3, uses `md_CMN_CMN_CmValidateReq_004('FF'H, v_pilotTimer, '01'H)`)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1). Test System then counts the number of CM_VALIDATE.CNF (step 1) repetitions including 'result' equals to '01'H and all additional valid parameters after sending an invalid 'signalType' equals to 'FF'H in CM_VALIDATE.REQ (step 2) after each CM_VALIDATE.CNF message (step 1). Test System then checks the repetition of CM_VALIDATE.CNF messages (step 1) and whether it is limited to 2 retries by the SUT."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Send valid `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`; await CNF step 1. 2) After each CNF step 1, send `CM_VALIDATE.REQ` (step 2) with **invalid `signalType = 'FF'H`** (`v_pilotTimer := int2hex(float2int((par_TP_EV_vald_toggle*10.0)-1.0),2)`, result `'01'H`); count CNF step-1 repetitions.
- **Expected**: CNF (step 1, `result='01'H`) repetitions limited to **2 retries** despite the invalid `signalType`.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmValidate_005
- **Source**: Table 70, §8.3.3 (+ Annex C.1.3, `md_CMN_CMN_CmValidateReq_004('00'H, v_pilotTimer, par_cmValidate_result_notReady)`)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1). After receipt of a CM_VALIDATE.CNF message (step 1) with 'result' equals to '01'H and all additional valid parameters, Test System sends a CM_VALIDATE.REQ message (step 2) with result equals to '00'H and waits for termination of the SLAC matching process. Test System then checks that no CM_VALIDATE.CNF message is sent by the SUT until the TT_match_sequence timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Send `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`; await CNF step 1 (`result='01'H`). 2) Send `CM_VALIDATE.REQ` (step 2) with `result='00'H` (`par_cmValidate_result_notReady`). 3) Wait until `TT_match_sequence` expires.
- **Expected**: **No** further `CM_VALIDATE.CNF` from the SUT until `TT_match_sequence` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate); N/A on `EvseSlac` (PIXIT := none_) per Annex B. The post-step-2 window is watched with the strict ATS catch-all (`expect_silence`).
- **Status**: IMPLEMENTED (`test_secc_cm_validate.py`)

## TC_SECC_CMN_VTB_CmValidate_006
- **Source**: Table 71, §8.3.3 (+ Annex C.1.3, `md_CMN_CMN_CmValidateReq_004('00'H, v_pilotTimer, par_cmValidate_result_success)`)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1). After receipt of a CM_VALIDATE.CNF message (step 1) with 'result' equals to '01'H and all additional valid parameters, Test System sends a CM_VALIDATE.REQ message (step 2) with result equals to '02'H and waits for termination of the SLAC matching process. Test System then checks that no CM_VALIDATE.CNF message is sent by the SUT until the TT_match_sequence timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`; await CNF step 1. 2) `CM_VALIDATE.REQ` (step 2) `result='02'H` (`par_cmValidate_result_success`). 3) Wait for `TT_match_sequence` expiry.
- **Expected**: **No** `CM_VALIDATE.CNF` from SUT until `TT_match_sequence` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmValidate_007
- **Source**: Table 72, §8.3.3 (+ Annex C.1.3, `md_CMN_CMN_CmValidateReq_004('00'H, v_pilotTimer, par_cmValidate_result_failure)`)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1). After receipt of a CM_VALIDATE.CNF message (step 1) with 'result' equals to '01'H and all additional valid parameters, Test System sends a CM_VALIDATE.REQ message (step 2) with result equals to '03'H and waits for termination of the SLAC matching process. Test System then checks that no CM_VALIDATE.CNF message is sent by the SUT until the TT_match_sequence timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`; await CNF step 1. 2) `CM_VALIDATE.REQ` (step 2) `result='03'H` (`par_cmValidate_result_failure`). 3) Wait for `TT_match_sequence` expiry.
- **Expected**: **No** `CM_VALIDATE.CNF` until `TT_match_sequence` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmValidate_008
- **Source**: Table 73, §8.3.3 (+ Annex C.1.3, `md_CMN_CMN_CmValidateReq_004('00'H, v_pilotTimer, par_cmValidate_result_notRequired)`)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1). After receipt of a CM_VALIDATE.CNF message (step 1) with 'result' equals to '01'H and all additional valid parameters, Test System sends a CM_VALIDATE.REQ message (step 2) with result equals to '04'H and waits for termination of the SLAC matching process. Test System then checks that no CM_VALIDATE.CNF message is sent by the SUT until the TT_match_sequence timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`; await CNF step 1. 2) `CM_VALIDATE.REQ` (step 2) `result='04'H` (`par_cmValidate_result_notRequired`). 3) Wait for `TT_match_sequence` expiry.
- **Expected**: **No** `CM_VALIDATE.CNF` until `TT_match_sequence` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmValidate_009
- **Source**: Table 74, §8.3.3 (+ Annex C.1.3 — multi-tester, `f_SECC_CMN_PR_InitConfiguration_SLAC_002` with `v_SLAC_Tester2..5`)
- **Objective**: "Test System executes GoodCase procedure on a first instance and then executes a GoodCase procedure in parallel on a second instance while the first instance is waiting for CM_VALIDATE.REQ message (step 1). Then Test System executes the CM_VALIDATE.REQ message (step 1) sequence on the first instance, afterwards it sends the CM_VALIDATE.REQ message (step 1) on the second instance in parallel while the Test System is proceeding the validation process on the first instance. Test System then checks that the CM_VALIDATE.CNF message (step 1) with 'result' equals to '00'H and all additional valid parameters is sent to the second instance by the SUT (Processing blocked by first instance)."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001` **and** `f_SECC_CMN_TB_VTB_CmValidatePreCondition_001` (multi-tester config `SLAC_002`, `tc_TP_EVSE_match_session.start(par_TT_EVSE_match_session)`, second `SLAC_Tester2` started with `f_SECC_CMN_TB_VTB_CmValidatePreCondition_001()`).
- **Stimulus/steps**: 1) First instance: run GoodCase, begin CM_VALIDATE sequence (`f_SECC_CMN_TB_VTB_CmValidate_006()`). 2) Second instance (`v_SLAC_Tester2`): send `CM_VALIDATE.REQ` (step 1) in parallel (`f_SECC_CMN_TB_VTB_CmValidate_009()`) while first instance validates (`f_SECC_CMN_TB_VTB_CmValidate_007`). (Behavior-fn bodies not extracted.)
- **Expected**: SUT sends `CM_VALIDATE.CNF` (step 1) with `result = '00'H` to the **second** instance (processing blocked by the first instance).
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo`; N/A on `EvseSlac` per Annex B. The multi-tester rig (v_SLAC_Tester2) is realised on the single-TAP SIL as a second, independent SLAC identity (own EV MAC + runID) on the same virtual PLC wire; the instance-2 step-1 CNF must carry result '00'H (blocked by instance 1) while instance 1 completes step 2 with result '02'H — both asserted hard.
- **Status**: IMPLEMENTED (`test_secc_cm_validate.py`)

## TC_SECC_CMN_VTB_CmValidate_010
- **Source**: Table 75, §8.3.3 (+ Annex C.1.3, `f_SECC_CMN_TB_VTB_CmValidate_008(par_cmValidate_result_failure)`)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1) if the SUT is not able to perform any BCB-Toggle. Test System then checks that a CM_VALIDATE.CNF message with 'result' equals to '03'H and all additional valid parameters is sent by the SUT."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Send `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`, SUT unable to BCB-toggle. Annex: `f_SECC_CMN_TB_VTB_CmValidate_008(par_cmValidate_result_failure)`; on pass `setverdict(pass, "CM_VALIDATE.CNF message with 'failure' is correct. SUT is not able to perform any BCB-Toggle.")` (body not extracted).
- **Expected**: `CM_VALIDATE.CNF` with `result = '03'H` (failure — cannot BCB-toggle).
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); **`PIXIT_SECC_CMN_CmValidate := none_`** (the only CmValidate TC with `none_`).
- **SIL feasibility**: RUN on `EvseSlac` (the only `none_`-selected CmValidate TC; libslac answers every CM_VALIDATE.REQ with result '03'H — cannot BCB-toggle, [V2G3-A09-80]); N/A on `EvseSlacNeo` (declares cmValidate) per Annex B.
- **Status**: IMPLEMENTED (`test_secc_cm_validate.py`)

## TC_SECC_CMN_VTB_CmValidate_011
- **Source**: Table 76, §8.3.3 (+ Annex C.1.3, `f_SECC_CMN_TB_VTB_CmValidate_008(par_cmValidate_result_notRequired)` then `_007`)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1) if the SUT indicates that a validation is not required. Test System then checks that a CM_VALIDATE.CNF message (step 1) with 'result' equals to '04'H and all additional valid parameters is sent by the SUT. Furthermore Test System checks that the validation process can be finished if the EVCC continues the process by sending a CM_VALIDATE.REQ message (step 2) with a valid 'pilotTimer' unequals to '00'H and all additional valid parameters."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`; SUT indicates validation not required. 2) Continue with `CM_VALIDATE.REQ` (step 2) valid `pilotTimer != '00'H`. Annex: `f_SECC_CMN_TB_VTB_CmValidate_008(par_cmValidate_result_notRequired)` → `f_SECC_CMN_TB_VTB_CmValidate_007` (bodies not extracted).
- **Expected**: `CM_VALIDATE.CNF` (step 1) `result = '04'H` (not required); validation then finishes when EVCC continues (step 2).
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`, `PIXIT_SECC_CMN_ArchitectureValidationNotRequired := true`.
- **SIL feasibility**: N/A on BOTH variants — requires `ArchitectureValidationNotRequired := true`, which neither declares (EvseSlacNeo always performs the validation and answers step 1 with '01'H); the implemented body documents what a future SUT declaring it must pass.
- **Status**: IMPLEMENTED (N/A on both variants at runtime)

## TC_SECC_CMN_VTB_CmValidate_012
- **Source**: Table 77, §8.3.3 (+ Annex C.1.3, `f_SECC_CMN_TB_VTB_CmValidate_008(par_cmValidate_result_notRequired)` then `f_SECC_CMN_TB_VTB_CmSlacMatch_001(fail)`)
- **Objective**: "Test System executes GoodCase procedure, sends the CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters and waits for the CM_VALIDATE.CNF message (step 1) if the SUT indicates that a validation is not required. Test System then checks that a CM_VALIDATE.CNF message (step 1) with 'result' equals to '04'H and all additional valid parameters is sent by the SUT. Furthermore Test System checks that the SUT responds to a valid CM_SLAC_MATCH.REQ message by sending a CM_SLAC_MATCH.CNF message with the current runID, valid NID and NMK, EV MAC, EVSE MAC and all additional valid parameters if Test System skips the validation process."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`; expect CNF step-1 `result='04'H`. 2) **Skip** validation and send a valid `CM_SLAC_MATCH.REQ`; expect a valid `CM_SLAC_MATCH.CNF`. Annex: `f_SECC_CMN_TB_VTB_CmValidate_008(par_cmValidate_result_notRequired)` then `f_SECC_CMN_TB_VTB_CmSlacMatch_001(fail)`.
- **Expected**: CNF step-1 `result='04'H`; then valid `CM_SLAC_MATCH.CNF` (current runID, valid NID+NMK, EV MAC, EVSE MAC).
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`, `PIXIT_SECC_CMN_ArchitectureValidationNotRequired := true`.
- **SIL feasibility**: N/A on BOTH variants — requires `ArchitectureValidationNotRequired := true`, which neither declares (see TC_011); the implemented body documents what a future SUT declaring it must pass (CNF '04'H, then a valid CM_SLAC_MATCH exchange with NMK/NID checks).
- **Status**: IMPLEMENTED (N/A on both variants at runtime)

## TC_SECC_CMN_VTB_CmValidate_013
- **Source**: Table 78, §8.3.3 (+ Annex C.1.3, `f_SECC_CMN_TB_VTB_CmValidate_010`)
- **Objective**: "Test System executes GoodCase procedure, indicates CP State A and sends a CM_VALIDATE.REQ message (step 1) with 'pilotTimer' equals to '00'H and all additional valid parameters. Test System then checks that no CM_VALIDATE.CNF message (step 1) is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Set CP to **State A**. 2) Send `CM_VALIDATE.REQ` (step 1) `pilotTimer='00'H`. 3) Wait for `TT_match_response` expiry. Annex: `f_SECC_CMN_TB_VTB_CmValidate_010(v_HAL_61851_Listener)` (body not extracted).
- **Expected**: **No** `CM_VALIDATE.CNF` (step 1) until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate); N/A on `EvseSlac` per Annex B. CP State A, then the step-1 REQ immediately (the A-to-REQ race is the point); the TT_match_response (+0.25 s) window is watched with the strict catch-all, tolerating only late CM_ATTEN_CHAR.IND retransmissions (the function's explicit branch).
- **Status**: IMPLEMENTED (`test_secc_cm_validate.py`)

---

# §8.3.4 — SECC test cases for CmSlacMatch

## TC_SECC_CMN_VTB_CmSlacMatch_001
- **Source**: Table 79, §8.3.4 (+ Annex C.1.4, `f_SECC_CMN_TB_VTB_CmSlacMatch_001(fail)`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process, sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters and waits for CM_SLAC_MATCH.CNF message. Test System then checks that a CM_SLAC_MATCH.CNF message with the current runID, valid NID and NMK, EV MAC, EVSE MAC, and all additional valid parameter is sent by the SUT."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001` (rig: `good_case(up_to="atten_char")`).
- **Stimulus/steps**: 1) Send valid `CM_SLAC_MATCH.REQ` (current runID, EV MAC = tester MAC, EVSE MAC = learned SUT MAC, `mvf_length`=REQ default). 2) Await `CM_SLAC_MATCH.CNF` within `TT_match_response`. Rig: `ev.slac_match(run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S+margin)`, then `set_key(nmk)` + `wait_for_slac_state("MATCHED")`.
- **Expected**: `CM_SLAC_MATCH.CNF` with current runID, EV MAC, EVSE MAC, non-zero NMK, and NID consistent with NMK (`derive_nid_from_nmk`); SLAC state → MATCHED after link-up.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. CNF checked against the full Annex F template (md_CMN_CMN_CmSlacMatchCnf_001) with the ATS retry procedure.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py::test_tc_secc_cmn_vtb_cm_slac_match_001`)

## TC_SECC_CMN_VTB_CmSlacMatch_002
- **Source**: Table 80, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`, `f_SECC_CMN_TB_VTB_CmSlacMatch_001(fail)`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process, sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters and waits for CM_SLAC_MATCH.CNF message. Test System then checks that a CM_SLAC_MATCH.CNF message with the current runID, valid NID and NMK, EV MAC, EVSE MAC, and all additional valid parameter is sent by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` — GoodCase **including a completed CM_VALIDATE exchange**.
- **Stimulus/steps**: same match stimulus as _001 but after a successful CM_VALIDATE precondition.
- **Expected**: valid `CM_SLAC_MATCH.CNF` (current runID, valid NID+NMK, EV MAC, EVSE MAC).
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate; the `PR_CmValidate_001` precondition runs the REAL BCB-toggle validation, failures INCONCLUSIVE); N/A on `EvseSlac` per Annex B.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_003
- **Source**: Table 81, §8.3.4 (+ Annex C.1.4, `f_SECC_CMN_TB_VTB_CmSlacMatch_002()`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process, sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters and ignores the received CM_SLAC_MATCH.CNF message. After 'TT_match_response' timeout, Test System sends another CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters and waits for the repetition of a valid CM_SLAC_MATCH.CNF message. Test System then checks that a CM_SLAC_MATCH.CNF message with the current runID, valid NID and NMK, EV MAC, EVSE MAC, and all additional valid parameters is retransmitted by the SUT."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Send valid `CM_SLAC_MATCH.REQ`; receive & **ignore** CNF (do NOT `set_key`, so SUT parks in WaitForLinkState). 2) Wait past `TT_match_response`. 3) Re-send the same `CM_SLAC_MATCH.REQ`; expect a retransmitted CNF. Rig: two single-shot `slac_match` calls (no retries), the second sent on the expiry of the TT_match_response timer armed at the FIRST send; requires SUT config `link_status_detection: true` (the SECC parks in WaitForLinkState after the first CNF).
- **Expected**: retransmitted valid `CM_SLAC_MATCH.CNF` (current runID, valid NID+NMK, EV MAC, EVSE MAC).
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. Both CNFs checked against the full Annex F template.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py::test_tc_secc_cmn_vtb_cm_slac_match_003`)

## TC_SECC_CMN_VTB_CmSlacMatch_004
- **Source**: Table 82, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`, `f_SECC_CMN_TB_VTB_CmSlacMatch_002()`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process, sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters and ignores the received CM_SLAC_MATCH.CNF message. After 'TT_match_response' timeout, Test System sends another CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters and waits for the repetition of a valid CM_SLAC_MATCH.CNF message. Test System then checks that a CM_SLAC_MATCH.CNF message with the current runID, valid NID and NMK, EV MAC, EVSE MAC, and all additional valid parameters is retransmitted by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: same retransmit sequence as _003 but with validation precondition.
- **Expected**: retransmitted valid `CM_SLAC_MATCH.CNF`.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate; the `PR_CmValidate_001` precondition runs the REAL BCB-toggle validation, failures INCONCLUSIVE); N/A on `EvseSlac` per Annex B.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_005
- **Source**: Table 83, §8.3.4 (+ Annex C.1.4, `f_SECC_CMN_TB_VTB_CmSlacMatch_003()`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) After atten-char, **wait `TT_EVSE_match_session` (10 s)** to expire. 2) Drain wire, send valid `CM_SLAC_MATCH.REQ` (`wait=False`). 3) Assert no CNF within `TT_match_response`. Rig: the WHOLE session window is actively watched with the strict catch-all (`expect_silence` — no blind sleeping, no drain), then `slac_match(wait=False)` + another watched `TT_match_response` (+0.25 s) window.
- **Expected**: **no** `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. The session window is PIXIT-dependent (f_..._003: TT_EVSE_match_session = 10 s on none_, TT_match_sequence = 400 ms on cmValidate), each + the 0.25 s transmission delay.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py::test_tc_secc_cmn_vtb_cm_slac_match_005`)

## TC_SECC_CMN_VTB_CmSlacMatch_006
- **Source**: Table 84, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`, `f_SECC_CMN_TB_VTB_CmSlacMatch_003()`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: as _005 but with validation precondition.
- **Expected**: **no** `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate; the `PR_CmValidate_001` precondition runs the REAL BCB-toggle validation, failures INCONCLUSIVE); N/A on `EvseSlac` per Annex B.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_007
- **Source**: Table 85, §8.3.4 (+ Annex C.1.4, `f_SECC_CMN_TB_VTB_CmSlacMatch_004(md_CMN_CMN_CmSlacMatchReq_002(m_CMN_CMN_SlacPayloadHeaderInvalid_001(), '003E'H, par_testSystem_mac, 0…0'H, vc_sut_mac, vc_RunID))`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'applicationType' equals to 'FF'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Before `TT_EVSE_match_session` timeout, send a `CM_SLAC_MATCH.REQ` with **invalid `applicationType = 'FF'H`** (`m_CMN_CMN_SlacPayloadHeaderInvalid_001`, `mvf_length='003E'H`). 2) After `TT_EVSE_match_session` expires, send a valid `CM_SLAC_MATCH.REQ`. 3) Assert no CNF until `TT_match_response` expires. Rig: `slac_match(application_type=0xFF, wait=False)` (override) + the watched session/response silence windows (`expect_silence`, strict catch-all).
- **Expected**: **no** `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. f_..._004 shape: invalid REQ sent immediately, the WHOLE session window watched with the strict catch-all (any CNF/A.9 frame fails; late CM_ATTEN_CHAR.IND tolerated), then a fully VALID REQ, then a TT_match_response (+0.25 s) silence window ([V2G3-A09-96]).
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_008
- **Source**: Table 86, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`; same invalid-applicationType REQ as _007)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'applicationType' equals to 'FF'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: as _007 with `applicationType='FF'H`, but validation precondition.
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate; the `PR_CmValidate_001` precondition runs the REAL BCB-toggle validation, failures INCONCLUSIVE); N/A on `EvseSlac` per Annex B.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_009
- **Source**: Table 87, §8.3.4 (+ Annex C.1.4, `f_SECC_CMN_TB_VTB_CmSlacMatch_004(md_CMN_CMN_CmSlacMatchReq_002(m_CMN_CMN_SlacPayloadHeaderInvalid_002(), '003E'H, …))`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'securityType' equals to 'FF'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Before timeout, send `CM_SLAC_MATCH.REQ` with **invalid `securityType = 'FF'H`** (`m_CMN_CMN_SlacPayloadHeaderInvalid_002`). 2) After `TT_EVSE_match_session`, send valid REQ. 3) Assert no CNF. Rig: `slac_match(security_type=0xFF, wait=False)` + the watched session/response silence windows (`expect_silence`, strict catch-all).
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. Same f_..._004 shape as _007 with the `security_type` override.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_010
- **Source**: Table 88, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`; invalid `securityType='FF'H`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'securityType' equals to 'FF'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: as _009 with validation precondition.
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmSlacMatch_011
- **Source**: Table 89, §8.3.4 (+ Annex C.1.4, `f_SECC_CMN_TB_VTB_CmSlacMatch_004(md_CMN_CMN_CmSlacMatchReq_002(m_CMN_CMN_SlacPayloadHeader_001(), '0000'H, …))`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'mfvLength' equals to '0000'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Before timeout, send `CM_SLAC_MATCH.REQ` with **invalid `mfvLength = '0000'H`** (`mvf_length` override; note: normal REQ value is `'003E'H`). 2) After `TT_EVSE_match_session`, send valid REQ. 3) Assert no CNF. Rig: `slac_match(mvf_length=0x0000, wait=False)` + the watched session/response silence windows (`expect_silence`, strict catch-all).
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. Same f_..._004 shape as _007 with the `mvf_length=0` override.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_012
- **Source**: Table 90, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`; invalid `mfvLength='0000'H`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'mfvLength' equals to '0000'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: as _011 with validation precondition.
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmSlacMatch_013
- **Source**: Table 91, §8.3.4 (+ Annex C.1.4, `md_CMN_CMN_CmSlacMatchReq_002(m_CMN_CMN_SlacPayloadHeader_001(), '003E'H, par_testSystem_mac, '00…0001'H, vc_sut_mac, vc_RunID)`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'evID' equals to '00000000000000000000000000000001'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Before timeout, send `CM_SLAC_MATCH.REQ` with **invalid `evID` (`pev_id`) = `00…0001'H`** (all-zero except final byte 0x01, 17 bytes). 2) After `TT_EVSE_match_session`, send valid REQ. 3) Assert no CNF. Rig: `slac_match(pev_id=b"\x00"*16+b"\x01", wait=False)` + the watched session/response silence windows (`expect_silence`, strict catch-all).
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. Same f_..._004 shape as _007 with the byte-exact `pev_id` override (16 zero bytes + 0x01).
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_014
- **Source**: Table 92, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`; invalid `evID='00…0001'H`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'evID' equals to '00000000000000000000000000000001'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: as _013 with validation precondition.
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmSlacMatch_015
- **Source**: Table 93, §8.3.4 (+ Annex C.1.4, `md_CMN_CMN_CmSlacMatchReq_002(m_CMN_CMN_SlacPayloadHeader_001(), '003E'H, '000000000000'H, …)`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'evMac' equals to '000000000000'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Before timeout, send `CM_SLAC_MATCH.REQ` with **invalid `evMac` (`pev_mac`) = `000000000000'H`** (6 zero bytes). 2) After `TT_EVSE_match_session`, send valid REQ. 3) Assert no CNF. Rig: `slac_match(pev_mac=b"\x00"*6, wait=False)` + the watched session/response silence windows (`expect_silence`, strict catch-all).
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. Same f_..._004 shape as _007 with the `pev_mac` all-zero override.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_016
- **Source**: Table 94, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`; invalid `evMac='000000000000'H`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'evMac' equals to '000000000000'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: as _015 with validation precondition.
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmSlacMatch_017
- **Source**: Table 95, §8.3.4 (+ Annex C.1.4, `md_CMN_CMN_CmSlacMatchReq_002(m_CMN_CMN_SlacPayloadHeader_001(), '003E'H, par_testSystem_mac, '00…0001'H, …)`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'evseID' equals to '000000000000000000000000000000001'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Before timeout, send `CM_SLAC_MATCH.REQ` with **invalid `evseID` (`evse_id`) = `00…0001'H`** (17 bytes, all-zero except final 0x01). 2) After `TT_EVSE_match_session`, send valid REQ. 3) Assert no CNF. Rig: `slac_match(evse_id=b"\x00"*16+b"\x01", wait=False)` + the watched session/response silence windows (`expect_silence`, strict catch-all).
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. Same f_..._004 shape as _007 with the byte-exact `evse_id` override.
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_018
- **Source**: Table 96, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`; invalid `evseID='00…0001'H`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'evseID' equals to '000000000000000000000000000000001'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: as _017 with validation precondition.
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmSlacMatch_019
- **Source**: Table 97, §8.3.4 (+ Annex C.1.4, `md_CMN_CMN_CmSlacMatchReq_002(m_CMN_CMN_SlacPayloadHeader_001(), '003E'H, …, '000000000000'H, vc_RunID)`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'evseMac' equals to '000000000000'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Before timeout, send `CM_SLAC_MATCH.REQ` with **invalid `evseMac` (`evse_mac`) = `000000000000'H`** (6 zero bytes). 2) After `TT_EVSE_match_session`, send valid REQ. 3) Assert no CNF. Rig: `slac_match(evse_mac=b"\x00"*6, wait=False)` + the watched session/response silence windows (`expect_silence`, strict catch-all).
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. Same f_..._004 shape as _007 with the `evse_mac` all-zero override (forcing the invalid value instead of the learned SUT MAC).
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_020
- **Source**: Table 98, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`; invalid `evseMac='000000000000'H`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'evseMac' equals to '000000000000'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: as _019 with validation precondition.
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmSlacMatch_021
- **Source**: Table 99, §8.3.4 (+ Annex C.1.4, `var RunID v_RunID := f_randomHexStringGen(16); if(v_RunID != vc_RunID){ f_SECC_CMN_TB_VTB_CmSlacMatch_004(md_CMN_CMN_CmSlacMatchReq_002(…, v_RunID)) } else setverdict(inconc,"Invalid runID is equal to current runID.")`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'runID' was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Generate a random 8-byte `runID` (`f_randomHexStringGen(16)`) that differs from the session `vc_RunID` (else verdict `inconc`). 2) Before timeout, send `CM_SLAC_MATCH.REQ` with that **invalid (mismatched) `runID`**. 3) After `TT_EVSE_match_session`, send valid REQ. 4) Assert no CNF. Rig: `slac_match(run_id=<random != RUN_ID>, wait=False)` + the watched session/response silence windows (`expect_silence`, strict catch-all).
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. Same f_..._004 shape as _007 with a random mismatched `run_id` (`os.urandom(8)`; a collision with the session runID raises INCONCLUSIVE, mirroring the Annex `inconc` guard).
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_022
- **Source**: Table 100, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`; random invalid `runID`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters after TT_EVSE_match_session timer has expired. Furthermore an additional CM_SLAC_MATCH.REQ message with an invalid 'runID' was sent before timeout was triggered. Test System then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: as _021 with validation precondition.
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmSlacMatch_023
- **Source**: Table 101, §8.3.4 (+ Annex C.1.4, `f_SECC_CMN_TB_VTB_CmSlacMatch_005(v_HAL_61851_Listener)`)
- **Objective**: "Test System executes GoodCase procedure without SLAC validation process, indicates CP State A and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters. Test system then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_AttenuationCharacterization_001`.
- **Stimulus/steps**: 1) Set CP to **State A**. 2) Send a valid `CM_SLAC_MATCH.REQ` (current runID, EV MAC, EVSE MAC). 3) Assert no CNF until `TT_match_response` expires. Rig: `ev.set_cp_state("A")`, `slac_match(run_id=RUN_ID, wait=False)`, then a watched TT_match_response (+0.25 s) window (`expect_silence`, strict catch-all; late CM_ATTEN_CHAR.IND tolerated). `f_SECC_CMN_TB_VTB_CmSlacMatch_005` body not extracted.
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires (SUT aborts on CP-A).
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := none_`.
- **SIL feasibility**: RUN on `EvseSlac` (PIXIT := none_); N/A on `EvseSlacNeo` per Annex B. CP State A, then a fully valid REQ IMMEDIATELY; the TT_match_response (+0.25 s) window is watched with the strict catch-all (late CM_ATTEN_CHAR.IND explicitly tolerated).
- **Status**: IMPLEMENTED (`test_secc_cm_slac_match.py`)

## TC_SECC_CMN_VTB_CmSlacMatch_024
- **Source**: Table 102, §8.3.4 (+ Annex C.1.4, precondition `f_SECC_CMN_PR_CmValidate_001`, `f_SECC_CMN_TB_VTB_CmSlacMatch_005`)
- **Objective**: "Test System executes GoodCase procedure with SLAC validation process, indicates CP State A and sends a CM_SLAC_MATCH.REQ message with the current runID, EV MAC, EVSE MAC and all additional valid parameters. Test system then checks that no CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmValidate_001` (with CM_VALIDATE).
- **Stimulus/steps**: as _023 with validation precondition.
- **Expected**: no `CM_SLAC_MATCH.CNF` until `TT_match_response` expires.
- **Config/PICS/PIXIT**: `CF_05_001`; PICS: (none); `PIXIT_SECC_CMN_CmValidate := cmValidate`.
- **SIL feasibility**: RUN on `EvseSlacNeo` (PIXIT := cmValidate, real CM_VALIDATE precondition/exchange); N/A on `EvseSlac` (PIXIT := none_) per Annex B.
- **Status**: IMPLEMENTED

---

## Implementation status

All 24 CmSlacMatch TCs (`test_secc_cm_slac_match.py`) and all 13 CmValidate TCs
(`test_secc_cm_validate.py`) are implemented and run per the Annex B selection:

- odd/`none_` CmSlacMatch TCs and CmValidate_010 run on `EvseSlac`;
- even/`cmValidate` CmSlacMatch TCs and CmValidate_001–009/013 run on `EvseSlacNeo`
  (real BCB-toggle validation, `f_SECC_CMN_PR_CmValidate_001` precondition with
  INCONCLUSIVE mapping);
- CmValidate_011/012 are N/A on both variants
  (`PIXIT_SECC_CMN_ArchitectureValidationNotRequired := false` on both).

The malformed-field overrides (`application_type`, `security_type`, `mvf_length`, `pev_id`,
`pev_mac`, `evse_id`, `evse_mac`, `run_id`), the CP-state setter and the random-runID
INCONCLUSIVE guard are all in place; negative windows are actively watched with the Annex E
catch-all semantics (`expect_silence`: any A.9-set frame fails, with the functions' explicit
tolerated branches — late CM_ATTEN_CHAR.IND — honoured).
