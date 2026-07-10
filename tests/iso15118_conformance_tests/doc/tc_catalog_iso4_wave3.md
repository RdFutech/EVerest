# TC catalog WAVE 3 — ISO 15118-4 SECC ATS, session-negotiation message groups

Companion to `tc_catalog_iso4_index.md`. This catalog gives the **full per-TC extraction**
for the five V2G session-negotiation message groups that follow SupportedAppProtocol /
SessionSetup (already fully detailed in the index):

1. **ServiceDiscovery** (§10.2.2.2, Annex E.1.2.2) — 8 TCs (CMN 4 / AC 2 / DC 2)
2. **ServiceDetail** (§10.2.2.3, Annex E.1.2.3) — 12 TCs (all CMN)
3. **PaymentServiceSelection** (§10.2.2.4, Annex E.1.2.4) — 10 TCs (all CMN)
4. **PaymentDetails** (§10.2.2.5, Annex E.1.2.5) — 10 TCs (all CMN, all PnC)
5. **Authorization** (§10.2.2.6, Annex E.1.2.6) — 17 TCs (all CMN)

Source standard: `iso-15118-4-2018.pdf` (ISO 15118-4:2018(E)), repo root.
**Printed→physical page offset: PDF page = printed page + 8** (same convention as the index).
Descriptions come from the §10.2.2.x tables; the precondition / behavior-function names and
the exact ResponseCode wiring come from the Annex E.1.2.x TTCN-3 wrappers.

## SUT / campaign context (unchanged from the index)

SUT = the EVerest SECC (`Evse15118D20` / `EvseV2G`), DC config
`config-test-conformance-dc.yaml`, **eIM, TLS off, DIN off, no AC, no PnC**. Config Id for
every V2G app-layer SECC TC is **`CF_04_001`** (a handful of negative cases carry `CF_04_003`
— noted per-TC; both are message-layer configs and behave the same for our purposes).
Standard formal wrapper for every TC:
`f_SECC_CMN_PR_InitConfiguration_001` → *precondition* → *behavior fn* →
`f_SECC_CMN_PO_InitialState_001` + `f_SECC_CMN_PO_ShutdownConfiguration_001`.

Preconditions chain forward through the message flow, each reusing the previous group's
GoodCase:
`SessionSetup_001` → `ServiceDiscovery_001` → `ServiceDetail_001` →
`PaymentServiceSelection_001` → (`PaymentDetails_001` | direct) → `Authorization_001`.
The PnC branch inserts `PaymentDetails_001` (and, for the cert-management variants,
`CertificateInstallation_001` / `CertificateUpdate_001`) before Authorization; the eIM branch
goes `PaymentServiceSelection_001` → Authorization directly.

### Standardised timers asserted by these groups (Annex A.1)
- **`par_V2G_SECC_Sequence_Timeout` / `V2G_Sequence_Timeout` = 60 s** — sequence-idle
  timeout; the "waits until V2G_Sequence_Timeout" TCs stay silent, then the SUT must abort.
- **`par_CMN_TCP_Connection_Termination_Timeout` = 5 s** — window in which the SUT must close
  TCP after a failure/timeout. Asserted by every negative and every sequence-timeout TC.
- **`V2G_SECC_Ongoing_Timer`** — the SECC-side Authorization "Ongoing" processing bound; the
  Authorization ongoing-timeout TCs (014–017) drive the SUT to emit
  `EVSEProcessing = Ongoing[_WaitingForCustomerInteraction]` until this timer expires, then
  assert TCP close. (`V2G_EVCC_Ongoing_Timer` bounds the TS side in the happy-path repeats.)

### Applicability legend (for the DC / eIM / no-TLS / no-PnC SUT)
- **FEASIBLE happy** — reachable GoodCase, positive ResponseCode, no PnC/TLS/AC needed.
- **FEASIBLE negative** — reachable error case (sequence/unknown-session/invalid-field).
- **FEASIBLE slow(~Ns)** — reachable but waits a 60 s sequence / ongoing timer first.
- **N/A PnC** — needs Plug-and-Charge / contract certs (`PICS = pnC`, `PaymentDetails`
  precondition, GenChallenge/signature). eIM SUT skips.
- **N/A AC-cfg** — needs the AC config.
- **DEFERRED PAUSE** — pause/resume (sleep-mode + SLAC cross-layer); deferred.
- **VAS-gated** — only meaningful if the SUT actually advertises a Value-Added Service in
  `ServiceDiscoveryRes`; otherwise vacuous (see the ServiceDetail group note).

---

## 1. ServiceDiscovery — §10.2.2.2 / Annex E.1.2.2

8 TCs: **CMN 001–004** (§10.2.2.2.1), **AC 001–002** (§10.2.2.2.2), **DC 001–002**
(§10.2.2.2.3). The four CMN TCs are plain ServiceDiscovery message behavior (happy /
sequence-error / unknown-session / sequence-timeout) and are the feasible first-wave set for
our SUT. **Important:** unlike most groups, the AC *and* DC ServiceDiscovery TCs here are NOT
plain energy-mode variants — all four (AC 001/002, DC 001/002) are **pause/resume** tests
(SessionStop(Pause) → sleep phase → wake → resume → ServiceDiscovery, behavior fn
`_ServiceDiscovery_005`), so even the DC pair is **DEFERRED PAUSE**, not a quick DC win. The
CMN precondition is `f_SECC_CMN_PR_SessionSetup_001` (GoodCase through SessionSetup).

#### TC_SECC_CMN_VTB_ServiceDiscovery_001
- **Source**: Table 133 (printed 249 / PDF 257) + Annex E.1.2.2 (PDF 790).
- **Objective**: GoodCase; TS sends `ServiceDiscoveryReq` with the current SessionID and all
  mandatory params. Checks SUT replies `ServiceDiscoveryRes` with the current SessionID,
  ResponseCode `OK`, PaymentOption, valid SupportedEnergyTransferMode and all mandatory params.
- **Precondition**: `f_SECC_CMN_PR_SessionSetup_001`.
- **Stimulus/steps**: send valid ServiceDiscovery.Req → await ServiceDiscovery.Res. Behavior
  `f_SECC_CMN_TB_VTB_ServiceDiscovery_001(fail)`.
- **Expected**: ServiceDiscovery.Res, ResponseCode `OK`, PaymentOptionList, SupportedEnergyTransferMode.
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **Feasibility**: **FEASIBLE happy — primary happy-path ServiceDiscovery TC (CMN+DC). Implement first.**
- **Status**: IMPLEMENTED (test_secc_iso2_service_discovery.py) -- PASS d20+v2g

#### TC_SECC_CMN_VTB_ServiceDiscovery_002
- **Source**: Table 134 (printed 250 / PDF 258) + Annex E.1.2.2 (PDF 790).
- **Objective**: GoodCase; TS sends a valid **`AuthorizationReq` instead of
  `ServiceDiscoveryReq`** (sequence error). Checks SUT replies `AuthorizationRes` with the
  current SessionID, ResponseCode `FAILED_SequenceError`, all mandatory params, then closes
  TCP within `par_CMN_TCP_Connection_Termination_Timeout` (5 s).
- **Precondition**: `f_SECC_CMN_PR_SessionSetup_001`.
- **Stimulus/steps**: send Authorization.Req first → await Authorization.Res(FAILED_SequenceError)
  → observe TCP close. Behavior `f_SECC_CMN_TB_VTB_ServiceDiscovery_002`.
- **Expected**: Authorization.Res, `FAILED_SequenceError`, current SessionID; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **Feasibility**: **FEASIBLE negative** — sequence error; no TLS/PnC.
- **Status**: IMPLEMENTED -- PASS v2g; XFAIL d20 (closes TCP without FAILED_SequenceError response)

#### TC_SECC_CMN_VTB_ServiceDiscovery_003
- **Source**: Table 135 (printed 250–251 / PDF 258–259) + Annex E.1.2.2 (PDF 790).
- **Objective**: GoodCase; TS sends `ServiceDiscoveryReq` with an **invalid SessionID** and
  all mandatory params. Checks SUT replies `ServiceDiscoveryRes` with a valid SessionID,
  ResponseCode `FAILED_UnknownSession`, all mandatory params, then closes TCP within
  `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_SessionSetup_001`.
- **Stimulus/steps**: send ServiceDiscovery.Req(bad SessionID) → await
  ServiceDiscovery.Res(FAILED_UnknownSession) → observe TCP close. Behavior
  `f_SECC_CMN_TB_VTB_ServiceDiscovery_003`.
- **Expected**: ServiceDiscovery.Res, `FAILED_UnknownSession`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **Feasibility**: **FEASIBLE negative** — unknown-session; no TLS/PnC.
- **Status**: IMPLEMENTED -- XFAIL d20 (no SessionID validation, answers OK); XFAIL v2g (FAILED_UnknownSession sent but TCP kept open >5 s)

#### TC_SECC_CMN_VTB_ServiceDiscovery_004
- **Source**: Table 136 (printed 251 / PDF 259) + Annex E.1.2.2 (PDF 790).
- **Objective**: GoodCase; TS waits until **`V2G_Sequence_Timeout`** expires after receiving
  `SessionSetupRes` (new SessionID, `OK_NewSessionEstablished`) — i.e. sends no
  ServiceDiscoveryReq. Checks SUT terminates the session by closing TCP within
  `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_SessionSetup_001`.
- **Stimulus/steps**: complete SessionSetup, then stay silent past the sequence timeout;
  observe TCP close. Behavior `f_SECC_CMN_TB_VTB_ServiceDiscovery_004`.
- **Expected**: SUT terminates session (TCP close ≤5 s after the ~60 s timeout).
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **Feasibility**: **FEASIBLE slow(~60 s)** — sequence-timeout wait.
- **Status**: IMPLEMENTED -- PASS d20+v2g (60 s sequence timeout enforced)

#### TC_SECC_AC_VTB_ServiceDiscovery_001 / _002
- **Source**: Tables 137–138 (printed 251–252 / PDF 259–260) + Annex E.1.2.2 (PDF 790–791).
- **Objective (both)**: pause/resume. GoodCase → `SessionStopReq(ChargingSession=Pause)` →
  await SessionStopRes → SUT tears down the logical network and turns off the oscillator for
  the whole sleep phase → after wake (BCB toggle `PICS_CMN_CMN_WakeUp` for _001; B1/B2
  transition `PIXIT_CMN_CMN_WakeUp` for _002) with successful link re-detection → GoodCase →
  `ServiceDiscoveryReq` with the current SessionID. Checks SUT replies `ServiceDiscoveryRes`,
  current SessionID, ResponseCode `OK`, and the **PaymentOption and ChargeService selected by
  the EVCC in the previous (paused) session**.
- **Precondition**: `f_SECC_AC_PR_SessionStop_001` + `f_SECC_startSleepingPhase(...)` +
  `f_SECC_CMN_PR_SessionSetupPausedSession_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDiscovery_005(fail)`.
  Formal wrapper `map`s `pt_SLAC_Port` and `unmap`s `pt_V2G_TCP_TLS_ALM_SECC_Port`.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_ChargingMode := aC`,
  `PICS_SECC_CMN_Pause := true`, `PICS_CMN_CMN_CombinedTesting := true`,
  `PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp` (_001) / `>` (_002).
- **Feasibility**: **N/A AC-cfg + DEFERRED PAUSE** — needs AC config *and* SLAC cross-layer /
  sleep support.
- **Status**: NOT IMPLEMENTED (pause/resume + AC config; deferred)

#### TC_SECC_DC_VTB_ServiceDiscovery_001 / _002
- **Source**: Tables 139–140 (printed 253–254 / PDF 261–262) + Annex E.1.2.2 (PDF 791).
- **Objective (both)**: identical pause/resume flow to the AC pair but with
  `PICS_CMN_CMN_ChargingMode := dC` (wake by BCB toggle for _001, B1/B2 for _002). Same
  expectation: `ServiceDiscoveryRes` `OK` with the PaymentOption + ChargeService from the
  previously paused session.
- **Precondition**: `f_SECC_DC_PR_SessionStop_001` + `f_SECC_startSleepingPhase(...)` +
  `f_SECC_CMN_PR_SessionSetupPausedSession_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDiscovery_005(fail)`.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_ChargingMode := dC`,
  `PICS_SECC_CMN_Pause := true`, `PICS_CMN_CMN_CombinedTesting := true`,
  `PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp` (_001) / `>` (_002).
- **Feasibility**: **DEFERRED PAUSE** — DC energy scope but cross-layer pause/sleep; NOT a
  plain-DC quick win (contrast the index's "CMN+DC feasible" quick take — that applies only
  to the four CMN TCs).
- **Status**: NOT IMPLEMENTED (pause/resume; deferred)

---

## 2. ServiceDetail — §10.2.2.3 / Annex E.1.2.3

12 TCs, all CMN. These exercise the ServiceDetail message (VAS parameter-set retrieval). Each
eIM TC is mirrored by a PnC (`PICS = pnC`, PKI_1) twin that reuses the *same* behavior fn but
inserts a certificate/internet-access service: (001 eIM ↔ 002 PnC), (003 ↔ 004), (005 ↔ 006),
(007 ↔ 008), (009 ↔ 010), (011 ↔ 012). Precondition for all 12 is
`f_SECC_CMN_PR_ServiceDiscovery_001`.

> **VAS-gated applicability (critical):** ServiceDetail is only reachable if the SUT
> advertises at least one Value-Added Service in `ServiceDiscoveryRes`. Our DC/eIM SECC
> typically offers only the mandatory charge service and no VAS. If so, the *valid-ServiceID*
> happy paths (001/002/011/012) and the invalid-ServiceID negatives are **vacuous / cannot be
> stimulated** (there is no ServiceID to name, valid or invalid), and the whole group may be
> N/A for our SUT. Confirm what EVerest advertises before scheduling any of these. The eIM
> variants (001/003/005/007/009/011) additionally list `PIXIT_SECC_CMN_TLS := true`, whose
> relevance to a non-transport message is unclear — flag if it gates them off on our TLS-off
> config. Below, "FEASIBLE* (VAS-gated)" means "feasible only if a VAS is offered."

#### TC_SECC_CMN_VTB_ServiceDetail_001
- **Source**: Table 141 (printed 255 / PDF 263) + Annex E.1.2.3 (PDF 792).
- **Objective**: GoodCase; TS sends `ServiceDetailReq` with the current SessionID, valid
  ServiceID and all mandatory params. Checks SUT replies `ServiceDetailRes`, current
  SessionID, ResponseCode `OK`, the requested ServiceID and the corresponding service
  information. If the SUT provides more than one service, the TS repeats with another valid
  ServiceDetailReq until info for every service is received.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`.
- **Stimulus/steps**: send valid ServiceDetail.Req → await ServiceDetail.Res. Behavior
  `f_SECC_CMN_TB_VTB_ServiceDetail_001(fail)`.
- **Expected**: ServiceDetail.Res, `OK`, requested ServiceID + service info.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`;
  `PIXIT_SECC_CMN_VAS := serviceDetail`, `PIXIT_SECC_CMN_TLS := true`,
  `PIXIT_SECC_CMN_InternetAccess := unknown`.
- **Feasibility**: **FEASIBLE* happy (VAS-gated)** — the ServiceDetail happy path, only if the
  SUT offers a VAS.
- **Status**: N/A (no VAS offered by this SUT)

#### TC_SECC_CMN_VTB_ServiceDetail_002
- **Source**: Table 142 (printed 255 / PDF 263) + Annex E.1.2.3 (PDF 792).
- **Objective**: As _001 but the corresponding service information is a **certificate** service.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`.
- **Stimulus/steps**: send valid ServiceDetail.Req → await ServiceDetail.Res(OK, certificate
  service info). Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_001(fail)`.
- **Expected**: ServiceDetail.Res, `OK`, requested ServiceID + certificate service info.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := pnC`,
  `PICS_CMN_CMN_PkiName := PKI_1`; `PIXIT_SECC_CMN_VAS := serviceDetail`,
  `PIXIT_CMN_CMN_PkiName := PKI_1`.
- **Feasibility**: **N/A PnC** — certificate (contract) VAS.
- **Status**: N/A (PnC)

#### TC_SECC_CMN_VTB_ServiceDetail_003
- **Source**: Table 143 (printed 256 / PDF 264) + Annex E.1.2.3 (PDF 792).
- **Objective**: GoodCase; TS sends a valid **`ServiceDiscoveryReq` instead of
  `ServiceDetailReq`** (sequence error). Checks SUT replies `ServiceDiscoveryRes`, current
  SessionID, `FAILED_SequenceError`, then closes TCP within
  `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`.
- **Stimulus/steps**: send ServiceDiscovery.Req → await ServiceDiscovery.Res(FAILED_SequenceError)
  → observe TCP close. Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_002`.
- **Expected**: ServiceDiscovery.Res, `FAILED_SequenceError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`;
  `PIXIT_SECC_CMN_VAS := serviceDetail`, `PIXIT_SECC_CMN_TLS := true`.
- **Feasibility**: **FEASIBLE* negative (VAS-gated)** — sequence error; reachable only if the
  ServiceDetail state is reachable (i.e. a VAS is offered).
- **Status**: N/A (VAS-gated state not reachable)

#### TC_SECC_CMN_VTB_ServiceDetail_004
- **Source**: Table 144 (printed 256 / PDF 264) + Annex E.1.2.3 (PDF 793).
- **Objective**: As _003 (ServiceDiscoveryReq instead of ServiceDetailReq → `FAILED_SequenceError`,
  TCP close) but the PnC twin.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_002`.
- **Expected**: ServiceDiscovery.Res, `FAILED_SequenceError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := pnC`,
  `PICS_CMN_CMN_PkiName := PKI_1`; `PIXIT_SECC_CMN_VAS := serviceDetail`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC)

#### TC_SECC_CMN_VTB_ServiceDetail_005
- **Source**: Table 145 (printed 257 / PDF 265) + Annex E.1.2.3 (PDF 793).
- **Objective**: GoodCase; TS sends `ServiceDetailReq` with an **invalid SessionID**, valid
  ServiceID. Checks SUT replies `ServiceDetailRes` with a valid SessionID,
  `FAILED_UnknownSession`, then closes TCP within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_003`.
- **Expected**: ServiceDetail.Res, `FAILED_UnknownSession`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`;
  `PIXIT_SECC_CMN_VAS := serviceDetail`, `PIXIT_SECC_CMN_TLS := true`.
- **Feasibility**: **FEASIBLE* negative (VAS-gated)** — unknown-session.
- **Status**: N/A (VAS-gated state not reachable)

#### TC_SECC_CMN_VTB_ServiceDetail_006
- **Source**: Table 146 (printed 257 / PDF 265) + Annex E.1.2.3 (PDF 793).
- **Objective**: As _005 (invalid SessionID → `FAILED_UnknownSession`, TCP close), PnC twin.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_003`.
- **Expected**: ServiceDetail.Res, `FAILED_UnknownSession`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := pnC`,
  `PICS_CMN_CMN_PkiName := PKI_1`; `PIXIT_SECC_CMN_VAS := serviceDetail`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC)

#### TC_SECC_CMN_VTB_ServiceDetail_007
- **Source**: Table 147 (printed 258 / PDF 266) + Annex E.1.2.3 (PDF 793–794).
- **Objective**: GoodCase; TS sends `ServiceDetailReq` with the current SessionID, **invalid
  ServiceID**. Checks SUT replies `ServiceDetailRes`, current SessionID,
  `FAILED_ServiceIDInvalid`, then closes TCP within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_004`.
- **Expected**: ServiceDetail.Res, `FAILED_ServiceIDInvalid`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`;
  `PIXIT_SECC_CMN_VAS := serviceDetail`, `PIXIT_SECC_CMN_TLS := true`.
- **Feasibility**: **FEASIBLE* negative (VAS-gated)** — invalid-ServiceID; needs the
  ServiceDetail state reachable.
- **Status**: IMPLEMENTED (test_secc_iso2_service_detail.py) -- PASS d20; XFAIL v2g (FAILED_ServiceIDInvalid sent but TCP kept open >5 s)

#### TC_SECC_CMN_VTB_ServiceDetail_008
- **Source**: Table 148 (printed 258 / PDF 266) + Annex E.1.2.3 (PDF 794).
- **Objective**: As _007 (invalid ServiceID → `FAILED_ServiceIDInvalid`, TCP close), PnC twin.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_004`.
- **Expected**: ServiceDetail.Res, `FAILED_ServiceIDInvalid`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := pnC`,
  `PICS_CMN_CMN_PkiName := PKI_1`; `PIXIT_SECC_CMN_VAS := serviceDetail`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC)

#### TC_SECC_CMN_VTB_ServiceDetail_009
- **Source**: Table 149 (printed 259 / PDF 267) + Annex E.1.2.3 (PDF 794).
- **Objective**: GoodCase; TS waits until **`V2G_Sequence_Timeout`** expires after receiving a
  `ServiceDiscoveryRes` (`OK`, PaymentOption `ExternalPayment`, valid SupportedEnergyTransferMode
  + ServiceList). Checks SUT terminates the session (TCP close within
  `par_CMN_TCP_Connection_Termination_Timeout`).
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_005`.
- **Expected**: TCP close ≤5 s after the ~60 s sequence timeout.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`;
  `PIXIT_SECC_CMN_VAS := serviceDetail`, `PIXIT_SECC_CMN_TLS := true`.
- **Feasibility**: **FEASIBLE slow(~60 s)** — sequence-timeout after ServiceDiscoveryRes.
  (Note: the ExternalPayment/eIM path is reachable regardless of VAS, so this one is likely
  feasible even with no VAS offered — it only depends on ServiceDiscoveryRes.)
- **Status**: IMPLEMENTED -- PASS d20+v2g (60 s sequence timeout enforced)

#### TC_SECC_CMN_VTB_ServiceDetail_010
- **Source**: Table 150 (printed 259 / PDF 267) + Annex E.1.2.3 (PDF 794–795).
- **Objective**: As _009 but after a `ServiceDiscoveryRes` with PaymentOption `Contract`
  (PnC), then sequence-timeout → TCP close.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_005`.
- **Expected**: TCP close ≤5 s after the ~60 s sequence timeout.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := pnC`,
  `PICS_CMN_CMN_PkiName := PKI_1`; `PIXIT_SECC_CMN_VAS := serviceDetail`.
- **Feasibility**: **N/A PnC** — Contract PaymentOption.
- **Status**: N/A (PnC)

#### TC_SECC_CMN_VTB_ServiceDetail_011
- **Source**: Table 151 (printed 260 / PDF 268) + Annex E.1.2.3 (PDF 795).
- **Objective**: As _001 (valid ServiceID → `OK` + service info) but the service information is
  **internetAccess**.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_001(fail)`.
- **Expected**: ServiceDetail.Res, `OK`, requested ServiceID + internetAccess service info.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`;
  `PIXIT_SECC_CMN_VAS := serviceDetail`, `PIXIT_SECC_CMN_TLS := true`,
  `PIXIT_SECC_CMN_InternetAccess := internetAccess`.
- **Feasibility**: **FEASIBLE* happy (VAS-gated)** — only if the SUT offers an internetAccess VAS.
- **Status**: N/A (no internetAccess VAS offered)

#### TC_SECC_CMN_VTB_ServiceDetail_012
- **Source**: Table 152 (printed 260 / PDF 268) + Annex E.1.2.3 (PDF 796).
- **Objective**: As _011 (valid ServiceID → `OK`) with internetAccess **and certificate**
  service info; PnC twin.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`. Behavior `f_SECC_CMN_TB_VTB_ServiceDetail_001(fail)`.
- **Expected**: ServiceDetail.Res, `OK`, requested ServiceID + internetAccess/certificate info.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := pnC`,
  `PICS_CMN_CMN_PkiName := PKI_1`; `PIXIT_SECC_CMN_VAS := serviceDetail`,
  `PIXIT_CMN_CMN_PkiName := PKI_1`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC)

---

## 3. PaymentServiceSelection — §10.2.2.4 / Annex E.1.2.4

10 TCs, all CMN. The **eIM subset is feasible**; the Contract/PnC parts are N/A. Note the two
happy paths differ by whether a VAS is offered: **_001** (`PIXIT_SECC_CMN_VAS := none`,
precondition `ServiceDiscovery_001`) is the happy path when **no VAS** is offered — this is
the primary happy-path TC for our SUT — while **_002** (eIM `ExternalPayment`, precondition
`ServiceDetail_001`) is the with-VAS happy path. The negatives cover sequence error, unknown
session, invalid selected service (`FAILED_ServiceSelectionInvalid`), no charge service
selected (`FAILED_NoChargeServiceSelected`), sequence timeout, and mismatched payment option
(`FAILED_PaymentSelectionInvalid`). Negatives carry `CF_04_003`.

#### TC_SECC_CMN_VTB_PaymentServiceSelection_001
- **Source**: Table 153 (printed 261 / PDF 269) + Annex E.1.2.4 (PDF 796).
- **Objective**: GoodCase; TS sends `PaymentServiceSelectionReq` with the current SessionID, a
  SelectedPaymentOption, valid ServiceID and all mandatory params. Checks SUT replies
  `PaymentServiceSelectionRes`, current SessionID, ResponseCode `OK`, all mandatory params.
- **Precondition**: `f_SECC_CMN_PR_ServiceDiscovery_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentServiceSelection_001(fail)`.
- **Expected**: PaymentServiceSelection.Res, `OK`.
- **Config/PICS/PIXIT**: `CF_04_001`; PICS none; `PIXIT_SECC_CMN_VAS := none`.
- **Feasibility**: **FEASIBLE happy — primary happy-path PaymentServiceSelection TC for our
  no-VAS eIM SUT. Implement first.**
- **Status**: IMPLEMENTED (test_secc_iso2_payment_service_selection.py) -- PASS d20+v2g

#### TC_SECC_CMN_VTB_PaymentServiceSelection_002
- **Source**: Table 154 (printed 262 / PDF 270) + Annex E.1.2.4 (PDF 796).
- **Objective**: GoodCase; TS sends `PaymentServiceSelectionReq` with SelectedPaymentOption
  **`ExternalPayment`**, valid ServiceID. Checks SUT replies `PaymentServiceSelectionRes`,
  current SessionID, `OK`.
- **Precondition**: `f_SECC_CMN_PR_ServiceDetail_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentServiceSelection_001(fail)`.
- **Expected**: PaymentServiceSelection.Res, `OK`.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`;
  `PIXIT_SECC_CMN_VAS := serviceDetail`, `PIXIT_SECC_CMN_TLS := true`.
- **Feasibility**: **FEASIBLE happy (eIM)** but VAS-gated via the `ServiceDetail_001`
  precondition — needs a VAS to reach ServiceDetail. Prefer _001 unless a VAS is offered.
- **Status**: N/A (with-VAS happy path; no VAS offered -- covered by _001)

#### TC_SECC_CMN_VTB_PaymentServiceSelection_003
- **Source**: Table 155 (printed 262 / PDF 270) + Annex E.1.2.4 (PDF 797).
- **Objective**: As _002 but SelectedPaymentOption **`Contract`** → `OK`.
- **Precondition**: `f_SECC_CMN_PR_ServiceDetail_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentServiceSelection_001(fail)`.
- **Expected**: PaymentServiceSelection.Res, `OK`.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := pnC`,
  `PICS_CMN_CMN_PkiName := PKI_1`; `PIXIT_SECC_CMN_VAS := serviceDetail`.
- **Feasibility**: **N/A PnC** — Contract payment option.
- **Status**: N/A (PnC)

#### TC_SECC_CMN_VTB_PaymentServiceSelection_004
- **Source**: Table 156 (printed 263 / PDF 271) + Annex E.1.2.4 (PDF 797).
- **Objective**: GoodCase; TS sends a valid **`ServiceDiscoveryReq` instead of
  `PaymentServiceSelectionReq`** (sequence error). Checks SUT replies `ServiceDiscoveryRes`,
  current SessionID, `FAILED_SequenceError`, then closes TCP within
  `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_ServiceDetail_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentServiceSelection_002`.
- **Expected**: ServiceDiscovery.Res, `FAILED_SequenceError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_003`; PICS/PIXIT none.
- **Feasibility**: **FEASIBLE negative** (VAS-gated via `ServiceDetail_001` precondition — see
  note; if no VAS, the precondition may instead need to reach PaymentServiceSelection via the
  no-VAS path — confirm).
- **Status**: IMPLEMENTED -- PASS d20+v2g (FAILED_SequenceError + close on both stacks)

#### TC_SECC_CMN_VTB_PaymentServiceSelection_005
- **Source**: Table 157 (printed 263 / PDF 271) + Annex E.1.2.4 (PDF 797).
- **Objective**: GoodCase; TS sends `PaymentServiceSelectionReq` with an **invalid SessionID**.
  Checks SUT replies with a valid SessionID, `FAILED_UnknownSession`, then closes TCP within
  `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_ServiceDetail_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentServiceSelection_003`.
- **Expected**: PaymentServiceSelection.Res, `FAILED_UnknownSession`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_003`; PICS/PIXIT none.
- **Feasibility**: **FEASIBLE negative** (VAS-gated via precondition — see note).
- **Status**: IMPLEMENTED -- XFAIL d20 (no SessionID validation, answers OK); XFAIL v2g (FAILED_UnknownSession sent but TCP kept open >5 s)

#### TC_SECC_CMN_VTB_PaymentServiceSelection_006
- **Source**: Table 158 (printed 264 / PDF 272) + Annex E.1.2.4 (PDF 798).
- **Objective**: GoodCase; TS sends `PaymentServiceSelectionReq` with the current SessionID,
  SelectedPaymentOption, **invalid ServiceID**. Checks SUT replies with the current SessionID,
  `FAILED_ServiceSelectionInvalid`, then closes TCP within
  `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_ServiceDetail_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentServiceSelection_004`.
- **Expected**: PaymentServiceSelection.Res, `FAILED_ServiceSelectionInvalid`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_003`; PICS/PIXIT none.
- **Feasibility**: **FEASIBLE negative** — unoffered/invalid selected service.
- **Status**: IMPLEMENTED -- XFAIL d20 (accepts an unoffered extra ServiceID with OK); XFAIL v2g (FAILED_ServiceSelectionInvalid sent but TCP kept open >5 s)

#### TC_SECC_CMN_VTB_PaymentServiceSelection_007
- **Source**: Table 159 (printed 264 / PDF 272) + Annex E.1.2.4 (PDF 798).
- **Objective**: GoodCase; TS sends `PaymentServiceSelectionReq` with the current SessionID,
  SelectedPaymentOption, all mandatory params but **without a ServiceID value equal to 1**
  (i.e. no charge service selected). Checks SUT replies with the current SessionID,
  `FAILED_NoChargeServiceSelected`, then closes TCP within
  `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_ServiceDetail_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentServiceSelection_005`.
- **Expected**: PaymentServiceSelection.Res, `FAILED_NoChargeServiceSelected`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_003`; PICS/PIXIT none.
- **Feasibility**: **FEASIBLE negative** — no-charge-service-selected.
- **Status**: IMPLEMENTED -- PASS d20; XFAIL v2g (FAILED_NoChargeServiceSelected sent but TCP kept open >5 s)

#### TC_SECC_CMN_VTB_PaymentServiceSelection_008
- **Source**: Table 160 (printed 265 / PDF 273) + Annex E.1.2.4 (PDF 798).
- **Objective**: GoodCase; TS waits until **`V2G_Sequence_Timeout`** expires after receiving a
  `ServiceDetailRes` (`OK`, requested ServiceID). Checks SUT terminates the session (TCP close
  within `par_CMN_TCP_Connection_Termination_Timeout`).
- **Precondition**: `f_SECC_CMN_PR_ServiceDetail_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentServiceSelection_006`.
- **Expected**: TCP close ≤5 s after the ~60 s sequence timeout.
- **Config/PICS/PIXIT**: `CF_04_001`; PICS/PIXIT none.
- **Feasibility**: **FEASIBLE slow(~60 s)** (VAS-gated — waits after a ServiceDetailRes, so
  needs a VAS to reach that state).
- **Status**: N/A (VAS-gated ServiceDetail state not reachable)

#### TC_SECC_CMN_VTB_PaymentServiceSelection_009
- **Source**: Table 161 (printed 265 / PDF 273) + Annex E.1.2.4 (PDF 798–799).
- **Objective**: GoodCase; TS sends `PaymentServiceSelectionReq` with SelectedPaymentOption
  **`contract`**, valid ServiceID — but the SUT is configured for **externalPayment/eIM**.
  Checks SUT replies with the current SessionID, `FAILED_PaymentSelectionInvalid`, then closes
  TCP within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_ServiceDetail_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentServiceSelection_007`.
- **Expected**: PaymentServiceSelection.Res, `FAILED_PaymentSelectionInvalid`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_003`; `PICS_CMN_CMN_IdentificationMode := eIM`;
  `PIXIT_SECC_CMN_PaymentOption := externalPayment`.
- **Feasibility**: **FEASIBLE negative (eIM config)** — the EV requests contract, the eIM SUT
  must reject it. This is the eIM-side mismatch case (contrast _010). VAS-gated via precondition.
- **Status**: IMPLEMENTED -- PASS d20; XFAIL v2g (FAILED_PaymentSelectionInvalid sent but TCP kept open >5 s)

#### TC_SECC_CMN_VTB_PaymentServiceSelection_010
- **Source**: Table 162 (printed 266 / PDF 274) + Annex E.1.2.4 (PDF 799).
- **Objective**: Mirror of _009: TS sends SelectedPaymentOption **`externalPayment`** while
  the SUT is configured for **contract/PnC** → `FAILED_PaymentSelectionInvalid`, TCP close.
- **Precondition**: `f_SECC_CMN_PR_ServiceDetail_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentServiceSelection_007`.
- **Expected**: PaymentServiceSelection.Res, `FAILED_PaymentSelectionInvalid`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_003`; `PICS_CMN_CMN_IdentificationMode := pnC`;
  `PIXIT_SECC_CMN_PaymentOption := contract`.
- **Feasibility**: **N/A PnC** — requires the SUT configured for contract/PnC.
- **Status**: N/A (PnC)

---

## 4. PaymentDetails — §10.2.2.5 / Annex E.1.2.5

10 TCs, all CMN, **all Plug-and-Charge** (`PICS_CMN_CMN_IdentificationMode := pnC`, contract
certificate chains, EMAID, GenChallenge). **The entire group is N/A for our eIM SUT.**
Recorded for completeness. The happy cases (001/002/003) reuse behavior
`_PaymentDetails_001` from three different cert-provisioning preconditions
(`PaymentServiceSelection_001`, `CertificateInstallation_001`, `CertificateUpdate_001`); the
negatives cover sequence error, unknown session, sequence timeout, and a family of invalid
contract-cert chains (expired / invalid-content / expired-issuer-SubCA) each asserting a
`FAILED_*` (or one-of `FAILED`/`FAILED_NoCertificateAvailable`/`FAILED_CertificateNotAllowedAtThisEVSE`)
ResponseCode.

#### TC_SECC_CMN_VTB_PaymentDetails_001
- **Source**: Table 163 (printed 266 / PDF 274) + Annex E.1.2.5 (PDF 799).
- **Objective**: GoodCase; TS sends `PaymentDetailsReq` with the current SessionID, valid
  EMAID, contract certificate chain. Checks SUT replies `PaymentDetailsRes`, current
  SessionID, `OK`, valid GenChallenge.
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentDetails_001(fail)`.
- **Expected**: PaymentDetails.Res, `OK`, valid GenChallenge.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := pnC`,
  `PICS_CMN_CMN_PkiName := PKI_1`; `PIXIT_SECC_CMN_CertificateHandling := _none`,
  `PIXIT_CMN_CMN_PkiName := PKI_1`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_PaymentDetails_002
- **Source**: Table 164 (printed 267 / PDF 275) + Annex E.1.2.5 (PDF 799–800).
- **Objective**: As _001 (valid EMAID + contract cert chain → `OK`, valid GenChallenge) but
  after a certificate **installation** provisioning.
- **Precondition**: `f_SECC_CMN_PR_CertificateInstallation_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentDetails_001(fail)`.
- **Expected**: PaymentDetails.Res, `OK`, valid GenChallenge.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := pnC`, PKI_1;
  `PIXIT_SECC_CMN_CertificateHandling := certInstall`, `PIXIT_CMN_CMN_PkiName := PKI_1`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_PaymentDetails_003
- **Source**: Table 165 (printed 267 / PDF 275) + Annex E.1.2.5 (PDF 800).
- **Objective**: As _001 but after a certificate **update** provisioning.
- **Precondition**: `f_SECC_CMN_PR_CertificateUpdate_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentDetails_001(fail)`.
- **Expected**: PaymentDetails.Res, `OK`, valid GenChallenge.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `PIXIT_SECC_CMN_CertificateHandling := certUpdate`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_PaymentDetails_004
- **Source**: Table 166 (printed 268 / PDF 276) + Annex E.1.2.5 (PDF 800).
- **Objective**: GoodCase; TS sends a valid **`ServiceDiscoveryReq` instead of
  `PaymentDetailsReq`** → `ServiceDiscoveryRes`, `FAILED_SequenceError`, TCP close within
  `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentDetails_002`.
- **Expected**: ServiceDiscovery.Res, `FAILED_SequenceError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `CertificateHandling := _none`.
- **Feasibility**: **N/A PnC** — reachable only via the PnC PaymentServiceSelection (contract) path.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_PaymentDetails_005
- **Source**: Table 167 (printed 268 / PDF 276) + Annex E.1.2.5 (PDF 800).
- **Objective**: GoodCase; TS sends `PaymentDetailsReq` with an **invalid SessionID** →
  `FAILED_UnknownSession`, TCP close.
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentDetails_003`.
- **Expected**: PaymentDetails.Res, `FAILED_UnknownSession`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `CertificateHandling := _none`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_PaymentDetails_006
- **Source**: Table 168 (printed 269 / PDF 277) + Annex E.1.2.5 (PDF 800).
- **Objective**: GoodCase; TS waits until **`V2G_Sequence_Timeout`** expires after receiving a
  `PaymentServiceSelectionRes` (`OK`) → SUT terminates session (TCP close).
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior `f_SECC_CMN_TB_VTB_PaymentDetails_004`.
- **Expected**: TCP close ≤5 s after the ~60 s sequence timeout.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `CertificateHandling := _none`.
- **Feasibility**: **N/A PnC** — sequence-timeout after a contract PaymentServiceSelection.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_PaymentDetails_007
- **Source**: Table 169 (printed 269 / PDF 277) + Annex E.1.2.5 (PDF 801).
- **Objective**: GoodCase; TS sends `PaymentDetailsReq` with valid EMAID but an **invalid
  contract certificate chain (Expired)** → `FAILED_CertificateExpired`, TCP close.
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior
  `f_SECC_CMN_TB_VTB_PaymentDetails_005("CRT_CONTRACT_LEAF_EXPIRED","CRT_MO_SUB2_VALID","CRT_MO_SUB1_VALID", fAILED_CertificateExpired)`.
- **Expected**: PaymentDetails.Res, `FAILED_CertificateExpired`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `CertificateHandling := _none`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_PaymentDetails_008
- **Source**: Table 170 (printed 270 / PDF 278) + Annex E.1.2.5 (PDF 801).
- **Objective**: GoodCase; **invalid contract cert chain (Invalid content → Country name was
  set)** → ResponseCode `FAILED` / `FAILED_NoCertificateAvailable` /
  `FAILED_CertificateNotAllowedAtThisEVSE`, TCP close.
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior
  `f_SECC_CMN_TB_VTB_PaymentDetails_005("CRT_CONTRACT_LEAF_INVALID_CONTENT","CRT_MO_SUB2_VALID","CRT_MO_SUB1_VALID", m_CMN_failedResponseCodeList_003())`.
- **Expected**: PaymentDetails.Res, one-of the failed-list codes above; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `CertificateHandling := _none`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_PaymentDetails_009
- **Source**: Table 171 (printed 270 / PDF 278) + Annex E.1.2.5 (PDF 801).
- **Objective**: GoodCase; **invalid contract cert chain (Expired issuer Sub CA 1)** →
  ResponseCode `FAILED` / `FAILED_NoCertificateAvailable` /
  `FAILED_CertificateNotAllowedAtThisEVSE`, TCP close.
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior
  `f_SECC_CMN_TB_VTB_PaymentDetails_005("CRT_CONTRACT_LEAF_EXPIRED_ISSUER_SUB1","CRT_MO_SUB2_EXPIRED","CRT_MO_SUB1_VALID", m_CMN_failedResponseCodeList_003())`.
- **Expected**: PaymentDetails.Res, one-of the failed-list codes; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `CertificateHandling := _none`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_PaymentDetails_010
- **Source**: Table 172 (printed 271 / PDF 279) + Annex E.1.2.5 (PDF 801).
- **Objective**: GoodCase; **invalid contract cert chain (Expired issuer Sub CA 2)** →
  ResponseCode `FAILED` / `FAILED_NoCertificateAvailable` /
  `FAILED_CertificateNotAllowedAtThisEVSE`, TCP close.
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior
  `f_SECC_CMN_TB_VTB_PaymentDetails_005("CRT_CONTRACT_LEAF_EXPIRED_ISSUER_SUB2","CRT_MO_SUB2_VALID","CRT_MO_SUB1_EXPIRED", m_CMN_failedResponseCodeList_003())`.
- **Expected**: PaymentDetails.Res, one-of the failed-list codes; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `CertificateHandling := _none`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

---

## 5. Authorization — §10.2.2.6 / Annex E.1.2.6

17 TCs, all CMN. Two authorization paths: **eIM** (`AuthorizationReq` with no signature,
precondition `PaymentServiceSelection_001`) and **PnC** (signature + GenChallenge,
precondition `PaymentDetails_001`). **The eIM subset is feasible**; the PnC-variant TCs
(GenChallenge / signature / cert-provisioning) are N/A. The eIM-feasible set is:
**001** (happy), **003** (sequence error), **005** (unknown session), **008** (sequence
timeout), **014** (SECC Ongoing-timer timeout). The other twelve (002, 004, 006, 007, 009,
010, 011, 012, 013, 015, 016, 017) are PnC. Happy paths loop `AuthorizationReq`↔`AuthorizationRes`
while `EVSEProcessing = Ongoing[_WaitingForCustomerInteraction]`, ending on `Finished` (or
`V2G_EVCC_Ongoing_Timer`); the 014–017 quartet instead drives the SUT-side
`V2G_SECC_Ongoing_Timer` to expiry, then asserts TCP close.

#### TC_SECC_CMN_VTB_Authorization_001
- **Source**: Table 173 (printed 272 / PDF 280) + Annex E.1.2.6 (PDF 802).
- **Objective**: GoodCase; TS sends `AuthorizationReq` with the current SessionID and all
  mandatory params. Checks SUT replies `AuthorizationRes`, current SessionID, `OK`,
  `EVSEProcessing = Finished`. If an earlier `AuthorizationRes` had
  `EVSEProcessing = Ongoing_WaitingForCustomerInteraction`, the TS repeats the
  `AuthorizationReq` until authorization finishes or `V2G_EVCC_Ongoing_Timer` expires.
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_001(fail)`.
- **Expected**: Authorization.Res, `OK`, `EVSEProcessing = Finished` (possibly after Ongoing repeats).
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`;
  `PIXIT_SECC_CMN_AuthorizationOngoing := unknown`.
- **Feasibility**: **FEASIBLE happy — primary happy-path Authorization TC (eIM). Implement first.**
- **Status**: IMPLEMENTED (test_secc_iso2_authorization.py) -- PASS d20+v2g (Ongoing->Finished loop settles in 1-2 polls)

#### TC_SECC_CMN_VTB_Authorization_002
- **Source**: Table 174 (printed 272 / PDF 280) + Annex E.1.2.6 (PDF 802–803).
- **Objective**: As _001 but PnC: `AuthorizationReq` with a **valid signature** and valid
  GenChallenge → `OK`, `EVSEProcessing = Finished` (Ongoing repeats allowed).
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_002(fail)`.
- **Expected**: Authorization.Res, `OK`, `EVSEProcessing = Finished`.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `PIXIT_CMN_CMN_PkiName := PKI_1`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_003
- **Source**: Table 175 (printed 273 / PDF 281) + Annex E.1.2.6 (PDF 803).
- **Objective**: GoodCase; TS sends a valid **`ServiceDiscoveryReq` instead of
  `AuthorizationReq`** → `ServiceDiscoveryRes`, current SessionID, `FAILED_SequenceError`,
  TCP close within `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_003`.
- **Expected**: ServiceDiscovery.Res, `FAILED_SequenceError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`.
- **Feasibility**: **FEASIBLE negative (eIM)** — sequence error.
- **Status**: IMPLEMENTED -- PASS d20+v2g

#### TC_SECC_CMN_VTB_Authorization_004
- **Source**: Table 176 (printed 273 / PDF 281) + Annex E.1.2.6 (PDF 803).
- **Objective**: As _003 (ServiceDiscoveryReq instead → `FAILED_SequenceError`, TCP close) but
  reached via the PnC precondition.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_003`.
- **Expected**: ServiceDiscovery.Res, `FAILED_SequenceError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1.
- **Feasibility**: **N/A PnC** — same behavior fn as _003 but needs the PnC PaymentDetails
  precondition to reach the authorization state.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_005
- **Source**: Table 177 (printed 274 / PDF 282) + Annex E.1.2.6 (PDF 803).
- **Objective**: GoodCase; TS sends `AuthorizationReq` with an **invalid SessionID** →
  `ServiceDiscoveryRes` with a valid SessionID, `FAILED_UnknownSession`, TCP close.
  (Response message is `ServiceDiscoveryRes` per the description table.)
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_004`.
- **Expected**: `FAILED_UnknownSession`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`.
- **Feasibility**: **FEASIBLE negative (eIM)** — unknown-session.
- **Status**: IMPLEMENTED -- XFAIL d20 (no SessionID validation, answers OK); XFAIL v2g (FAILED_UnknownSession sent but TCP kept open >5 s)

#### TC_SECC_CMN_VTB_Authorization_006
- **Source**: Table 178 (printed 274 / PDF 282) + Annex E.1.2.6 (PDF 804).
- **Objective**: PnC; `AuthorizationReq` with a **valid signature, invalid SessionID**, valid
  GenChallenge → `FAILED_UnknownSession`, TCP close.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_005`.
- **Expected**: `FAILED_UnknownSession`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_007
- **Source**: Table 179 (printed 275 / PDF 283) + Annex E.1.2.6 (PDF 804).
- **Objective**: PnC; `AuthorizationReq` with a valid signature, current SessionID, **invalid
  GenChallenge** → `FAILED_ChallengeInvalid`, TCP close.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_006`.
- **Expected**: `FAILED_ChallengeInvalid`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `PIXIT_CMN_CMN_PkiName := PKI_1`.
- **Feasibility**: **N/A PnC** — GenChallenge is PnC-only.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_008
- **Source**: Table 180 (printed 275 / PDF 283) + Annex E.1.2.6 (PDF 804).
- **Objective**: GoodCase; TS waits until **`V2G_Sequence_Timeout`** expires after receiving a
  `PaymentServiceSelectionRes` (`OK`) → SUT terminates session (TCP close).
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_007`.
- **Expected**: TCP close ≤5 s after the ~60 s sequence timeout.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`.
- **Feasibility**: **FEASIBLE slow(~60 s) (eIM)** — sequence timeout on the eIM path.
- **Status**: IMPLEMENTED -- PASS d20+v2g (60 s sequence timeout enforced)

#### TC_SECC_CMN_VTB_Authorization_009
- **Source**: Table 181 (printed 276 / PDF 284) + Annex E.1.2.6 (PDF 804–805).
- **Objective**: As _008 but waits `V2G_Sequence_Timeout` after a `PaymentDetailsRes` (`OK`,
  valid GenChallenge) → TCP close. PnC path.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_007`.
- **Expected**: TCP close ≤5 s after the ~60 s sequence timeout.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `PIXIT_CMN_CMN_PkiName := PKI_1`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_010
- **Source**: Table 182 (printed 276 / PDF 284) + Annex E.1.2.6 (PDF 805).
- **Objective**: PnC; `AuthorizationReq` with an **invalid signature (wrong private key used)**,
  current SessionID, valid GenChallenge → `FAILED_SignatureError`, TCP close.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_008`.
- **Expected**: `FAILED_SignatureError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `PIXIT_CMN_CMN_PkiName := PKI_1`.
- **Feasibility**: **N/A PnC** — signature is PnC-only.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_011
- **Source**: Table 183 (printed 277 / PDF 285) + Annex E.1.2.6 (PDF 805).
- **Objective**: PnC; `AuthorizationReq` with an **invalid signature (signed body changed
  after signature calculation)**, current SessionID, valid GenChallenge →
  `FAILED_SignatureError`, TCP close.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_009`.
- **Expected**: `FAILED_SignatureError`; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `PIXIT_CMN_CMN_PkiName := PKI_1`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_012
- **Source**: Table 184 (printed 277 / PDF 285) + Annex E.1.2.6 (PDF 805).
- **Objective**: PnC happy path (valid signature, current SessionID, valid GenChallenge → `OK`,
  `EVSEProcessing = Finished`, Ongoing repeats) after a certificate **installation** provisioning.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_002(fail)`.
- **Expected**: Authorization.Res, `OK`, `EVSEProcessing = Finished`.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `PIXIT_SECC_CMN_CertificateHandling := certInstall`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_013
- **Source**: Table 185 (printed 278 / PDF 286) + Annex E.1.2.6 (PDF 805–806).
- **Objective**: As _012 but after a certificate **update** provisioning → `OK`, `Finished`.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_002(fail)`.
- **Expected**: Authorization.Res, `OK`, `EVSEProcessing = Finished`.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `PIXIT_SECC_CMN_CertificateHandling := certUpdate`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_014
- **Source**: Table 186 (printed 278 / PDF 286) + Annex E.1.2.6 (PDF 806).
- **Objective**: GoodCase; TS sends `AuthorizationReq` (current SessionID) → `AuthorizationRes`,
  `OK`, `EVSEProcessing = Finished`. Then the **repetition of the Authorization sequence is
  checked** (`EVSEProcessing = Ongoing_WaitingForCustomerInteraction`) until the SUT-side
  **`V2G_SECC_Ongoing_Timer`** expires; the TS then checks the SUT closes TCP within
  `par_CMN_TCP_Connection_Termination_Timeout`.
- **Precondition**: `f_SECC_CMN_PR_PaymentServiceSelection_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_010`.
- **Expected**: `OK`, `EVSEProcessing = Finished` then Ongoing repeats to SECC-timer expiry;
  TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS_CMN_CMN_IdentificationMode := eIM`,
  `PICS_SECC_CMN_EIMDone := v2gAuthorization`.
- **Feasibility**: **FEASIBLE slow (eIM)** — drives the SECC Ongoing-timer to expiry. Confirm
  EVerest enforces `V2G_SECC_Ongoing_Timer`; slow (waits the ongoing timer, then a 5 s close).
- **Status**: IMPLEMENTED -- XFAIL both stacks (eIM DummyTokenProvider auto-authorizes; SECC Ongoing-timer dwell not stimulable)

#### TC_SECC_CMN_VTB_Authorization_015
- **Source**: Table 187 (printed 279 / PDF 287) + Annex E.1.2.6 (PDF 806).
- **Objective**: As _014 (repetition with `EVSEProcessing = Ongoing` until `V2G_SECC_Ongoing_Timer`
  expiry, then TCP close) but PnC.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_011`.
- **Expected**: Ongoing repeats to SECC-timer expiry; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `PIXIT_CMN_CMN_PkiName := PKI_1`,
  `PIXIT_SECC_CMN_AuthorizationOngoing := ongoing`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_016
- **Source**: Table 188 (printed 280 / PDF 288) + Annex E.1.2.6 (PDF 806).
- **Objective**: As _015 (Ongoing repetition → `V2G_SECC_Ongoing_Timer` expiry → TCP close),
  PnC after a certificate **installation** provisioning.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_011`.
- **Expected**: Ongoing repeats to SECC-timer expiry; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1; `PIXIT_SECC_CMN_CertificateHandling := certInstall`,
  `PIXIT_SECC_CMN_AuthorizationOngoing := ongoing`.
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

#### TC_SECC_CMN_VTB_Authorization_017
- **Source**: Table 189 (printed 280 / PDF 288) + Annex E.1.2.6 (PDF 806, wrapper begins at
  page bottom).
- **Objective**: As _015/_016 (Ongoing repetition → `V2G_SECC_Ongoing_Timer` expiry → TCP
  close), PnC — by pattern the certificate **update** provisioning variant.
- **Precondition**: `f_SECC_CMN_PR_PaymentDetails_001`. Behavior `f_SECC_CMN_TB_VTB_Authorization_011`
  (**inferred** — the E.1.2.6 wrapper body for _017 was not captured in the read range;
  consistent with _015/_016). Description table's PICS row (certUpdate expected) was partly
  clipped — verify against the standard.
- **Expected**: Ongoing repeats to SECC-timer expiry; TCP closed ≤5 s.
- **Config/PICS/PIXIT**: `CF_04_001`; `PICS = pnC`, PKI_1 (certUpdate — to confirm).
- **Feasibility**: **N/A PnC**.
- **Status**: N/A (PnC; runtime skip, eIM SUT)

---

## Summary — TC counts and IDs per group

| Group | n | eIM-feasible (subject to notes) | N/A PnC | Deferred / AC-cfg |
|---|---|---|---|---|
| ServiceDiscovery | 8 | CMN 001–004 (4) | — | AC 001/002 (AC-cfg+pause), DC 001/002 (pause) |
| ServiceDetail | 12 | 001,003,005,007,009,011 (6, all VAS-gated except 009) | 002,004,006,008,010,012 | — |
| PaymentServiceSelection | 10 | 001,002,004,005,006,007,008,009 (8) | 003,010 | — |
| PaymentDetails | 10 | 0 | all 10 | — |
| Authorization | 17 | 001,003,005,008,014 (5) | 002,004,006,007,009,010,011,012,013,015,016,017 (12) | — |

Total extracted: **57 TCs** (8 + 12 + 10 + 10 + 17).

Immediate first-wave happy paths for the DC/eIM/no-TLS/no-PnC SUT:
`ServiceDiscovery_001` → `PaymentServiceSelection_001` (no-VAS) → `Authorization_001`,
plus their negatives (ServiceDiscovery 002/003, PSS 004/005/006/007/009, Authorization
003/005) and the slow sequence-timeout cases (ServiceDiscovery_004, PSS_008,
Authorization_008/014).

---

## Implementation results (2026-07-10, SIL rig, both stacks)

Test files: `test_secc_iso2_service_discovery.py`, `test_secc_iso2_service_detail.py`,
`test_secc_iso2_payment_service_selection.py`, `test_secc_iso2_payment_details.py`,
`test_secc_iso2_authorization.py` (74 collected pytest items; live TCs parametrized
d20+v2g). Empirical SUT offer (both stacks): ChargeService ServiceID 1
(EVCharging, FreeService, DC_extended+DC_core), PaymentOptionList=[ExternalPayment],
**no ServiceList/VAS** → ServiceDetail VAS paths N/A; PSS_002/008 N/A.

| Group | pass | xfail | skip (N/A / NOT IMPL) |
|---|---|---|---|
| ServiceDiscovery | 5 | 3 | 4 |
| ServiceDetail | 3 | 1 | 10 |
| PaymentServiceSelection | 6 | 6 | 4 |
| PaymentDetails | 0 | 0 | 10 |
| Authorization | 6 | 4 | 12 |
| **total** | **20** | **14** | **40** |

SUT deviations found (all xfail-tracked):
1. **d20 closes without FAILED_SequenceError response** (wave-2 deviation repeats):
   ServiceDiscovery_002. (In the deeper states d20 DOES respond FAILED_SequenceError —
   PSS_004 / Authorization_003 pass on both stacks, matching the libiso15118
   `respond_error_and_stop` fix wave.)
2. **No SessionID validation on both stacks** for ServiceDiscoveryReq (d20;
   answers OK) and on d20 for PaymentServiceSelection/Authorization:
   ServiceDiscovery_003, PSS_005, Authorization_005 [d20].
3. **v2g responds FAILED_\* but keeps TCP open** past the 5 s termination window
   (only the 60 s sequence timeout ends the session); it does close promptly after
   FAILED_SequenceError: ServiceDiscovery_003, ServiceDetail_007, PSS_005/006/007/009,
   Authorization_005 [v2g].
4. **d20 accepts an unoffered extra ServiceID** in SelectedServiceList with OK
   instead of FAILED_ServiceSelectionInvalid: PSS_006 [d20].
5. **Authorization_014 not stimulable**: the eIM DummyTokenProvider auto-authorizes at
   session start, so EVSEProcessing settles to Finished and the SECC Ongoing-timer
   dwell (Ongoing_WaitingForCustomerInteraction) never occurs.

All six 60 s sequence-timeout TCs (ServiceDiscovery_004, ServiceDetail_009,
Authorization_008 × both stacks) PASS — both stacks enforce V2G_Sequence_Timeout
in these states.
