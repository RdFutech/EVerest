# TC catalog INDEX — ISO 15118-4 SECC ATS for ISO 15118-2 messages

Source standard: `iso-15118-4-2018.pdf` (ISO 15118-4:2018(E), first edition 2018-02),
repo root. **Printed→physical page offset: PDF page = printed page + 8** (printed p.1
"Scope" = PDF p.9; printed 405 = PDF 413; printed 671 = PDF 679; printed 773 = PDF 781 —
all verified against the page-number footers). Read the PDF with the +8 offset; the Read
tool caps at 20 PDF pages/call.

SUT for this campaign = the EVerest SECC (`Evse15118D20` / `EvseV2G`) driven over the SIL
rig, DC config `config-test-conformance-dc.yaml`, **eIM, TLS off, DIN off, no AC**. (An AC
config also exists and unlocks the `TC_SECC_AC_*` and `ChargingStatus` groups later.)
Test System = a scripted Python EV on the V2G TCP/EXI wire, mirroring the ISO 15118-5 SLAC
suite's harness (`harness/`). Established per-TC template: see the `-5` catalogs
(`doc/tc_catalog_*.md`).

This is an INDEX. Full per-TC extraction is provided here ONLY for the first two groups
(**SupportedAppProtocol**, **SessionSetup**); all other groups get a summary row.

---

## 1. Document structure

ISO 15118-4 contains **one ATS** covering BOTH the EVCC-as-SUT and SECC-as-SUT cases, split
across three protocol "layers", each with a *descriptions* clause and a matching *formal
TTCN-3 specification* annex:

| Layer / message set | Descriptions clause | Formal spec annex | Function spec annex | Templates annex |
|---|---|---|---|---|
| V2GTP transport | §8 (printed 198) | Annex C (printed 745) | Annex G (1051) | Annex K (1375) |
| SDP (SECC discovery) | §9 (printed 208) | Annex D (printed 752) | Annex H (1056) | Annex L (1376) |
| **V2G application-layer messages** | **§10 (printed 236)** | **Annex E (printed 773)** | **Annex I (1061)** | **Annex M (1377)** |

For each layer, SECC test cases come first, then EVCC. **The SECC ATS for the -2 V2G
messages this campaign targets lives in §10.2 (descriptions, printed 236–412 / PDF 244–412)
and Annex E.1 (formal TTCN-3, printed 773–859 / PDF 781–867).** EVCC counterparts are §10.3
(printed 405→ / PDF 413→) and Annex E.2 (printed 860→ / PDF 868→) — out of scope here.

Config/PICS/PIXIT (**Annex A**, printed 671–674 / PDF 679–682):
- **A.1 Timer configuration** — printed 671 / PDF 679 (module `Timer_15118` + `Timer_15118_2`).
- **A.2 PICS configuration** — printed 672 / PDF 680 (modules `Pics_15118`, `Pics_15118_2`).
- **A.3 PIXIT configuration** — printed 673 / PDF 681 (modules `Pixit_15118`, `Pixit_15118_2`).

Other supporting annexes: **B** control parts (which TCs run under which PICS flags, printed
675 / PDF 683), **F** common test-support functions (pre/post/behavior/library, printed
1009), **I.1** the per-message SECC *behavior* function bodies (`f_SECC_..._TB_VTB_...`,
printed 1061 / PDF 1069+ — the actual step logic the description tables summarize), **M**
message templates, **O** data type definitions.

### TC id naming scheme

```
TC_SECC_<PROFILE>_VTB_<MessageGroup>_<NNN>
         │          │                └─ zero-padded ordinal, 001..
         │          └─ "VTB" = Valid Test Behavior (all SECC message TCs use this tag)
         └─ CMN | AC | DC   (profile: protocol-common / AC-energy-transfer / DC-energy-transfer)
```
`SECC` = SUT role (EVCC TCs use `TC_EVCC_...`). The **profile split is the central
structural fact**: nearly every message group is partitioned into CMN (protocol behavior
independent of energy-transfer mode), **AC** (AC-specific), and **DC** (DC-specific)
subclauses (§10.2.2.x.1/.2/.3). A DC-only SUT runs CMN+DC and skips AC. Formal-spec module
names are `TestCases_SECC_<MessageGroup>` (no profile in the module name; profiles are just
different `testcase` entries within it). Behavior functions:
`f_SECC_<PROFILE>_TB_VTB_<MessageGroup>_<NNN>`; preconditions
`f_SECC_<PROFILE>_PR_<...>_NNN`; post `f_SECC_CMN_PO_...`.

There are 293 unique SECC TCs total across all three layers (276 in the -2 app layer §10.2 +
17 transport in §8/§9).

### Timer table (Annex A.1, module `Timer_15118` / `Timer_15118_2`) — values as declared

Standardised V2G timers (the ones TCs assert against):
- **`par_V2G_SECC_Sequence_Timeout := 60.0`** s — the SECC message-sequence timeout
  (V2G_SECC_Sequence_Timeout). SUT must abort a session if the next request does not arrive
  within 60 s. (Note: the ISO 15118-2 nominal is 60 s; the -4 ATS also uses this to bound
  waits.)
- **`par_V2G_EVCC_CommunicationSetup_Timeout := 20.0`** s (V2G_SECC_CommunicationSetup_Timeout,
  tested by SAP_005 / SessionSetup_004).
- `par_V2G_SECC_CommunicationSetup_Performance_Time := 18.0` s.
- **`par_CMN_TCP_Connection_Termination_Timeout := 5.0`** s — window in which the SUT must
  close the TCP connection after a failure/timeout (asserted by most negative TCs).
- Per-message EVCC send timeouts (`par_V2G_EVCC_Msg_Timeout_<Msg>Req`): 2.0 s typical;
  ServiceDetail / PowerDelivery / CertificateInstallation / CertificateUpdate = 5.0 s;
  **CurrentDemand = 0.25 s**.
- `par_V2G_EVCC_Ongoing_Timeout := 60.0`; `par_V2G_EVCC_Ongoing_Performance_Timeout := 55.0`.
- `par_V2G_EVCC_CableCheck_Timeout := 40.0`; `par_V2G_EVCC_PreCharge_Timeout := 7.0`.
- Non-standardised harness timers: `par_CMN_HAL_Timeout := 2.0`, `par_CMN_Transmission_Delay
  := 0.25`, `par_CMN_setKey := 3.0`, `par_SECC_waitForNextTC := 20.0`, `par_SECC_T_step_X1
  := 3.0`, `par_SECC_Pmax0W := 200.0`, `par_SECC_B1_B2_Timeout := 8.0`,
  `par_V2G_SECC_CPState_Error_Detection_Timeout := 1.5`,
  `par_V2G_SECC_CPState_Detection_Timeout := 0.25`.

### PICS / PIXIT defaults relevant to our SUT (Annex A.2 / A.3)

- `PICS_CMN_CMN_ChargingMode := aC` **(default is AC — must be overridden to `dC`)**.
- `PICS_CMN_CMN_IdentificationMode := eIM` (matches our SUT).
- `PIXIT_SECC_CMN_TLS := false` (matches — TLS off).
- `PICS_SECC_CMN_Pause := false`; `PICS_CMN_CMN_CombinedTesting := false` (defaults; the
  AC/DC SessionSetup pause TCs require both `true` — see feasibility notes below).
- `PICS_SECC_CMN_EIMDone := v2gAuthorization`; `PIXIT_SECC_CMN_PaymentOption :=
  externalPayment` (eIM authorization semantics).
- `PICS_SECC_DC_WeldingDetection := true`; `PICS_SECC_CMN_EvStateInChargeProgress := C`.

**Config Id for every V2G app-layer SECC TC is `CF_04_001`.**

---

## 2. Per-group summary table

Page ranges are `printed (PDF)`. Applicability is a guess for **our DC / eIM / no-TLS /
no-PnC / no-DIN** SUT: `YES` = run now, `DC-only` = CMN+DC apply & AC N/A, `PnC-N/A` =
requires Plug-and-Charge/contract certs (eIM SUT skips), `AC-cfg` = needs the AC config,
`PAUSE` = requires pause/sleep-mode + SLAC cross-layer (deferred).

### 2a. V2G application-layer message groups (§10.2 / Annex E.1) — 276 SECC TCs

| Group | TCs (CMN/AC/DC) | n | Descr. pages | Formal-spec pages | Scope (one line) | Applicability |
|---|---|---|---|---|---|---|
| SupportedAppProtocol | 6 / 1 / 0 | 7 | 236–238 (244–246) | 773–774 (781–782) | Handshake app-protocol negotiation (ISO namespace, version, timeouts) | **YES** (CMN6; AC1=AC-cfg) |
| SessionSetup | 4 / 6 / 6 | 16 | 239–248 (247–256) | 775–781 (783–789) | New/old session establish; CMN=happy+seq/timeouts, AC/DC=pause-resume | CMN4 **YES**; AC/DC=PAUSE |
| ServiceDiscovery | 4 / 2 / 2 | 8 | 249–253 (257–261) | 782–783 (790–791) | Service list/response, energy-transfer-mode advertisement | CMN+DC **YES**; AC=AC-cfg |
| ServiceDetail | 12 / 0 / 0 | 12 | 254–260 (262–268) | 784–787 (792–795) | VAS service detail parameter sets | YES if VAS offered; else vacuous |
| PaymentServiceSelection | 10 / 0 / 0 | 10 | 261–265 (269–273) | 788–790 (796–798) | Select payment (ExternalPayment/Contract) + selected services | eIM subset **YES**; PnC parts N/A |
| PaymentDetails | 10 / 0 / 0 | 10 | 266–271 (274–279) | 791–793 (799–801) | Contract cert chain submission (PnC) | **PnC-N/A** (eIM) |
| Authorization | 17 / 0 / 0 | 17 | 272–280 (280–288) | 794–798 (802–806) | Authorization req/res, EIM vs PnC (challenge/sig) paths | eIM subset **YES**; PnC parts N/A |
| ChargeParameterDiscovery | 2 / 36 / 36 | 74 | 281–339 (289–347) | 799–823 (807–831) | Charge params + SASchedule negotiation (largest group) | CMN2+DC36 **DC-only**; AC36=AC-cfg |
| PowerDelivery | 0 / 14 / 21 | 35 | 340–357 (348–365) | 824–833 (832–841) | Start/Stop/Renegotiate power, charge profile | DC21 **DC-only**; AC14=AC-cfg |
| CertificateUpdate | 17 / 0 / 0 | 17 | 358–366 (366–374) | 834–838 (842–846) | Contract cert update (PnC/TLS) | **PnC-N/A** (eIM) |
| CertificateInstallation | 8 / 0 / 0 | 8 | 367–370 (375–378) | 839–841 (847–849) | Contract cert install (PnC/TLS) | **PnC-N/A** (eIM) |
| SessionStop | 0 / 4 / 9 | 13 | 371–377 (379–385) | 842–845 (850–853) | Terminate/pause session | DC9 **DC-only**; AC4=AC-cfg |
| ChargingStatus | 0 / 9 / 0 | 9 | 378–382 (386–390) | 846–847 (854–855) | AC charging-loop status (AC analogue of CurrentDemand) | **AC-cfg** (AC-only) |
| MeteringReceipt | 0 / 7 / 7 | 14 | 383–389 (391–397) | 848–851 (856–859) | Signed metering receipt in charge loop | DC7 **DC-only** (needs ReceiptRequired); AC7=AC-cfg |
| CableCheck | 0 / 0 / 8 | 8 | 390–394 (398–402) | 852–854 (860–862) | DC cable isolation check | **DC-only** YES |
| PreCharge | 0 / 0 / 4 | 4 | 395–396 (403–404) | 855 (863) | DC pre-charge voltage ramp | **DC-only** YES |
| CurrentDemand | 0 / 0 / 9 | 9 | 397–401 (405–409) | 856–858 (864–866) | DC charge loop (current/voltage demand) | **DC-only** YES |
| WeldingDetection | 0 / 0 / 5 | 5 | 402–404 (410–412) | 859 (867) | DC post-charge welding detection | **DC-only** YES |

### 2b. Transport-layer groups (§8 V2GTP / §9 SDP) — 17 SECC TCs (mostly SIL-feasible)

| Group | n | Descr. clause | Formal spec | Scope | Applicability |
|---|---|---|---|---|---|
| `TC_SECC_CMN_VTB_SDP` | 7 | §9.2 (208 / 216) | Annex D.1 (752 / 760) | SDP discovery: timeouts, invalid fields, TLS/no-TLS security option | eIM/no-TLS subset **YES** |
| `TC_SECC_CMN_VTB_V2GTPSDP` | 5 | §8.2 (198 / 206) | Annex C.1 (745 / 753) | V2GTP header framing over the SDP exchange | **YES** |
| `TC_SECC_CMN_VTB_V2GTPSessionSetup` | 5 | §8.2 (198 / 206) | Annex C.1 (745 / 753) | V2GTP header framing over a V2G (SessionSetup) message | **YES** |

Rough applicability tally for the DC/eIM/no-TLS SUT: **~110 immediately in-scope**
(CMN protocol + all DC groups + transport, minus PnC/TLS-gated cases), **~79 AC-config-only**,
**~35 PnC-N/A**, **~28 pause/sleep cross-layer (deferred)**.

---

## 3. Full detail — first two groups

Per-TC template (from the -5 catalogs): Source · Objective · Precondition · Stimulus/steps ·
Expected · Config/PICS/PIXIT · SIL feasibility · Status. "GoodCase procedure" = the harness
drives the SUT through the normal message flow up to the point under test (the reusable
`f_SECC_CMN_PR_*` preconditions); C++ GoodCase message builders already exist in
`lib/everest/iso15118/test/iso15118/conformance/support/message_builders_iso2.hpp`.

Common to both groups: **Config Id `CF_04_001`**; formal wrapper always does
`f_SECC_CMN_PR_InitConfiguration_001` → precondition → behavior fn → post
`f_SECC_CMN_PO_InitialState_001` + `f_SECC_CMN_PO_ShutdownConfiguration_001`. The concrete
step logic lives in the `f_SECC_CMN_TB_VTB_*` behavior fns in **Annex I.1.1/I.1.2 (printed
1061/1063, PDF 1069/1071)** — only the wrappers + description tables are transcribed below.

### §10.2.1.1 — SupportedAppProtocol (Tables 111–116; Annex E.1.1.1)

#### TC_SECC_CMN_VTB_SupportedAppProtocol_001
- **Source**: Table 111 (printed 236 / PDF 244) + Annex E.1.1.1 (PDF 781).
- **Objective**: GoodCase; TS sends `SupportedAppProtocolReq` with a list of valid
  AppProtocols including the ISO namespace + all mandatory params. Checks SUT replies
  `SupportedAppProtocolRes` with ResponseCode `OK_SuccessfulNegotiation` **or**
  `OK_SuccessfulNegotiationWithMinorDeviation`.
- **Precondition**: `f_SECC_CMN_PR_Binding_001` (+ `f_SECC_CMN_PR_InitConfiguration_002`).
- **Stimulus/steps**: send valid SAP.Req → await SAP.Res. Behavior `f_SECC_CMN_TB_VTB_SupportedAppProtocol_001`.
- **Expected**: SAP.Res, ResponseCode OK_SuccessfulNegotiation[WithMinorDeviation], all mandatory params.
- **Config/PICS/PIXIT**: `CF_04_001`; PICS none; **`PIXIT_SECC_CMN_TLS := true`** (this
  variant negotiates over TLS).
- **SIL feasibility**: happy path, **but TLS-gated** — with our TLS-off SUT this exact
  variant is N/A; use _004 (its TLS-off twin, same behavior fn) as the real happy-path TC.
- **Status**: TODO

#### TC_SECC_CMN_VTB_SupportedAppProtocol_002
- **Source**: Table 112 (printed 237 / PDF 245) + Annex E.1.1.1 (PDF 781).
- **Objective**: GoodCase; TS sends `SupportedAppProtocolReq` with an **invalid ISO
  namespace**. Checks SUT replies `FAILED_NoNegotiation` and terminates the session by
  closing TCP within `par_CMN_TCP_Connection_Termination_Timeout` (5 s).
- **Precondition**: `f_SECC_CMN_PR_Binding_001`.
- **Stimulus/steps**: send SAP.Req with bad namespace → await SAP.Res(FAILED_NoNegotiation)
  → observe TCP close. Behavior `f_SECC_CMN_TB_VTB_SupportedAppProtocol_002`.
- **Expected**: SAP.Res ResponseCode `FAILED_NoNegotiation`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **SIL feasibility**: **FEASIBLE** — negative handshake, no TLS/PnC needed.
- **Status**: TODO

#### TC_SECC_CMN_VTB_SupportedAppProtocol_003
- **Source**: Table 113 (printed 237 / PDF 245) + Annex E.1.1.1 (PDF 782).
- **Objective**: GoodCase; TS waits until **`V2G_Sequence_Timeout`** expires after the SDP
  response (valid security option, `transportProtocol=0x00`, valid port/IP) — i.e. the EV
  sends nothing after SDP. Checks SUT closes TCP within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_Binding_001`.
- **Stimulus/steps**: complete SDP, then stay silent past the sequence timeout; observe SUT
  TCP close. Behavior `f_SECC_CMN_TB_VTB_SupportedAppProtocol_003` (no fail arg).
- **Expected**: SUT terminates session (TCP close ≤5 s after the timeout).
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **SIL feasibility**: **FEASIBLE** but slow (waits the sequence timeout ~60 s before the assert).
- **Status**: TODO

#### TC_SECC_CMN_VTB_SupportedAppProtocol_004
- **Source**: Table 114 (printed 237–238 / PDF 245–246) + Annex E.1.1.1 (PDF 782).
- **Objective**: Same happy-path as _001 (valid AppProtocol list incl. ISO namespace →
  `OK_SuccessfulNegotiation[WithMinorDeviation]`) but for the **eIM / no-TLS** config.
  Reuses behavior fn `f_SECC_CMN_TB_VTB_SupportedAppProtocol_001`.
- **Precondition**: `f_SECC_CMN_PR_Binding_001`.
- **Stimulus/steps**: send valid SAP.Req → await SAP.Res(OK...). Behavior `..._SupportedAppProtocol_001`.
- **Expected**: SAP.Res, ResponseCode OK_SuccessfulNegotiation[WithMinorDeviation].
- **Config/PICS/PIXIT**: `CF_04_001`; **`PICS_CMN_CMN_IdentificationMode := eIM`**,
  **`PIXIT_SECC_CMN_TLS := false`**.
- **SIL feasibility**: **FEASIBLE — the primary happy-path TC for our SUT.** Implement first.
- **Status**: TODO

#### TC_SECC_CMN_VTB_SupportedAppProtocol_005
- **Source**: Table 115 (printed 238 / PDF 246) + Annex E.1.1.1 (PDF 782, uses an `alt` on
  `tc_V2G_SECC_CommunicationSetup_Timer.timeout` vs `pt_V2G_UDP_SDP_Port.receive`).
- **Objective**: GoodCase; TS waits until **`V2G_SECC_CommunicationSetup_Timeout`** (20 s)
  expires on the SUT side. Checks SUT **stops waiting for the TCP/TLS connection and does
  not respond to a TCP/TLS handshake request** (and emits no further SDP response).
- **Precondition**: `f_SECC_CMN_PR_Binding_001` — then simply let the comm-setup timer lapse.
- **Stimulus/steps**: after binding, do NOT establish TCP; wait past 20 s; then attempt a
  TCP/TLS handshake and assert the SUT ignores it / no SDP is received.
- **Expected**: no SDP message; SUT does not accept the late TCP/TLS handshake.
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none. (No `TB_VTB` behavior fn — the whole
  test is the timer/alt in the wrapper.)
- **SIL feasibility**: **FEASIBLE** but requires driving SDP timing precisely and is slow
  (~20 s). Verifies the SECC comm-setup timeout — check EVerest actually enforces it.
- **Status**: TODO

#### TC_SECC_CMN_VTB_SupportedAppProtocol_006
- **Source**: Table 116 (printed 238–239 / PDF 246–247) + Annex E.1.1.1 (PDF 783).
- **Objective**: GoodCase; TS sends valid AppProtocols where **VersionNumberMinor does not
  match the SUT's**. Checks SUT replies `OK_SuccessfulNegotiationWithMinorDeviation`.
  Reuses behavior fn `f_SECC_CMN_TB_VTB_SupportedAppProtocol_004`.
- **Precondition**: `f_SECC_CMN_PR_Binding_001`.
- **Stimulus/steps**: send SAP.Req with mismatched minor version → await SAP.Res.
- **Expected**: ResponseCode exactly `OK_SuccessfulNegotiationWithMinorDeviation`.
- **Config/PICS/PIXIT**: `CF_04_001`; **`PIXIT_SECC_CMN_VersionNumberMinor`** selects the
  minor version to mismatch.
- **SIL feasibility**: **FEASIBLE** — no TLS/PnC. Confirm EVerest sets the "minor deviation"
  code rather than plain OK.
- **Status**: TODO

> AC handshake note: there is also `TC_SECC_AC_VTB_SupportedAppProtocol_001` (1 TC, in the
> AC subclause) — AC-config-only, not detailed here.

### §10.2.2.1 — SessionSetup (Tables 117–131+; Annex E.1.2.1)

Two very different halves:
- **CMN 001–004** (§10.2.2.1.1) — plain SessionSetup message behavior, precondition
  `f_SECC_CMN_PR_SupportedAppProtocol_001`. **These are the feasible, first-wave TCs.**
- **AC 001–006 (§10.2.2.1.2) and DC 001–006 (§10.2.2.1.3)** — **all six are pause/resume
  (sleep-mode) tests**: they SessionStop(Pause) → sleep phase (oscillator off) →
  wake (BCB toggle or B1/B2 transition) → resume, then SessionSetup with old/new/zero
  SessionID. The formal wrappers `map(pt_SLAC_Port)` + `f_SECC_startSleepingPhase(...)` +
  `unmap(pt_V2G_TCP_TLS_ALM_SECC_Port)` — i.e. **cross-layer with the -5 SLAC stack and
  sleep mode**. Require `PICS_SECC_CMN_Pause := true` + `PICS_CMN_CMN_CombinedTesting :=
  true`. Deferred (pause is a known hard area for this SUT).

The three DC/AC ResponseCode expectations map to the resume style: old SessionID →
`OK_OldSessionJoined`; new SessionID or SessionID `0` → `OK_NewSessionEstablished`. The
wake mechanism differs by ordinal: BCB toggle (`PICS_CMN_CMN_WakeUp`) for _001–003,
B1/B2 transition (`PIXIT_CMN_CMN_WakeUp`) for _004–006.

#### TC_SECC_CMN_VTB_SessionSetup_001
- **Source**: Table 117 (printed 239 / PDF 247) + Annex E.1.2.1 (PDF 783).
- **Objective**: GoodCase; TS sends `SessionSetupReq` with SessionID `0`, valid EvccID + all
  mandatory params. Checks SUT replies `SessionSetupRes` with a **new SessionID**,
  ResponseCode `OK_NewSessionEstablished`, valid EvseId + all mandatory params.
- **Precondition**: `f_SECC_CMN_PR_SupportedAppProtocol_001` (GoodCase through SAP).
- **Stimulus/steps**: send SessionSetup.Req(SessionID=0) → await SessionSetup.Res. Behavior
  `f_SECC_CMN_TB_VTB_SessionSetup_001(fail)`.
- **Expected**: SessionSetup.Res, new non-zero SessionID, `OK_NewSessionEstablished`, valid EvseId.
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **SIL feasibility**: **FEASIBLE — primary happy-path SessionSetup TC. Implement first.**
- **Status**: TODO

#### TC_SECC_CMN_VTB_SessionSetup_002
- **Source**: Table 118 (printed 240 / PDF 248) + Annex E.1.2.1 (PDF 783–784).
- **Objective**: GoodCase; TS sends a valid **`ServiceDiscoveryReq` instead of
  `SessionSetupReq`** (sequence error). Checks SUT replies `ServiceDiscoveryRes` with the
  current SessionID, ResponseCode `FAILED_SequenceError`, all mandatory params, then closes
  TCP within `par_CMN_TCP_Connection_Termination_Timeout` (5 s).
- **Precondition**: `f_SECC_CMN_PR_SupportedAppProtocol_001`.
- **Stimulus/steps**: send ServiceDiscovery.Req first → await ServiceDiscovery.Res(FAILED_SequenceError)
  → observe TCP close. Behavior `f_SECC_CMN_TB_VTB_SessionSetup_002`.
- **Expected**: ServiceDiscovery.Res, `FAILED_SequenceError`, current SessionID; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **SIL feasibility**: **FEASIBLE** — negative sequence test, no TLS/PnC.
- **Status**: TODO

#### TC_SECC_CMN_VTB_SessionSetup_003
- **Source**: Table 119 (printed 240–241 / PDF 248–249) + Annex E.1.2.1 (PDF 784).
- **Objective**: GoodCase; after receiving `SupportedAppProtocolRes` (OK_SuccessfulNegotiation,
  valid schema), TS waits until **`V2G_Sequence_Timeout`** expires (sends no SessionSetupReq).
  Checks SUT closes TCP within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_SupportedAppProtocol_001`.
- **Stimulus/steps**: complete SAP, then stay silent past the sequence timeout; observe TCP
  close. Behavior `f_SECC_CMN_TB_VTB_SessionSetup_003`.
- **Expected**: SUT terminates the session (TCP close ≤5 s after timeout).
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **SIL feasibility**: **FEASIBLE** but slow (~60 s sequence-timeout wait).
- **Status**: TODO

#### TC_SECC_CMN_VTB_SessionSetup_004
- **Source**: Table 120 (printed 241 / PDF 249) + Annex E.1.2.1 (PDF 784).
- **Objective**: GoodCase; after receiving `SupportedAppProtocolRes` (OK_SuccessfulNegotiation,
  valid schema), TS waits until **`V2G_SECC_CommunicationSetup_Timeout`** (20 s) expires.
  Checks SUT closes TCP within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_SupportedAppProtocol_001`.
- **Stimulus/steps**: complete SAP, then let the comm-setup timer lapse; observe TCP close.
  Behavior `f_SECC_CMN_TB_VTB_SessionSetup_004`. (Note: wrapper omits the
  `tc_V2G_EVCC_CommunicationSetup_Timer.stop` used by the others — it relies on the timeout.)
- **Expected**: SUT terminates the session (TCP close ≤5 s after the comm-setup timeout).
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **SIL feasibility**: **FEASIBLE** but slow (~20 s). Distinguishes the two setup timeouts
  from _003 — confirm EVerest enforces `V2G_SECC_CommunicationSetup_Timeout` distinctly.
- **Status**: TODO

#### TC_SECC_AC_VTB_SessionSetup_001..006  and  TC_SECC_DC_VTB_SessionSetup_001..006
- **Source**: AC Tables 121–126 (printed 241–245 / PDF 249–253); DC Tables 127–131+ (printed
  245–249 / PDF 253–257). Annex E.1.2.1 (AC PDF 784–787, DC PDF 787–789).
- **Objective (all 12)**: pause/resume. GoodCase → `SessionStopReq(ChargingSession=Pause)` →
  await SessionStopRes → SUT tears down the logical network and **turns off the oscillator
  for the whole sleep phase** → after wake (`PICS_CMN_CMN_WakeUp` BCB toggle for _001–003;
  `PIXIT_CMN_CMN_WakeUp` B1/B2 transition for _004–006) with successful link re-detection →
  GoodCase again → `SessionSetupReq`. The SessionID sent selects the expected result:
  previous SessionID → `OK_OldSessionJoined` (_001/_004); new SessionID (_002/_005) or
  SessionID `0` (_003/_006) → `OK_NewSessionEstablished`.
- **Precondition**: `f_SECC_{AC,DC}_PR_SessionStop_001` + `f_SECC_startSleepingPhase` +
  `f_SECC_CMN_PR_SupportedAppProtocolPausedSession_001`. Behavior
  `f_SECC_CMN_TB_VTB_SessionSetup_005` (old-session) / `_006(bool)` (new/zero-session).
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_ChargingMode := aC` (AC) / `dC` (DC),
  **`PICS_SECC_CMN_Pause := true`**, **`PICS_CMN_CMN_CombinedTesting := true`**, plus a
  `PIXIT_CMN_CMN_WakeUp` vs `PICS_CMN_CMN_WakeUp` ordering constraint per TC.
- **SIL feasibility**: **DEFERRED (PAUSE)** — cross-layer: the formal spec `map`s the SLAC
  port and drives an oscillator/sleep phase, so this needs the -5 SLAC harness + pause
  support in the SUT. The DC six are in-energy-scope but pause is a known hard area; the AC
  six additionally need the AC config.
- **Status**: TODO

---

## 4. Prior C++ message-level -4 ATS work (`lib/everest/iso15118/test/`)

The system-level suite can reference/reuse the in-tree C++ (Catch2) tests. **Most relevant
(ISO 15118-2 conformance scaffolding, 2025 Pionix):**
- `iso15118/conformance/support/message_builders_iso2.hpp` — shared **GoodCase** valid
  req/res constructors for every -2 message, explicitly "for ISO 15118-2 conformance test
  cases … test bodies then mutate a field to form a SemITB stimulus". Lifted from
  `fsm/ev_iso2_dc_charge.cpp`. (Currently not yet #included by any test — it is the seed for
  the message-level ATS.)

**In-process EVCC↔SECC loopback integration tests (full wire path: EXI + V2GTP + TCP):**
- `iso15118/evcc_secc_iso2_dc_loopback.cpp`, `iso15118/evcc_secc_iso2_ac_loopback.cpp`
- `iso15118/evcc_secc_dc_loopback.cpp`, `evcc_secc_ac_loopback.cpp`,
  `evcc_secc_dc_loopback_tls.cpp`, `evcc_secc_din_dc_loopback.cpp`

**Per-state SECC message unit tests (ISO 15118-2), `iso15118/states/iso2/`:**
`session_setup.cpp`, `service_discovery.cpp`, `service_detail.cpp`,
`payment_service_selection.cpp`, `authorization.cpp`, `charge_parameter_discovery.cpp`,
`cable_check.cpp`, `pre_charge.cpp`, `current_demand.cpp`, `charging_status.cpp`,
`power_delivery.cpp`, `welding_detection.cpp`, `session_stop.cpp`
(EV-side mirrors in `iso15118/states_ev/iso2/`; DIN mirrors in `states/din/`, `states_ev/din/`).

**FSM / handshake tests:** `iso15118/fsm/session_setup.cpp`, `fsm/service_detail.cpp`,
`fsm/ev_handshake.cpp`, `fsm/ev_sap_priority.cpp`, `fsm/ev_iso2_dc_charge.cpp`,
`fsm/ev_iso2_ac_charge.cpp`, `fsm/d20_transitions.cpp`, `fsm/dc_pre_charge.cpp`.
**Timeouts:** `iso15118/d20/timeouts.cpp`. **SECC server harness:** `iso15118/secc.cpp`.
**IO/SDP/TLS:** `iso15118/io/sdp_server_test.cpp`, `io/sdp_client_test.cpp`,
`io/connection_client_ssl_test.cpp`, `io/connection_client_ssl_tls12_test.cpp`,
`io/connection_client_plain_test.cpp` (+ PKI cert configs under `io/pki/`).

---

## 5. Wave plan (by dependency & complexity)

Preconditions chain forward (`SupportedAppProtocol` → `SessionSetup` → `ServiceDiscovery` →
… → charge loop), so implement in that order; each group's precondition reuses the previous
group's GoodCase.

- **Wave 0 — harness + handshake.** SIL rig against `config-test-conformance-dc.yaml` (eIM,
  TLS off). Implement **SupportedAppProtocol** (focus _004 happy, _002/_006 negative/minor,
  _003/_005 timeouts — skip _001 TLS variant) and **SessionSetup CMN 001–004**. Establishes
  the reusable `f_SECC_CMN_PR_SupportedAppProtocol_001` / `_SessionSetup_001` preconditions.
  Reuse `message_builders_iso2.hpp` GoodCase constructors.
- **Wave 1 — session negotiation (CMN + DC).** ServiceDiscovery (CMN4+DC2), ServiceDetail
  (VAS-dependent), PaymentServiceSelection (eIM subset), Authorization (eIM subset). Mostly
  request/response validation; no power flow.
- **Wave 2 — DC charge setup.** ChargeParameterDiscovery (CMN2+DC36 — largest, SASchedule
  logic), PowerDelivery (DC21), CableCheck (DC8), PreCharge (DC4). Needs DC power-electronics
  feedback modeling in the SIL.
- **Wave 3 — DC charge loop + teardown.** CurrentDemand (DC9), MeteringReceipt (DC7, needs
  ReceiptRequired), SessionStop (DC9 non-pause), WeldingDetection (DC5).
- **Wave 4 — transport hardening.** V2GTPSDP (5), V2GTPSessionSetup (5), SDP (7) — malformed
  framing / SDP timeouts; independent of the app flow, can run any time after Wave 0.
- **Deferred / separate campaigns:**
  - **PAUSE cross-layer**: SessionSetup AC/DC (12) + SessionStop pause cases — require -5 SLAC
    harness integration + SUT pause/sleep support.
  - **AC config**: all `TC_SECC_AC_*` + ChargingStatus (9) — the AC SUT config.
    **Wave 7 (see `tc_catalog_iso4_wave7.md`) implemented the AC-specific SECC
    groups for the -2 messages against `config-test-conformance-ac.yaml`:**
    ChargeParameterDiscovery AC (36), PowerDelivery AC (14), ChargingStatus (9,
    AC-only), SessionStop AC (4), MeteringReceipt AC (7) — the AC HLC charge loop
    (CPD → PowerDelivery(Start) → ChargingStatus → PowerDelivery(Stop) →
    SessionStop) runs end-to-end on both stacks. The remaining AC pause/reneg
    variants stay deferred (as their DC twins).
  - **PnC / TLS**: PaymentDetails (10), CertificateInstallation (8), CertificateUpdate (17),
    PnC branches of Authorization/PaymentServiceSelection, SAP_001 TLS variant — require TLS
    + a contract-cert PKI; out of scope for the eIM/no-TLS SUT.
```
