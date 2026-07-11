# TC catalog WAVE 7 — ISO 15118-4 SECC ATS, AC-specific message groups

Companion to `tc_catalog_iso4_index.md` and the wave-3/4/5/6 catalogs. This
catalog gives the **full per-TC extraction** for the five AC-specific SECC TC
groups for the ISO 15118-2 messages, run against the AC SUT config:

1. **ChargeParameterDiscovery AC** (§10.2.2.7.2, Annex E.1.2.7) — 36 TCs (Tables 192–227)
2. **PowerDelivery AC** (§10.2.2.8.1, Annex E.1.2.8) — 14 TCs (Tables 264–277)
3. **ChargingStatus** (§10.2.2.12.1, Annex E.1.2.12) — 9 TCs, AC-only (Tables 337–345)
4. **SessionStop AC** (§10.2.2.11.1, Annex E.1.2.11) — 4 TCs (Tables 324–327)
5. **MeteringReceipt AC** (§10.2.2.13.1, Annex E.1.2.13) — 7 TCs (Tables 346–352)

Source standard: `iso-15118-4-2018.pdf` (ISO 15118-4:2018(E)), repo root.
**Printed→physical page offset: PDF page = printed page + 8.**

## SUT / campaign context (AC config)

SUT = the EVerest SECC (`Evse15118D20` = "d20" / `EvseV2G` = "v2g"), **AC config
`config-test-conformance-ac.yaml`**, **eIM, TLS off, DIN off (DIN is DC-only), no
PnC**. connector_1 EvseManager `charge_mode: AC`, `ac_hlc_enabled: true`,
`ac_hlc_use_5percent: true`, `ac_nominal_voltage: 230`, `ac_enforce_hlc: false`,
`ev_receipt_required: false`; three-phase grid (`phase_count: 3`, `fuse_limit_A:
16`). No DC power-electronics modules (`powersupply_dc` / `iso_monitor` dropped).
Config Id for every V2G app-layer SECC TC is **`CF_04_001`**;
`PICS_CMN_CMN_ChargingMode := aC`.

**The AC session flow has NO CableCheck / PreCharge / WeldingDetection:**
`… Authorization → ChargeParameterDiscovery(AC) → PowerDelivery(Start)` (SUT
closes its AC contactors) `→ ChargingStatus loop → PowerDelivery(Stop) →
SessionStop(Terminate)`. Verified end-to-end on **both** stacks in the SIL.

### Standardised timers (Annex A.1) — same as the DC waves
- `V2G_Sequence_Timeout` = 60 s (sequence-idle abort); `par_CMN_TCP_Connection_
  Termination_Timeout` = 5 s (post-failure TCP close window); `par_TP_match_leave`
  = 1 s (SessionStop data-link teardown).

### Applicability legend
- **FEASIBLE happy / negative / slow(~60 s)** — as the DC waves.
- **FEASIBLE discovery** — SUT-optional (renegotiation); discovered empirically.
- **N/A PnC** — the whole MeteringReceipt group + the ChargingStatus/CurrentDemand
  ReceiptRequired twins (needs pnC + ReceiptRequired).
- **DEFERRED RENEG** — needs a renegotiation → ChargeParameterDiscovery → charge
  loop chain; deferred.
- **DEFERRED PAUSE** — pause/resume (sleep-mode + SLAC cross-layer); deferred.

### Harness / bridge additions (this wave)

`exi_codec_bridge` (`applications/exi_codec_bridge/main.cpp`):
- `AC_EVChargeParameter` **encode** in ChargeParameterDiscoveryReq (EAmount /
  EVMaxVoltage / EVMaxCurrent / EVMinCurrent + optional DepartureTime).
- `AC_EVSEChargeParameter` **decode** in ChargeParameterDiscoveryRes (AC_EVSEStatus
  + EVSENominalVoltage + EVSEMaxCurrent).
- `AC_EVSEStatus` decode helper (NotificationMaxDelay / EVSENotification / RCD).
- **ChargingStatusReq** encode (empty body) + **ChargingStatusRes** decode (EVSEID,
  SAScheduleTupleID, AC_EVSEStatus, optional EVSEMaxCurrent / MeterInfo /
  ReceiptRequired). Selftest roundtrips for the AC CPD and ChargingStatus messages;
  `--selftest` green, build clean.

`harness/v2g.py` + `harness/test_ev.py`:
- `charge_parameter_discovery(...)` builds an `AC_EVChargeParameter` when the
  energy-transfer mode starts with `AC` (else DC, as before).
- `power_delivery(..., dc=True)` — `dc=False` omits the DC_EVPowerDeliveryParameter
  (AC PowerDeliveryReq has no energy-transfer-specific parameter).
- `charging_status()` / `charging_status_loop()` (+ async wrappers) — the AC charge
  loop, analogue of `current_demand` / `current_demand_loop`.
- `good_case(up_to=…, ac=True)` — AC branch: ChargeParameterDiscovery(AC) →
  set CP C → PowerDelivery(Start) → ChargingStatus loop → PowerDelivery(Stop) →
  CP B → SessionStop. Phases: `charge_parameters`, `power_delivery_start`,
  `charging_status`, `power_delivery_stop`, `session_stop`.

---

## 1. ChargeParameterDiscovery AC — §10.2.2.7.2 / Annex E.1.2.7

36 TCs (Tables 192–227). The AC set **mirrors the DC set but with a shifted
ordinal scheme** (the negatives are 003/004/005 and renegotiation is 002, whereas
DC used 002/003/004 and 005). Precondition for the feasible ones is
`f_SECC_CMN_PR_Authorization_001` (harness `good_case(up_to="authorization",
ac=True)`). AC energy transfer uses an `AC_EVChargeParameter`
(EAmount/EVMaxVoltage/EVMaxCurrent/EVMinCurrent); the response carries an
`AC_EVSEChargeParameter` with **EVSENominalVoltage 230 V** (ac_nominal_voltage)
and an AC_EVSEStatus.

| TC | Table | Objective | Behavior fn | Feasibility |
|---|---|---|---|---|
| 001 | 192 | happy, no MaxEntries/DepartureTime | _001 | FEASIBLE happy (primary) |
| 002 | 193 | renegotiation, no MaxEntries/DepartureTime | _001 | DEFERRED RENEG |
| 003 | 194 | invalid SessionID → FAILED_UnknownSession + close | _002 | FEASIBLE negative |
| 004 | 195 | invalid ETM `dC_extended` → FAILED_WrongEnergyTransferMode + close | _003 | FEASIBLE negative |
| 005 | 196 | EVMaxCurrent `-100` → FAILED_WrongChargeParameter + close | _004 | FEASIBLE negative |
| 006 | 197 | DepartureTime + salesTariff | _006 | FEASIBLE happy |
| 007 | 198 | pause (BCB toggle) | _005 | DEFERRED PAUSE |
| 008 | 199 | salesTariff | _006 | FEASIBLE happy |
| 009 | 200 | renegotiation + salesTariff | _006 | DEFERRED RENEG |
| 010 | 201 | DepartureTime + salesTariff | _006 | FEASIBLE happy |
| 011 | 202 | pause (BCB toggle) | _007 | DEFERRED PAUSE |
| 012 | 203 | MaxEntries, no DepartureTime | _001 | FEASIBLE happy |
| 013 | 204 | MaxEntries + salesTariff | _006 | FEASIBLE happy |
| 014 | 205 | Ongoing-timer expiry, then close | _008 | FEASIBLE (xfail, not stimulable) |
| 015 | 206 | MaxEntries + DepartureTime + salesTariff | _006 | FEASIBLE happy |
| 016 | 207 | MaxEntries + DepartureTime | _001 | FEASIBLE happy |
| 017–022 | 208–213 | pause (BCB toggle) variants | _005/_007 | DEFERRED PAUSE |
| 023–028 | 214–219 | renegotiation variants | _001/_006 | DEFERRED RENEG |
| 029–036 | 220–227 | pause (B1/B2 transition) variants | _005/_007 | DEFERRED PAUSE |

Split: **12 feasible** (001/003/004/005/006/008/010/012/013/014/015/016 — 8 happy,
3 negatives, 014 xfail), **8 DEFERRED RENEG** (002/009/023–028), **16 DEFERRED
PAUSE** (007/011/017–022/029–036). Every deferred TC is a runtime-skip row.

---

## 2. PowerDelivery AC — §10.2.2.8.1 / Annex E.1.2.8

14 TCs (Tables 264–277). **AC PowerDeliveryReq carries no energy-transfer-specific
parameter** (no DC_EVPowerDeliveryParameter). ChargeProgress=Start with CP State
C/D closes the SUT contactors. Behavior-fn numbering shared AC/DC: `_001`=OK,
`_002`=SequenceError, `_003`=UnknownSession, `_004`=ChargingProfileInvalid,
`_005`=TariffSelectionInvalid, `_006`=FAILED (invalid renegotiate),
`f_SECC_CMN_TB_VTB_PowerDelivery_001`=sequence-timeout.

| TC | Table | ChargeProgress | Precondition (harness phase) | Expected | Feasibility |
|---|---|---|---|---|---|
| 001 | 264 | Start (CP C) | ChargeParameterDiscovery (`power_delivery_start`) | PowerDeliveryRes OK | FEASIBLE happy |
| 002 | 265 | Start (CP D) | ChargeParameterDiscovery (`charge_parameters`+CP D) | PowerDeliveryRes OK | FEASIBLE happy |
| 003 | 266 | Renegotiate | ChargingStatus loop (`charging_status`) | PowerDeliveryRes OK | FEASIBLE discovery |
| 004 | 267 | Start after reneg | ChargeParameterDiscoveryRenegotiation | PowerDeliveryRes OK | DEFERRED RENEG |
| 005 | 268 | Stop (+CP B) | ChargingStatus loop (`charging_status`) | PowerDeliveryRes OK | FEASIBLE happy |
| 006 | 269 | Start (wrong msg) | ChargeParameterDiscovery | ServiceDiscoveryRes FAILED_SequenceError + close | FEASIBLE negative |
| 007 | 270 | Stop (wrong msg) | ChargingStatus loop | ServiceDiscoveryRes FAILED_SequenceError + close | FEASIBLE negative |
| 008 | 271 | Start, bad SessionID | ChargeParameterDiscovery (+CP C) | PowerDeliveryRes FAILED_UnknownSession + close | FEASIBLE negative |
| 009 | 272 | Stop, bad SessionID | ChargingStatus loop | PowerDeliveryRes FAILED_UnknownSession + close | FEASIBLE negative |
| 010 | 273 | Start, invalid ChargingProfile | ChargeParameterDiscovery (+CP C) | PowerDeliveryRes FAILED_ChargingProfileInvalid + close | FEASIBLE negative |
| 011 | 274 | Start, invalid SAScheduleTupleID | ChargeParameterDiscovery (+CP C) | PowerDeliveryRes FAILED_TariffSelectionInvalid + close | FEASIBLE negative |
| 012 | 275 | (silent) | ChargeParameterDiscovery | close after V2G_Sequence_Timeout | FEASIBLE slow(~60 s) |
| 013 | 276 | (silent) | ChargingStatus loop | close after V2G_Sequence_Timeout | FEASIBLE slow(~60 s) |
| 014 | 277 | Renegotiate, no prior Start | ChargeParameterDiscovery | PowerDeliveryRes FAILED + close | FEASIBLE negative |

Split: **13 feasible**, **1 DEFERRED RENEG** (004). Renegotiation (003) is
discovered empirically (both stacks answer OK → supported).

---

## 3. ChargingStatus — §10.2.2.12.1 / Annex E.1.2.12  (AC-only)

9 TCs (Tables 337–345), the AC analogue of DC CurrentDemand. ChargingStatusReq is
an **empty body**; ChargingStatusRes carries EVSEID, SAScheduleTupleID, an
**AC_EVSEStatus** (NotificationMaxDelay, EVSENotification, RCD), optional
EVSEMaxCurrent / MeterInfo / ReceiptRequired. Precondition
`f_SECC_AC_PR_PowerDeliveryStart_001` (harness `good_case(up_to=
"power_delivery_start", ac=True)`).

| TC | Table | Objective | Expected | Feasibility |
|---|---|---|---|---|
| 001 | 337 | happy; ReceiptRequired false | ChargingStatusRes OK, RR false, AC_EVSEStatus | FEASIBLE happy |
| 002 | 338 | pnC, ReceiptRequired true | ChargingStatusRes OK, RR true | N/A PnC |
| 003 | 339 | ServiceDiscoveryReq instead | ServiceDiscoveryRes FAILED_SequenceError + close | FEASIBLE negative |
| 004 | 340 | invalid SessionID | ChargingStatusRes FAILED_UnknownSession + close | FEASIBLE negative |
| 005 | 341 | silent after PowerDeliveryRes | close after V2G_Sequence_Timeout | FEASIBLE slow(~60 s) |
| 006 | 342 | happy + MeterInfo | ChargingStatusRes OK, RR false, MeterInfo | FEASIBLE happy (MeterInfo N/A) |
| 007 | 343 | pnC, RR true, MeterInfo | ChargingStatusRes OK, RR true | N/A PnC |
| 008 | 344 | happy + MeterInfo incl MeterReading | ChargingStatusRes OK, RR false | FEASIBLE happy (MeterInfo N/A) |
| 009 | 345 | pnC, RR true, MeterInfo incl MeterReading | ChargingStatusRes OK, RR true | N/A PnC |

Behavior fns: 001→_001, 003→_002, 004→_003, 005→sequence-timeout, 006/008→_005;
002/007/009 pnC. Split: **6 feasible** (001/003/004/005/006/008), **3 N/A PnC**
(002/007/009). MeterInfo (006/008) is PIXIT-driven; the free-service SUT may omit
it, so only the reachable OK + AC_EVSEStatus is asserted.

---

## 4. SessionStop AC — §10.2.2.11.1 / Annex E.1.2.11

4 TCs (Tables 324–327), all ChargingSession=Terminate. **No WeldingDetection group
on AC** — all four use precondition `f_SECC_AC_PR_PowerDeliveryStop_001` (harness
`good_case(up_to="power_delivery_stop", ac=True)`).

| TC | Table | Objective | Expected | Feasibility |
|---|---|---|---|---|
| 001 | 324 | Terminate | SessionStopRes OK, data-link close (par_TP_match_leave) | FEASIBLE happy |
| 002 | 325 | ServiceDiscoveryReq instead | ServiceDiscoveryRes FAILED_SequenceError + close | FEASIBLE negative |
| 003 | 326 | invalid SessionID | SessionStopRes FAILED_UnknownSession + close | FEASIBLE negative |
| 004 | 327 | silent after PowerDeliveryRes | close after V2G_Sequence_Timeout | FEASIBLE slow(~60 s) |

Behavior fns: 001→_001, 002→_002, 003→_003, 004→sequence-timeout. All 4 feasible.

---

## 5. MeteringReceipt AC — §10.2.2.13.1 / Annex E.1.2.13

7 TCs (Tables 346–352). **The entire group is N/A for this eIM SUT.** Every TC
sets `PICS_CMN_CMN_IdentificationMode := pnC` and `PIXIT_SECC_CMN_ReceiptRequired
:= true`: MeteringReceipt is reachable only when the SUT set ReceiptRequired=true
in a prior ChargingStatusRes. Precondition `f_SECC_AC_PR_ChargingStatus_001`.

| TC | Table | Objective | Feasibility |
|---|---|---|---|
| 001 | 346 | valid signature, SessionID, SAScheduleTupleID, MeterInfo | N/A PnC (empirically discovered) |
| 002 | 347 | ServiceDiscoveryReq instead | N/A PnC |
| 003 | 348 | valid signature, invalid SessionID | N/A PnC |
| 004 | 349 | valid signature, invalid MeterReading | N/A PnC |
| 005 | 350 | silent after ChargingStatusRes (RR false) | N/A PnC |
| 006 | 351 | invalid signature (wrong key) | N/A PnC |
| 007 | 352 | invalid signature (tampered body) | N/A PnC |

AC_001 is implemented as an **empirical-discovery** test: it drives the AC
ChargingStatus loop and confirms the SUT sets ReceiptRequired=false in every
ChargingStatusRes (it never requests a receipt), then gates the case N/A with that
evidence. AC_002–007 are gated N/A without booting.

---

## Implementation results (2026-07-11, SIL rig, both stacks, config-test-conformance-ac.yaml)

Test files: `test_secc_iso2_ac_charge_parameter_discovery.py`,
`test_secc_iso2_ac_power_delivery.py`, `test_secc_iso2_charging_status.py`,
`test_secc_iso2_ac_session_stop.py`, `test_secc_iso2_ac_metering_receipt.py`.
Live TCs are parametrized d20+v2g (via the `iso_implementation` fixture);
deferred (RENEG/PAUSE), N/A-PnC TCs are runtime skips that still appear as NOT RUN
rows.

**The AC HLC charge loop works end-to-end on BOTH stacks** (SLAC → SDP → SAP →
SessionSetup → ServiceDiscovery → PaymentServiceSelection → Authorization →
ChargeParameterDiscovery(AC) → PowerDelivery(Start) closes contactors →
ChargingStatus loop → PowerDelivery(Stop) → SessionStop(Terminate)). CPD settles
to EVSEProcessing Finished in one poll with a valid SAScheduleList and an
AC_EVSEChargeParameter (EVSENominalVoltage 230 V, AC_EVSEStatus). ChargingStatusRes
carries AC_EVSEStatus + EVSEID + SAScheduleTupleID; ReceiptRequired is never set.

### Per-group collection (exact `--collect-only`) + live behaviour

| Group | collected | live d20+v2g rows | runtime-skip rows | notes |
|---|---|---|---|---|
| ChargeParameterDiscovery AC | 48 | 24 (12 ×2) | 24 (8 RENEG + 16 PAUSE) | 8 happy PASS; 003/005 per #1/#4; 004 #F-AC-1; 014 #5 |
| PowerDelivery AC | 27 | 26 (13 ×2) | 1 (RENEG 004) | Start/Stop/Renegotiate PASS; negatives per #1/#2 |
| ChargingStatus | 15 | 12 (6 ×2) | 3 (PnC 002/007/009) | 001/003/006/008 PASS; 004 #1; seq-timeout PASS |
| SessionStop AC | 8 | 8 (4 ×2) | 0 | 001 PASS; 002 #3(d20); 003 #1; seq-timeout PASS |
| MeteringReceipt AC | 8 | 2 (001 ×2, discovery→N/A) | 6 (PnC 002–007) | 001 skips N/A with evidence (#6) |
| **total** | **106** | | | |

Representative live results verified on both stacks: CPD 001/006/008/010/012/013
/015/016 PASS; 003 xfail #1 (d20 no-session-validation; v2g #2 no-close);
004 PASS d20 / xfail **#F-AC-1** v2g; 005 xfail #4; 014 xfail #5. PowerDelivery
001/002/003/005/006/007/010/011 PASS; 008/009 xfail #1; 014 xfail #4;
v2g negatives xfail #2. ChargingStatus 001/003/006/008 PASS, 005 PASS (60 s),
004 xfail #1. SessionStop 001 PASS, 002 xfail #3 (d20), 003 xfail #1, 004 PASS
(60 s); v2g SessionStop 002/003 PASS (v2g closes in the terminal state).
MeteringReceipt 001 skipped N/A (ReceiptRequired=false in all 5 ChargingStatusRes).

### SUT deviations found (xfail-tracked). Finding numbers cross-reference the
### wave-3/4/5 app-layer "SUT deviations found" lists; F-AC-1 is new (AC-specific).

1. **No SessionID validation** (wave-3 #2 / wave-4 #1 / wave-5 #1 repeats) —
   CPD_003, ChargingStatus_004, PowerDelivery_008/009, SessionStop_003: **d20**
   answers OK instead of FAILED_UnknownSession.
2. **v2g responds FAILED_\* but keeps TCP open** past the 5 s termination window
   (wave-3 #3 / wave-4 #2 / wave-5 #2 repeats) — the CPD/PowerDelivery negatives on
   the EvseV2G stack; only the 60 s sequence timeout ends the session. (SessionStop
   002/003 on v2g DO close — the terminal SessionStop state closes correctly.)
3. **d20 closes TCP without first sending FAILED_SequenceError in the SessionStop
   state** (wave-5 #3) — SessionStop_002: d20 closes the connection instead of
   answering ServiceDiscoveryRes(FAILED_SequenceError) first. (In the CPD /
   PowerDelivery states d20 answers the FAILED_SequenceError + closes → PASS.)
4. **d20 does not validate the AC charge-parameter range** (wave-4 #4 analogue) —
   CPD_005: an EVMaxCurrent of −100 A is accepted with OK instead of
   FAILED_WrongChargeParameter. **d20 accepts ChargeProgress=Renegotiate with no
   prior Start** (wave-5 #4) — PowerDelivery_014: OK instead of FAILED.
5. **SECC Ongoing-timer dwell not stimulable** (wave-4 #5) — CPD_014: the AC charge
   parameters settle to EVSEProcessing Finished immediately, so the SECC
   Ongoing-timer dwell never occurs.
6. **MeteringReceipt is not applicable** — empirically confirmed (MeteringReceipt
   AC_001): across the ChargingStatus loop the SUT never sets ReceiptRequired=true,
   so no MeteringReceiptReq is ever in sequence. The whole group (pnC +
   ReceiptRequired) is N/A on this eIM free-service SUT.

**F-AC-1 (NEW, AC-specific) — EvseV2G misclassifies a wrong AC energy-transfer
mode.** CPD_004: with a ChargeParameterDiscoveryReq requesting `DC_extended` (a DC
mode the AC SUT does not offer, carrying a DC_EVChargeParameter), **EvseV2G
answers ChargeParameterDiscoveryRes with `FAILED_WrongChargeParameter`** (it flags
the attached DC_EVChargeParameter) **instead of the mandated
`FAILED_WrongEnergyTransferMode`**. Evse15118D20 is ATS-correct
(`FAILED_WrongEnergyTransferMode` + close). Both stacks reject the request; the
ResponseCode differs. *Fix direction: EvseV2G should classify an unsupported
RequestedEnergyTransferMode as FAILED_WrongEnergyTransferMode before validating
the (mismatched) charge-parameter subtree.*

Renegotiation (PowerDelivery_003) is supported by BOTH stacks (OK) — a capability
observation, not a deviation. All AC 60 s sequence-timeout TCs (CPD_012/013,
ChargingStatus_005, SessionStop_004) enforce V2G_Sequence_Timeout as in the DC
waves.
