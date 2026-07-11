# TC catalog WAVE 4 — ISO 15118-4 SECC ATS, DC charge-setup message groups

Companion to `tc_catalog_iso4_index.md` and `tc_catalog_iso4_wave3.md`. This
catalog gives the **full per-TC extraction** for the three DC charge-setup
message groups that follow Authorization:

1. **ChargeParameterDiscovery** (§10.2.2.7, Annex E.1.2.7) — 74 TCs (CMN 2 / AC 36 / DC 36)
2. **CableCheck** (§10.2.2.14, Annex E.1.2.14) — 8 TCs (all DC)
3. **PreCharge** (§10.2.2.15, Annex E.1.2.15) — 4 TCs (all DC)

Source standard: `iso-15118-4-2018.pdf` (ISO 15118-4:2018(E)), repo root.
**Printed→physical page offset: PDF page = printed page + 8** (same convention as
the index). Descriptions come from the §10.2.2.x tables; the precondition /
behavior-function names and the exact ResponseCode wiring come from the Annex
E.1.2.x TTCN-3 wrappers.

## SUT / campaign context (unchanged from waves 2/3)

SUT = the EVerest SECC (`Evse15118D20` / `EvseV2G`), DC config
`config-test-conformance-dc.yaml`, **eIM, TLS off, DIN off, no AC, no PnC**, with
the `DCSupplySimulator` (`powersupply_dc`) and `IMDSimulator` (`iso_monitor`,
`selftest_success: true`, `resistance_F_Ohm: 900000`) modules providing the DC
power-electronics / isolation feedback. Config Id for every V2G app-layer SECC TC
is **`CF_04_001`**. Standard formal wrapper for every TC:
`f_SECC_CMN_PR_InitConfiguration_001` → *precondition* → *behavior fn* →
`f_SECC_CMN_PO_InitialState_001` + `f_SECC_CMN_PO_ShutdownConfiguration_001`.

Preconditions chain forward through the DC charge flow, each reusing the previous
group's GoodCase:
`Authorization_001` → `ChargeParameterDiscovery_001` → `CableCheck_001` →
`PreCharge_001` → (PowerDelivery / CurrentDemand — later wave).

### Standardised timers asserted by these groups (Annex A.1)
- **`par_V2G_SECC_Sequence_Timeout` / `V2G_Sequence_Timeout` = 60 s** — sequence-idle
  timeout; the "waits until V2G_Sequence_Timeout" TCs stay silent, then the SUT
  must abort (close TCP).
- **`par_CMN_TCP_Connection_Termination_Timeout` = 5 s** — window in which the SUT
  must close TCP after a failure/timeout. Asserted by every negative and every
  sequence-timeout TC.
- **`par_V2G_EVCC_CableCheck_Timeout` = 40 s** — bounds the CableCheck
  EVSEProcessing `Ongoing`→`Finished` loop (the EV keeps sending CableCheckReq
  while the SUT runs its IMD self-test).
- **`par_V2G_EVCC_PreCharge_Timeout` = 7 s** — bounds the PreCharge voltage-ramp
  loop (`V2G_SECC_PreCharge_Timer` on the SUT side).
- **`V2G_SECC_Ongoing_Timer`** — the SECC-side ChargeParameterDiscovery "Ongoing"
  processing bound (DC_014 drives it to expiry, then asserts TCP close). Like the
  Authorization Ongoing-timer TCs of wave 3, this is not stimulable on the eIM SUT
  (charge params settle to `Finished` immediately).

### Applicability legend (for the DC / eIM / no-TLS / no-PnC SUT)
- **FEASIBLE happy** — reachable GoodCase, positive ResponseCode.
- **FEASIBLE negative** — reachable error case (sequence / unknown-session /
  wrong-energy-transfer-mode / wrong-charge-parameter).
- **FEASIBLE slow(~Ns)** — reachable but waits a 60 s sequence / ongoing timer.
- **N/A AC-cfg** — needs the AC config (all `TC_SECC_AC_*`).
- **DEFERRED PAUSE** — pause/resume (sleep-mode + SLAC cross-layer); deferred.
- **DEFERRED RENEG** — needs a renegotiation precondition (a full DC charge loop
  entered via PowerDelivery(renegotiate) then a new ChargeParameterDiscovery);
  the charge-loop harness is a later wave, so these are deferred.

---

### ChargeParameterDiscovery (§10.2.2.7 / Annex E.1.2.7)

This group covers the `ChargeParameterDiscovery` V2G message (charge-parameter
exchange + SASchedule/salesTariff negotiation, with the EVSEProcessing
`Ongoing`→`Finished` loop) with the SECC as SUT. It holds **74 TCs**: **2 CMN**
(§10.2.2.7.1, Tables 190–191), **36 AC** (§10.2.2.7.2, Tables 192–227) and **36
DC** (§10.2.2.7.3, Tables 228–263); the formal TTCN-3 wrappers are in Annex
E.1.2.7 (PDF 807–832). For a DC / eIM / no-TLS / no-PnC SUT the CMN pair
(sequence-error + sequence-timeout) is feasible, and of the DC set **~20 are
feasible** (the plain happy paths + the three negative ResponseCode checks + one
slow EVSEProcessing-`Ongoing` loop) while **16 are DEFERRED PAUSE** (sleep-mode +
BCB-toggle / B1-B2 wake) and **8 are DEFERRED RENEG** (need a renegotiation /
charge-loop precondition). All 36 AC TCs are AC-config and are listed one-line
only ("AC-config-wave-later").

Precondition for every feasible CPD TC is `f_SECC_CMN_PR_Authorization_001`
(GoodCase through Authorization); in the harness this is `good_case(up_to=
"authorization")`.

#### TC_SECC_CMN_VTB_ChargeParameterDiscovery_001
- **Source**: Table 190 (printed 281 / PDF 289) + Annex E.1.2.7 (PDF 831).
- **Objective**: GoodCase; the Test System sends a valid **ServiceDiscoveryReq
  instead of a ChargeParameterDiscoveryReq** (out-of-sequence).
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_CMN_TB_VTB_ChargeParameterDiscovery_001()`.
- **Expected**: ServiceDiscoveryRes, current SessionID, `FAILED_SequenceError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_ChargingMode := dC`.
- **Feasibility**: FEASIBLE negative.
- **Status**: IMPLEMENTED (test_secc_iso2_charge_parameter_discovery.py) -- PASS d20+v2g (FAILED_SequenceError + close on both stacks)

#### TC_SECC_CMN_VTB_ChargeParameterDiscovery_002
- **Source**: Table 191 (printed 282 / PDF 290) + Annex E.1.2.7 (PDF 832).
- **Objective**: GoodCase; after `AuthorizationRes` (OK / EVSEProcessing Finished)
  the Test System stays silent until **`V2G_Sequence_Timeout`** expires.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_CMN_TB_VTB_ChargeParameterDiscovery_002()`.
- **Expected**: SUT terminates the session (TCP close ≤5 s after the ~60 s timeout).
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_ChargingMode := dC`.
- **Feasibility**: FEASIBLE slow(~60 s).
- **Status**: IMPLEMENTED -- PASS d20+v2g (60 s sequence timeout enforced)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_001
- **Source**: Table 228 (printed 311 / PDF 319) + Annex E.1.2.7 (PDF 818).
- **Objective**: GoodCase; ChargeParameterDiscoveryReq with the current SessionID,
  valid RequestedEnergyTransferMode, **without** MaxEntriesSAScheduleTuple and
  DepartureTime.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_001(fail)`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`, EVSEProcessing `Finished`, valid
  SAScheduleList; if `Ongoing` was seen, loop CPDReq until Finished or `V2G_EVCC_Ongoing_Timer`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, DepartureTime false, MaxEntriesSAScheduleTuple false.
- **Feasibility**: FEASIBLE happy — primary happy-path CPD TC (DC).
- **Status**: IMPLEMENTED -- PASS d20+v2g (Finished in 1 poll, valid SAScheduleList)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_002
- **Source**: Table 229 (printed 312 / PDF 320) + Annex E.1.2.7 (PDF 819).
- **Objective**: GoodCase; ChargeParameterDiscoveryReq with an **invalid SessionID**,
  valid RequestedEnergyTransferMode.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_002()`.
- **Expected**: ChargeParameterDiscoveryRes, `FAILED_UnknownSession`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`.
- **Feasibility**: FEASIBLE negative.
- **Status**: IMPLEMENTED -- XFAIL d20 (no SessionID validation, answers OK); XFAIL v2g (FAILED_UnknownSession sent but TCP kept open >5 s)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_003
- **Source**: Table 230 (printed 312 / PDF 320) + Annex E.1.2.7 (PDF 819).
- **Objective**: GoodCase; ChargeParameterDiscoveryReq with an **invalid /
  mismatched RequestedEnergyTransferMode** (an energy-transfer mode the SUT does
  not offer).
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_003()`.
- **Expected**: ChargeParameterDiscoveryRes, `FAILED_WrongEnergyTransferMode`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`.
- **Feasibility**: FEASIBLE negative.
- **Status**: IMPLEMENTED -- PASS d20 (FAILED_WrongEnergyTransferMode + close); XFAIL v2g (code sent but TCP kept open >5 s)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_004
- **Source**: Table 231 (printed 313 / PDF 321) + Annex E.1.2.7 (PDF 820).
- **Objective**: GoodCase; ChargeParameterDiscoveryReq with a valid mode but an
  **invalid DC_EVChargeParameter — EVMaximumCurrentLimit `-100`**.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_004()`.
- **Expected**: ChargeParameterDiscoveryRes, `FAILED_WrongChargeParameter`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`.
- **Feasibility**: FEASIBLE negative.
- **Status**: IMPLEMENTED -- XFAIL d20 (accepts EVMaximumCurrentLimit -100 with OK -- NEW finding, no DC charge-parameter range validation); XFAIL v2g (FAILED_WrongChargeParameter sent but TCP kept open >5 s)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_005
- **Source**: Table 232 (printed 313 / PDF 321) + Annex E.1.2.7 (PDF 820).
- **Objective**: GoodCase; **initiates a renegotiation** and sends a new
  ChargeParameterDiscoveryReq (valid mode, without MaxEntries/DepartureTime).
- **Precondition**: `f_SECC_DC_PR_PowerDeliveryRenegotiation_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_001(fail)`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, valid scheduleList; loop while `Ongoing`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, Renegotiation true, DepartureTime false, MaxEntries false.
- **Feasibility**: DEFERRED RENEG.
- **Status**: NOT IMPLEMENTED (renegotiation / charge-loop precondition; later wave)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_006
- **Source**: Table 233 (printed 314 / PDF 322) + Annex E.1.2.7 (PDF 821).
- **Objective**: GoodCase; CPDReq valid mode, without MaxEntries, **with DepartureTime**.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_001(fail)`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, valid scheduleList; loop while `Ongoing`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, DepartureTime true, MaxEntries false.
- **Feasibility**: FEASIBLE happy.
- **Status**: IMPLEMENTED -- PASS d20+v2g

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_007
- **Source**: Table 234 (printed 315 / PDF 323) + Annex E.1.2.7 (PDF 821).
- **Objective**: GoodCase; **pause** (SessionStop(Pause)) → sleep → **resume via BCB
  toggle** → CPDReq without MaxEntries/DepartureTime.
- **Precondition**: `f_SECC_DC_PR_SessionStop_001` + `f_SECC_startSleepingPhase` +
  `f_SECC_CMN_PR_AuthorizationPausedSession_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_005()`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, valid scheduleList,
  reusing the SAScheduleTuple selected in the paused session.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, Pause true, CombinedTesting true.
- **Feasibility**: DEFERRED PAUSE.
- **Status**: NOT IMPLEMENTED (pause/resume; deferred)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_008
- **Source**: Table 235 (printed 315 / PDF 323) + Annex E.1.2.7 (PDF 821).
- **Objective**: GoodCase; CPDReq valid mode, without MaxEntries/DepartureTime,
  **salesTariff expected** in the response.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_006(fail)`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, scheduleList + salesTariff; loop while `Ongoing`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`; `PIXIT_SECC_CMN_SalesTariff := salesTariff`.
- **Feasibility**: FEASIBLE happy — but our free-service SUT advertises no
  SalesTariff, so the salesTariff assertion is N/A; the reachable OK/Finished/
  scheduleList is checked.
- **Status**: IMPLEMENTED (salesTariff N/A on this SUT — see test note) -- PASS d20+v2g

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_009
- **Source**: Table 236 (printed 316 / PDF 324) + Annex E.1.2.7 (PDF 822).
- **Objective**: GoodCase; **renegotiation**, new CPDReq without MaxEntries/DepartureTime, salesTariff.
- **Precondition**: `f_SECC_DC_PR_PowerDeliveryRenegotiation_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_006(fail)`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, scheduleList + salesTariff.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, Renegotiation true.
- **Feasibility**: DEFERRED RENEG.
- **Status**: NOT IMPLEMENTED (renegotiation; later wave)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_010
- **Source**: Table 237 (printed 317 / PDF 325) + Annex E.1.2.7 (PDF 822).
- **Objective**: GoodCase; CPDReq valid mode, without MaxEntries, **with DepartureTime**, salesTariff.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_006(fail)`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, scheduleList + salesTariff.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, DepartureTime true; salesTariff.
- **Feasibility**: FEASIBLE happy (salesTariff N/A on this SUT).
- **Status**: IMPLEMENTED -- PASS d20+v2g

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_011
- **Source**: Table 238 (printed 318 / PDF 326) + Annex E.1.2.7 (PDF 822).
- **Objective**: GoodCase; **pause** → **resume via BCB toggle** → CPDReq valid mode, without MaxEntries/DepartureTime.
- **Precondition**: pause/sleep chain. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_007()`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, scheduleList + salesTariff, SAScheduleTuple from previous session.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, Pause true.
- **Feasibility**: DEFERRED PAUSE.
- **Status**: NOT IMPLEMENTED (pause/resume; deferred)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_012
- **Source**: Table 239 (printed 319 / PDF 327) + Annex E.1.2.7 (PDF 823).
- **Objective**: GoodCase; CPDReq valid mode, **with MaxEntriesSAScheduleTuple**, without DepartureTime.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_001(fail)`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, valid scheduleList (MaxEntries considered).
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, MaxEntries true.
- **Feasibility**: FEASIBLE happy.
- **Status**: IMPLEMENTED -- PASS d20+v2g

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_013
- **Source**: Table 240 (printed 319 / PDF 327) + Annex E.1.2.7 (PDF 823).
- **Objective**: GoodCase; CPDReq valid mode, with MaxEntries, without DepartureTime, salesTariff.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_006(fail)`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, scheduleList (MaxEntries considered) + salesTariff.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, MaxEntries true; salesTariff.
- **Feasibility**: FEASIBLE happy (salesTariff N/A on this SUT).
- **Status**: IMPLEMENTED -- PASS d20+v2g

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_014
- **Source**: Table 241 (printed 320 / PDF 328) + Annex E.1.2.7 (PDF 823).
- **Objective**: GoodCase; CPDReq valid mode; verify the **EVSEProcessing `Ongoing`
  repetition loop until `V2G_SECC_Ongoing_Timer` expires on the SUT**, then TCP close.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_008()`.
- **Expected**: repeated ChargeParameterDiscoveryRes with EVSEProcessing `Ongoing`
  until the SUT-side ongoing timer elapses; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`; `PIXIT_SECC_CMN_ChargeParameterDiscoveryOngoing := ongoing`.
- **Feasibility**: FEASIBLE slow — but like Authorization_014 the eIM SUT settles
  charge params to `Finished` immediately, so the SECC Ongoing-timer dwell is not
  stimulable.
- **Status**: IMPLEMENTED -- XFAIL both stacks (Ongoing-timer dwell not stimulable; settles to Finished immediately)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_015
- **Source**: Table 242 (printed 321 / PDF 329) + Annex E.1.2.7 (PDF 823).
- **Objective**: GoodCase; CPDReq valid mode, **with MaxEntries and DepartureTime**, salesTariff.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_006(fail)`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, scheduleList (MaxEntries considered) + salesTariff.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, DepartureTime true, MaxEntries true; salesTariff.
- **Feasibility**: FEASIBLE happy (salesTariff N/A on this SUT).
- **Status**: IMPLEMENTED -- PASS d20+v2g

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_016
- **Source**: Table 243 (printed 322 / PDF 330) + Annex E.1.2.7 (PDF 824).
- **Objective**: GoodCase; CPDReq valid mode, with MaxEntries and DepartureTime.
- **Precondition**: `f_SECC_CMN_PR_Authorization_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_001(fail)`.
- **Expected**: ChargeParameterDiscoveryRes, `OK`/`Finished`, scheduleList (MaxEntries considered).
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, DepartureTime true, MaxEntries true.
- **Feasibility**: FEASIBLE happy.
- **Status**: IMPLEMENTED -- PASS d20+v2g

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_017 .. _022
- **Source**: Tables 244–249 (printed 322–327 / PDF 330–335) + Annex E.1.2.7 (PDF 824–826).
- **Objective (all six)**: GoodCase; **pause** → **resume via BCB toggle** → CPDReq
  with the MaxEntries/DepartureTime/salesTariff combination varying per ordinal;
  the response reuses the SAScheduleTuple selected in the paused session.
- **Precondition**: `f_SECC_DC_PR_SessionStop_001` + `f_SECC_startSleepingPhase` +
  `f_SECC_CMN_PR_AuthorizationPausedSession_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_005/007()`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, Pause true (`PIXIT WakeUp > PICS WakeUp`).
- **Feasibility**: DEFERRED PAUSE.
- **Status**: NOT IMPLEMENTED (pause/resume; deferred)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_023 .. _028
- **Source**: Tables 250–255 (printed 328–332 / PDF 336–340) + Annex E.1.2.7 (PDF 826–828).
- **Objective (all six)**: GoodCase; **initiates a renegotiation** and sends a new
  CPDReq with the MaxEntries/DepartureTime/salesTariff combination varying per ordinal.
- **Precondition**: `f_SECC_DC_PR_PowerDeliveryRenegotiation_001`. Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_001/006(fail)`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, Renegotiation true.
- **Feasibility**: DEFERRED RENEG.
- **Status**: NOT IMPLEMENTED (renegotiation; later wave)

#### TC_SECC_DC_VTB_ChargeParameterDiscovery_029 .. _036
- **Source**: Tables 256–263 (printed 333–339 / PDF 341–347) + Annex E.1.2.7 (PDF 828–831).
- **Objective (all eight)**: GoodCase; **pause** → **resume via B1/B2 transition**
  (`PIXIT_CMN_CMN_WakeUp`) → CPDReq with the MaxEntries/DepartureTime combination
  varying per ordinal; SAScheduleTuple reused from the paused session.
- **Precondition**: pause/sleep chain (`f_SECC_startSleepingPhase(PIXIT_CMN_CMN_WakeUp − 5.0)`).
  Behavior `f_SECC_DC_TB_VTB_ChargeParameterDiscovery_005/007()`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, Pause true (`PIXIT WakeUp < PICS WakeUp`).
- **Feasibility**: DEFERRED PAUSE.
- **Status**: NOT IMPLEMENTED (pause/resume; deferred)

#### TC_SECC_AC_VTB_ChargeParameterDiscovery_001 .. _036 — AC-config-wave-later
§10.2.2.7.2, Tables 192–227 (printed 283–310 / PDF 291–318). The AC subclause
mirrors the DC set (happy paths with MaxEntries/DepartureTime/salesTariff
combinations, the three negatives, the Ongoing-loop, plus BCB-toggle and B1/B2
pause/resume variants) but for AC energy transfer. All 36 need
`config-test-conformance-ac.yaml`. Listed one-line only, all
**N/A AC-cfg (AC-config-wave-later)**; each is present in the test file as a
runtime skip so it appears as a proper NOT RUN row.

#### ChargeParameterDiscovery summary
| Profile | n | feasible (impl) | deferred | N/A AC-cfg |
|---|---|---|---|---|
| CMN | 2 | 2 (001 negative, 002 slow) | 0 | 0 |
| DC | 36 | 12 (001–004, 006, 008, 010, 012–016 incl. 014 xfail) | 24 (8 RENEG: 005/009/023–028; 16 PAUSE: 007/011/017–022/029–036) | 0 |
| AC | 36 | 0 | 0 | 36 |
| **Total** | **74** | **14** | **24** | **36** |

---

### CableCheck (§10.2.2.14 / Annex E.1.2.14)

CableCheck test cases are defined in subclause 10.2.2.14 ("SECC test cases for
CableCheck", §10.2.2.14.1 "DC specific test cases", Tables 360–367) with formal
TTCN-3 wrappers in Annex E.1.2.14 (module `TestCases_SECC_CableCheck`). There are
8 test cases, all DC-only (`TC_SECC_DC_VTB_CableCheck_001..008`). They exercise
the DC cable-insulation (IMD) self-test; none require PnC/TLS (each sets only
`PICS_CMN_CMN_ChargingMode := dC`), so all are feasible against a DC / eIM /
no-TLS / no-PnC SUT — six fast happy/negative, one sequence-timeout (slow), one
CP-state fault. Precondition for every TC is `f_SECC_DC_PR_ChargeParameterDiscovery_001`
(harness: `good_case(up_to="charge_parameters")`).

#### TC_SECC_DC_VTB_CableCheck_001
- **Source**: Table 360 (printed 391 / PDF 399) + Annex E.1 (PDF 861).
- **Objective**: GoodCase; the Test System signals CP State C and sends a
  CableCheckReq with the current SessionID and all mandatory parameters. Checks
  the SUT sends a CableCheckRes with the current SessionID, ResponseCode `OK`,
  EVSEProcessing `Finished` and all mandatory parameters. If a CableCheckRes with
  EVSEProcessing `Ongoing` was received before, the TS sends another CableCheckReq;
  the sequence repeats until the SUT's cable check has finished or
  `V2G_EVCC_CableCheck_Timer` (40 s) has expired.
- **Precondition**: `f_SECC_DC_PR_ChargeParameterDiscovery_001`. Behavior `f_SECC_DC_TB_VTB_CableCheck_001(v_HAL_61851_Listener, fail)`.
- **Expected**: CableCheckRes, `OK`, EVSEProcessing `Ongoing`→`Finished`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, `PICS_SECC_CMN_EvStateInChargeProgress := C`; `PIXIT_SECC_DC_CableCheckOngoing == unknown`.
- **Feasibility**: FEASIBLE happy — primary happy-path CableCheck TC (CP C).
- **Status**: IMPLEMENTED (test_secc_iso2_cable_check.py) -- PASS d20+v2g

#### TC_SECC_DC_VTB_CableCheck_002
- **Source**: Table 361 (printed 391–392 / PDF 399–400) + Annex E.1 (PDF 861).
- **Objective**: as _001 but signals **CP State D** before the CableCheckReq → CableCheckRes, `OK`, `Finished` (Ongoing repeats allowed).
- **Precondition**: `f_SECC_DC_PR_ChargeParameterDiscovery_001`. Behavior `f_SECC_DC_TB_VTB_CableCheck_001(v_HAL_61851_Listener, fail)`.
- **Expected**: CableCheckRes, `OK`, EVSEProcessing `Ongoing`→`Finished`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, `PICS_SECC_CMN_EvStateInChargeProgress := D`.
- **Feasibility**: FEASIBLE happy.
- **Status**: IMPLEMENTED -- PASS d20+v2g -- PASS d20+v2g

#### TC_SECC_DC_VTB_CableCheck_003
- **Source**: Table 362 (printed 392 / PDF 400) + Annex E.1 (PDF 861).
- **Objective**: GoodCase; CP State C/D; the TS sends a valid **ServiceDiscoveryReq
  instead of a CableCheckReq** (sequence error). Checks the SUT sends a
  ServiceDiscoveryRes with the current SessionID, `FAILED_SequenceError`, then
  closes TCP within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_DC_PR_ChargeParameterDiscovery_001`. Behavior `f_SECC_DC_TB_VTB_CableCheck_002(v_HAL_61851_Listener)`.
- **Expected**: ServiceDiscoveryRes, `FAILED_SequenceError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`.
- **Feasibility**: FEASIBLE negative.
- **Status**: IMPLEMENTED -- PASS d20+v2g

#### TC_SECC_DC_VTB_CableCheck_004
- **Source**: Table 363 (printed 392–393 / PDF 400–401) + Annex E.1 (PDF 861).
- **Objective**: GoodCase; CP State C/D; CableCheckReq with an **invalid SessionID**.
  Checks CableCheckRes with a valid SessionID, `FAILED_UnknownSession`, then TCP close ≤5 s.
- **Precondition**: `f_SECC_DC_PR_ChargeParameterDiscovery_001`. Behavior `f_SECC_DC_TB_VTB_CableCheck_003(v_HAL_61851_Listener)`.
- **Expected**: CableCheckRes, `FAILED_UnknownSession`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`.
- **Feasibility**: FEASIBLE negative.
- **Status**: IMPLEMENTED -- XFAIL d20 (no SessionID validation, answers OK); XFAIL v2g (FAILED_UnknownSession sent but TCP kept open >5 s) [repeats wave-2/3 finding]

#### TC_SECC_DC_VTB_CableCheck_005
- **Source**: Table 364 (printed 393 / PDF 401) + Annex E.1 (PDF 862).
- **Objective**: GoodCase; after a ChargeParameterDiscoveryRes (`OK`, `Finished`,
  valid scheduleList) the TS stays silent until **`V2G_Sequence_Timeout`** expires.
  Checks the SUT closes TCP within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_DC_PR_ChargeParameterDiscovery_001`. Behavior `f_SECC_DC_TB_VTB_CableCheck_004()`.
- **Expected**: TCP close ≤5 s after the ~60 s timeout.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`.
- **Feasibility**: FEASIBLE slow(~60 s).
- **Status**: IMPLEMENTED -- PASS d20+v2g (60 s sequence timeout enforced)

#### TC_SECC_DC_VTB_CableCheck_006
- **Source**: Table 365 (printed 393–394 / PDF 401–402) + Annex E.1 (PDF 862).
- **Objective**: GoodCase; CableCheckReq with the current SessionID → CableCheckRes
  `OK`, `Finished`; the **repetition of the CableCheck sequence** (EVSEProcessing
  `Ongoing`) is checked until finished or `V2G_EVCC_CableCheck_Timer` expires.
- **Precondition**: `f_SECC_DC_PR_ChargeParameterDiscovery_001`. Behavior `f_SECC_DC_TB_VTB_CableCheck_001(v_HAL_61851_Listener, fail)`.
- **Expected**: CableCheckRes, `OK`, EVSEProcessing `Ongoing`→`Finished`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, `PICS_SECC_CMN_EvStateInChargeProgress := C` (objective text mentions CP D but PICS lists C — uncertain, verify); `PIXIT_SECC_DC_CableCheckOngoing == ongoing`.
- **Feasibility**: FEASIBLE happy (repeated Ongoing).
- **Status**: IMPLEMENTED -- PASS d20+v2g

#### TC_SECC_DC_VTB_CableCheck_007
- **Source**: Table 366 (printed 394 / PDF 402) + Annex E.1 (PDF 862).
- **Objective**: as _006 but signals **CP State D**; repetition checked until finished or `V2G_EVCC_CableCheck_Timer` expires → CableCheckRes `OK`, `Finished`.
- **Precondition**: `f_SECC_DC_PR_ChargeParameterDiscovery_001`. Behavior `f_SECC_DC_TB_VTB_CableCheck_001(v_HAL_61851_Listener, fail)`.
- **Expected**: CableCheckRes, `OK`, EVSEProcessing `Ongoing`→`Finished`.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`, `PICS_SECC_CMN_EvStateInChargeProgress := D`; `PIXIT_SECC_DC_CableCheckOngoing == ongoing`.
- **Feasibility**: FEASIBLE happy.
- **Status**: IMPLEMENTED -- PASS d20+v2g -- PASS d20+v2g

#### TC_SECC_DC_VTB_CableCheck_008
- **Source**: Table 367 (printed 394–395 / PDF 402–403) + Annex E.1 (PDF 863).
- **Objective**: GoodCase; the TS signals **no CP State C or D** and sends a
  CableCheckReq. Checks the SUT sends a CableCheckRes with the current SessionID,
  ResponseCode `FAILED`, then closes TCP within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_DC_PR_ChargeParameterDiscovery_001`. Behavior `f_SECC_DC_TB_VTB_CableCheck_005()`.
- **Expected**: CableCheckRes, `FAILED`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC` (requires holding the CP off both State C and D).
- **Feasibility**: FEASIBLE negative (needs CP-state gating of the isolation test).
- **Status**: IMPLEMENTED -- XFAIL both (SIL CP-wire model does not gate the isolation test on the EV CP state; SUT answers OK)

#### CableCheck summary
| n | feasible | status |
|---|----------|--------|
| 001 | happy (CP C) | PASS d20+v2g |
| 002 | happy (CP D) | PASS d20+v2g |
| 003 | negative (sequence) | PASS d20+v2g |
| 004 | negative (unknown session) | XFAIL both (no SessionID validation / no close) |
| 005 | slow (~60 s sequence timeout) | PASS d20+v2g |
| 006 | happy (repetition) | PASS d20+v2g |
| 007 | happy (CP D, repetition) | PASS d20+v2g |
| 008 | negative (no CP C/D) | XFAIL both (CP state not gated in SIL) |

---

### PreCharge (§10.2.2.15 / Annex E.1.2.15)

PreCharge test cases are defined in subclause 10.2.2.15 ("SECC test cases for
PreCharge", §10.2.2.15.1 "DC specific test cases", Tables 368–371) with formal
TTCN-3 wrappers in Annex E.1.2.15 (module `TestCases_SECC_PreCharge`). There are 4
test cases, all DC-only (`TC_SECC_DC_VTB_PreCharge_001..004`). They cover the DC
pre-charge voltage ramp and its error/timeout handling; none require PnC/TLS (each
sets only `PICS_CMN_CMN_ChargingMode := dC`), so all are feasible against a DC /
eIM / no-TLS / no-PnC SUT — one happy, two negative, one sequence-timeout (slow).
Precondition for every TC is `f_SECC_DC_PR_CableCheck_001` (harness:
`good_case(up_to="cable_check")`).

#### TC_SECC_DC_VTB_PreCharge_001
- **Source**: Table 368 (printed 395 / PDF 403) + Annex E.1 (PDF 863).
- **Objective**: GoodCase; the TS sends a PreChargeReq with the current SessionID,
  target voltage and current and all mandatory parameters. Checks the SUT sends a
  PreChargeRes with the current SessionID, ResponseCode `OK`, EVSEStatusCode
  `EVSE_Ready` and all mandatory parameters. If the TS sends another valid
  PreChargeReq the SUT shall respond again; the sequence repeats until the required
  voltage has been reached or `V2G_EVCC_PreCharge_Timer` (7 s) has expired.
- **Precondition**: `f_SECC_DC_PR_CableCheck_001`. Behavior `f_SECC_DC_TB_VTB_PreCharge_001(fail)`.
- **Expected**: PreChargeRes, `OK`, EVSEStatusCode `EVSE_Ready`, EVSEPresentVoltage rising toward target.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`.
- **Feasibility**: FEASIBLE happy — primary happy-path PreCharge TC.
- **Status**: IMPLEMENTED (test_secc_iso2_pre_charge.py) -- PASS d20+v2g

#### TC_SECC_DC_VTB_PreCharge_002
- **Source**: Table 369 (printed 396 / PDF 404) + Annex E.1 (PDF 863).
- **Objective**: GoodCase; the TS sends a valid **ServiceDiscoveryReq instead of a
  PreChargeReq** (sequence error). Checks ServiceDiscoveryRes with the current
  SessionID, `FAILED_SequenceError`, then TCP close ≤5 s.
- **Precondition**: `f_SECC_DC_PR_CableCheck_001`. Behavior `f_SECC_DC_TB_VTB_PreCharge_002()`.
- **Expected**: ServiceDiscoveryRes, `FAILED_SequenceError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`.
- **Feasibility**: FEASIBLE negative.
- **Status**: IMPLEMENTED -- PASS d20+v2g (d20 answers with the charge-loop response type carrying FAILED_SequenceError)

#### TC_SECC_DC_VTB_PreCharge_003
- **Source**: Table 370 (printed 396 / PDF 404) + Annex E.1 (PDF 863–864).
- **Objective**: GoodCase; PreChargeReq with an **invalid SessionID**, target
  voltage/current. Checks PreChargeRes with a valid SessionID,
  `FAILED_UnknownSession`, then TCP close ≤5 s.
- **Precondition**: `f_SECC_DC_PR_CableCheck_001`. Behavior `f_SECC_DC_TB_VTB_PreCharge_003()`.
- **Expected**: PreChargeRes, `FAILED_UnknownSession`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`.
- **Feasibility**: FEASIBLE negative.
- **Status**: IMPLEMENTED -- XFAIL d20 (no SessionID validation, answers OK); XFAIL v2g (FAILED_UnknownSession sent but TCP kept open >5 s)

#### TC_SECC_DC_VTB_PreCharge_004
- **Source**: Table 371 (printed 396–397 / PDF 404–405) + Annex E.1 (PDF 864).
- **Objective**: GoodCase; after the preceding response (the table text names a
  CableCheckRes; for a PreCharge sequence-timeout this is the CableCheck done state
  — uncertain, verify) the TS stays silent until **`V2G_Sequence_Timeout`** expires.
  Checks the SUT closes TCP within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_DC_PR_CableCheck_001`. Behavior `f_SECC_DC_TB_VTB_PreCharge_004()`.
- **Expected**: TCP close ≤5 s after the ~60 s timeout.
- **Config/PICS/PIXIT**: `CF_04_001`; `dC`.
- **Feasibility**: FEASIBLE slow(~60 s).
- **Status**: IMPLEMENTED -- PASS d20+v2g (60 s sequence timeout enforced)

#### PreCharge summary
| n | feasible | status |
|---|----------|--------|
| 001 | happy (voltage ramp) | PASS d20+v2g |
| 002 | negative (sequence) | PASS d20+v2g |
| 003 | negative (unknown session) | XFAIL both (no SessionID validation / no close) |
| 004 | slow (~60 s sequence timeout) | PASS d20+v2g |

---

## Implementation results (2026-07-11, SIL rig, both stacks)

Test files: `test_secc_iso2_charge_parameter_discovery.py`,
`test_secc_iso2_cable_check.py`, `test_secc_iso2_pre_charge.py`. Live TCs are
parametrized d20+v2g; deferred (PAUSE/RENEG) and AC TCs are runtime skips that
still appear as NOT RUN rows.

Empirical SUT behaviour (both stacks):
- ChargeParameterDiscovery settles to `EVSEProcessing = Finished` in one poll with
  a valid SAScheduleList (single SAScheduleTuple, one PMaxScheduleEntry, no
  SalesTariff — free service); DC_EVSEChargeParameter present with EVSE
  max/min voltage/current + peak-current-ripple.
- CableCheck runs the IMDSimulator self-test (isolation Valid, R_F 900000) and
  reaches `Finished` within a couple of polls.
- PreCharge ramps the DCSupplySimulator toward the EV target voltage and settles
  within the ~7 s PreCharge timer.

Per-group pytest tally (live TCs parametrized d20+v2g):

| Group | pass | xfail | skip (deferred / AC) | collected |
|---|---|---|---|---|
| ChargeParameterDiscovery | 21 | 7 | 60 (24 deferred RENEG/PAUSE + 36 AC) | 88 |
| CableCheck | 12 | 4 | 0 | 16 |
| PreCharge | 6 | 2 | 0 | 8 |
| **total** | **39** | **13** | **60** | **112** |

SUT deviations found (xfail-tracked; finding numbers cross-reference the
`tc_catalog_iso4_wave3.md` "SUT deviations found" list):
1. **No SessionID validation** (wave-3 finding #2 repeats) — CPD DC_002 /
   CableCheck_004 / PreCharge_003: d20 answers OK instead of
   FAILED_UnknownSession (v2g sends FAILED_UnknownSession but see #2).
2. **v2g responds FAILED_\* but keeps TCP open** past the 5 s termination window
   (wave-3 finding #3 repeats) — CPD DC_002/003/004, CableCheck_004,
   PreCharge_003; only the 60 s sequence timeout ends the session.
3. **d20 close-without-FAILED_SequenceError did NOT recur in wave 4** (wave-3
   finding #1): all wave-4 sequence-error TCs (CPD CMN_001, CableCheck_003,
   PreCharge_002) PASS on d20 — it responds FAILED_SequenceError and closes.
   Caveat: in the PreCharge state d20 carries the FAILED_SequenceError in a
   **current-state response message type** (PowerDelivery/CurrentDemand/
   WeldingDetection/SessionStop Res family), not the ServiceDiscoveryRes echo the
   -4 ATS describes; the TCs assert the ResponseCode, so this passes, but it is a
   message-type deviation to keep an eye on.
4. **NEW — d20 does not validate the DC_EVChargeParameter range** (CPD DC_004):
   an EVMaximumCurrentLimit of −100 A is accepted with OK instead of
   FAILED_WrongChargeParameter. (v2g sends FAILED_WrongChargeParameter but keeps
   TCP open, #2.) d20 DOES validate RequestedEnergyTransferMode (DC_003 passes:
   FAILED_WrongEnergyTransferMode + close).
5. **SECC Ongoing-timer dwell not stimulable** (CPD DC_014; wave-3 finding #5
   analogue) — charge parameters settle to EVSEProcessing Finished immediately.
6. **NEW (SIL-model limitation) — CP state does not gate the isolation test**
   (CableCheck_008): with the CP held off State C/D the SUT still runs the cable
   check and answers OK; the FAILED case cannot be stimulated on the SIL rig.

All four 60 s sequence-timeout TCs (CPD CMN_002, CableCheck_005, PreCharge_004 ×
both stacks) PASS — both stacks enforce V2G_Sequence_Timeout in the DC
charge-setup states. Measured actuals: the CableCheck IMD self-test reaches
Finished in ~1–3 polls (well inside the 40 s V2G_EVCC_CableCheck_Timeout budget);
PreCharge reaches the 400 V target in ~1–2 polls (inside the 7 s
V2G_SECC_PreCharge_Timer).
