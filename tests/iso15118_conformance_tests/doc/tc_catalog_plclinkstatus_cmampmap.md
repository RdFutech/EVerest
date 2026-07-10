# SECC SLAC TC Catalog — PLCLinkStatus (§8.3.5) + CmAmpMap (§8.3.6)

Source: ISO 15118-5:2018(E) (SIST EN ISO 15118-5:2019), `sist-en-iso-15118-5-2019.pdf`.
Scope: SECC test groups `TC_SECC_*_VTB_PLCLinkStatus_*` (§8.3.5, Tables 103–126) and
`TC_SECC_CMN_VTB_CmAmpMap_*` (§8.3.6, Tables 127–134), enriched with formal TTCN-3 specs
from Annex C.1.5 / C.1.6, plus the Annex A timer table and the §7.3 SECC PICS/PIXIT items.

SUT under consideration: **DC charger config** (`PICS_CMN_CMN_ChargingMode := dC`), and it
**does not support the optional CM_AMP_MAP** (`PIXIT_CMN_CMN_CmAmpMap := false`).

> **Standard discrepancy (Annex C):** The heading **C.1.5 "SECC test cases for PLCLinkStatus"**
> (printed p.209) is immediately followed by `module TestCases_SECC_CmAmpMap { ... }` containing
> `TC_SECC_CMN_VTB_CmAmpMap_001..008`. **C.1.6 "SECC test cases for CmAmpMap"** (printed p.212)
> then repeats the *same* `TestCases_SECC_CmAmpMap` module. So the printed pp.209–214 contain the
> CmAmpMap formal spec **twice** and the PLCLinkStatus TTCN-3 testcase bodies are **absent** from
> this range (C.1.5 does `import from TestBehavior_SECC_PLCLinkStatus all;`, confirming it was
> *meant* to be PLCLinkStatus). Consequently, formal-spec enrichment below is available only for
> CmAmpMap; PLCLinkStatus TC bodies are reconstructed from the §8.3.5 tables alone.

---

# Timers (Annex A)

Annex A.1 defines timers as TTCN-3 `modulepar float` values (seconds). **No tolerance column
exists in Annex A** — values are given as exact module parameters; "tolerance" is not specified
(n/s) at this location. Reference timer names (TT_/TP_/T_) map to their `par_*` module parameter.

## `module Timer_15118` → `group Timer_par_15118`
| Parameter | Value (s) | Tolerance | Group |
|---|---|---|---|
| par_CMN_Transmission_Delay | 0.25 | n/s | Non-standardised CMN |
| par_CMN_HAL_Timeout | 2.0 | n/s | Non-standardised CMN |
| par_CMN_waitForNextHAL | 0.5 | n/s | Non-standardised CMN |
| par_CMN_Intern_PTC_Timeout | 0.4 | n/s | Non-standardised CMN |
| par_CMN_setKey | 3.0 | n/s | Non-standardised CMN |
| par_EVCC_waitForNextTC | 2.0 | n/s | Non-standardised EVCC |
| par_SECC_waitForNextTC | 20.0 | n/s | Non-standardised SECC |
| par_SECC_T_step_X1 | 3.0 | n/s | Non-standardised SECC |
| par_SECC_Pmax0W | 200.0 | n/s | Non-standardised SECC |

## `module Timer_15118_3` → `group Timer_par_15118_3`
| Parameter | Value (s) | Tolerance | Group |
|---|---|---|---|
| par_TT_match_response | 0.2 | n/s | SLAC timeout |
| par_TP_match_sequence | 0.1 | n/s | SLAC timeout |
| par_TP_EV_batch_msg_interval | 0.03 | n/s | SLAC timeout |
| par_TT_EV_atten_results | 1.2 | n/s | SLAC timeout |
| par_TT_EVSE_SLAC_init_min | 20.0 | n/s | SLAC timeout |
| par_TT_EVSE_SLAC_init_max | 50.0 | n/s | SLAC timeout |
| par_TT_EVSE_match_MNBC | 0.6 | n/s | SLAC timeout |
| par_TT_EVSE_match_session | 10.0 | n/s | SLAC timeout |
| par_TT_match_sequence | 0.4 | n/s | SLAC timeout |
| par_TT_match_join | 12.0 | n/s | SLAC timeout |
| par_TT_link_status_response | 5.0 | n/s | SLAC timeout |
| par_TT_matching_rate | 0.4 | n/s | SLAC timeout |
| par_TT_matching_repetition | 10.0 | n/s | SLAC timeout |
| par_TP_match_response | 0.1 | n/s | SLAC timeout |
| par_T_step_EF_min | 4.0 | n/s | SLAC timeout |
| par_T_step_EF_max | 8.0 | n/s | SLAC timeout |
| par_T_conn_max_comm | 8.0 | n/s | SLAC timeout |
| par_TT_polling_pause | 0.25 | n/s | SLAC timeout |
| par_TP_match_leave | 1.0 | n/s | SLAC timeout |
| par_TP_EV_vald_state_duration | 0.3 | n/s | SLAC timeout |
| par_T_vald_state_duration_max | 0.4 | n/s | SLAC timeout |
| par_TP_EV_vald_toggle | 2.0 | n/s | SLAC timeout |
| par_TT_amp_map_exchange | 0.2 | n/s | SLAC timeout |
| par_T_conn_resume | 6.0 | n/s | SLAC timeout |
| par_CMN_waitForKeyReset | 20.0 | n/s | Non-standardised CMN |
| par_CMN_waitForConnectionLoss | 5.0 | n/s | Non-standardised CMN |
| par_SECC_change_to_Nominal | 3.0 | n/s | Non-standardised SECC |
| par_SECC_EIM_Timeout | 10.0 | n/s | Non-standardised SECC |
| par_SECC_PLCNodeReady_delay | 1.0 | n/s | Non-standardised SECC |
| par_SECC_waitForEIMAuthorization | 10.0 | n/s | Non-standardised SECC |
| par_SECC_waitForPlugin | 600.0 | n/s | Non-standardised SECC |
| par_EVCC_PLCNodeReady_delay | 15.0 | n/s | Non-standardised EVCC |
| par_EVCC_setDC_delay | 1.0 | n/s | Non-standardised EVCC |

**Timers referenced by the TCs in this catalog:** `TT_match_join` (par_TT_match_join = 12.0 s),
`TP_match_leave` (par_TP_match_leave = 1.0 s), `TT_match_response` (par_TT_match_response = 0.2 s),
`par_T_conn_resume` (6.0 s), `T_step_EF` (par_T_step_EF_min = 4.0 s / par_T_step_EF_max = 8.0 s),
`par_SECC_T_step_X1` (3.0 s), `par_TT_amp_map_exchange` (0.2 s).

---

# SECC PICS/PIXIT (§7.3)

Identifiers + default values come from Annex A.2 (`module Pics_15118` / `Pics_15118_3`) and A.3
(`module Pixit_15118` / `Pixit_15118_3`); allowed values are those exercised in the §7.3 config
tables (Table 12 SECC-AC, Table 13 SECC-DC) and the per-TC PICS/PIXIT selections. `n/a-DC` marks
AC-only items irrelevant to the DC SUT.

## PICS (SECC-relevant)
| Identifier | Meaning | Allowed values | Default (Annex A.2) | SUT (DC) |
|---|---|---|---|---|
| PICS_CMN_CMN_ChargingMode | Charging mode of SUT | aC \| dC | aC | **dC** |
| PICS_CMN_CMN_IdentificationMode | Identification/authorization mode | eIM \| pnC | eIM | eIM |
| PICS_CMN_CMN_CombinedTesting | Combined (multi-message-set) testing enabled | true \| false | false | as per TC |
| PICS_CMN_CMN_PlugType | Connector plug type | type2 (…) | type2 | per HW |
| PICS_CMN_AC_CableCapability | AC cable current capability | capability32A (…) | capability32A | n/a-DC |
| PICS_CMN_CMN_WakeUp | CMN wake-up time (s) | float | 300.0 | 300.0 |
| PICS_SECC_CMN_Pause | SUT supports V2G Pause | true \| false | false | per TC |
| PICS_SECC_CMN_EIMDone | When EIM authorization completes | v2gAuthorization \| beforePlugin \| afterPlugin \| duringSlac | v2gAuthorization | per TC |
| PICS_CMN_CMN_InitiateCmAmpMap | SUT initiates CM_AMP_MAP exchange | true \| false | true | per TC |
| PICS_CMN_CMN_SlacTimeouts | SLAC timeout tests supported | true \| false | true | true |
| PICS_CMN_CMN_InvalidSlacDataFieldsAndMessages | Invalid-SLAC-message tests supported | true \| false | true | true |
| PICS_CMN_CMN_InvalidStatesAndDutyCycles | Invalid-state/duty-cycle tests supported | true \| false | true | true |

## PIXIT (SECC-relevant)
| Identifier | Meaning | Allowed values | Default (Annex A.3) | SUT (DC) |
|---|---|---|---|---|
| PIXIT_CMN_CMN_WakeUp | CMN wake-up time used by TS (s) | float | 200.0 | 200.0 |
| PIXIT_CMN_CMN_CmAmpMap | SUT supports optional CM_AMP_MAP | true \| false | false | **false** |
| PIXIT_SECC_CMN_CmValidate | SUT CM_VALIDATE handling | none_ \| cmValidate | none_ | none_ |
| PIXIT_SECC_CMN_ArchitectureValidationNotRequired | Architecture validation not required | true \| false | false | false |
| PIXIT_SECC_AC_InitialDutyCyle | AC initial CP duty cycle | dc5 \| dc100 | dc5 | n/a-DC |
| PIXIT_SECC_AC_ConnectionLossHandling | AC connection-loss handling option | optionA \| optionB | optionA | n/a-DC |

**Config Id:** every SECC TC in this catalog uses `CF_05_001` (EVCC TCs use `CF_05_002`).
The numbered "Configuration" rows in §7.3 Table 12 (SECC AC) / Table 13 (SECC DC) enumerate the
valid PICS/PIXIT combinations to execute; the per-TC `PICS selection` / `PIXIT selection` cells
below are the authoritative selection for each individual test.

---

# §8.3.5 — SECC test cases for PLCLinkStatus

## TC_SECC_CMN_VTB_PLCLinkStatus_001
- **Source**: Table 103, §8.3.5.1 (PLCLinkStatus formal body absent from Annex C pp.209–214, see note)
- **Objective**: "Test System executes GoodCase procedure, indicates the key at the local PLC node after receipt of a valid CM_SLAC_MATCH.CNF message and then waits for AVLN establishment by exchange of communication with the internal PLC Node. Test System then checks that the data link connection is established within 'TT_match_join'." (Doc ref: ISO 15118-3:2015:IS, HPGP Spec 1.1, §15118-3:A.9.5.3.3; Req [V2G3-A09-105])
- **Precondition**: `f_SECC_CMN_PR_CmSetKey_001` — run the SLAC matching sequence up to receipt of a valid `CM_SLAC_MATCH.CNF` (SUT supplies NMK/NID); i.e. matched but link not yet joined. (function body not extracted)
- **Stimulus/steps**: 1) Complete GoodCase SLAC (CM_SLAC_PARM, sounding/atten-char, CM_SLAC_MATCH) → SUT sends valid `CM_SLAC_MATCH.CNF`. 2) Test System sets the matched key (NMK) at the local PLC node (CM_SET_KEY with the NMK from the CNF). 3) Wait for AVLN to form by HPGP exchange with the internal PLC node.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_001` — data link connection established within `TT_match_join` (par_TT_match_join = 12.0 s). (function body not extracted)
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: (none); PIXIT selection: (none).
- **SIL feasibility**: FEASIBLE — link comes up once both sides share the matched NMK via CM_SET_KEY; observe SECC slac state MATCHED / dlink_ready and time to join (< 12 s) to ms.
- **Status**: TODO

## TC_SECC_CMN_VTB_PLCLinkStatus_002
- **Source**: Table 104, §8.3.5.1
- **Objective**: "Test System executes GoodCase procedure and establishes a new AVLN. Test System then checks that SUT leaves the logical network within 'TP_match_leave' if CP State A was detected before." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1, §15118-3:9.7; Req [V2G3-M09-19])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — establish a fully matched AVLN (SLAC done + key set, HPGP link up). (function body not extracted)
- **Stimulus/steps**: 1) Establish new AVLN (link up). 2) Set CP State A (EV unplug / no vehicle) on the pilot. 3) Observe SUT reaction.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_002` — SUT leaves the logical network within `TP_match_leave` (par_TP_match_leave = 1.0 s) after CP State A.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: (none); PIXIT selection: (none).
- **SIL feasibility**: FEASIBLE — CP State A is settable; "leaves logical network" observable via SECC slac state → UNMATCHED / dlink_ready=false; measure ≤ 1.0 s.
- **Status**: TODO

## TC_SECC_CMN_VTB_PLCLinkStatus_003
- **Source**: Table 105, §8.3.5.1
- **Objective**: "Test System executes GoodCase procedure, establishes a new AVLN and sends a CM_SLAC_PARM.REQ message with a valid runID and all additional valid parameters. Test System then checks that no CM_SLAC_PARM.CNF message is sent by the SUT until the TT_match_response timer has expired if the SUT is in state 'Matched'." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1, §15118-3:A.9.6.3.2; Req [V2G3-A09-118], [V2G3-A09-03])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up (state 'Matched').
- **Stimulus/steps**: 1) Establish AVLN (SUT in 'Matched'). 2) Send `CM_SLAC_PARM.REQ` with a valid runID and all valid parameters. 3) Watch for any `CM_SLAC_PARM.CNF` from SUT for the duration of `TT_match_response`.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_003` — SUT sends **no** `CM_SLAC_PARM.CNF` until `TT_match_response` (par_TT_match_response = 0.2 s) has expired while in 'Matched'.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: (none); PIXIT selection: (none).
- **SIL feasibility**: FEASIBLE — full field control over CM_SLAC_PARM.REQ; observe absence of CNF over 0.2 s window; SUT 'Matched' state observable via interface.
- **Status**: TODO

## TC_SECC_CMN_VTB_PLCLinkStatus_004
- **Source**: Table 106, §8.3.5.1
- **Objective**: "Test System starts GoodCase procedure five times in parallel and starts five independent SLAC processes. Test System then checks that the SUT will respond to each EVCC instance with a CM_ATTEN_CHAR.IND message with the current runID, EV MAC and all additional valid parameters. Futhermore a successful link establishment with the first instance will be checked." (Doc ref: ISO 15118-3:2015:IS multiple; Reqs [V2G3-A09-04], [V2G3-A09-11], [V2G3-A09-15], [V2G3-A09-18], [V2G3-M09-01], [V2G3-M08-01], [V2G3-M06-11], [V2G3-M07-01], [V2G3-A09-03], [V2G3-A09-01], [V2G3-A09-17])
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — bring CP to State B (plugged, ready to start SLAC). (function body not extracted)
- **Stimulus/steps**: 1) Start 5 concurrent, independent SLAC processes (5 distinct EV MAC / runID pairs) on the PLC wire. 2) For each, drive GoodCase SLAC. 3) Complete link establishment for the first instance.
- **Expected**: SUT responds to each EVCC instance with `CM_ATTEN_CHAR.IND` carrying the current runID, EV MAC and all valid params; first instance reaches link-up. Behavior functions: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_009`, `f_SECC_CMN_TB_VTB_CmSlacParm_001`, `f_SECC_CMN_TB_VTB_AttenuationCharacterization_001`, `f_SECC_CMN_TB_VTB_CmSlacMatch_001`, `f_SECC_CMN_TB_VTB_CmSetKey_001`, `f_SECC_CMN_TB_VTB_PLCLinkStatus_001`. (bodies not extracted)
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: (none); PIXIT selection: (none).
- **SIL feasibility**: NEEDS-multi-EVCC-instances — current rig is a single scripted EV; requires 5 concurrent virtual EVCC SLAC state machines (distinct MAC/runID) multiplexed on the virtual PLC wire and per-instance CM_ATTEN_CHAR.IND correlation.
- **Status**: TODO

## TC_SECC_CMN_VTB_PLCLinkStatus_005
- **Source**: Table 107, §8.3.5.1
- **Objective**: "Test System executes GoodCase procedure and establishes a new AVLN. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT leaves the logical network (setting previous key again on Test System side)." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1, §15118-3:7.5.1; 7.7; 12.3; Reqs [V2G3-M07-03], [V2G3-M07-34], [V2G3-M12-01])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) Establish AVLN (link up). 2) Set a **new (different) key** at the local PLC node → HPGP link drops (connection loss). 3) Restore the previous NMK on Test System side. 4) Observe SUT.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_009` — SUT leaves the logical network on connection loss.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: (none); PIXIT selection: (none).
- **SIL feasibility**: FEASIBLE — link-down simulated via the NMK mechanism (set a mismatching NMK → link down); "leaves logical network" observable via SUT slac state → UNMATCHED.
- **Status**: TODO

### §8.3.5.2 — AC-specific test cases (all N/A for DC SUT; PICS ChargingMode := aC)

## TC_SECC_AC_VTB_PLCLinkStatus_001
- **Source**: Table 108, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure, initiates an EIM authorization during the SLAC process, indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Test System then checks if the SUT has changed from 5 % initial duty cycle to a nominal duty cycle during the matching process by detecting X2(5 %) to X1(100 %) to X2(nominal) transition after successful EIM process during the matching process." (Doc ref: ISO 15118-3:2015:IS, §15118-3:A.9.5.3.3; 15118-3:6.4.2.1; Reqs [V2G3-A09-105], [V2G3-M06-06])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN establishment context.
- **Stimulus/steps**: 1) GoodCase SLAC with EIM authorization triggered during SLAC. 2) Indicate key at local node. 3) Observe CP duty-cycle transitions X2(5%)→X1(100%)→X2(nominal).
- **Expected**: `f_SECC_AC_TB_VTB_PLCLinkStatus_001` — data link up within `TT_match_join`; SUT transitions from dc5 to nominal via X2(5%)→X1(100%)→X2(nominal) after EIM.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_CMN_CMN_IdentificationMode := eIM, PICS_SECC_CMN_EIMDone := duringSlac`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc5`.
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC`; SUT is a DC config, and the check is on AC 5%→nominal CP duty-cycle behavior.
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_002
- **Source**: Table 109, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle and waits for successful data link detection triggered by the SUT. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection) and the successful data link detection within 'par_T_conn_resume'." (Doc ref: ISO 15118-3:2015:IS, §7.6.1; 7.6.2; 7.6.2.1; 7.6.3; 12.3; Reqs [V2G3-M07-20..23], [V2G3-M07-26], [V2G3-M07-31], [V2G3-M12-01], [V2G3-M07-32])
- **Precondition**: `f_SECC_AC_PR_SessionStop_001, f_SECC_startSleepingPhase` — run full session to a Pause SessionStop, then enter the sleeping phase. (bodies not extracted)
- **Stimulus/steps**: 1) GoodCase + full V2G session. 2) Send `SessionStopReq` (SessionID, ChargingSession 'Pause', mandatory params). 3) Enter sleeping phase; monitor +12 V. 4) After `PICS_CMN_CMN_WakeUp`, resume by BCB toggle. 5) Await SUT-triggered data-link detection.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_004` — +12 V not turned off during sleep; BCB-toggle wake-up detected and data link re-detected within `par_T_conn_resume` (6.0 s).
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC`; also needs V2G session + BCB toggle + +12 V monitoring beyond the SLAC rig.
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_003
- **Source**: Table 110, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PIXIT_CMN_CMN_WakeUp' the SUT resumes the previously paused session by initiating a B1/B2 transition. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (initiating a B1/B2 transition) and the successful data link detection within 'par_T_conn_resume' and the processing of the SDP procedure (SUT is ready for Binding process)." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-24], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32], [V2G3-M07-33])
- **Precondition**: `f_SECC_AC_PR_SessionStop_001, f_SECC_startSleepingPhase` — Pause SessionStop then sleep.
- **Stimulus/steps**: 1) Full session + `SessionStopReq` (Pause). 2) Sleep; monitor +12 V. 3) After `PIXIT_CMN_CMN_WakeUp` the SUT itself resumes via a B1/B2 transition. 4) Await data link + SDP.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_005` — +12 V kept on; B1/B2 wake-up + data-link detection within `par_T_conn_resume` (6.0 s); SDP processed, SUT ready for Binding.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC`; also needs V2G session + B1/B2/CP observation + SDP + +12 V monitoring.
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_004
- **Source**: Table 111, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle and waits for failed link detection (new logical network parameter was set from the Test System before). Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks that the SUT applys CP State E or F for T_step_EF and will process the start of a new matching process." (Doc ref: ISO 15118-3:2015:IS §7.6.2.1; 7.6.3; 7.5.1.1; Reqs [V2G3-M07-27], [V2G3-M07-31], [V2G3-M07-08], [V2G3-M07-32])
- **Precondition**: `f_SECC_AC_PR_SessionStop_001, f_SECC_startSleepingPhase, f_randomHexStringGen, f_SECC_CMN_TB_VTB_CmSetKey_001, f_SECC_startSleepingPhase` — Pause + sleep; generate a random NMK and set a **new key** so the resumed link fails; sleep again. (bodies not extracted)
- **Stimulus/steps**: 1) Session + Pause SessionStop; set a fresh (mismatching) logical-network key. 2) Sleep; monitor +12 V. 3) After WakeUp, BCB toggle. 4) Link fails to come up (key mismatch). 5) Observe SUT CP + restart of matching.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_006` — +12 V kept on; on failed link, SUT applies CP State E or F for `T_step_EF` (4.0–8.0 s) and starts a new matching process.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC`. (Link-down itself is feasible via the NMK mechanism; failure would be needing V2G session + CP E/F observation.)
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_005
- **Source**: Table 112, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure (5 % duty cycle), indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT performs a CP State X2 to X1 to E/F transition. Furthermore Test System checks that the SUT applies CP State E or F for T_step_EF and will switch to CP State X1 or X2 afterwards." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1 §7.5.1; 7.5.1.1; Reqs [V2G3-M07-03], [V2G3-M07-05..09])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC at 5% duty cycle; indicate key; verify link up within `TT_match_join`. 2) Set a new (mismatching) key at local node → connection loss. 3) Observe CP X2→X1→E/F, hold E/F for `T_step_EF`, then X1 or X2.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_007` — link up < 12 s; on connection loss SUT drives CP X2→X1→E/F, holds E/F for `T_step_EF`, then returns to X1/X2.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc5`.
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC` + AC CP duty-cycle observation. (Link-down trigger feasible via NMK.)
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_006
- **Source**: Table 113, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure (Nominal duty cycle), indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT performs a CP State X2 to X1 to E/F transition. Furthermore Test System checks that the SUT applys CP State E or F for T_step_EF and will switch to CP State X1 or X2 afterwards (Option A)." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1 §7.5.1; 7.5.1.1; 7.7; 7.5.1.2; Reqs [V2G3-M07-03], [V2G3-M07-05..11], [V2G3-M07-34])
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — CP State B.
- **Stimulus/steps**: 1) GoodCase SLAC at nominal duty cycle; indicate key; link up within `TT_match_join`. 2) Set new key → connection loss. 3) Observe CP X2→X1→E/F, E/F for `T_step_EF`, then X1/X2 (Option A handling).
- **Expected**: many behavior functions culminating in `f_SECC_CMN_TB_VTB_PLCLinkStatus_007`: `f_SECC_AC_TB_VTB_CmSlacParm_001`, `f_SECC_CMN_TB_VTB_CmSlacParm_001`, `f_SECC_CMN_TB_VTB_AttenuationCharacterization_001`, `f_SECC_CMN_TB_VTB_CmValidate_001`, `f_SECC_CMN_TB_VTB_CmSlacMatch_001`, `f_SECC_CMN_TB_VTB_CmSetKey_001`, `f_SECC_CMN_TB_VTB_PLCLinkStatus_001`, `f_SECC_CMN_TB_VTB_PLCLinkStatus_007`. (bodies not extracted)
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_SECC_CMN_EIMDone := afterPlugin, PICS_CMN_CMN_ChargingMode := aC, PICS_CMN_CMN_IdentificationMode := eIM`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc5, PIXIT_SECC_AC_ConnectionLossHandling := optionA`.
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC` + AC CP observation. (Link-down feasible via NMK.)
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_007
- **Source**: Table 114, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure (Nominal duty cycle), indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT stays in CP State X2 and will process the start of a new matching process (Option B)." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1 §7.5.1; 7.7; 7.5.1.2; Reqs [V2G3-M07-03], [V2G3-M07-34], [V2G3-M07-10], [V2G3-M07-12])
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — CP State B.
- **Stimulus/steps**: 1) GoodCase SLAC nominal duty cycle; link up within `TT_match_join`. 2) Set new key → connection loss. 3) Observe SUT staying in CP State X2 and restarting matching (Option B).
- **Expected**: behavior functions ending `f_SECC_AC_TB_VTB_PLCLinkStatus_002`: `f_SECC_AC_TB_VTB_CmSlacParm_001`, `f_SECC_CMN_TB_VTB_CmSlacParm_001`, `f_SECC_CMN_TB_VTB_AttenuationCharacterization_001`, `f_SECC_CMN_TB_VTB_CmValidate_001`, `f_SECC_CMN_TB_VTB_CmSlacMatch_001`, `f_SECC_CMN_TB_VTB_CmSetKey_001`, `f_SECC_CMN_TB_VTB_PLCLinkStatus_001`, `f_SECC_AC_TB_VTB_PLCLinkStatus_002`. (bodies not extracted)
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_SECC_CMN_EIMDone := afterPlugin, PICS_CMN_CMN_ChargingMode := aC, PICS_CMN_CMN_IdentificationMode := eIM`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc5, PIXIT_SECC_AC_ConnectionLossHandling := optionB`.
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC` + AC CP observation. (Link-down feasible via NMK.)
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_008
- **Source**: Table 115, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a terminated V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Terminate' and all additional mandatory parameters and waits for a SessionStopRes message with the current SessionID and all additional mandatory parameters. Furthermore Test System checks if the SUT terminates the TCP connection after. Test System then checks that the SUT leaves the logical network after 'TP_match_leave' by using the CM_NW_STATS message sequence." (Doc ref: ISO 15118-3:2015:IS §9.7; A.9.7; Reqs [V2G3-M09-17], [V2G3-A09-121])
- **Precondition**: `f_SECC_AC_PR_SessionStop_002` — session up to a Terminate SessionStop. (body not extracted)
- **Stimulus/steps**: 1) Full session. 2) `SessionStopReq` (SessionID, ChargingSession 'Terminate'). 3) Await `SessionStopRes`; check TCP termination. 4) Use `CM_NW_STATS` sequence to verify SUT left logical network after `TP_match_leave`.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_008` — SUT terminates TCP; leaves logical network after `TP_match_leave` (1.0 s), verified via CM_NW_STATS.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_CMN_CMN_CombinedTesting := true, PICS_SECC_CMN_Pause := false`; PIXIT selection: (none).
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC`; also needs V2G session + TCP-termination observation (CM_NW_STATS is feasible via SLAC field control).
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_009
- **Source**: Table 116, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure, initiates an EIM authorization during the SLAC process, indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Test System then checks if the SUT has changed from 100 % initial duty cycle to a nominal duty cycle during the matching process by detecting X1(100 %) to X2(nominal) transition after successful EIM process during the matching process." (Doc ref: ISO 15118-3:2015:IS §A.9.5.3.3; Req [V2G3-A09-105])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001`.
- **Stimulus/steps**: 1) GoodCase SLAC with EIM during SLAC, 100% initial duty cycle. 2) Indicate key; link up within `TT_match_join`. 3) Observe CP X1(100%)→X2(nominal) after EIM.
- **Expected**: `f_SECC_AC_TB_VTB_PLCLinkStatus_001` — link up < 12 s; dc100 → nominal via X1(100%)→X2(nominal).
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_CMN_CMN_IdentificationMode := eIM, PICS_SECC_CMN_EIMDone := duringSlac`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc100`.
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC` + AC CP duty-cycle observation.
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_010
- **Source**: Table 117, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection), the B1/B2 transition by the oscillator and the processing of the SDP procedure (SUT is ready for Binding process)." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-25], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32])
- **Precondition**: `f_SECC_AC_PR_SessionStop_001, f_SECC_startSleepingPhase`.
- **Stimulus/steps**: 1) Session + Pause SessionStop. 2) Sleep; monitor +12 V. 3) After WakeUp, BCB toggle. 4) Observe B1/B2 by oscillator + SDP.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_010` — +12 V kept on; BCB-toggle wake-up + B1/B2 (oscillator) + SDP; ready for Binding.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC`; also V2G session + BCB toggle + CP/SDP + +12 V monitoring.
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_011
- **Source**: Table 118, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure (100 % duty cycle), indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT performs a CP State X1 to E/F transition. Furthermore Test System checks that the SUT applies CP State E or F for T_step_EF and will switch to CP State X1 or X2 afterwards." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1 §7.5.1; 7.5.1.1; Reqs [V2G3-M07-03], [V2G3-M07-04], [V2G3-M07-08], [V2G3-M07-09])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001`.
- **Stimulus/steps**: 1) GoodCase SLAC at 100% duty cycle; link up < `TT_match_join`. 2) Set new key → connection loss. 3) Observe CP X1→E/F, hold E/F for `T_step_EF`, then X1/X2.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_011`.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc100`.
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC` + AC CP observation. (Link-down feasible via NMK.)
- **Status**: TODO

## TC_SECC_AC_VTB_PLCLinkStatus_012
- **Source**: Table 119, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1' Test System resumes the previously paused session by initiating a BCB toggle. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection) and the B1/B2 transition by the oscillator. As a result of 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1', SUT shall signal B1/B2 transition earlier than 'par_SECC_T_step_X1' within B1." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-25], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32], [V2G3-M07-33])
- **Precondition**: `f_SECC_AC_PR_SessionStop_001, f_SECC_startSleepingPhase`.
- **Stimulus/steps**: 1) Session + Pause SessionStop. 2) Sleep (WakeUp < par_SECC_T_step_X1 = 3.0 s); monitor +12 V. 3) BCB toggle. 4) Verify SUT signals B1/B2 earlier than `par_SECC_T_step_X1` within B1.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_012` — +12 V kept on; BCB-toggle wake-up; B1/B2 signaled before `par_SECC_T_step_X1` (3.0 s).
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true, PICS_CMN_CMN_WakeUp < par_SECC_T_step_X1`; PIXIT selection: (none).
- **SIL feasibility**: N/A-AC-charging-mode — requires `ChargingMode := aC`; also V2G session + BCB toggle + CP timing observation + +12 V monitoring.
- **Status**: TODO

### §8.3.5.3 — DC-specific test cases (applicable to DC SUT)

## TC_SECC_DC_VTB_PLCLinkStatus_001
- **Source**: Table 120, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle and waits for successful data link detection triggered by the SUT. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection) and the successful data link detection within 'par_T_conn_resume'." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2; 7.6.2.1; 7.6.3; 12.3; Reqs [V2G3-M07-20..23], [V2G3-M07-26], [V2G3-M07-31], [V2G3-M12-01], [V2G3-M07-32])
- **Precondition**: `f_SECC_DC_PR_SessionStop_001, f_SECC_startSleepingPhase` — DC session up to a Pause SessionStop, then sleep. (bodies not extracted)
- **Stimulus/steps**: 1) GoodCase + full DC V2G session. 2) `SessionStopReq` (SessionID, ChargingSession 'Pause', mandatory params). 3) Sleep; monitor +12 V supply. 4) After `PICS_CMN_CMN_WakeUp` resume by BCB toggle. 5) Await SUT-triggered data-link detection.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_004` — +12 V not turned off during sleep; BCB-toggle wake-up detected; data link re-detected within `par_T_conn_resume` (6.0 s).
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: NEEDS-V2G-session+BCB-toggle+12V-monitor — the SLAC link re-detection is feasible via NMK, but the TC requires a full DC V2G session to reach Pause SessionStop, a controllable BCB toggle on the wire, and +12 V supply monitoring on CP, none of which are in the current SLAC-only rig.
- **Status**: TODO

## TC_SECC_DC_VTB_PLCLinkStatus_002
- **Source**: Table 121, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PIXIT_CMN_CMN_WakeUp' the SUT resumes the previously paused session by initiating 5 % duty cycle. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (initiating 5 % duty cycle) and the successful data link detection within 'par_T_conn_resume' and the processing of the SDP procedure (SUT is ready for Binding process)." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-24], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32], [V2G3-M07-33])
- **Precondition**: `f_SECC_DC_PR_SessionStop_001, f_SECC_startSleepingPhase`.
- **Stimulus/steps**: 1) DC session + `SessionStopReq` (Pause). 2) Sleep; monitor +12 V. 3) After `PIXIT_CMN_CMN_WakeUp` the SUT itself resumes by initiating 5 % duty cycle. 4) Await data-link detection + SDP.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_005` — +12 V kept on; wake-up via 5% duty cycle; data link within `par_T_conn_resume` (6.0 s); SDP processed, SUT ready for Binding.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: NEEDS-V2G-session+CP-duty-cycle-observation+SDP — feasible SLAC link check, but requires DC V2G session to Pause, observing SUT-initiated 5% CP duty cycle, +12 V monitoring, and SDP layer.
- **Status**: TODO

## TC_SECC_DC_VTB_PLCLinkStatus_003
- **Source**: Table 122, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle and waits for failed link detection (new logical network parameter was set from the Test System before). Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks that the SUT applys CP State E or F for T_step_EF and will process the start of a new matching process." (Doc ref: ISO 15118-3:2015:IS §7.6.2.1; 7.6.3; 7.5.1.1; Reqs [V2G3-M07-27], [V2G3-M07-31], [V2G3-M07-08], [V2G3-M07-32])
- **Precondition**: `f_SECC_DC_PR_SessionStop_001, f_SECC_startSleepingPhase, f_randomHexStringGen, f_SECC_CMN_TB_VTB_CmSetKey_001, f_SECC_startSleepingPhase` — DC Pause + sleep; generate a random NMK, set a **new key** so the resumed link fails; sleep again.
- **Stimulus/steps**: 1) DC session + Pause SessionStop; set a fresh mismatching NMK. 2) Sleep; monitor +12 V. 3) After WakeUp, BCB toggle. 4) Link fails (key mismatch). 5) Observe CP E/F + restart of matching.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_006` — +12 V kept on; on failed link, SUT applies CP State E or F for `T_step_EF` (4.0–8.0 s) and starts new matching.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: NEEDS-V2G-session+CP-E/F-observation — link-down/failure is FEASIBLE via the NMK mechanism (set mismatching NMK), but the TC needs a DC V2G session to Pause, +12 V monitoring, and observation of SUT-driven CP E/F for T_step_EF.
- **Status**: TODO

## TC_SECC_DC_VTB_PLCLinkStatus_004
- **Source**: Table 123, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure, indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT performs a CP State X2 to X1 to E/F transition. Furthermore Test System checks that the SUT applys CP State E or F for T_step_EF and will switch to CP State X1 or X2 afterwards." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1 §7.5.1; 7.5.1.1; Reqs [V2G3-M07-03], [V2G3-M07-05..09])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC; indicate key; verify link up within `TT_match_join` (12.0 s). 2) Set a new (mismatching) key at local node → connection loss. 3) Observe CP X2→X1→E/F, hold E/F for `T_step_EF`, then switch to X1 or X2.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_007` — link up < 12 s; on connection loss SUT drives CP X2→X1→E/F, holds E/F for `T_step_EF` (4.0–8.0 s), then returns to X1/X2.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC`; PIXIT selection: (none).
- **SIL feasibility**: NEEDS-CP-pilot-observation — the connection-loss trigger and link-up check are FEASIBLE via the NMK mechanism and slac state, but the expected result checks the SUT-driven CP pilot sequence (X2→X1→E/F, hold for T_step_EF) which needs pilot voltage/duty-cycle observation of the SUT beyond the current rig.
- **Status**: TODO

## TC_SECC_DC_VTB_PLCLinkStatus_005
- **Source**: Table 124, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a terminated V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Terminate' and all additional mandatory parameters and waits for a SessionStopRes message with the current SessionID and all additional mandatory parameters. Furthermore Test System checks if the SUT terminates the TCP connection after successful charging process. Test System then checks that the SUT leaves the logical network after 'TP_match_leave' by using the CM_NW_STATS message sequence." (Doc ref: ISO 15118-3:2015:IS §9.7; A.9.7; Reqs [V2G3-M09-17], [V2G3-A09-121])
- **Precondition**: `f_SECC_DC_PR_SessionStop_002` — DC session up to a Terminate SessionStop. (body not extracted)
- **Stimulus/steps**: 1) Full DC charging session. 2) `SessionStopReq` (SessionID, ChargingSession 'Terminate'). 3) Await `SessionStopRes`; verify TCP termination after successful charging. 4) Use `CM_NW_STATS` sequence to confirm SUT left logical network after `TP_match_leave`.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_008` — SUT terminates TCP; leaves logical network after `TP_match_leave` (1.0 s), verified via CM_NW_STATS.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_CMN_CMN_CombinedTesting := true, PICS_SECC_CMN_Pause := false`; PIXIT selection: (none).
- **SIL feasibility**: NEEDS-V2G-session+TCP-termination-observation — the CM_NW_STATS sequence and "leaves logical network after TP_match_leave" are FEASIBLE via SLAC field control + slac state, but the TC requires a full DC V2G charging session to Terminate SessionStop and observation of SUT TCP-connection teardown.
- **Status**: TODO

## TC_SECC_DC_VTB_PLCLinkStatus_006
- **Source**: Table 125, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection), the 5 % duty cycle detection and the processing of the SDP procedure (SUT is ready for Binding process)." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-25], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32])
- **Precondition**: `f_SECC_DC_PR_SessionStop_001, f_SECC_startSleepingPhase`.
- **Stimulus/steps**: 1) DC session + Pause SessionStop. 2) Sleep; monitor +12 V. 3) After WakeUp, BCB toggle. 4) Observe BCB-toggle detection + SUT 5% duty cycle + SDP.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_010` — +12 V kept on; BCB-toggle wake-up + 5% duty-cycle detection + SDP; ready for Binding.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: NEEDS-V2G-session+BCB-toggle+CP-duty-cycle-observation+SDP — requires DC V2G session to Pause, controllable BCB toggle, +12 V monitoring, SUT 5% duty-cycle observation, and SDP layer.
- **Status**: TODO

## TC_SECC_DC_VTB_PLCLinkStatus_007
- **Source**: Table 126, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1' Test System resumes the previously paused session by initiating a BCB toggle. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection) and the 5 % duty cycle detection by the oscillator. As a result of 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1', SUT shall signal 5 % duty cycle not earlier than 'par_SECC_T_step_X1' within B1." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-25], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32], [V2G3-M07-33])
- **Precondition**: `f_SECC_DC_PR_SessionStop_001, f_SECC_startSleepingPhase`.
- **Stimulus/steps**: 1) DC session + Pause SessionStop. 2) Sleep (WakeUp < par_SECC_T_step_X1 = 3.0 s); monitor +12 V. 3) BCB toggle. 4) Verify SUT signals 5% duty cycle **not earlier than** `par_SECC_T_step_X1` within B1.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_012` — +12 V kept on; BCB-toggle wake-up; 5% duty cycle signaled no earlier than `par_SECC_T_step_X1` (3.0 s) within B1.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true, PICS_CMN_CMN_WakeUp < par_SECC_T_step_X1`; PIXIT selection: (none).
- **SIL feasibility**: NEEDS-V2G-session+BCB-toggle+CP-duty-cycle-timing-observation — requires DC V2G session to Pause, controllable BCB toggle, +12 V monitoring, and ms-accurate observation of SUT 5% duty-cycle onset vs par_SECC_T_step_X1.
- **Status**: TODO

---

# §8.3.6 — SECC test cases for CmAmpMap

All CmAmpMap TCs require `PIXIT_CMN_CMN_CmAmpMap := true`. The SUT sets
`PIXIT_CMN_CMN_CmAmpMap := false` (optional CM_AMP_MAP not supported) ⇒ **all 8 are N/A** for this
SUT. Formal-spec enrichment below comes from Annex C.1.6 (`module TestCases_SECC_CmAmpMap`,
printed pp.212–214; the same module is also duplicated under the mislabeled C.1.5 heading). All 8
share the same TTCN-3 skeleton: preconditions `f_SECC_CMN_PR_InitConfiguration_SLAC_001` then a
`preConVerdict :=` precondition; on `preConVerdict == pass` the test behavior function is called;
post-conditions `f_SECC_CMN_PO_InitialState_001` + `f_SECC_CMN_PO_ShutdownConfiguration_SLAC_001`.
All run on `SECC_Tester system SystemSECC`.

## TC_SECC_CMN_VTB_CmAmpMap_001
- **Source**: Table 127, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_001`)
- **Objective**: "Test System executes GoodCase procedure, establishes a new AVLN and sends CM_AMP_MAP.REQ message with a new amplitude map and all additional valid parameters. Test System then checks that a CM_AMP_MAP.CNF message with 'result' equals to '00'H is sent by the SUT. Furthermore the reduction of the transmission power of the requested carriers will be checked with additional equipment." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; A.9; A.9.2.1; Reqs [V2G3-A09-106], [V2G3-A09-110], [V2G3-A09-115], [V2G3-A09-01], [V2G3-A09-17])
- **Precondition**: Annex C: `f_SECC_CMN_PR_PLCLinkStatus_001` (via `preConVerdict`) after `f_SECC_CMN_PR_InitConfiguration_SLAC_001` — matched AVLN established.
- **Stimulus/steps**: 1) GoodCase SLAC → new AVLN. 2) Send `CM_AMP_MAP.REQ` with a new amplitude map and all valid params. 3) (Annex C) call `f_SECC_CMN_TB_VTB_CmAmpMap_001(fail)`; if verdict pass, call `f_SECC_CMN_checkTXPowerLimitation()`.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_001`, then `f_SECC_CMN_checkTXPowerLimitation` — SUT sends `CM_AMP_MAP.CNF` with result = '00'H; TX power reduction on requested carriers verified with additional RF equipment.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := true`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: N/A-CmAmpMap-unsupported — SUT has `PIXIT_CMN_CMN_CmAmpMap := false`; additionally the TX-power-limitation check needs RF measurement equipment ("checked with additional equipment") not present in a SIL rig.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmAmpMap_002
- **Source**: Table 128, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_002`)
- **Objective**: "Test System executes GoodCase procedure and establishes a new AVLN. Test System then checks that CM_AMP_MAP.REQ message with a new amplitude map and all additional valid parameters is sent by the SUT until 'par_TT_amp_map_exchange' has expired." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; A.9; A.9.2.1; Reqs [V2G3-A09-106], [V2G3-A09-109], [V2G3-A09-111], [V2G3-A09-01], [V2G3-A09-17])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC → new AVLN. 2) (Annex C) call `f_SECC_CMN_TB_VTB_CmAmpMap_002(fail)`. 3) Observe whether SUT itself sends `CM_AMP_MAP.REQ` (SUT-initiated) with a new amplitude map + valid params until `par_TT_amp_map_exchange` expires.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_002` — SUT sends CM_AMP_MAP.REQ with new amp map + valid params until `par_TT_amp_map_exchange` (0.2 s) has expired.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := false`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: N/A-CmAmpMap-unsupported — `PIXIT_CMN_CMN_CmAmpMap := false` on SUT.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmAmpMap_003
- **Source**: Table 129, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_003`)
- **Objective**: "Test System executes GoodCase procedure and counts the number of CM_AMP_MAP.REQ repetitions including a new amplitude map and all additional valid parameter without sending a CM_AMP_MAP.CNF message until the TT_match_response timer has expired. Test System then checks the repetition of CM_AMP_MAP.REQ messages and whether it is limited to 2 retries by the SUT." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; Reqs [V2G3-A09-106], [V2G3-A09-109], [V2G3-A09-111], [V2G3-A09-112])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC. 2) SUT sends CM_AMP_MAP.REQ; Test System withholds `CM_AMP_MAP.CNF` until `TT_match_response` expires. 3) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_003()`. 4) Count SUT retries.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_003` — SUT repeats CM_AMP_MAP.REQ, limited to 2 retries.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := false`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: N/A-CmAmpMap-unsupported — `PIXIT_CMN_CMN_CmAmpMap := false` on SUT.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmAmpMap_004
- **Source**: Table 130, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_004`)
- **Objective**: "Test System executes GoodCase procedure and counts the number of CM_AMP_MAP.REQ repetitions including a new amplitude map and all additional valid parameter after sending an invalid 'result' equals to 'FF'H in the CM_AMP_MAP.CNF messages. Test System then checks the repetition of CM_AMP_MAP.REQ messages and whether it is limited to 2 retries by the SUT." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; Reqs [V2G3-A09-106], [V2G3-A09-109], [V2G3-A09-111], [V2G3-A09-112], [V2G3-A09-114])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC. 2) On SUT CM_AMP_MAP.REQ, reply with `CM_AMP_MAP.CNF` result = 'FF'H (invalid). 3) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_004()`. 4) Count SUT retries.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_004` — SUT repeats CM_AMP_MAP.REQ, limited to 2 retries.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := false`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: N/A-CmAmpMap-unsupported — `PIXIT_CMN_CMN_CmAmpMap := false` on SUT.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmAmpMap_005
- **Source**: Table 131, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_005`)
- **Objective**: "Test System executes GoodCase procedure, establishes a new AVLN and sends an invalid CM_AMP_MAP.REQ message with 'amLen' equals to '00'H and all additional valid parameters. Test System then checks that no CM_AMP_MAP.CNF message is sent by the SUT until TT_match_response timer has expired. This sequence will be repeated for 2 retries." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.3.2; Reqs [V2G3-A09-106], [V2G3-A09-115], [V2G3-A09-113])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC → new AVLN. 2) Send invalid `CM_AMP_MAP.REQ` with amLen = '00'H + valid params. 3) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_005()`. 4) Confirm no CNF until `TT_match_response` expires; repeat for 2 retries.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_005` — SUT sends no CM_AMP_MAP.CNF for the invalid REQ until `TT_match_response` (0.2 s) expires; over 2 retries.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := true`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: N/A-CmAmpMap-unsupported — `PIXIT_CMN_CMN_CmAmpMap := false` on SUT.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmAmpMap_006
- **Source**: Table 132, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_006`)
- **Objective**: "Test System executes GoodCase procedure, establishes a new AVLN, sends a CM_AMP_MAP.REQ message with a new amplitude map and all additional valid parameters and waits for a valid CM_AMP_MAP.CNF message. Test System then sends another valid CM_AMP_MAP.REQ message and checks that a CM_AMP_MAP.CNF message with 'result' equals to '00'H and all additional valid parameters is sent by the SUT again." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; Reqs [V2G3-A09-106], [V2G3-A09-110], [V2G3-A09-115], [V2G3-A09-116])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC → new AVLN. 2) Send `CM_AMP_MAP.REQ` (new amp map + valid params); wait for valid `CM_AMP_MAP.CNF`. 3) Send a second valid `CM_AMP_MAP.REQ`. 4) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_006()`.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_006` — SUT again sends `CM_AMP_MAP.CNF` result = '00'H + valid params.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := true`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: N/A-CmAmpMap-unsupported — `PIXIT_CMN_CMN_CmAmpMap := false` on SUT.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmAmpMap_007
- **Source**: Table 133, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_007`)
- **Objective**: "Test System executes GoodCase procedure, establishes a new AVLN and sends a burst of 3 CM_AMP_MAP.REQ messages with a new amplitude map and all additional valid parameters. Test System then checks that a CM_AMP_MAP.CNF message with 'result' equals to '00'H and all additional valid parameters is sent by the SUT for each request message." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; Reqs [V2G3-A09-106], [V2G3-A09-110], [V2G3-A09-115], [V2G3-A09-116])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC → new AVLN. 2) Send a burst of 3 `CM_AMP_MAP.REQ` (new amp map + valid params). 3) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_007()`.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_007` — SUT sends a `CM_AMP_MAP.CNF` (result = '00'H + valid params) for each of the 3 requests.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := true`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: N/A-CmAmpMap-unsupported — `PIXIT_CMN_CMN_CmAmpMap := false` on SUT.
- **Status**: TODO

## TC_SECC_CMN_VTB_CmAmpMap_008
- **Source**: Table 134, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_008`)
- **Objective**: "Test System executes GoodCase procedure, initiates an amplitude map process with transmission power limitation check and sends a valid SDP request message. Test System then checks that the SUT sends a valid SDP response message. Furthermore the usability of the matched bandwidth (number of allocatable carriers) will be checked after amplitude map process." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; A.9; A.9.2.1; Reqs [V2G3-A09-106], [V2G3-A09-110], [V2G3-A09-115], [V2G3-A09-01], [V2G3-A09-17])
- **Precondition**: Annex C: `f_SECC_CMN_PR_CmAmpMap_001` (via `preConVerdict`) after `f_SECC_CMN_PR_InitConfiguration_SLAC_001` — an amplitude-map process has been completed as precondition. (body not extracted)
- **Stimulus/steps**: 1) GoodCase + amplitude-map process with TX power limitation check. 2) Send a valid SDP request. 3) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_008()`. 4) Check matched-bandwidth usability (number of allocatable carriers) post amp-map.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_008` — SUT sends a valid SDP response; number of allocatable carriers (matched bandwidth) usable after amp-map process.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := true`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: N/A-CmAmpMap-unsupported — `PIXIT_CMN_CMN_CmAmpMap := false` on SUT; also needs SDP layer + carrier/bandwidth measurement.
- **Status**: TODO
