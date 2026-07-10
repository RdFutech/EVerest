# ISO 15118-5 SECC test-case catalog — CmSlacParm (§8.3.1) & AttenuationCharacterization (§8.3.2)

Extracted from *SIST EN ISO 15118-5:2019* (`sist-en-iso-15118-5-2019.pdf`).
Description tables live in §8.3 (printed pp.62-79); the formal TTCN-3-style
specifications are in Annex C.1.1 (CmSlacParm) and C.1.2
(AttenuationCharacterization), printed pp.186-197.

Notes that apply throughout:

- Every TC runs `on SECC_Tester system SystemSECC` with Config Id `CF_05_001`.
- Every TC wraps its body with pre-condition
  `f_SECC_CMN_PR_InitConfiguration_SLAC_001(v_HAL_61851_Listener, system)` and
  post-conditions `f_SECC_CMN_PO_InitialState_001` +
  `f_SECC_CMN_PO_ShutdownConfiguration_SLAC_001` (function bodies not extracted;
  they map to enable/disable of the EV BSP and reset of the SLAC stack — the rig
  does this in `plug_in`/`unplug`).
- The `f_SECC_..._TB_VTB_...` "expected behavior" functions named in the
  description tables are the actual checkers. Their bodies live in the
  `TestBehavior_SECC_*` modules, which were **not** in the extracted Annex pages;
  where a TB body is not extracted this is stated explicitly. The Annex C bodies
  *do* give the concrete variable/template values passed into them, which are
  captured below.
- Timer values (harness `Defs`, cross-checked against -3): `TT_match_response =
  200 ms`, `TT_match_sequence = 400 ms`, `TT_EV_atten_results = 1200 ms`,
  `TT_EVSE_match_MNBC = 600 ms`, `TT_EVSE_match_session = 10000 ms`,
  `TT_EVSE_SLAC_init = 40000 ms`, `TT_match_join = 12000 ms`, `T_step_EF =
  4000 ms`; counters `C_EV_START_ATTEN_CHAR_INDS = 3`, `C_EV_match_retry = 2`,
  `num_sounds = 10`, attenuation-group list length `= 58`.
- Rig recap (for SIL feasibility): scripted python EV on a virtual PLC wire with
  full field-level control of every SLAC message (`slac_parm`,
  `start_atten_char`, `mnbc_sound`, `atten_char_rsp`, `slac_match`, `set_key`,
  all accept arbitrary `**overrides`); CP states settable A-E + diode fault;
  deterministic `profile_db` (default 25 dB) `CM_ATTEN_PROFILE.IND` injection per
  sound; virtual modem answers `CM_SET_KEY`/OP_ATTR/LINK_STATUS and simulates
  link-up on NMK match; SECC slac state (UNMATCHED/MATCHING/MATCHED) and
  `dlink_ready` observable; timers measurable to ~ms.

---

# §8.3.1 — SECC test cases for CmSlacParm

## §8.3.1.1 Common test cases

## TC_SECC_CMN_VTB_CmSlacParm_001
- **Source**: Table 33, §8.3.1.1 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure, indicates the initial CP State B transition independant of duty cycle. Test System then sends a CM_SLAC_PARM.REQ message with a valid runID and all additional valid parameters and waits for the CM_SLAC_PARM.CNF message. Test System then checks that a CM_SLAC_PARM.CNF message with the current runID, EV MAC and all additional valid parameters is sent by the SUT."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — enable EV BSP and apply CP State B, wait until the SECC applies ~5 % PWM and enters SLAC MATCHING (practically: `plug_in(cp_state="B")`).
- **Stimulus/steps**: 1) Plug in, CP State B (independent of duty cycle). 2) Send `CM_SLAC_PARM.REQ` with a valid `run_id` and all valid fields (`application_type=0`, `security_type=0`). 3) Wait for `CM_SLAC_PARM.CNF`. Annex body: `f_SECC_CMN_TB_VTB_CmSlacParm_001(fail)` (TB body not extracted).
- **Expected**: `CM_SLAC_PARM.CNF` with the current `run_id`, `forwarding_sta = EV MAC`, `application_type=COMMON`, `security_type=COMMON`, `m_sound_target = broadcast`, `num_sounds=10`, valid `timeout`/`resp_type`, within `TT_match_response`; SECC enters MATCHING.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT selection — none.
- **SIL feasibility**: FEASIBLE — implemented and passing.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmSlacParm_002
- **Source**: Table 34, §8.3.1.1 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure, indicates the initial CP State C transition independant of duty cycle. Test System then sends a CM_SLAC_PARM.REQ message with a valid parameters and waits for the CM_SLAC_PARM.CNF message. Test System then checks that a CM_SLAC_PARM.CNF message with the current runID, EV MAC and all additional valid parameters is sent by the SUT."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` with Annex `vc_state := C` — plug in and step to CP State C before sending the REQ (`plug_in(cp_state="C")`).
- **Stimulus/steps**: 1) Plug in, transition to CP State C. 2) Send valid `CM_SLAC_PARM.REQ`. 3) Wait for CNF. Annex body: `f_SECC_CMN_TB_VTB_CmSlacParm_001(fail)`.
- **Expected**: same field checks as _001; `CM_SLAC_PARM.CNF` with current `run_id`, EV MAC, all valid params within `TT_match_response`.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — implemented.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmSlacParm_003
- **Source**: Table 35, §8.3.1.1 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure, indicates the initial CP State D transition independant of duty cycle. Test System then sends a CM_SLAC_PARM.REQ message with a valid runID and all additional valid parameters and waits for the CM_SLAC_PARM.CNF message. Test System then checks that a CM_SLAC_PARM.CNF message with the current runID, EV MAC and all additional valid parameters is sent by the SUT."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` with Annex `vc_state := D` — plug in and step to CP State D (`plug_in(cp_state="D")`).
- **Stimulus/steps**: 1) Plug in, transition to CP State D. 2) Send valid `CM_SLAC_PARM.REQ`. 3) Wait for CNF. Annex body: `f_SECC_CMN_TB_VTB_CmSlacParm_001(fail)`.
- **Expected**: same field checks as _001 within `TT_match_response`.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — implemented.
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_CmSlacParm_004
- **Source**: Table 36, §8.3.1.1 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure and indicates the initial CP State B transition. Test System then waits until the TT_EVSE_SLAC_init timer (maximum value) has expired before sending the CM_SLAC_PARM.REQ message with a valid runID and all additional valid parameters. Test System then checks that no CM_SLAC_PARM.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — CP State B.
- **Stimulus/steps**: 1) Plug in, CP State B. 2) Wait until `TT_EVSE_SLAC_init` (max value, 40000 ms) has expired. 3) Send a valid `CM_SLAC_PARM.REQ`. Annex body: `f_SECC_CMN_TB_VTB_CmSlacParm_002(v_HAL_61851_Listener, omit, false)` — the `omit` (no invalid header override) + `false` argument distinguishes this from the invalid-header variants _005/_006 (TB body not extracted).
- **Expected**: NO `CM_SLAC_PARM.CNF` from the SUT until `TT_match_response` has expired (i.e. SECC has abandoned SLAC after slac-init timeout and does not answer).
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `plug_in(B)`, `asyncio.sleep(40 s+)`, `slac_parm(wait=False)`, then `expect_none(CM_SLAC_PARM.CNF, TT_match_response+margin)`. Only cost is the 40 s dwell; assumes the SUT actually enforces a `TT_EVSE_SLAC_init` abandonment.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmSlacParm_005
- **Source**: Table 37, §8.3.1.1 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure and indicates the initial CP State B transition. Test System then waits until the TT_EVSE_SLAC_init timer (maximum value) has expired before sending the CM_SLAC_PARM.REQ message with a valid runID and all additional valid parameters. Furthermore an additional CM_SLAC_PARM.REQ message with an invalid 'applicationType' equals to 'FF'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_PARM.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — CP State B.
- **Stimulus/steps**: 1) Plug in, CP State B. 2) Wait for `TT_EVSE_SLAC_init` (max, 40000 ms) to expire. 3) Send a valid `CM_SLAC_PARM.REQ`. 4) Send an additional `CM_SLAC_PARM.REQ` with **invalid `applicationType = 0xFF`** before the timeout is triggered. Annex body: `f_SECC_CMN_TB_VTB_CmSlacParm_002(v_HAL_61851_Listener, m_CMN_CMN_SlacPayloadHeaderInvalid_001(), true)` — `SlacPayloadHeaderInvalid_001` = header with `applicationType = 0xFF`.
- **Expected**: NO `CM_SLAC_PARM.CNF` until `TT_match_response` has expired.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `slac_parm(application_type=0xFF)` override drives the invalid header; same 40 s dwell + `expect_none` pattern as _004.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmSlacParm_006
- **Source**: Table 38, §8.3.1.1 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure and indicates the initial CP State B transition. Test System then waits until the TT_EVSE_SLAC_init timer (maximum value) has expired before sending the CM_SLAC_PARM.REQ message with a valid runID and all additional valid parameters. Furthermore an additional CM_SLAC_PARM.REQ message with an invalid 'securityType' equals to 'FF'H was sent before timeout was triggered. Test System then checks that no CM_SLAC_PARM.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — CP State B.
- **Stimulus/steps**: as _005 but the additional `CM_SLAC_PARM.REQ` carries **invalid `securityType = 0xFF`**. Annex body: `f_SECC_CMN_TB_VTB_CmSlacParm_002(v_HAL_61851_Listener, m_CMN_CMN_SlacPayloadHeaderInvalid_002(), true)` — `SlacPayloadHeaderInvalid_002` = header with `securityType = 0xFF`.
- **Expected**: NO `CM_SLAC_PARM.CNF` until `TT_match_response` has expired.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `slac_parm(security_type=0xFF)` override; same pattern as _004/_005.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmSlacParm_007
- **Source**: Table 39, §8.3.1.1 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure, indicates the initial CP State B transition, CP State A again and sends a CM_SLAC_PARM.REQ message with a valid runID and all additional valid parameters. Test System then checks that no CM_SLAC_PARM.CNF message is sent by the SUT until the TT_match_response timer has expired."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — CP State B.
- **Stimulus/steps**: 1) Plug in, CP State B. 2) Go back to **CP State A** (disconnect). 3) Send a valid `CM_SLAC_PARM.REQ`. Annex body: `f_SECC_CMN_TB_VTB_CmSlacParm_003(v_HAL_61851_Listener)` (TB body not extracted).
- **Expected**: NO `CM_SLAC_PARM.CNF` until `TT_match_response` has expired (session torn down by CP A).
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `plug_in(B)`, `set_cp_state("A")`, `slac_parm(wait=False)`, `expect_none`. CP A is a supported state.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmSlacParm_008
- **Source**: Table 40, §8.3.1.1 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure and stays for 'par_SECC_waitForPlugin' in CP State A (SUT goes to sleep after time period in CP State A). After 'par_SECC_waitForPlugin' Test System indicates the initial CP State B transition, sends CM_SLAC_PARM.REQ messages with a valid runID and all additional valid parameters and waits for the CM_SLAC_PARM.CNF message as long as 'par_T_conn_max_comm' is running. Test System then checks that a CM_SLAC_PARM.CNF message with the current runID, EV MAC and all additional valid parameters is sent by the SUT after wakeup by plug-in."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` with Annex `vc_sleepAfterPlugOut := true` — begin in CP State A, let the SUT sleep.
- **Stimulus/steps**: 1) Stay in CP State A for `par_SECC_waitForPlugin` (SUT sleeps). 2) Indicate CP State B transition (plug-in wakeup). 3) Send `CM_SLAC_PARM.REQ` (valid) while `par_T_conn_max_comm` runs. 4) Wait for CNF. Annex body: `f_SECC_CMN_TB_VTB_CmSlacParm_004()` (TB body not extracted).
- **Expected**: `CM_SLAC_PARM.CNF` with current `run_id`, EV MAC and valid params sent after wakeup-by-plug-in.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none. Uses PIXIT-like params `par_SECC_waitForPlugin`, `par_T_conn_max_comm`.
- **SIL feasibility**: NEEDS-sleep/wake-support — requires the SUT to implement `par_SECC_waitForPlugin` sleep-in-CP-A and wake-on-plug-in behaviour, and a way to observe that it slept then answered. Rig can hold CP A and re-plug, but sleep/wake is not an existing primitive.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmSlacParm_009
- **Source**: Table 41, §8.3.1.1 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure and stays for 'par_SECC_waitForPlugin' in CP State A (SUT goes to sleep after time period in CP State A). After 'par_SECC_waitForPlugin' Test System indicates the initial CP State B transition and waits for a 5 % duty cycle as long as 'par_T_conn_max_comm' is running. After duty cycle detection Test System sends one CM_SLAC_PARM.REQ message with a valid runID and all additional valid parameters and waits for the CM_SLAC_PARM.CNF message. Test System then checks that a CM_SLAC_PARM.CNF message with the current runID, EV MAC and all additional valid parameters is sent by the SUT after wakeup by plug-in."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` with Annex `vc_sleepAfterPlugOut := true`.
- **Stimulus/steps**: as _008 but after wakeup the TS **waits for a 5 % duty cycle** (within `par_T_conn_max_comm`) before sending a single valid `CM_SLAC_PARM.REQ`. Annex body: `f_SECC_CMN_TB_VTB_CmSlacParm_005(v_HAL_61851_Listener)` (TB body not extracted).
- **Expected**: `CM_SLAC_PARM.CNF` with current `run_id`, EV MAC and valid params after wakeup-by-plug-in.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none. Params `par_SECC_waitForPlugin`, `par_T_conn_max_comm`.
- **SIL feasibility**: NEEDS-sleep/wake-support + duty-cycle-detection — combines _008's sleep/wake gap with an explicit "wait for 5 % duty" gate that the rig does not currently expose as a wait primitive (it only samples duty in `plug_in`).
- **Status**: TODO

## §8.3.1.2 AC specific test cases

## TC_SECC_AC_VTB_CmSlacParm_001
- **Source**: Table 42, §8.3.1.2 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure, indicates the initial CP State B, waits for 5 % duty cycle and executes successful EIM process. Test System then checks that a nominal duty cycle can be detected after SUT changes CP State to E or F for T_step_EF. Furthermore a successful SLAC matching process shall be performed afterwards."
- **Precondition**: `f_SECC_CMN_PR_StateB_001`, with Annex `vc_activateNominal := false`, `vc_testCaseSpecific := true`.
- **Stimulus/steps**: 1) Plug in, CP State B. 2) Wait for 5 % duty cycle. 3) Execute a successful EIM process (identification after plug-in). 4) Observe SUT toggling CP State to **E or F for `T_step_EF` (4000 ms)** and returning a **nominal duty cycle**. 5) Run the full GoodCase SLAC chain. Annex body chains: `f_SECC_AC_TB_VTB_CmSlacParm_001` -> `CmSlacParm_001` -> `AttenuationCharacterization_001` -> (if `PIXIT_SECC_CMN_CmValidate == cmValidate`) `CmValidate_001` -> `CmSlacMatch_001` -> start `tc_TT_match_join(par_TT_match_join)` + `CmSetKey_001` -> `PLCLinkStatus_001` (TB bodies not extracted).
- **Expected**: nominal duty cycle detected after CP E/F for `T_step_EF`; then a complete successful SLAC (PARM/AttenChar/[Validate]/Match/SetKey/link-up).
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS `PICS_CMN_CMN_ChargingMode := aC`, `PICS_CMN_CMN_IdentificationMode := eIM`, `PICS_SECC_CMN_EIMDone := afterPlugin`; PIXIT `PIXIT_SECC_AC_InitialDutyCyle := dc5`.
- **SIL feasibility**: NEEDS-CP-E/F-observation + nominal-duty-detection + EIM-hook — the checker verifies the *SUT* drives CP to E/F for `T_step_EF` and then a nominal PWM (AC HLC restart); rig can set its own CP but has no primitive to observe the SUT's CP E/F transition, nominal-duty detection, or drive an AC EIM authorization. Also this config is DC in the repo (`config-test-conformance-dc.yaml`); an AC HLC config is required.
- **Status**: TODO

## TC_SECC_AC_VTB_CmSlacParm_002
- **Source**: Table 43, §8.3.1.2 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure, indicates the initial CP State B transition and waits for 5 % duty cycle fallback if the TT_EVSE_SLAC_init timer has expired and no CM_SLAC_PARM.REQ messages was sent before. Test System then counts the number of fallback sequences. Test System then checks that a 5 % duty cycle can be detected after SUT changes CP State to E or F for T_step_EF and whether this sequence is limited to 2 retries by the SUT. When the repetition limit is reached, the Test System checks if the SUT is initiating a oscillator shutdown."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` with Annex `vc_activateNominal := false`.
- **Stimulus/steps**: 1) Plug in, CP State B. 2) Send NO `CM_SLAC_PARM.REQ`; let `TT_EVSE_SLAC_init` expire. 3) Count 5 %-duty fallback sequences the SUT emits, each preceded by CP E/F for `T_step_EF`. 4) Confirm the fallback is limited to **2 retries** and that after the limit the SUT performs an **oscillator shutdown**. Annex body: `f_SECC_AC_TB_VTB_CmSlacParm_002(v_HAL_61851_Listener)` (TB body not extracted).
- **Expected**: 5 % duty detected after each CP E/F/`T_step_EF`; number of fallback sequences `= 2`; oscillator shutdown after the limit.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS `PICS_CMN_CMN_ChargingMode := aC`, `PICS_CMN_CMN_IdentificationMode := eIM`; PIXIT `PIXIT_SECC_AC_InitialDutyCyle := dc5`.
- **SIL feasibility**: NEEDS-CP-E/F-observation + fallback-sequence-counting + oscillator-shutdown-detection — none of these SUT-side AC fallback observables exist in the rig, and requires an AC HLC config.
- **Status**: TODO

## TC_SECC_AC_VTB_CmSlacParm_003
- **Source**: Table 44, §8.3.1.2 (+ Annex C.1.1)
- **Objective**: "Test System executes GoodCase procedure, indicates the initial CP State B waits for 100 % duty cycle and executes successful EIM process. Test System then checks that a nominal duty cycle can be detected after SUT changes CP State to E or F for T_step_EF. Furthermore a successful SLAC matching process shall be performed afterwards."
- **Precondition**: `f_SECC_CMN_PR_StateB_001` with Annex `vc_testCaseSpecific := true`.
- **Stimulus/steps**: as AC_001 but the initial duty cycle is **100 %** (not 5 %). Annex body chains: `f_SECC_AC_TB_VTB_CmSlacParm_001` -> `CmSlacParm_001` -> `AttenuationCharacterization_001` -> [`CmValidate_001` if PIXIT] -> `CmSlacMatch_001` -> `tc_TT_match_join(par_TT_match_join)` + `CmSetKey_001` -> `PLCLinkStatus_001`.
- **Expected**: nominal duty cycle detected after CP E/F for `T_step_EF`; full successful SLAC afterwards.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS `PICS_CMN_CMN_ChargingMode := aC`, `PICS_CMN_CMN_IdentificationMode := eIM`, `PICS_SECC_CMN_EIMDone := afterPlugin`; PIXIT `PIXIT_SECC_AC_InitialDutyCyle := dc100`.
- **SIL feasibility**: NEEDS-CP-E/F-observation + nominal-duty-detection + EIM-hook (100 % initial duty) + AC HLC config — same gaps as AC_001.
- **Status**: TODO

## TC_SECC_AC_VTB_CmSlacParm_004
- **Source**: Table 45, §8.3.1.2 (+ Annex C.1.1)
- **Objective**: "Test System executes successful EIM process before plug-in, the GoodCase procedure and indicates the initial CP State B. Test System then checks that a nominal duty cycle can be detected. Furthermore a successful SLAC matching process shall be performed afterwards."
- **Precondition**: `f_SECC_CMN_PR_SetProximityPilot_001` with Annex `vc_testCaseSpecific := true` — set the proximity pilot / EIM authorization **before** plug-in (function body not extracted; distinct from `StateB_001`).
- **Stimulus/steps**: 1) Execute successful **EIM before plug-in** (`PICS_SECC_CMN_EIMDone := beforePlugin`). 2) Plug in, CP State B. 3) Confirm a nominal duty cycle is detected (no E/F step needed here). 4) Run the full GoodCase SLAC chain. Annex body chains: `f_SECC_AC_TB_VTB_CmSlacParm_003` -> `CmSlacParm_001` -> `AttenuationCharacterization_001` -> [`CmValidate_001` if PIXIT] -> `CmSlacMatch_001` -> `tc_TT_match_join(par_TT_match_join)` + `CmSetKey_001` -> `PLCLinkStatus_001`.
- **Expected**: nominal duty cycle detected; full successful SLAC afterwards.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS `PICS_CMN_CMN_ChargingMode := aC`, `PICS_CMN_CMN_IdentificationMode := eIM`, `PICS_SECC_CMN_EIMDone := beforePlugin`; PIXIT — none listed.
- **SIL feasibility**: NEEDS-EIM-before-plugin-hook + nominal-duty-detection + AC HLC config — requires driving authorization before plug-in and observing SUT nominal-duty detection; not exposed by the rig today.
- **Status**: TODO

---

# §8.3.2 — SECC test cases for AttenuationCharacterization

Common preconditions in this group:
`f_SECC_CMN_PR_CmSlacParm_001` = plug in (State B) and complete the
`CM_SLAC_PARM.REQ`/`.CNF` exchange, leaving the SECC ready to receive sounding
(rig: `good_case(up_to="slac_parm")`). Recurring templates from Annex C.1.2:
`m_CMN_CMN_SlacPayloadHeader_001()` = valid header; `..._Invalid_001()` =
`applicationType=0xFF`; `..._Invalid_002()` = `securityType=0xFF`;
`md_CMN_CMN_Acvarfield_001(mac, runID)` = valid `CM_ATTEN_CHAR.RSP` var-field;
`md_CMN_CMN_Acvarfield_002(sourceAddress, runID, sourceID, respID, result)` =
parametrized `CM_ATTEN_CHAR.RSP`; `md_CMN_CMN_CmStartAttenCharInd_001(header,
numSounds, timeOut, respType, forwardingSta, runID)` = parametrized
`CM_START_ATTEN_CHAR.IND`; `f_randomHexStringGen(16)` = random runID.

## TC_SECC_CMN_VTB_AttenuationCharacterization_001
- **Source**: Table 46, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then waits for the CM_ATTEN_CHAR.IND message. Test System then checks that a CM_ATTEN_CHAR.IND message with the current runID, EV MAC, 58 attenuation entries and all additional valid parameters is sent by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001` — CP State B + completed CM_SLAC_PARM exchange.
- **Stimulus/steps**: 1) Good case up to slac_parm. 2) Send **3** `CM_START_ATTEN_CHAR.IND` (current runID, valid). 3) Send **10** `CM_MNBC_SOUND.IND` with a **decrementing `remaining_sound_count`** (9..0); inject a deterministic 25 dB `CM_ATTEN_PROFILE.IND` per sound. 4) Wait for `CM_ATTEN_CHAR.IND`. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_001(fail)`.
- **Expected**: `CM_ATTEN_CHAR.IND` with current `run_id`, `source_address = EV MAC`, `num_sounds=10`, `num_groups=58`, **58** attenuation entries (all = 25 dB in the sim), within `TT_EV_atten_results`.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — implemented (`ev.sounding(...)`).
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_AttenuationCharacterization_002
- **Source**: Table 47, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure and sends a new CM_SLAC_PARM.REQ message with a new runID and all additional valid parameters after receiving a valid CM_ATTEN_CHAR.IND message with the current runID, 58 attenuation entries, EV MAC and all additional valid parameters. Test System then waits for the confirmation of a new SLAC process, receiving a CM_SLAC_PARM.CNF message because it shall be considered as a new retry by the EV. Test System then checks that a CM_SLAC_PARM.CNF message with current runID, EV MAC and all additional valid parameters is sent by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: 1) Good case up to slac_parm. 2) Full sounding, receive valid `CM_ATTEN_CHAR.IND` (58 entries). 3) Send a **new `CM_SLAC_PARM.REQ` with a NEW runID** (a fresh SLAC retry). 4) Wait for `CM_SLAC_PARM.CNF`. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_002()`.
- **Expected**: `CM_SLAC_PARM.CNF` with the **new** current `run_id`, EV MAC and valid params — SUT treats the new PARM.REQ as a new retry and restarts SLAC.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `good_case(up_to="atten_char")` (or sounding), then `slac_parm(run_id=<new>)` and assert a CNF with the new runID. Verifies SECC accepts a mid-session PARM restart.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_003
- **Source**: Table 48, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 9 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then waits for the CM_ATTEN_CHAR.IND message. Test System then checks that a CM_ATTEN_CHAR.IND message with the current runID, EV MAC, 58 attenuation entries and all additional valid parameters is sent by the SUT if the anticipated number of CM_ATTEN_PROFILE.IND messages is not achieved (n := 9 soundings)."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: 1) Good case up to slac_parm. 2) Send **3** `CM_START_ATTEN_CHAR.IND` (announcing 10 sounds). 3) Send only **9** `CM_MNBC_SOUND.IND` (decrementing counter) — one short of the announced count (`n := 9`). 4) Wait for `CM_ATTEN_CHAR.IND`. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_003(1)`.
- **Expected**: `CM_ATTEN_CHAR.IND` with current `run_id`, EV MAC, **58** attenuation entries still sent by the SUT even though the anticipated 10th sound never arrived (SECC falls back after `TT_EVSE_match_MNBC = 600 ms`).
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `sounding(n_sounds=9)` (rig parametrizes the sound count) and assert an `CM_ATTEN_CHAR.IND` still arrives with 58 groups.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_004
- **Source**: Table 49, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then counts the number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC, 58 attenuation entries and all additional valid parameter without sending a CM_ATTEN_CHAR.RSP message until the TT_match_response timer has expired. Test System then checks the repetition of CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: 1) Good case up to slac_parm. 2) Full sounding (3 START + 10 SOUND). 3) Receive the first `CM_ATTEN_CHAR.IND` but do **NOT** send `CM_ATTEN_CHAR.RSP`. 4) Count retransmissions, each firing after `TT_match_response` (200 ms). Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_004()`.
- **Expected**: `CM_ATTEN_CHAR.IND` retransmission limited to **2 retries** (`C_EV_match_retry = 2`); each IND carries current runID/EV MAC/58 entries.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — implemented (counts INDs without sending RSP).
- **Status**: IMPLEMENTED

## TC_SECC_CMN_VTB_AttenuationCharacterization_005
- **Source**: Table 50, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then counts the number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC, 58 attenuation entries and all additional valid parameters after sending an invalid 'applicationType' equals to 'FF'H in CM_ATTEN_CHAR.RSP after each CM_ATTEN_CHAR.IND message. Test System then checks the repetition of CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: 1) Good case up to slac_parm + full sounding. 2) After **each** `CM_ATTEN_CHAR.IND`, send a `CM_ATTEN_CHAR.RSP` with **invalid `applicationType = 0xFF`**. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_005(m_CMN_CMN_SlacPayloadHeaderInvalid_001(), md_CMN_CMN_Acvarfield_001(par_testSystem_mac, vc_RunID))` — invalid header (appType 0xFF) + valid var-field.
- **Expected**: SUT ignores the bad RSP and keeps retransmitting `CM_ATTEN_CHAR.IND`; repetition limited to **2 retries** (`C_EV_match_retry = 2`).
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `atten_char_rsp(application_type=0xFF)` override after each IND, then count INDs (as in _004).
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_006
- **Source**: Table 51, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then counts the number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC, 58 attenuation entries and all additional valid parameters after sending an invalid 'securityType' equals to 'FF'H in CM_ATTEN_CHAR.RSP after each CM_ATTEN_CHAR.IND message. Test System then checks the repetition of CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _005 but the `CM_ATTEN_CHAR.RSP` carries **invalid `securityType = 0xFF`**. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_005(m_CMN_CMN_SlacPayloadHeaderInvalid_002(), md_CMN_CMN_Acvarfield_001(par_testSystem_mac, vc_RunID))`.
- **Expected**: `CM_ATTEN_CHAR.IND` repetition limited to **2 retries**.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `atten_char_rsp(security_type=0xFF)` override + count INDs.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_007
- **Source**: Table 52, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then counts the number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC, 58 attenuation entries and all additional valid parameters after sending an invalid 'sourceAddress' equals to '000000000000'H in CM_ATTEN_CHAR.RSP after each CM_ATTEN_CHAR.IND message. Test System then checks the repetition of CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _005 but the `CM_ATTEN_CHAR.RSP` var-field carries **invalid `sourceAddress = 00:00:00:00:00:00`**. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_005(m_CMN_CMN_SlacPayloadHeader_001(), md_CMN_CMN_Acvarfield_002('000000000000'H, vc_RunID, '00…00'H, '00…00'H, '00'H))` (valid header, sourceAddress zeroed).
- **Expected**: `CM_ATTEN_CHAR.IND` repetition limited to **2 retries**.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `atten_char_rsp(source_address=b"\x00"*6)` override + count INDs.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_008
- **Source**: Table 53, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then counts the number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC, 58 attenuation entries and all additional valid parameters after sending an invalid 'runID' in CM_ATTEN_CHAR.RSP after each CM_ATTEN_CHAR.IND message. Test System then checks the repetition of CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _005 but the `CM_ATTEN_CHAR.RSP` carries an **invalid `runID`** = a fresh random 16-hex value (`f_randomHexStringGen(16)`) guaranteed different from `vc_RunID`. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_005(m_CMN_CMN_SlacPayloadHeader_001(), md_CMN_CMN_Acvarfield_002(par_testSystem_mac, v_RunID, '00…00'H, '00…00'H, '00'H))` guarded by `if (v_RunID != vc_RunID)` (else inconclusive).
- **Expected**: `CM_ATTEN_CHAR.IND` repetition limited to **2 retries**.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `atten_char_rsp(run_id=<random != session>)` override + count INDs.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_009
- **Source**: Table 54, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then counts the number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC, 58 attenuation entries and all additional valid parameters after sending an invalid 'sourceID' equals to '00000000000000000000000000000001'H in CM_ATTEN_CHAR.RSP after each CM_ATTEN_CHAR.IND message. Test System then checks the repetition of CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _005 but the `CM_ATTEN_CHAR.RSP` carries **invalid `sourceID = 0x00…01`** (17-byte field ending in 01). Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_005(m_CMN_CMN_SlacPayloadHeader_001(), md_CMN_CMN_Acvarfield_002(par_testSystem_mac, vc_RunID, '00…0001'H, '00…00'H, '00'H))` (3rd arg = sourceID).
- **Expected**: `CM_ATTEN_CHAR.IND` repetition limited to **2 retries**.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `atten_char_rsp` override of the sourceID field + count INDs (confirm the codec exposes this field).
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_010
- **Source**: Table 55, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then counts the number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC, 58 attenuation entries and all additional valid parameters after sending an invalid 'respID' equals to '00000000000000000000000000000001'H in CM_ATTEN_CHAR.RSP after each CM_ATTEN_CHAR.IND message. Test System then checks the repetition of CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _005 but the `CM_ATTEN_CHAR.RSP` carries **invalid `respID = 0x00…01`**. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_005(m_CMN_CMN_SlacPayloadHeader_001(), md_CMN_CMN_Acvarfield_002(par_testSystem_mac, vc_RunID, '00…00'H, '00…0001'H, '00'H))` (4th arg = respID).
- **Expected**: `CM_ATTEN_CHAR.IND` repetition limited to **2 retries**.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `atten_char_rsp` override of the respID field + count INDs (confirm codec field).
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_011
- **Source**: Table 56, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then counts the number of CM_ATTEN_CHAR.IND repetitions including the current runID, EV MAC, 58 attenuation entries and all additional valid parameters after sending an invalid 'result' equals to 'FF'H in CM_ATTEN_CHAR.RSP after each CM_ATTEN_CHAR.IND message. Test System then checks the repetition of CM_ATTEN_CHAR.IND messages and whether it is limited to 2 retries by the SUT."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _005 but the `CM_ATTEN_CHAR.RSP` carries **invalid `result = 0xFF`** (valid = 0x00). Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_005(m_CMN_CMN_SlacPayloadHeader_001(), md_CMN_CMN_Acvarfield_002(par_testSystem_mac, vc_RunID, '00…00'H, '00…00'H, 'FF'H))` (5th arg = result).
- **Expected**: `CM_ATTEN_CHAR.IND` repetition limited to **2 retries**.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `atten_char_rsp(result=0xFF)` override + count INDs.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_012
- **Source**: Table 57, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters after the TT_match_sequence timer has expired. Test System then checks that no CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_match_sequence timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: 1) Good case up to slac_parm. 2) Let the `TT_match_sequence` timer (400 ms) expire. 3) THEN send 3 `CM_START_ATTEN_CHAR.IND` + 10 `CM_MNBC_SOUND.IND` (decrementing). Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_006()`.
- **Expected**: NO `CM_ATTEN_CHAR.IND` from the SUT (the sounding arrived after `TT_match_sequence` expired, so the SECC ignores it).
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — after slac_parm, `asyncio.sleep(TT_match_sequence + margin)`, then run sounding without waiting and `expect_none(CM_ATTEN_CHAR.IND)`. Needs deterministic control over the START-after-timeout gap.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_013
- **Source**: Table 58, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends an invalid 'applicationType' equals to 'FF'H in the 3 CM_START_ATTEN_CHAR.IND messages and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameter. Test System then checks that no CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: 1) Good case up to slac_parm. 2) Send the 3 `CM_START_ATTEN_CHAR.IND` with **invalid `applicationType = 0xFF`**, then 10 valid `CM_MNBC_SOUND.IND`. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_007(md_CMN_CMN_CmStartAttenCharInd_001(m_CMN_CMN_SlacPayloadHeaderInvalid_001(), vc_Num_sounds, vc_Time_out, '01'H, par_testSystem_mac, vc_RunID))`.
- **Expected**: NO `CM_ATTEN_CHAR.IND` until `TT_EV_atten_results` (1200 ms) has expired.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `start_atten_char(application_type=0xFF)` for all 3, valid sounds, then `expect_none(CM_ATTEN_CHAR.IND, TT_EV_atten_results+margin)`.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_014
- **Source**: Table 59, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends an invalid 'securityType' equals to 'FF'H in the 3 CM_START_ATTEN_CHAR.IND messages and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameter. Test System then checks that no CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _013 but the 3 `CM_START_ATTEN_CHAR.IND` carry **invalid `securityType = 0xFF`**. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_007(md_CMN_CMN_CmStartAttenCharInd_001(m_CMN_CMN_SlacPayloadHeaderInvalid_002(), vc_Num_sounds, vc_Time_out, '01'H, par_testSystem_mac, vc_RunID))`.
- **Expected**: NO `CM_ATTEN_CHAR.IND` until `TT_EV_atten_results` has expired.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `start_atten_char(security_type=0xFF)` for all 3 + `expect_none`.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_015
- **Source**: Table 60, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends an invalid 'numSounds' equals to '00'H in the 3 CM_START_ATTEN_CHAR.IND messages and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameter. Test System then checks that no CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _013 but the 3 `CM_START_ATTEN_CHAR.IND` carry **invalid `numSounds = 0x00`** (valid header). Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_007(md_CMN_CMN_CmStartAttenCharInd_001(m_CMN_CMN_SlacPayloadHeader_001(), '00'H, vc_Time_out, '01'H, par_testSystem_mac, vc_RunID))`.
- **Expected**: NO `CM_ATTEN_CHAR.IND` until `TT_EV_atten_results` has expired.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `start_atten_char(num_sounds=0)` + `expect_none`.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_016
- **Source**: Table 61, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends an invalid 'timeOut' equals to '00'H in the 3 CM_START_ATTEN_CHAR.IND messages and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameter. Test System then checks that no CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _013 but the 3 `CM_START_ATTEN_CHAR.IND` carry **invalid `timeOut = 0x00`**. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_007(md_CMN_CMN_CmStartAttenCharInd_001(m_CMN_CMN_SlacPayloadHeader_001(), vc_Num_sounds, '00'H, '01'H, par_testSystem_mac, vc_RunID))`.
- **Expected**: NO `CM_ATTEN_CHAR.IND` until `TT_EV_atten_results` has expired.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `start_atten_char(timeout=0)` + `expect_none`.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_017
- **Source**: Table 62, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends an invalid 'respType' equals to '00'H in the 3 CM_START_ATTEN_CHAR.IND messages and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameter. Test System then checks that no CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _013 but the 3 `CM_START_ATTEN_CHAR.IND` carry **invalid `respType = 0x00`** (valid = 0x01). Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_007(md_CMN_CMN_CmStartAttenCharInd_001(m_CMN_CMN_SlacPayloadHeader_001(), vc_Num_sounds, vc_Time_out, '00'H, par_testSystem_mac, vc_RunID))`.
- **Expected**: NO `CM_ATTEN_CHAR.IND` until `TT_EV_atten_results` has expired.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `start_atten_char(resp_type=0)` + `expect_none`.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_018
- **Source**: Table 63, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends an invalid 'runID' in the 3 CM_START_ATTEN_CHAR.IND messages and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters. Test System then checks that no CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: as _013 but the 3 `CM_START_ATTEN_CHAR.IND` carry an **invalid `runID`** = random `f_randomHexStringGen(16)` (differs from session runID), while the 10 SOUND.IND keep the current runID. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_007(md_CMN_CMN_CmStartAttenCharInd_001(m_CMN_CMN_SlacPayloadHeader_001(), vc_Num_sounds, vc_Time_out, '01'H, par_testSystem_mac, v_RunID))` guarded by `if (v_RunID != vc_RunID)`.
- **Expected**: NO `CM_ATTEN_CHAR.IND` until `TT_EV_atten_results` has expired.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — `start_atten_char(run_id=<random>)` for the 3 STARTs, SOUNDs with the session runID, then `expect_none`.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_019
- **Source**: Table 64, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, indicates CP State A and sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters. Test System then checks that no CM_ATTEN_CHAR.IND message is sent by the SUT until the TT_EV_atten_results timer has expired."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: 1) Good case up to slac_parm. 2) Indicate **CP State A** (disconnect). 3) Send 3 valid `CM_START_ATTEN_CHAR.IND` + 10 `CM_MNBC_SOUND.IND`. Annex body: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_008(v_HAL_61851_Listener)`.
- **Expected**: NO `CM_ATTEN_CHAR.IND` until `TT_EV_atten_results` has expired (session torn down by CP A).
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none.
- **SIL feasibility**: FEASIBLE — after slac_parm `set_cp_state("A")`, run sounding without waiting, `expect_none`. CP A is supported.
- **Status**: TODO

## TC_SECC_CMN_VTB_AttenuationCharacterization_020
- **Source**: Table 65, §8.3.2 (+ Annex C.1.2)
- **Objective**: "Test System executes GoodCase procedure, sends 3 CM_START_ATTEN_CHAR.IND messages with the current runID and all additional valid parameters and 10 CM_MNBC_SOUND.IND messages with the current runID, a decrementing counter and all additional valid parameters, so that the SUT can measure the individual attenuation values. Test System then waits for the CM_ATTEN_CHAR.IND message. Test System then checks that a CM_ATTEN_CHAR.IND message with the current runID, EV MAC, 58 attenuation entries and all additional valid parameters is sent by the SUT. Furthermore Test System executes a plug-out, injects an 10 dB attenuator on the control pilot and repeats the SLAC attenuation process by initiating a plug-in again. Test System then checks that SUT has sent the measured attenuation values by comparing both processes. (The mean of the attenuation values of test run 1 should be 'par_SECC_attenuationDeviation' smaller than the mean of the attenuation values of test run 2)."
- **Precondition**: `f_SECC_CMN_PR_CmSlacParm_001`.
- **Stimulus/steps**: 1) Run 1: full sounding, capture `CM_ATTEN_CHAR.IND` (58 entries), store `v_attenuation_list := vc_attenuation_list`, reset (`f_SECC_CMN_Reset_001`). 2) Plug-out, **inject a 10 dB attenuator on the control pilot**, plug-in again, redo `CM_SLAC_PARM` + sounding (run 2). 3) Compare. Annex body chain: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_001(fail)` -> save list -> `f_SECC_CMN_Reset_001` -> `f_SECC_CMN_TB_VTB_CmSlacParm_001(fail)` -> `f_SECC_CMN_TB_VTB_AttenuationCharacterization_001(fail)` -> `f_SECC_CMN_compareAttenuationValues_001(v_attenuation_list, vc_attenuation_list)`.
- **Expected**: two valid `CM_ATTEN_CHAR.IND` (58 entries each); **mean(run 1) is `par_SECC_attenuationDeviation` smaller than mean(run 2)** — i.e. the SUT's reported attenuation rises by ~10 dB with the attenuator.
- **Config/PICS/PIXIT**: Config `CF_05_001`; PICS/PIXIT — none. Uses PIXIT-like `par_SECC_attenuationDeviation`.
- **SIL feasibility**: NEEDS-two-run-attenuation-compare — injection itself is FEASIBLE (rig `profile_db` is per-sound: run 1 at 25 dB, run 2 at 35 dB to emulate +10 dB attenuator), and replug is supported. Gap is orchestration: two full SLAC runs across an unplug/replug, capturing both `CM_ATTEN_CHAR.IND` lists and asserting mean(run2) - mean(run1) ~= par_SECC_attenuationDeviation. No existing multi-run compare primitive.
- **Status**: TODO

---

# Appendix — ISO 15118-5 Annex B.1.1 "SECC control parts — AC specific control parts"

Condensed from *SIST EN ISO 15118-5:2019* Annex B (normative) "Control part
specification", §B.1.1 (printed pp.167–172). Annex B is the **TTCN-3 control
part**: unlike the §8.3 description tables and the Annex C testcase bodies, it is
the top-level *execution schedule* that says **which SECC test cases run, and
under which PICS/PIXIT conditions**, when the SUT is an AC charger
(`PICS_CMN_CMN_ChargingMode := aC`).

Two AC control modules are defined; each is a `control { ... }` block of guarded
`execute(TC_...())` statements:

- `module AC_SECC_SLAC_Control` — the **good-case / positive** schedule.
- `module AC_SECC_SLAC_Error_Control` — the **error/negative** schedule, split
  into three PICS-gated test groups.

> **Note on scope (important):** B.1.1 as printed is the *control part* — the
> per-TC PICS/PIXIT selection logic reproduced below. It does **not** contain
> the CP duty-cycle / EIM *behavior-function bodies* (`f_SECC_AC_TB_VTB_*`);
> those live in the `TestBehavior_SECC_*` modules, which are **not** in the
> extracted pages (same gap noted for the CMN TB bodies above). What B.1.1
> authoritatively pins is the applicability gating each AC TC must honour, which
> drives the AC SUT profile / PICS record — so it is captured here for the TC
> implementer.

## `AC_SECC_SLAC_Control` (good case)

| Test case(s) | Guard condition (PICS/PIXIT) |
|---|---|
| `CmSlacParm_001`, `_002`, `_003` | unconditional |
| `AC_CmSlacParm_001` | `InitialDutyCyle==dc5 && IdentificationMode==eIM && EIMDone==afterPlugin` |
| `AC_CmSlacParm_003` | `InitialDutyCyle==dc100 && IdentificationMode==eIM && EIMDone==afterPlugin` |
| `AC_CmSlacParm_004` | `IdentificationMode==eIM && EIMDone==beforePlugin` |
| `CmSlacParm_008`, `_009` | unconditional |
| `AttenuationCharacterization_001`, `_002`, `_003`, `_020` | unconditional |
| `CmValidate_001`, `_002` | `CmValidate==cmValidate` |
| `CmValidate_011`, `_012` | `CmValidate==cmValidate && ArchitectureValidationNotRequired` |
| `CmSlacMatch_001`, `_003` | `CmValidate==none_` |
| `CmSlacMatch_002`, `_004` | `CmValidate==cmValidate` |
| `PLCLinkStatus_001` | `not PIXIT_CMN_CMN_CmAmpMap` |
| `PLCLinkStatus_003`, `_004` | unconditional |
| `AC_PLCLinkStatus_001` | `InitialDutyCyle==dc5 && IdentificationMode==eIM && EIMDone==duringSlac` |
| `AC_PLCLinkStatus_002` | `Pause && CombinedTesting && PIXIT_WakeUp > PICS_WakeUp` |
| `AC_PLCLinkStatus_003` | `Pause && CombinedTesting && PIXIT_WakeUp < PICS_WakeUp` |
| `AC_PLCLinkStatus_008` | `not Pause && CombinedTesting` |
| `AC_PLCLinkStatus_009` | `InitialDutyCyle==dc100 && IdentificationMode==eIM && EIMDone==duringSlac` |
| `AC_PLCLinkStatus_010` | `Pause && CombinedTesting && PIXIT_WakeUp > PICS_WakeUp` |
| `AC_PLCLinkStatus_012` | `Pause && CombinedTesting && PICS_WakeUp < par_SECC_T_step_X1 && PIXIT_WakeUp > PICS_WakeUp` |
| `CmAmpMap_001`, `_006` | `InitiateCmAmpMap && PIXIT_CmAmpMap` |
| `CmAmpMap_002`, `_007`, `_008` | `not InitiateCmAmpMap && PIXIT_CmAmpMap` |

## `AC_SECC_SLAC_Error_Control` (negative), gated by three PICS groups

**Test Group 1 — `if (PICS_CMN_CMN_SlacTimeouts)`:**
- `CmSlacParm_004` (unconditional)
- `AC_CmSlacParm_002` — guard `InitialDutyCyle==dc5 && IdentificationMode==eIM`
- `AttenuationCharacterization_005`, `_012`
- `CmValidate_003` (`CmValidate==cmValidate`)
- `CmSlacMatch_005` (`CmValidate==none_`), `CmSlacMatch_006` (`CmValidate==cmValidate`)
- `CmAmpMap_003` (`not InitiateCmAmpMap && PIXIT_CmAmpMap`)

**Test Group 2 — `if (PICS_CMN_CMN_InvalidSlacDataFieldsAndMessages)`:**
- `CmSlacParm_005`, `_006`
- `AttenuationCharacterization_005..011`, `_013..018`
- `CmValidate_004..010` (all `CmValidate==cmValidate`, except `_010` `==none_`)
- `CmSlacMatch` odd `007..021` (`CmValidate==none_`); even `008..022` (`==cmValidate`)
- `CmAmpMap_004` (`not InitiateCmAmpMap && PIXIT_CmAmpMap`), `_005` (`InitiateCmAmpMap && PIXIT_CmAmpMap`)

**Test Group 3 — `if (PICS_CMN_CMN_InvalidStatesAndDutyCycles)`:**
- `CmSlacParm_007`
- `AttenuationCharacterization_019`
- `CmValidate_013` (`CmValidate==cmValidate`)
- `CmSlacMatch_023` (`CmValidate==none_`), `_024` (`==cmValidate`)
- `PLCLinkStatus_002`, `_005` (unconditional)
- `AC_PLCLinkStatus_004` — `Pause && CombinedTesting && PIXIT_WakeUp > PICS_WakeUp`
- `AC_PLCLinkStatus_005` — `InitialDutyCyle==dc5`
- `AC_PLCLinkStatus_006` — `InitialDutyCyle==dc5 && ConnectionLossHandling==optionA && IdentificationMode==eIM && EIMDone==afterPlugin`
- `AC_PLCLinkStatus_007` — `InitialDutyCyle==dc5 && ConnectionLossHandling==optionB && IdentificationMode==eIM && EIMDone==afterPlugin`
- `AC_PLCLinkStatus_011` — `InitialDutyCyle==dc100`

## Takeaways for the AC SUT profile / TC implementer

- The four `AC_CmSlacParm` TCs split on **`PIXIT_SECC_AC_InitialDutyCyle`**
  (`dc5` vs `dc100`) and **`PICS_SECC_CMN_EIMDone`** (`afterPlugin`,
  `beforePlugin`, `duringSlac`). The EVerest AC SUT here declares
  `IdentificationMode := eIM` and, with `ac_hlc_use_5percent: true`, the
  `dc5` initial-duty profile — i.e. `AC_CmSlacParm_001` (afterPlugin) and
  `AC_CmSlacParm_002` (the 5%-fallback / oscillator-shutdown timeout TC) are the
  primary in-profile AC CmSlacParm cases; `_003` needs a `dc100` profile and
  `_004` needs `EIMDone := beforePlugin`.
- `EIMDone := afterPlugin` is satisfied natively by the SUT's DummyTokenProvider
  (it publishes the token on `SessionStarted`, i.e. right after plug-in).
  `beforePlugin` (AC_CmSlacParm_004) and precisely-timed `duringSlac`
  (AC_PLCLinkStatus_001/009) require injecting the authorization at a controlled
  moment, which the current rig does not expose (see the EIM-timing note in the
  harness/report).
- Everything under `Pause`/`CombinedTesting` (AC_PLCLinkStatus_002/003/004/008/
  010/012) additionally needs a full V2G session + SessionStop(Pause) + BCB
  toggle / +12 V monitoring, which is beyond the SLAC-only rig.
