# SECC SLAC TC Catalog — PLCLinkStatus (§8.3.5) + CmAmpMap (§8.3.6)

Source: ISO 15118-5:2018(E) (SIST EN ISO 15118-5:2019), `sist-en-iso-15118-5-2019.pdf`.
Scope: SECC test groups `TC_SECC_*_VTB_PLCLinkStatus_*` (§8.3.5, Tables 103–126) and
`TC_SECC_CMN_VTB_CmAmpMap_*` (§8.3.6, Tables 127–134), enriched with formal TTCN-3 specs
from Annex C.1.5 / C.1.6, plus the Annex A timer table and the §7.3 SECC PICS/PIXIT items.

SUT under consideration: the suite parametrizes every TC over TWO SLAC module variants
(conftest.py `SLAC_IMPLS`): **EvseSlac** (`PIXIT_CMN_CMN_CmAmpMap := false`) and **EvseSlacNeo**
(`PIXIT_CMN_CMN_CmAmpMap := true`, SECC-initiated exchange via conftest `initiate_amp_map: true`).
The CMN/DC TCs run against the DC config (`config-test-conformance-dc.yaml`,
`PICS_CMN_CMN_ChargingMode := dC`); the AC-specific TCs RUN in
`test_secc_ac_plc_link_status.py` against a dedicated AC SUT config
(`config-test-conformance-ac.yaml`; the dc100 TCs re-home to
`config-test-conformance-ac-dc100.yaml` per-test). Applicability is decided per variant by
the Annex B gates in `harness/pics.py` (runtime `skip_unless_pics` + collection-time
`@pics.requires_pics`). Strict-review findings and deviations from the published -5 text are
recorded in `doc/review_vs_iso15118_5.md`.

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
tables (Table 12 SECC-AC, Table 13 SECC-DC) and the per-TC PICS/PIXIT selections. The two
per-variant SUT columns mirror `harness/pics.py` (`SUT_PICS_BY_VARIANT`) exactly.

## PICS (SECC-relevant)
| Identifier | Meaning | Allowed values | Default (Annex A.2) | EvseSlac | EvseSlacNeo |
|---|---|---|---|---|---|
| PICS_CMN_CMN_ChargingMode | Charging mode of SUT | aC \| dC | aC | **dC** (DC config; the AC TCs run their own AC configs) | **dC** (ditto) |
| PICS_CMN_CMN_IdentificationMode | Identification/authorization mode | eIM \| pnC | eIM | eIM | eIM |
| PICS_CMN_CMN_CombinedTesting | Combined (multi-message-set) testing enabled | true \| false | false | as per TC | as per TC |
| PICS_CMN_CMN_PlugType | Connector plug type | type2 (…) | type2 | per HW | per HW |
| PICS_CMN_AC_CableCapability | AC cable current capability | capability32A (…) | capability32A | per AC config | per AC config |
| PICS_CMN_CMN_WakeUp | CMN wake-up time (s) | float | 300.0 | 300.0 | 300.0 |
| PICS_SECC_CMN_Pause | SUT supports V2G Pause | true \| false | false | per TC | per TC |
| PICS_SECC_CMN_EIMDone | When EIM authorization completes | v2gAuthorization \| beforePlugin \| afterPlugin \| duringSlac | v2gAuthorization | per TC | per TC |
| PICS_CMN_CMN_InitiateCmAmpMap | SUT initiates CM_AMP_MAP exchange | true \| false | true | **false** | **true** |
| PICS_CMN_CMN_SlacTimeouts | SLAC timeout tests supported | true \| false | true | true | true |
| PICS_CMN_CMN_InvalidSlacDataFieldsAndMessages | Invalid-SLAC-message tests supported | true \| false | true | true | true |
| PICS_CMN_CMN_InvalidStatesAndDutyCycles | Invalid-state/duty-cycle tests supported | true \| false | true | true | true |

## PIXIT (SECC-relevant)
| Identifier | Meaning | Allowed values | Default (Annex A.3) | EvseSlac | EvseSlacNeo |
|---|---|---|---|---|---|
| PIXIT_CMN_CMN_WakeUp | CMN wake-up time used by TS (s) | float | 200.0 | 200.0 | 200.0 |
| PIXIT_CMN_CMN_CmAmpMap | SUT supports optional CM_AMP_MAP | true \| false | false | **false** | **true** |
| PIXIT_SECC_CMN_CmValidate | SUT CM_VALIDATE handling | none_ \| cmValidate | none_ | **none_** | **cmValidate** |
| PIXIT_SECC_CMN_ArchitectureValidationNotRequired | Architecture validation not required | true \| false | false | false | false |
| PIXIT_SECC_AC_InitialDutyCyle | AC initial CP duty cycle | dc5 \| dc100 | dc5 | dc5 (AC config; dc100 TCs re-home to the dc100 config) | dc5 (ditto) |
| PIXIT_SECC_AC_ConnectionLossHandling | AC connection-loss handling option | optionA \| optionB | optionA | optionA | optionA |

Neither variant implements a SUT-self-initiated wake after pause (`harness/pics.py`
`self_initiated_wakeup = False`), so the "PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp"
selections (AC_PLCLinkStatus_003, DC_PLCLinkStatus_002) are deselected per Annex B.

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
- **SIL feasibility**: RUN on `EvseSlac`; N/A on `EvseSlacNeo` (Annex B executes this TC only under `not PIXIT_CMN_CMN_CmAmpMap`). Link establishment is observed ON THE WIRE at the Test System's own PLC node (`par_testSystem_plc_node_mac`) via CM_NW_STATS membership queries — cb_tandem_sim answers them from its NMK-based membership model; no MQTT proxy. Join time measured from the CM_SLAC_MATCH.CNF, bound TT_match_join + 0.25 s transmission delay.
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

## TC_SECC_CMN_VTB_PLCLinkStatus_002
- **Source**: Table 104, §8.3.5.1
- **Objective**: "Test System executes GoodCase procedure and establishes a new AVLN. Test System then checks that SUT leaves the logical network within 'TP_match_leave' if CP State A was detected before." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1, §15118-3:9.7; Req [V2G3-M09-19])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — establish a fully matched AVLN (SLAC done + key set, HPGP link up). (function body not extracted)
- **Stimulus/steps**: 1) Establish new AVLN (link up). 2) Set CP State A (EV unplug / no vehicle) on the pilot. 3) Observe SUT reaction.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_002` — SUT leaves the logical network within `TP_match_leave` (par_TP_match_leave = 1.0 s) after CP State A.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: (none); PIXIT selection: (none).
- **SIL feasibility**: RUN on both variants. Network leave observed ON THE WIRE via CM_NW_STATS membership at the Test System's PLC node (`f_SECC_getPLCLinkTermination` analog), bound TP_match_leave + 0.25 s transmission delay — no MQTT/SUT-internal state in the verdict.
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

## TC_SECC_CMN_VTB_PLCLinkStatus_003
- **Source**: Table 105, §8.3.5.1
- **Objective**: "Test System executes GoodCase procedure, establishes a new AVLN and sends a CM_SLAC_PARM.REQ message with a valid runID and all additional valid parameters. Test System then checks that no CM_SLAC_PARM.CNF message is sent by the SUT until the TT_match_response timer has expired if the SUT is in state 'Matched'." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1, §15118-3:A.9.6.3.2; Req [V2G3-A09-118], [V2G3-A09-03])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up (state 'Matched').
- **Stimulus/steps**: 1) Establish AVLN (SUT in 'Matched'). 2) Send `CM_SLAC_PARM.REQ` with a valid runID and all valid parameters. 3) Watch for any `CM_SLAC_PARM.CNF` from SUT for the duration of `TT_match_response`.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_003` — SUT sends **no** `CM_SLAC_PARM.CNF` until `TT_match_response` (par_TT_match_response = 0.2 s) has expired while in 'Matched'.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: (none); PIXIT selection: (none).
- **SIL feasibility**: RUN on both variants — fresh CM_SLAC_PARM.REQ (new runID) in 'Matched'; the TT_match_response (+0.25 s) window is watched with the ATS catch-all (`expect_silence`: ANY A.9 frame fails), tolerating only the pending CM_AMP_MAP retransmissions on the initiate_cm_amp_map (Neo) variant.
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

## TC_SECC_CMN_VTB_PLCLinkStatus_004
- **Source**: Table 106, §8.3.5.1
- **Objective**: "Test System starts GoodCase procedure five times in parallel and starts five independent SLAC processes. Test System then checks that the SUT will respond to each EVCC instance with a CM_ATTEN_CHAR.IND message with the current runID, EV MAC and all additional valid parameters. Futhermore a successful link establishment with the first instance will be checked." (Doc ref: ISO 15118-3:2015:IS multiple; Reqs [V2G3-A09-04], [V2G3-A09-11], [V2G3-A09-15], [V2G3-A09-18], [V2G3-M09-01], [V2G3-M08-01], [V2G3-M06-11], [V2G3-M07-01], [V2G3-A09-03], [V2G3-A09-01], [V2G3-A09-17])
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — bring CP to State B (plugged, ready to start SLAC). (function body not extracted)
- **Stimulus/steps**: 1) Start 5 concurrent, independent SLAC processes (5 distinct EV MAC / runID pairs) on the PLC wire. 2) For each, drive GoodCase SLAC. 3) Complete link establishment for the first instance.
- **Expected**: SUT responds to each EVCC instance with `CM_ATTEN_CHAR.IND` carrying the current runID, EV MAC and all valid params; first instance reaches link-up. Behavior functions: `f_SECC_CMN_TB_VTB_AttenuationCharacterization_009`, `f_SECC_CMN_TB_VTB_CmSlacParm_001`, `f_SECC_CMN_TB_VTB_AttenuationCharacterization_001`, `f_SECC_CMN_TB_VTB_CmSlacMatch_001`, `f_SECC_CMN_TB_VTB_CmSetKey_001`, `f_SECC_CMN_TB_VTB_PLCLinkStatus_001`. (bodies not extracted)
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: (none); PIXIT selection: (none).
- **SIL feasibility**: RUN on both variants — five concurrent SLAC identities (distinct EV MAC + runID) multiplexed on the single virtual PLC wire, interleaved sounding rounds, per-session CM_ATTEN_CHAR.IND correlation against the full Annex F template within TT_EV_atten_results; the first instance completes its match and link-up (CM_NW_STATS membership within TT_match_join). Tests the SHIPPED `max_matching_sessions` default — conftest no longer overrides it: if a variant's default is < 5 (Neo ships 4) the 5th CM_SLAC_PARM.CNF times out and the TC FAILS, a genuine [V2G3-M09-01] non-conformance of the default configuration to be fixed in the module.
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

## TC_SECC_CMN_VTB_PLCLinkStatus_005
- **Source**: Table 107, §8.3.5.1
- **Objective**: "Test System executes GoodCase procedure and establishes a new AVLN. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT leaves the logical network (setting previous key again on Test System side)." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1, §15118-3:7.5.1; 7.7; 12.3; Reqs [V2G3-M07-03], [V2G3-M07-34], [V2G3-M12-01])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) Establish AVLN (link up). 2) Set a **new (different) key** at the local PLC node → HPGP link drops (connection loss). 3) Restore the previous NMK on Test System side. 4) Observe SUT.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_009` — SUT leaves the logical network on connection loss.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: (none); PIXIT selection: (none).
- **SIL feasibility**: RUN on both variants — link-down via the NMK mechanism (random mismatching NMK at the tester's node); leave observed via CM_NW_STATS within TP_match_leave (+0.25 s); then the old key is restored and `check_leaving_logical_network()` runs the f_..._008 sequence (TP_match_leave SLAC silence + one strict CM_NW_STATS query: the SUT's node must be ABSENT).
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

### §8.3.5.2 — AC-specific test cases (RUN against the dedicated AC SUT config: `test_secc_ac_plc_link_status.py`, `config-test-conformance-ac.yaml`; dc100 TCs re-home to `config-test-conformance-ac-dc100.yaml`)

## TC_SECC_AC_VTB_PLCLinkStatus_001
- **Source**: Table 108, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure, initiates an EIM authorization during the SLAC process, indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Test System then checks if the SUT has changed from 5 % initial duty cycle to a nominal duty cycle during the matching process by detecting X2(5 %) to X1(100 %) to X2(nominal) transition after successful EIM process during the matching process." (Doc ref: ISO 15118-3:2015:IS, §15118-3:A.9.5.3.3; 15118-3:6.4.2.1; Reqs [V2G3-A09-105], [V2G3-M06-06])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN establishment context.
- **Stimulus/steps**: 1) GoodCase SLAC with EIM authorization triggered during SLAC. 2) Indicate key at local node. 3) Observe CP duty-cycle transitions X2(5%)→X1(100%)→X2(nominal).
- **Expected**: `f_SECC_AC_TB_VTB_PLCLinkStatus_001` — data link up within `TT_match_join`; SUT transitions from dc5 to nominal via X2(5%)→X1(100%)→X2(nominal) after EIM.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_CMN_CMN_IdentificationMode := eIM, PICS_SECC_CMN_EIMDone := duringSlac`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc5`.
- **SIL feasibility**: RUN — `test_secc_ac_plc_link_status.py` against `config-test-conformance-ac.yaml` with `ManualTokenProviderStrategy`; the EIM is injected duringSlac (`inject_eim_token()` while the SUT is MATCHING). X2(5%)→X1(100%)→X2(nominal) asserted from the EV-side CP duty stream (continuous listener: any out-of-band duty fails), the nominal transition bounded by par_SECC_change_to_Nominal (3.0 s); link-up observed via CM_NW_STATS within TT_match_join.
- **Status**: IMPLEMENTED

## TC_SECC_AC_VTB_PLCLinkStatus_002
- **Source**: Table 109, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle and waits for successful data link detection triggered by the SUT. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection) and the successful data link detection within 'par_T_conn_resume'." (Doc ref: ISO 15118-3:2015:IS, §7.6.1; 7.6.2; 7.6.2.1; 7.6.3; 12.3; Reqs [V2G3-M07-20..23], [V2G3-M07-26], [V2G3-M07-31], [V2G3-M12-01], [V2G3-M07-32])
- **Precondition**: `f_SECC_AC_PR_SessionStop_001, f_SECC_startSleepingPhase` — run full session to a Pause SessionStop, then enter the sleeping phase. (bodies not extracted)
- **Stimulus/steps**: 1) GoodCase + full V2G session. 2) Send `SessionStopReq` (SessionID, ChargingSession 'Pause', mandatory params). 3) Enter sleeping phase; monitor +12 V. 4) After `PICS_CMN_CMN_WakeUp`, resume by BCB toggle. 5) Await SUT-triggered data-link detection.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_004` — +12 V not turned off during sleep; BCB-toggle wake-up detected and data link re-detected within `par_T_conn_resume` (6.0 s).
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: RUN — pause precondition after the COMPLETE AC charge loop + PowerDelivery(Stop) + SessionStop(Pause) (V2G layer via the exi_codec_bridge; hard FAIL if absent); +12 V during sleep asserted via the EV-side CP state stream (a supply drop would surface as CP E/F/A); single B-C-B BCB toggle; data link detection within par_T_conn_resume observed at the tester's PLC node (CM_NW_STATS); SDP rejoin must answer OK_OldSessionJoined.
- **Status**: IMPLEMENTED

## TC_SECC_AC_VTB_PLCLinkStatus_003
- **Source**: Table 110, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PIXIT_CMN_CMN_WakeUp' the SUT resumes the previously paused session by initiating a B1/B2 transition. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (initiating a B1/B2 transition) and the successful data link detection within 'par_T_conn_resume' and the processing of the SDP procedure (SUT is ready for Binding process)." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-24], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32], [V2G3-M07-33])
- **Precondition**: `f_SECC_AC_PR_SessionStop_001, f_SECC_startSleepingPhase` — Pause SessionStop then sleep.
- **Stimulus/steps**: 1) Full session + `SessionStopReq` (Pause). 2) Sleep; monitor +12 V. 3) After `PIXIT_CMN_CMN_WakeUp` the SUT itself resumes via a B1/B2 transition. 4) Await data link + SDP.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_005` — +12 V kept on; B1/B2 wake-up + data-link detection within `par_T_conn_resume` (6.0 s); SDP processed, SUT ready for Binding.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: N/A (PICS) — Annex B selects this TC only for `PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp` (SUT-SELF-initiated wake). Neither variant declares a self-initiated wake after pause (`self_initiated_wakeup = False` in harness/pics.py), so the selection expression does not hold — an honest N/A, no longer an AC-config limitation.
- **Status**: IMPLEMENTED (N/A on both variants at runtime)

## TC_SECC_AC_VTB_PLCLinkStatus_004
- **Source**: Table 111, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle and waits for failed link detection (new logical network parameter was set from the Test System before). Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks that the SUT applys CP State E or F for T_step_EF and will process the start of a new matching process." (Doc ref: ISO 15118-3:2015:IS §7.6.2.1; 7.6.3; 7.5.1.1; Reqs [V2G3-M07-27], [V2G3-M07-31], [V2G3-M07-08], [V2G3-M07-32])
- **Precondition**: `f_SECC_AC_PR_SessionStop_001, f_SECC_startSleepingPhase, f_randomHexStringGen, f_SECC_CMN_TB_VTB_CmSetKey_001, f_SECC_startSleepingPhase` — Pause + sleep; generate a random NMK and set a **new key** so the resumed link fails; sleep again. (bodies not extracted)
- **Stimulus/steps**: 1) Session + Pause SessionStop; set a fresh (mismatching) logical-network key. 2) Sleep; monitor +12 V. 3) After WakeUp, BCB toggle. 4) Link fails to come up (key mismatch). 5) Observe SUT CP + restart of matching.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_006` — +12 V kept on; on failed link, SUT applies CP State E or F for `T_step_EF` (4.0–8.0 s) and starts a new matching process.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: RUN — the failed-link stimulus is real: during the sleeping phase the Test System re-keys its own PLC node with a random NMK, so link establishment at the BCB wake FAILS (no CM_NW_STATS membership through par_T_conn_resume); then CP E/F for T_step_EF [4.0, 8.0] s (SLAC-silent, ATS catch-all), a valid AC duty afterwards, and a fresh CM_SLAC_PARM exchange completes the new matching process. +12 V during sleep asserted via the EV-side CP stream.
- **Status**: IMPLEMENTED

## TC_SECC_AC_VTB_PLCLinkStatus_005
- **Source**: Table 112, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure (5 % duty cycle), indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT performs a CP State X2 to X1 to E/F transition. Furthermore Test System checks that the SUT applies CP State E or F for T_step_EF and will switch to CP State X1 or X2 afterwards." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1 §7.5.1; 7.5.1.1; Reqs [V2G3-M07-03], [V2G3-M07-05..09])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC at 5% duty cycle; indicate key; verify link up within `TT_match_join`. 2) Set a new (mismatching) key at local node → connection loss. 3) Observe CP X2→X1→E/F, hold E/F for `T_step_EF`, then X1 or X2.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_007` — link up < 12 s; on connection loss SUT drives CP X2→X1→E/F, holds E/F for `T_step_EF`, then returns to X1/X2.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc5`.
- **SIL feasibility**: RUN — full f_..._007 cycle on the dc5 AC config: NMK-mismatch connection loss, network leave within TP_match_leave (+0.25 s, CM_NW_STATS), the X2→X1(100 %) step BEFORE E/F within par_T_conn_max_comm, E/F duration in [4.0, 8.0] s with SLAC silence, then a post-E/F duty in the exact AC ranges (3..7 % or 10..100 %). CP observed via the EV-side board-support duty stream.
- **Status**: IMPLEMENTED

## TC_SECC_AC_VTB_PLCLinkStatus_006
- **Source**: Table 113, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure (Nominal duty cycle), indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT performs a CP State X2 to X1 to E/F transition. Furthermore Test System checks that the SUT applys CP State E or F for T_step_EF and will switch to CP State X1 or X2 afterwards (Option A)." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1 §7.5.1; 7.5.1.1; 7.7; 7.5.1.2; Reqs [V2G3-M07-03], [V2G3-M07-05..11], [V2G3-M07-34])
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — CP State B.
- **Stimulus/steps**: 1) GoodCase SLAC at nominal duty cycle; indicate key; link up within `TT_match_join`. 2) Set new key → connection loss. 3) Observe CP X2→X1→E/F, E/F for `T_step_EF`, then X1/X2 (Option A handling).
- **Expected**: many behavior functions culminating in `f_SECC_CMN_TB_VTB_PLCLinkStatus_007`: `f_SECC_AC_TB_VTB_CmSlacParm_001`, `f_SECC_CMN_TB_VTB_CmSlacParm_001`, `f_SECC_CMN_TB_VTB_AttenuationCharacterization_001`, `f_SECC_CMN_TB_VTB_CmValidate_001`, `f_SECC_CMN_TB_VTB_CmSlacMatch_001`, `f_SECC_CMN_TB_VTB_CmSetKey_001`, `f_SECC_CMN_TB_VTB_PLCLinkStatus_001`, `f_SECC_CMN_TB_VTB_PLCLinkStatus_007`. (bodies not extracted)
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_SECC_CMN_EIMDone := afterPlugin, PICS_CMN_CMN_ChargingMode := aC, PICS_CMN_CMN_IdentificationMode := eIM`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc5, PIXIT_SECC_AC_ConnectionLossHandling := optionA`.
- **SIL feasibility**: RUN — gated on `PIXIT_SECC_AC_ConnectionLossHandling == optionA` (both variants declare optionA). First establishes the TC's nominal-duty premise (nominal duty after the afterPlugin EIM within par_SECC_change_to_Nominal — maps to INCONCLUSIVE if this SUT keeps the 5 % HLC duty), runs the nominal-duty SLAC chain (incl. the CmValidate step per the variant's declared PIXIT), then the same Option-A f_..._007 E/F cycle as _005.
- **Status**: IMPLEMENTED

## TC_SECC_AC_VTB_PLCLinkStatus_007
- **Source**: Table 114, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure (Nominal duty cycle), indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT stays in CP State X2 and will process the start of a new matching process (Option B)." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1 §7.5.1; 7.7; 7.5.1.2; Reqs [V2G3-M07-03], [V2G3-M07-34], [V2G3-M07-10], [V2G3-M07-12])
- **Precondition**: `f_SECC_CMN_PR_StateB_001` — CP State B.
- **Stimulus/steps**: 1) GoodCase SLAC nominal duty cycle; link up within `TT_match_join`. 2) Set new key → connection loss. 3) Observe SUT staying in CP State X2 and restarting matching (Option B).
- **Expected**: behavior functions ending `f_SECC_AC_TB_VTB_PLCLinkStatus_002`: `f_SECC_AC_TB_VTB_CmSlacParm_001`, `f_SECC_CMN_TB_VTB_CmSlacParm_001`, `f_SECC_CMN_TB_VTB_AttenuationCharacterization_001`, `f_SECC_CMN_TB_VTB_CmValidate_001`, `f_SECC_CMN_TB_VTB_CmSlacMatch_001`, `f_SECC_CMN_TB_VTB_CmSetKey_001`, `f_SECC_CMN_TB_VTB_PLCLinkStatus_001`, `f_SECC_AC_TB_VTB_PLCLinkStatus_002`. (bodies not extracted)
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_SECC_CMN_EIMDone := afterPlugin, PICS_CMN_CMN_ChargingMode := aC, PICS_CMN_CMN_IdentificationMode := eIM`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc5, PIXIT_SECC_AC_ConnectionLossHandling := optionB`.
- **SIL feasibility**: N/A (PICS) — Annex B selects this TC only for `PIXIT_SECC_AC_ConnectionLossHandling == optionB`; both variants declare optionA (the Option-A E/F cycle is positively verified by AC_005/AC_006). Honest N/A instead of a designed-in FAIL.
- **Status**: IMPLEMENTED (N/A on both variants at runtime)

## TC_SECC_AC_VTB_PLCLinkStatus_008
- **Source**: Table 115, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a terminated V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Terminate' and all additional mandatory parameters and waits for a SessionStopRes message with the current SessionID and all additional mandatory parameters. Furthermore Test System checks if the SUT terminates the TCP connection after. Test System then checks that the SUT leaves the logical network after 'TP_match_leave' by using the CM_NW_STATS message sequence." (Doc ref: ISO 15118-3:2015:IS §9.7; A.9.7; Reqs [V2G3-M09-17], [V2G3-A09-121])
- **Precondition**: `f_SECC_AC_PR_SessionStop_002` — session up to a Terminate SessionStop. (body not extracted)
- **Stimulus/steps**: 1) Full session. 2) `SessionStopReq` (SessionID, ChargingSession 'Terminate'). 3) Await `SessionStopRes`; check TCP termination. 4) Use `CM_NW_STATS` sequence to verify SUT left logical network after `TP_match_leave`.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_008` — SUT terminates TCP; leaves logical network after `TP_match_leave` (1.0 s), verified via CM_NW_STATS.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_CMN_CMN_CombinedTesting := true, PICS_SECC_CMN_Pause := false`; PIXIT selection: (none).
- **SIL feasibility**: RUN — complete AC charge sequence (charge loop + PowerDelivery(Stop)), SessionStop(Terminate) with the SessionID compared against the current session, TCP close observed (`v2g_wait_closed`), then f_..._008 to the word: TP_match_leave SLAC silence + ONE strict CM_NW_STATS query to the Test System's own PLC node (the SUT's node must be absent).
- **Status**: IMPLEMENTED

## TC_SECC_AC_VTB_PLCLinkStatus_009
- **Source**: Table 116, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure, initiates an EIM authorization during the SLAC process, indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Test System then checks if the SUT has changed from 100 % initial duty cycle to a nominal duty cycle during the matching process by detecting X1(100 %) to X2(nominal) transition after successful EIM process during the matching process." (Doc ref: ISO 15118-3:2015:IS §A.9.5.3.3; Req [V2G3-A09-105])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001`.
- **Stimulus/steps**: 1) GoodCase SLAC with EIM during SLAC, 100% initial duty cycle. 2) Indicate key; link up within `TT_match_join`. 3) Observe CP X1(100%)→X2(nominal) after EIM.
- **Expected**: `f_SECC_AC_TB_VTB_PLCLinkStatus_001` — link up < 12 s; dc100 → nominal via X1(100%)→X2(nominal).
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_CMN_CMN_IdentificationMode := eIM, PICS_SECC_CMN_EIMDone := duringSlac`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc100`.
- **SIL feasibility**: RUN — re-homed to `config-test-conformance-ac-dc100.yaml` (EvseManager `ac_hlc_use_5percent: false` ⇒ X1/100 % initial duty) with `ManualTokenProviderStrategy` so no EIM exists until the test injects it duringSlac — exactly the Table 116 configuration. X1(100 %)→X2(nominal) asserted with no 5 % period in between; nominal within par_SECC_change_to_Nominal; link-up via CM_NW_STATS within TT_match_join.
- **Status**: IMPLEMENTED

## TC_SECC_AC_VTB_PLCLinkStatus_010
- **Source**: Table 117, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection), the B1/B2 transition by the oscillator and the processing of the SDP procedure (SUT is ready for Binding process)." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-25], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32])
- **Precondition**: `f_SECC_AC_PR_SessionStop_001, f_SECC_startSleepingPhase`.
- **Stimulus/steps**: 1) Session + Pause SessionStop. 2) Sleep; monitor +12 V. 3) After WakeUp, BCB toggle. 4) Observe B1/B2 by oscillator + SDP.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_010` — +12 V kept on; BCB-toggle wake-up + B1/B2 (oscillator) + SDP; ready for Binding.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: RUN — pause after the complete AC charge loop, sleep dwell (+12 V asserted via the EV-side CP stream), single BCB toggle; the resume duty must be confirmed within par_T_conn_max_comm of the toggle end and lie in the exact AC valid ranges (3..7 % or 10..96 %); SDP rejoin must answer OK_OldSessionJoined.
- **Status**: IMPLEMENTED

## TC_SECC_AC_VTB_PLCLinkStatus_011
- **Source**: Table 118, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure (100 % duty cycle), indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT performs a CP State X1 to E/F transition. Furthermore Test System checks that the SUT applies CP State E or F for T_step_EF and will switch to CP State X1 or X2 afterwards." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1 §7.5.1; 7.5.1.1; Reqs [V2G3-M07-03], [V2G3-M07-04], [V2G3-M07-08], [V2G3-M07-09])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001`.
- **Stimulus/steps**: 1) GoodCase SLAC at 100% duty cycle; link up < `TT_match_join`. 2) Set new key → connection loss. 3) Observe CP X1→E/F, hold E/F for `T_step_EF`, then X1/X2.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_011`.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC`; PIXIT selection: `PIXIT_SECC_AC_InitialDutyCyle := dc100`.
- **SIL feasibility**: RUN — re-homed to the dc100 config WITH the manual token provider and NO EIM injection, so the SUT holds X1 (100 %) through matching and MATCHED and the connection loss really hits at X1 (Table 118's premise; mapped to INCONCLUSIVE via the precondition wrapper if not held). Then the X1→E/F cycle (f_..._011: no X2→X1 intermediate step), E/F in [4.0, 8.0] s, post-E/F duty in the AC ranges.
- **Status**: IMPLEMENTED

## TC_SECC_AC_VTB_PLCLinkStatus_012
- **Source**: Table 119, §8.3.5.2
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1' Test System resumes the previously paused session by initiating a BCB toggle. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection) and the B1/B2 transition by the oscillator. As a result of 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1', SUT shall signal B1/B2 transition earlier than 'par_SECC_T_step_X1' within B1." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-25], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32], [V2G3-M07-33])
- **Precondition**: `f_SECC_AC_PR_SessionStop_001, f_SECC_startSleepingPhase`.
- **Stimulus/steps**: 1) Session + Pause SessionStop. 2) Sleep (WakeUp < par_SECC_T_step_X1 = 3.0 s); monitor +12 V. 3) BCB toggle. 4) Verify SUT signals B1/B2 earlier than `par_SECC_T_step_X1` within B1.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_012` — +12 V kept on; BCB-toggle wake-up; B1/B2 signaled before `par_SECC_T_step_X1` (3.0 s).
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := aC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true, PICS_CMN_CMN_WakeUp < par_SECC_T_step_X1`; PIXIT selection: (none).
- **SIL feasibility**: RUN — pause + early BCB wake (short dwell so PICS_CMN_CMN_WakeUp < par_SECC_T_step_X1). The "not earlier than par_SECC_T_step_X1" branch is DEAD CODE in the published -5 (`tc_T_step_X1` is never `.start()`ed, so its `running` guard can never fire) — the interval is recorded informationally only; enforced: valid resume duty within par_T_conn_max_comm of the toggle end + SDP rejoin (OK_OldSessionJoined). +12 V asserted via the EV-side CP stream.
- **Status**: IMPLEMENTED

### §8.3.5.3 — DC-specific test cases (applicable to DC SUT)

## TC_SECC_DC_VTB_PLCLinkStatus_001
- **Source**: Table 120, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle and waits for successful data link detection triggered by the SUT. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection) and the successful data link detection within 'par_T_conn_resume'." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2; 7.6.2.1; 7.6.3; 12.3; Reqs [V2G3-M07-20..23], [V2G3-M07-26], [V2G3-M07-31], [V2G3-M12-01], [V2G3-M07-32])
- **Precondition**: `f_SECC_DC_PR_SessionStop_001, f_SECC_startSleepingPhase` — DC session up to a Pause SessionStop, then sleep. (bodies not extracted)
- **Stimulus/steps**: 1) GoodCase + full DC V2G session. 2) `SessionStopReq` (SessionID, ChargingSession 'Pause', mandatory params). 3) Sleep; monitor +12 V supply. 4) After `PICS_CMN_CMN_WakeUp` resume by BCB toggle. 5) Await SUT-triggered data-link detection.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_004` — +12 V not turned off during sleep; BCB-toggle wake-up detected; data link re-detected within `par_T_conn_resume` (6.0 s).
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: RUN — the V2G layer is driven via the exi_codec_bridge (hard FAIL if absent, not a skip); pause precondition after the COMPLETE DC charge loop + PowerDelivery(Stop) + SessionStop(Pause); +12 V during sleep asserted via the EV-side CP state stream; single B-C-B BCB toggle on the wire; data link detection within par_T_conn_resume observed at the tester's PLC node (CM_NW_STATS); SDP rejoin must answer OK_OldSessionJoined. PWM re-arm time recorded informationally only.
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

## TC_SECC_DC_VTB_PLCLinkStatus_002
- **Source**: Table 121, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PIXIT_CMN_CMN_WakeUp' the SUT resumes the previously paused session by initiating 5 % duty cycle. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (initiating 5 % duty cycle) and the successful data link detection within 'par_T_conn_resume' and the processing of the SDP procedure (SUT is ready for Binding process)." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-24], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32], [V2G3-M07-33])
- **Precondition**: `f_SECC_DC_PR_SessionStop_001, f_SECC_startSleepingPhase`.
- **Stimulus/steps**: 1) DC session + `SessionStopReq` (Pause). 2) Sleep; monitor +12 V. 3) After `PIXIT_CMN_CMN_WakeUp` the SUT itself resumes by initiating 5 % duty cycle. 4) Await data-link detection + SDP.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_005` — +12 V kept on; wake-up via 5% duty cycle; data link within `par_T_conn_resume` (6.0 s); SDP processed, SUT ready for Binding.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: N/A (PICS) — Annex B selects this TC only for `PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp` (SUT-SELF-initiated wake). Neither variant declares a self-initiated wake after pause (`self_initiated_wakeup = False` in harness/pics.py) — honest N/A instead of a tester-driven substitute wake.
- **Status**: IMPLEMENTED (N/A on both variants at runtime)

## TC_SECC_DC_VTB_PLCLinkStatus_003
- **Source**: Table 122, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle and waits for failed link detection (new logical network parameter was set from the Test System before). Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks that the SUT applys CP State E or F for T_step_EF and will process the start of a new matching process." (Doc ref: ISO 15118-3:2015:IS §7.6.2.1; 7.6.3; 7.5.1.1; Reqs [V2G3-M07-27], [V2G3-M07-31], [V2G3-M07-08], [V2G3-M07-32])
- **Precondition**: `f_SECC_DC_PR_SessionStop_001, f_SECC_startSleepingPhase, f_randomHexStringGen, f_SECC_CMN_TB_VTB_CmSetKey_001, f_SECC_startSleepingPhase` — DC Pause + sleep; generate a random NMK, set a **new key** so the resumed link fails; sleep again.
- **Stimulus/steps**: 1) DC session + Pause SessionStop; set a fresh mismatching NMK. 2) Sleep; monitor +12 V. 3) After WakeUp, BCB toggle. 4) Link fails (key mismatch). 5) Observe CP E/F + restart of matching.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_006` — +12 V kept on; on failed link, SUT applies CP State E or F for `T_step_EF` (4.0–8.0 s) and starts new matching.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: RUN — the failed-link stimulus re-keys the Test System's PLC node with a random NMK during the pause; after the BCB wake, link establishment must FAIL (no CM_NW_STATS membership through par_T_conn_resume), then CP E/F (duty 0) within par_T_conn_max_comm, SLAC silence for the T_step_EF minimum, E/F duration in [4.0, 8.0] s, a valid DC duty afterwards, and a fresh CM_SLAC_PARM exchange (new matching process). +12 V asserted via the EV-side CP stream.
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

## TC_SECC_DC_VTB_PLCLinkStatus_004
- **Source**: Table 123, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure, indicates the key at the local PLC node and then checks that the data link connection is established within 'TT_match_join'. Afterwards Test System initiates a connection loss by setting a new key at the local node. Test System then checks that the SUT performs a CP State X2 to X1 to E/F transition. Furthermore Test System checks that the SUT applys CP State E or F for T_step_EF and will switch to CP State X1 or X2 afterwards." (Doc ref: ISO 15118-3:2015:IS, HPGP 1.1 §7.5.1; 7.5.1.1; Reqs [V2G3-M07-03], [V2G3-M07-05..09])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC; indicate key; verify link up within `TT_match_join` (12.0 s). 2) Set a new (mismatching) key at local node → connection loss. 3) Observe CP X2→X1→E/F, hold E/F for `T_step_EF`, then switch to X1 or X2.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_007` — link up < 12 s; on connection loss SUT drives CP X2→X1→E/F, holds E/F for `T_step_EF` (4.0–8.0 s), then returns to X1/X2.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC`; PIXIT selection: (none).
- **SIL feasibility**: RUN — pure connection-loss CP E/F cycle, no V2G layer needed: NMK-mismatch loss, leave within TP_match_leave (CM_NW_STATS), the SUT-driven CP sequence observed via the EV-side board-support duty stream (X2→X1(100 %) step BEFORE E/F within par_T_conn_max_comm, E/F in [4.0, 8.0] s with SLAC silence, post-E/F duty 3..7 % or exactly 100 %).
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

## TC_SECC_DC_VTB_PLCLinkStatus_005
- **Source**: Table 124, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a terminated V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Terminate' and all additional mandatory parameters and waits for a SessionStopRes message with the current SessionID and all additional mandatory parameters. Furthermore Test System checks if the SUT terminates the TCP connection after successful charging process. Test System then checks that the SUT leaves the logical network after 'TP_match_leave' by using the CM_NW_STATS message sequence." (Doc ref: ISO 15118-3:2015:IS §9.7; A.9.7; Reqs [V2G3-M09-17], [V2G3-A09-121])
- **Precondition**: `f_SECC_DC_PR_SessionStop_002` — DC session up to a Terminate SessionStop. (body not extracted)
- **Stimulus/steps**: 1) Full DC charging session. 2) `SessionStopReq` (SessionID, ChargingSession 'Terminate'). 3) Await `SessionStopRes`; verify TCP termination after successful charging. 4) Use `CM_NW_STATS` sequence to confirm SUT left logical network after `TP_match_leave`.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_008` — SUT terminates TCP; leaves logical network after `TP_match_leave` (1.0 s), verified via CM_NW_STATS.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_CMN_CMN_CombinedTesting := true, PICS_SECC_CMN_Pause := false`; PIXIT selection: (none).
- **SIL feasibility**: RUN — complete DC charge sequence through WeldingDetection (the -2 DC teardown), SessionStop(Terminate) with the SessionID compared against the current session, TCP close observed (`v2g_wait_closed`), then f_..._008 to the word: TP_match_leave SLAC silence + ONE strict CM_NW_STATS query to the Test System's own PLC node (the SUT's node must be absent).
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

## TC_SECC_DC_VTB_PLCLinkStatus_006
- **Source**: Table 125, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' Test System resumes the previously paused session by initiating a BCB toggle. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection), the 5 % duty cycle detection and the processing of the SDP procedure (SUT is ready for Binding process)." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-25], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32])
- **Precondition**: `f_SECC_DC_PR_SessionStop_001, f_SECC_startSleepingPhase`.
- **Stimulus/steps**: 1) DC session + Pause SessionStop. 2) Sleep; monitor +12 V. 3) After WakeUp, BCB toggle. 4) Observe BCB-toggle detection + SUT 5% duty cycle + SDP.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_010` — +12 V kept on; BCB-toggle wake-up + 5% duty-cycle detection + SDP; ready for Binding.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true`; PIXIT selection: (none).
- **SIL feasibility**: RUN — pause after the complete DC charge loop, sleep dwell (+12 V asserted via the EV-side CP stream), single BCB toggle; the 5 % HLC duty (f_..._010 DC valid band 3..7 %) must be confirmed within par_T_conn_max_comm of the toggle end; SDP rejoin must answer OK_OldSessionJoined.
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

## TC_SECC_DC_VTB_PLCLinkStatus_007
- **Source**: Table 126, §8.3.5.3
- **Objective**: "Test System executes GoodCase procedure and initiates a paused V2G communication session by sending a SessionStopReq message with the current SessionID, ChargingSession 'Pause' and all additional mandatory parameters. After 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1' Test System resumes the previously paused session by initiating a BCB toggle. Test System checks that the SUT shall not turn off the +12 V supply during the sleeping phase. Furthermore Test System checks the wake-up process (BCB toggle detection) and the 5 % duty cycle detection by the oscillator. As a result of 'PICS_CMN_CMN_WakeUp' < 'par_SECC_T_step_X1', SUT shall signal 5 % duty cycle not earlier than 'par_SECC_T_step_X1' within B1." (Doc ref: ISO 15118-3:2015:IS §7.6.1; 7.6.2.1; 7.6.3; 9.5; 12.3; Reqs [V2G3-M07-20], [V2G3-M07-25], [V2G3-M07-31], [V2G3-M09-16], [V2G3-M12-01], [V2G3-M07-32], [V2G3-M07-33])
- **Precondition**: `f_SECC_DC_PR_SessionStop_001, f_SECC_startSleepingPhase`.
- **Stimulus/steps**: 1) DC session + Pause SessionStop. 2) Sleep (WakeUp < par_SECC_T_step_X1 = 3.0 s); monitor +12 V. 3) BCB toggle. 4) Verify SUT signals 5% duty cycle **not earlier than** `par_SECC_T_step_X1` within B1.
- **Expected**: `f_SECC_CMN_TB_VTB_PLCLinkStatus_012` — +12 V kept on; BCB-toggle wake-up; 5% duty cycle signaled no earlier than `par_SECC_T_step_X1` (3.0 s) within B1.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_ChargingMode := dC, PICS_SECC_CMN_Pause := true, PIXIT_CMN_CMN_WakeUp > PICS_CMN_CMN_WakeUp, PICS_CMN_CMN_CombinedTesting := true, PICS_CMN_CMN_WakeUp < par_SECC_T_step_X1`; PIXIT selection: (none).
- **SIL feasibility**: RUN — pause + early BCB wake (short dwell so PICS_CMN_CMN_WakeUp < par_SECC_T_step_X1). The "not earlier than par_SECC_T_step_X1" branch is DEAD CODE in the published -5 (`tc_T_step_X1` is never `.start()`ed) — the 5 %-duty delay is recorded informationally only; enforced: 5 % duty (3..7 %) within par_T_conn_max_comm of the toggle end + SDP rejoin (OK_OldSessionJoined). +12 V asserted via the EV-side CP stream.
- **Status**: IMPLEMENTED (`test_secc_plc_link_status.py`)

---

# §8.3.6 — SECC test cases for CmAmpMap

All CmAmpMap TCs require `PIXIT_CMN_CMN_CmAmpMap := true`. Per variant: **EvseSlac** declares
`false` (no CM_AMP_MAP handler) ⇒ all 8 are N/A on that variant (runtime skip per Annex B);
**EvseSlacNeo** declares `true` (responder + SECC-initiated exchange, conftest
`initiate_amp_map: true`) ⇒ **all 8 RUN with the full ATS assertions** in
`test_secc_cm_amp_map.py`. NOTE: the -5 text is internally INCONSISTENT for 007/008 — Tables
133/134 select `PICS_CMN_CMN_InitiateCmAmpMap := true` while the Annex B control part executes
both under `not PICS_CMN_CMN_InitiateCmAmpMap`; this SUT both initiates and responds, so the
suite runs all eight and documents the ambiguity in the test-file docstring rather than
deselecting either half. Formal-spec enrichment below comes from Annex C.1.6 (`module TestCases_SECC_CmAmpMap`,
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
- **SIL feasibility**: RUN on `EvseSlacNeo`; N/A on `EvseSlac` (PIXIT false). Annex F template REQ (amlen '0395'H) with the ATS retry procedure; CNF result '00'H asserted in a strict window. The TX-power-limitation check (f_SECC_CMN_checkTXPowerLimitation, "checked with additional equipment") needs a physical PLC PSD measurement a SIL rig cannot provide — documented, not asserted.
- **Status**: IMPLEMENTED (`test_secc_cm_amp_map.py`)

## TC_SECC_CMN_VTB_CmAmpMap_002
- **Source**: Table 128, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_002`)
- **Objective**: "Test System executes GoodCase procedure and establishes a new AVLN. Test System then checks that CM_AMP_MAP.REQ message with a new amplitude map and all additional valid parameters is sent by the SUT until 'par_TT_amp_map_exchange' has expired." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; A.9; A.9.2.1; Reqs [V2G3-A09-106], [V2G3-A09-109], [V2G3-A09-111], [V2G3-A09-01], [V2G3-A09-17])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC → new AVLN. 2) (Annex C) call `f_SECC_CMN_TB_VTB_CmAmpMap_002(fail)`. 3) Observe whether SUT itself sends `CM_AMP_MAP.REQ` (SUT-initiated) with a new amplitude map + valid params until `par_TT_amp_map_exchange` expires.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_002` — SUT sends CM_AMP_MAP.REQ with new amp map + valid params until `par_TT_amp_map_exchange` (0.2 s) has expired.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := false`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: RUN on `EvseSlacNeo`; N/A on `EvseSlac` (PIXIT false). The SUT-initiated CM_AMP_MAP.REQ is observed within par_TT_amp_map_exchange (+0.25 s) in a strict window, answered '00'H, and its amlen/AMDATA validated as a well-formed Table A.9 amplitude map.
- **Status**: IMPLEMENTED (`test_secc_cm_amp_map.py`)

## TC_SECC_CMN_VTB_CmAmpMap_003
- **Source**: Table 129, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_003`)
- **Objective**: "Test System executes GoodCase procedure and counts the number of CM_AMP_MAP.REQ repetitions including a new amplitude map and all additional valid parameter without sending a CM_AMP_MAP.CNF message until the TT_match_response timer has expired. Test System then checks the repetition of CM_AMP_MAP.REQ messages and whether it is limited to 2 retries by the SUT." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; Reqs [V2G3-A09-106], [V2G3-A09-109], [V2G3-A09-111], [V2G3-A09-112])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC. 2) SUT sends CM_AMP_MAP.REQ; Test System withholds `CM_AMP_MAP.CNF` until `TT_match_response` expires. 3) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_003()`. 4) Count SUT retries.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_003` — SUT repeats CM_AMP_MAP.REQ, limited to 2 retries.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := false`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: RUN on `EvseSlacNeo`; N/A on `EvseSlac` (PIXIT false). CNF withheld: the SUT-initiated REQ must be retransmitted exactly C_EV_match_retry = 2 times (each within TT_match_response +0.25 s of the previous), then a final silence window (a further REQ would exceed the retry limit, [V2G3-A09-112]).
- **Status**: IMPLEMENTED (`test_secc_cm_amp_map.py`)

## TC_SECC_CMN_VTB_CmAmpMap_004
- **Source**: Table 130, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_004`)
- **Objective**: "Test System executes GoodCase procedure and counts the number of CM_AMP_MAP.REQ repetitions including a new amplitude map and all additional valid parameter after sending an invalid 'result' equals to 'FF'H in the CM_AMP_MAP.CNF messages. Test System then checks the repetition of CM_AMP_MAP.REQ messages and whether it is limited to 2 retries by the SUT." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; Reqs [V2G3-A09-106], [V2G3-A09-109], [V2G3-A09-111], [V2G3-A09-112], [V2G3-A09-114])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC. 2) On SUT CM_AMP_MAP.REQ, reply with `CM_AMP_MAP.CNF` result = 'FF'H (invalid). 3) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_004()`. 4) Count SUT retries.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_004` — SUT repeats CM_AMP_MAP.REQ, limited to 2 retries.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := false`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: RUN on `EvseSlacNeo`; N/A on `EvseSlac` (PIXIT false). Each SUT-initiated REQ is answered with the invalid CM_AMP_MAP.CNF result 'FF'H; the SUT must ignore it ([V2G3-A09-114]) and retransmit, limited to 2 retries as in _003.
- **Status**: IMPLEMENTED (`test_secc_cm_amp_map.py`)

## TC_SECC_CMN_VTB_CmAmpMap_005
- **Source**: Table 131, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_005`)
- **Objective**: "Test System executes GoodCase procedure, establishes a new AVLN and sends an invalid CM_AMP_MAP.REQ message with 'amLen' equals to '00'H and all additional valid parameters. Test System then checks that no CM_AMP_MAP.CNF message is sent by the SUT until TT_match_response timer has expired. This sequence will be repeated for 2 retries." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.3.2; Reqs [V2G3-A09-106], [V2G3-A09-115], [V2G3-A09-113])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC → new AVLN. 2) Send invalid `CM_AMP_MAP.REQ` with amLen = '00'H + valid params. 3) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_005()`. 4) Confirm no CNF until `TT_match_response` expires; repeat for 2 retries.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_005` — SUT sends no CM_AMP_MAP.CNF for the invalid REQ until `TT_match_response` (0.2 s) expires; over 2 retries.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := true`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: RUN on `EvseSlacNeo`; N/A on `EvseSlac` (PIXIT false). Invalid REQ (amlen '0000'H with the full-size AMDATA) sent 3 times; after each, a TT_match_response (+0.25 s) window in which ANY A.9 frame fails ([V2G3-A09-113]: invalid content shall be ignored).
- **Status**: IMPLEMENTED (`test_secc_cm_amp_map.py`)

## TC_SECC_CMN_VTB_CmAmpMap_006
- **Source**: Table 132, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_006`)
- **Objective**: "Test System executes GoodCase procedure, establishes a new AVLN, sends a CM_AMP_MAP.REQ message with a new amplitude map and all additional valid parameters and waits for a valid CM_AMP_MAP.CNF message. Test System then sends another valid CM_AMP_MAP.REQ message and checks that a CM_AMP_MAP.CNF message with 'result' equals to '00'H and all additional valid parameters is sent by the SUT again." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; Reqs [V2G3-A09-106], [V2G3-A09-110], [V2G3-A09-115], [V2G3-A09-116])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC → new AVLN. 2) Send `CM_AMP_MAP.REQ` (new amp map + valid params); wait for valid `CM_AMP_MAP.CNF`. 3) Send a second valid `CM_AMP_MAP.REQ`. 4) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_006()`.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_006` — SUT again sends `CM_AMP_MAP.CNF` result = '00'H + valid params.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := true`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: RUN on `EvseSlacNeo`; N/A on `EvseSlac` (PIXIT false). Two full template exchanges; the SECOND CNF must again be result '00'H ([V2G3-A09-116]); per f_..._006 a TT_match_response timeout FAILS directly (no retransmission retries).
- **Status**: IMPLEMENTED (`test_secc_cm_amp_map.py`)

## TC_SECC_CMN_VTB_CmAmpMap_007
- **Source**: Table 133, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_007`)
- **Objective**: "Test System executes GoodCase procedure, establishes a new AVLN and sends a burst of 3 CM_AMP_MAP.REQ messages with a new amplitude map and all additional valid parameters. Test System then checks that a CM_AMP_MAP.CNF message with 'result' equals to '00'H and all additional valid parameters is sent by the SUT for each request message." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; Reqs [V2G3-A09-106], [V2G3-A09-110], [V2G3-A09-115], [V2G3-A09-116])
- **Precondition**: `f_SECC_CMN_PR_PLCLinkStatus_001` — matched AVLN up.
- **Stimulus/steps**: 1) GoodCase SLAC → new AVLN. 2) Send a burst of 3 `CM_AMP_MAP.REQ` (new amp map + valid params). 3) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_007()`.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_007` — SUT sends a `CM_AMP_MAP.CNF` (result = '00'H + valid params) for each of the 3 requests.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := true`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: RUN on `EvseSlacNeo`; N/A on `EvseSlac` (PIXIT false). Burst of 3 valid template REQs; one CNF result '00'H per request, EACH within its own TT_match_response (+0.25 s) strict window.
- **Status**: IMPLEMENTED (`test_secc_cm_amp_map.py`)

## TC_SECC_CMN_VTB_CmAmpMap_008
- **Source**: Table 134, §8.3.6 (+ Annex C.1.6: `TC_SECC_CMN_VTB_CmAmpMap_008`)
- **Objective**: "Test System executes GoodCase procedure, initiates an amplitude map process with transmission power limitation check and sends a valid SDP request message. Test System then checks that the SUT sends a valid SDP response message. Furthermore the usability of the matched bandwidth (number of allocatable carriers) will be checked after amplitude map process." (Doc ref: ISO 15118-3:2015:IS §A.9.6.1; A.9.6.2; A.9.6.3.2; A.9; A.9.2.1; Reqs [V2G3-A09-106], [V2G3-A09-110], [V2G3-A09-115], [V2G3-A09-01], [V2G3-A09-17])
- **Precondition**: Annex C: `f_SECC_CMN_PR_CmAmpMap_001` (via `preConVerdict`) after `f_SECC_CMN_PR_InitConfiguration_SLAC_001` — an amplitude-map process has been completed as precondition. (body not extracted)
- **Stimulus/steps**: 1) GoodCase + amplitude-map process with TX power limitation check. 2) Send a valid SDP request. 3) (Annex C) `f_SECC_CMN_TB_VTB_CmAmpMap_008()`. 4) Check matched-bandwidth usability (number of allocatable carriers) post amp-map.
- **Expected**: `f_SECC_CMN_TB_VTB_CmAmpMap_008` — SUT sends a valid SDP response; number of allocatable carriers (matched bandwidth) usable after amp-map process.
- **Config/PICS/PIXIT**: Config Id `CF_05_001`; PICS selection: `PICS_CMN_CMN_InitiateCmAmpMap := true`; PIXIT selection: `PIXIT_CMN_CMN_CmAmpMap := true`.
- **SIL feasibility**: RUN on `EvseSlacNeo`; N/A on `EvseSlac` (PIXIT false). Precondition: a completed, CONFIRMED amplitude-map exchange (INCONCLUSIVE on failure); then the SDP request/response is checked (security byte 'No transport security', transport TCP, valid endpoint — the eIM / TLS=false selection of f_SECC_CMN_TB_VTB_SDP_001). The allocatable-carrier bandwidth measurement needs a physical PLC measurement — documented, not asserted.
- **Status**: IMPLEMENTED (`test_secc_cm_amp_map.py`)
