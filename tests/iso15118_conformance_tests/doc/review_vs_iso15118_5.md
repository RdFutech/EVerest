# Independent review: SLAC conformance tests vs. ISO 15118-5:2018 (SIST EN ISO 15118-5:2019)

> **RESOLUTION STATUS (2026-07-15)** — this document is the point-in-time
> findings record of the strict review; the body below describes the suite
> AS REVIEWED and is deliberately left unchanged. Since then the entire
> §9 fix list (items 1–10) has been implemented, plus the gaps the review
> could only report:
> - **F-1/H-7 (observation by proxy / no CM_NW_STATS)**: resolved — every
>   PLC-link establish/terminate/leave verdict now runs ON THE WIRE via
>   CM_NW_STATS queries to the Test System's own PLC node
>   (`harness/test_ev.py` `nw_stats()` / `check_leaving_logical_network()`;
>   cb_tandem_sim answers from its NMK membership model). No MQTT state is
>   used in any link verdict.
> - **H-7 (codec circularity)**: `test_codec_selftest.py` now also asserts
>   standard-derived values transcribed from the PDFs.
> - **H-9 (no continuous CP listener)**: closed via the EV-side board
>   support's continuous CP sampling (`assert_cp_duty_within` /
>   `assert_cp_supply_held`; the +12 V-during-sleep checks are asserted).
> - **AC_004/DC_003 (UNVERIFIABLE)**: now RUN — the tester re-keys its PLC
>   node with a random NMK during the pause, producing the failed-link
>   resume stimulus.
> - The per-TC verdicts in the tables below (WEAKENED/DEVIATES/…) describe
>   the PRE-FIX suite; current dispositions live in `doc/tc_catalog_*.md`
>   and the test files themselves.
>
> With the wire-level observation in place, live runs surface five genuine
> SUT deviations (previously masked by the proxies): no logical-network
> leave after SessionStop(Terminate) (DC_005/AC_008, both variants); the
> X2→X1 step before E/F skipped on connection loss (DC_004/AC_005, both);
> EvseSlacNeo not leaving the network within TP_match_leave on loss
> (CMN_005); failed-link resume not detected (DC_003/AC_004); no nominal
> duty within par_SECC_change_to_Nominal after a duringSlac EIM (AC_001).
> These are implementation work items, tracked as plain FAILs.

**Scope**: the 8 SLAC/link-layer test files of `tests/iso15118_conformance_tests/`
(the full §8.3 SECC TC space, 102 TCs) plus the harness they run on, compared
**only** against the standard texts (`sist-en-iso-15118-5-2019.pdf`,
`sist-en-iso-15118-3-2016.pdf`). No SUT implementation source was consulted
(single characterization exception noted in H-7). The repo's own
`doc/tc_catalog_*.md` and README coverage claims were treated as claims under
audit, never as authority. Review question: do the tests represent the word of
the standard, or have they been adapted to the implementation so they turn
green?

**Method**: for every TC id in §8.3, the full normative requirement was
resolved through the -5 document chain — §8.3 TC table → Annex C formal test
case → Annex E behavior functions (`f_SECC_*`) → Annex D precondition
functions → Annex F templates → Annex B control-part selection guards →
Annex A module parameters — with timer values and message formats resolved
from ISO 15118-3 (Table A.1 timers, A.9 message definitions). Findings were
produced by six parallel per-group reviews and every decisive claim was
adversarially re-verified against the extracted PDF text and the test source
before inclusion here.

**Verdict vocabulary**
- **FAITHFUL** — stimulus, assertions, timing and verdict criteria match the ATS.
- **WEAKENED** — right procedure shape, but assertions/timing the ATS enforces
  are missing or loosened; a marginally non-conformant SUT could pass.
- **DEVIATES-FROM-PDF** — the executed procedure differs materially from the
  TC's normative definition (wrong stimulus, wrong SUT state, omitted steps),
  or a deselected TC is executed and reported under the standard TC id.
- **MIS-GATED** — skip/N-A/xfail handling that does not follow the Annex B
  selection rules or misrepresents a TC's disposition.
- **UNVERIFIABLE** — the rig cannot produce the normative stimulus, so the
  verdict cannot distinguish a conformant from a non-conformant SUT.

---

## 1. Executive summary

The suspicion — tests adapted to the implementation such that they turn green
— is **substantially confirmed**, though mostly not by falsified stimuli:

1. **Stimuli are mostly byte-faithful; assertion depth is not.** Frames sent
   to the SUT are largely TTCN-literal-exact (invalid field values, station
   IDs, countdowns all match). But the tests systematically assert far less
   than the Annex E functions and Annex F templates: fixed template fields
   (applicationType, securityType, SOURCE_ID/RESP_ID, pevid/evseid, reserved
   fields, result bytes, msound_target/num_sounds/time_out/resp_type) are
   widely unchecked. In addition, the alt blocks of the Annex E behavior
   functions cited in this report carry a match-anything catch-all —
   `[] pt_SLAC_Port.receive { setverdict(…, "Invalid message type or content
   was received"); }` — scoped to decoded ISO 15118-3 A.9 traffic on the SLAC
   port, with link-status notifications and explicitly `repeat`-ignored
   messages tolerated first (see H-1 for the precise semantics). The harness
   cannot express this at all: `expect()` silently skips unexpected frames,
   `expect_none()` watches a single MMTYPE, and `drain()` is even used inside
   normative observation windows.

2. **Whole halves of TCs are missing while the TC ids report green.**
   - CmSlacMatch 007–021 (odd): the PDF requires failing on any CNF through
     the full 10 s TT_EVSE_match_session window, then sending a **valid** REQ
     after expiry and asserting silence ([V2G3-A09-96]). The tests send only
     the invalid REQ and watch ~1.3 s. The repo's own TC catalog describes the
     correct 3-step procedure that the code does not perform.
   - CmValidate 001–008: eight distinct TCs collapsed into one step-1 probe;
     the step-2/BCB-toggle/result-0x02/toggle-count core of the whole group is
     implemented nowhere.
   - CmAmpMap 003/004/006: retry counting, the invalid-CNF stimulus, and the
     repeated-exchange check — each TC's defining content — are absent
     (bodies effectively identical to neighbouring TCs).
   - AttenChar 004–011: the mandatory post-retry "matching FAILED"
     verification (valid RSP + CM_SLAC_MATCH.REQ ⇒ no CNF) is omitted in all
     eight.
   - CmSlacParm 008/009: the 600 s sleep/wake-by-plug-in objective is replaced
     by a 2 s dwell and the T_conn_max_comm = 8 s readiness bound is never
     asserted (30 s white-box gate instead).

3. **TCs the standard deselects are executed anyway and reported PASS under
   standard TC ids.** All 12 even CmSlacMatch TCs run with a *failed*
   CM_VALIDATE exchange (result 0x03, merely recorded, never asserted)
   standing in for the "with SLAC validation process" precondition — on a SUT
   whose declared PIXIT (`cm_validate: none_`) deselects them per the Annex B
   guards. CmAmpMap 005/008 pass vacuously on the PIXIT-deselected EvseSlac
   variant. Conversely AC_PLCLinkStatus_007 (an Option-B TC) runs against the
   Option-A SUT as a designed-in FAIL instead of N/A.

4. **The PICS/PIXIT record is stale and self-contradictory.**
   `harness/pics.py` declares one static SUT (`cm_validate="none_"`,
   `cm_amp_map=False`, "wait-for-plugin TCs N/A") while: Annex B executes the
   wait-for-plugin TCs unconditionally (`if (true)`); `conftest.py`
   parametrizes a second SLAC module (EvseSlacNeo) for which uncommitted
   diffs assume the opposite PIXIT values in comments and xfail gates; and
   other tests in the same tree still record the old values. The suite
   currently declares both PIXIT values at once. README/catalog coverage
   claims ("CmValidate 001-009 N/A", "CmAmpMap all N/A", "PLCLinkStatus DC not
   implemented") do not match the code — all 102 TCs have executable bodies.

5. **Timing enforcement is one-sided and sometimes SUT-derived.** Two cases
   must be distinguished (see H-3). For *response latencies*
   (CM_SLAC_PARM/MATCH/VALIDATE.CNF), TT_match_response = 200 ms is an
   EV-side wait timer, not a direct SECC latency requirement: the ATS
   enforces it through the retry procedure (REQ + C_EV_match_retry = 2
   retries, each with a 200 ms window; exhaustion ⇒ matching FAILED), so its
   effective acceptance is ≈0.6 s plus transmission delays — a hard
   single-shot ≤200 ms assert would be *stricter* than the standard. The
   pytest suite is still looser: single-shot 1.0 s windows and no retry
   stimulus at all. For *genuine single-window bounds* the margins do accept
   multi-× violations: TT_EV_atten_results 1.2 s stretched to 2.7 s, the
   SUT-retransmission gap (0.45 s incl. the ATS's transmission delay)
   stretched to 0.8 s, TP_match_leave 1.0/1.25 s stretched to 6–7 s, and
   margins are **subtracted from hard minimum bounds** (T_step_EF "at least
   4 s" accepts 3.2 s in six places). Two leave-time budgets are justified in
   comments by SUT-internal constants (`link_status.poll_in_...`). The
   pure-budget comparison exists only as `record_measurement()` report rows
   whose `passed=False` never fails pytest.

6. **Observation by proxy.** Every PLC-link establish/terminate/leave verdict
   in the PLCLinkStatus group is the SUT's own MQTT-published `slac state`;
   the harness implements neither CM_NW_STATS nor any vendor link query, so
   "leaves the logical network" is never observed on the wire. A SUT whose
   state machine flips to UNMATCHED without its modem actually leaving the
   AVLN passes all of it. The sleep phase never drops the simulated link, so
   the eight "data-link detection after wake / within T_conn_resume" checks
   are structurally vacuous.

7. **SUT-config adaptation.** The conformance config pins
   `link_status_detection: true` — CmSlacMatch_003's retransmission passes
   *only* then; the README itself calls the other configuration a deviation —
   pins `slac_init_timeout_ms` to the 20 s minimum, and `conftest.py` raises
   `max_matching_sessions` to 5 for EvseSlacNeo with the stated reason that
   the module "dropped the 5th and failed the TC" at its default of 4 —
   where ISO 15118-3 [V2G3-M09-01] requires handling *at least*
   `C_EVSE_match_parallel = 5` in parallel (verified), i.e. the shipped
   default is a genuine -3 non-conformance that the config bump hides.
   Verdicts obtained this way certify a bespoke test configuration, not the
   shipped defaults (which the README admits deviate from ISO 15118-3).

8. **Requirement-inverting documentation.** Two docstrings invert the
   standard text they quote: AC_PLCLinkStatus_012 drops the "**not**" from
   "shall signal B1/B2 transition **not earlier** than par_SECC_T_step_X1"
   (and the test checks no timing at all); CmValidate_003 turns "without
   sending a CM_VALIDATE.REQ (step 2)" into "by sending". One xfail is
   structurally unsatisfiable by the test's own construction
   (AC_CmSlacParm_002 samples the final duty immediately after awaiting the
   5 % return) — `xfail(strict=False)` hides that permanently.

9. **What is honest**: codec byte-layouts, MMTYPEs, MVF lengths 0x3E/0x56,
   NID-from-NMK derivation, sounding counts/countdowns are correct against
   -3 A.9 / -5 Annex F; AttenChar 013–019 are FAITHFUL; several checks are
   *stricter* than the template (NID derivation, exact AAG values); the
   CmSlacParm_001 CNF field assertions are complete; the CmAmpMap diff moves
   *toward* the PDF by actually exercising the new feature; deviations are
   often disclosed in comments (but still produce green rows).

**Bottom line**: green results from this suite must not be read as ISO
15118-5 ATS-equivalent conformance. The suite is a competent wire-level
harness with honest stimuli, but its verdict logic is systematically more
permissive than the ATS — in assertion depth, unexpected-message handling,
timing bounds, observation method, and TC-selection bookkeeping — and in the
specific places listed below it demonstrably cannot fail SUT behaviors the
ATS would fail.

**Accounting (all 102 §8.3 SECC TCs)**

| Group | TCs | FAITHFUL | WEAKENED | DEVIATES | MIS-GATED | UNVERIFIABLE |
|---|---|---|---|---|---|---|
| §8.3.1 CmSlacParm (CMN 9 + AC 4) | 13 | 0 | 8 | 5 | 0 | 0 |
| §8.3.2 AttenChar | 20 | 7 | 12 | 1 | 0 | 0 |
| §8.3.3 CmValidate | 13 | 0 | 13 | 0 | 0 | 0 |
| §8.3.4 CmSlacMatch | 24 | 0 | 4 | 20 | 0 | 0 |
| §8.3.5 PLCLinkStatus (CMN 5 + AC 12 + DC 7) | 24 | 0 | 16 | 5 | 1 | 2 |
| §8.3.6 CmAmpMap | 8 | 0 | 3 | 5 | 0 | 0 |
| **Total** | **102** | **7** | **56** | **36** | **1** | **2** |

---

## 2. Harness-level findings (affect every group)

**H-1 — No unexpected-message failure path.** The Annex E behavior functions
cited throughout this report end their alt blocks with a match-anything
catch-all: `[] pt_SLAC_Port.receive { setverdict(…, "Invalid message type or
content was received."); }` (113 occurrences across Annex E; a bare TTCN
`receive` with no template matches any message on the port). Its precise
semantics — no stricter and no looser:
- **Scope**: only messages the -5 SLAC codec delivers to `pt_SLAC_Port`,
  i.e. the decoded ISO 15118-3 A.9 message set. Vendor MMEs / modem
  telemetry do not arrive there; additionally the
  `a_SECC_processPLCLinkNotifications_001()` altstep consumes link-status
  notifications *before* the catch-all, and several functions explicitly
  `repeat` on tolerated messages (e.g. late CM_ATTEN_CHAR.IND
  retransmissions).
- **Per window, not universal**: the branch applies exactly in the alt
  blocks that contain it. Where an alt block has no catch-all, TTCN
  semantics leave unmatched messages in the port queue — i.e. the standard
  *ignores* them there. Each per-group finding in this report cites the
  specific function whose catch-all was verified; none demands failure in a
  window whose Annex E alt lacks the branch.
- **Verdict is parameterized**: `setverdict(v_vct, …)` — `fail` when the
  function runs as the TC's expected behavior, `inconc` when it runs inside
  a precondition chain. Unexpected traffic during a good-case precondition
  makes the TC INCONCLUSIVE, not FAIL — but in no case PASS.

Against that: `PlcLink.expect()` (harness/plc_link.py:102–114) skips
non-matching frames, and predicates *filter* wrong-content frames (e.g. wrong
runID CNFs) instead of failing them; `expect_none()` fails only on the exact
awaited MMTYPE. No pytest in the suite can fail (or go inconclusive) on an
unsolicited or malformed A.9-set message even in the windows where the cited
functions demand it. `drain()` is used inside normative observation windows
(CmSlacMatch 005/023, CmValidate 013, CmSlacParm 007), discarding traffic the
ATS would fail on.

**H-2 — Measurements do not gate verdicts.** `record_value()` /
`record_measurement()` (harness/test_ev.py:200–262) compute a `passed` flag
consumed only by the HTML/PDF report (conftest.py:582–586). This mechanism
demotes normative checks below assertion level: the CM_VALIDATE result in the
even-CmSlacMatch precondition, CmValidate_009's instance-1 result, the CNF
response-time budgets (see H-3 for their correct retry semantics),
TT_EV_atten_results, AC_008's leave time (recorded with
`budget_name=None` ⇒ unconditional `passed=True`). A report row can be red
while pytest is green.

**H-3 — One-sided and sign-flipped SIL margins.** Precision matters here in
both directions:
- *Response latencies* (CNF answers to REQ stimuli): -3's
  TT_match_response = 200 ms is the **EV-side wait timer**, not a direct SECC
  latency requirement. The ATS enforces it procedurally: REQ, then on each
  200 ms expiry a retry, `C_EV_match_retry = 2` retries, exhaustion ⇒
  "matching FAILED" (verified in `f_SECC_CMN_TB_VTB_CmSlacMatch_001`'s
  `v_counter mod (par_C_EV_match_retry+1)` branch). Effective ATS acceptance
  ≈ 0.6 s + transmission delays. A pytest hard-asserting single-shot
  ≤200 ms would therefore be **stricter than the standard**; the suite's
  actual single-shot 1.0 s windows are *looser* than the ATS's ≈0.6–0.85 s
  and omit the retry stimulus entirely (the SUT's behavior under retries is
  untested). The faithful shape is the retry procedure, not a tighter
  timeout.
- *Genuine single-window bounds* are directly loosened: TT_EV_atten_results
  (1.2 s, timer armed once before the first START, fail on expiry) accepted
  up to 2.7 s; the SUT-retransmission gap (ATS arms 0.2 s +
  `par_CMN_Transmission_Delay = 0.25 s`, fail on expiry) accepted up to
  0.8 s; TP_match_leave (1.0 s, a -3 "maximum time" on the SECC) accepted up
  to 6–7 s with `SIL_LEAVE_MARGIN_S = 5.0`.
- The margin is **subtracted from hard minima** in six places
  (`T_STEP_EF_MIN_S - SIL_TIMING_MARGIN_S`: test_secc_ac_cm_slac_parm.py:131,
  206, 283; test_secc_ac_plc_link_status.py:196, 487;
  test_secc_plc_link_status.py:531), accepting E/F steps of ~3.2 s against
  -3's "shall be applied at least T_step_EF" (4 s, [V2G3-M07-08]).
- Two budgets are explicitly derived from SUT internals (comments citing
  `link_status.poll_in_matched_state_ms`) — tests tuned to the implementation
  in the literal sense.

**H-4 — Test System stimulus timing off-ATS.** -5 Annex A pins
`par_TP_EV_batch_msg_interval := 0.03` (30 ms). The harness sends
START_ATTEN_CHAR/MNBC_SOUND batches at 40 ms (`Defs.TP_EV_BATCH_MSG_INTERVAL_
MS = 40`, harness/slac_messages.py:66), while `harness/pics.py:61` documents
the correct 30 ms that nothing uses. Within -3's 20–50 ms band, but not the
ATS stimulus.

**H-5 — SUT-config pinning.** `config-test-conformance-dc.yaml` pins
`link_status_detection: true` (CmSlacMatch_003's retransmission — an
unconditional [V2G3-A09-97] requirement — passes only then; README.md:330–333
admits link-detection-off "ignores repeated REQs — a deviation if such a
configuration is fielded") and `slac_init_timeout_ms: 20000`. The README
concedes the field defaults deviate from ISO 15118-3 (`reset_instead_of_
fail: true`). Conformance verdicts therefore apply to a bespoke
configuration, not shipped defaults. (The 22 s dwell anchored to the pinned
20 s init timer is itself on the *strict* side — it cannot hide a violation,
only false-fail a longer-timer SUT.)

**H-6 — Config adapted to the TC.** `conftest.py` (SlacImplementationStrategy)
raises `max_matching_sessions` to 5 for EvseSlacNeo with the stated reason
that the module "dropped the 5th and failed the TC" at its default of 4 —
the canonical shape of tuning the SUT to the test. The 5-session TC
(CMN_PLCLinkStatus_004) reflects -3's `C_EVSE_match_parallel = 5` (Table A.1)
and [V2G3-M09-01]: "The EVSE shall be able to handle at least
C_EVSE_match_parallel processes in parallel" (both verified) — so a fielded
default of 4 is a genuine ISO 15118-3 non-conformance, and raising the limit
only in the conformance config makes the suite certify a configuration the
product does not ship.

**H-7 — Codec circularity, resolved.** `test_codec_selftest.py` validates the
Python codec against the SUT's `slac.hpp` — circular by construction. The
codec was therefore verified directly against -3 A.9 / -5 Annex F: MMTYPEs
(0x6064/0x6068/0x606C/0x6074/0x6078/0x607C/0x6084, 0x601C CM_AMP_MAP), field
layouts, MVF lengths 0x3E/0x56, NID-from-NMK derivation, countdown semantics
— all correct. Gaps: `expect()` matches MMTYPE only (no source-MAC pinning,
no payload template match, unicast addressing of CM_ATTEN_CHAR.IND never
checked); received MMV/FMI/FMSN header fields are never asserted; the harness
has **no CM_NW_STATS message and no vendor LINK_STATUS/OP_ATTR reader** (the
-5 leave-network observable).

**H-8 — Preconditions gate on SUT internals.** `plug_in()` waits for the
SECC's MQTT-published SLAC state "MATCHING" (up to 30 s) before sending the
first REQ. This (a) contradicts CmSlacParm_001's "independant of duty cycle"
objective and triples the ATS's TT_matching_repetition = 10 s readiness
bound, and (b) couples the Test System to SUT internals the -5 Test System
does not see.

**H-9 — No continuous CP listener.** The ATS runs a persistent IEC 61851
listener with per-phase valid duty/frequency ranges (invalid CP behavior at
any instant fails). The suite samples the CP at chosen instants; out-of-band
CP excursions and all pilot-frequency checks (980–1020 Hz) are unverified.

---

## 3. §8.3.1 CmSlacParm (13 TCs) — `test_secc_cm_slac_parm.py`, `test_secc_ac_cm_slac_parm.py`

| TC | Verdict | Reason (verified against grp1 extract / Annex C/D/E) |
|---|---|---|
| CMN_001 | WEAKENED | REQ gated on SUT-internal MATCHING + 5 % duty ("independant of duty cycle" objective; ATS bound TT_matching_repetition = 10 s vs 30 s allowance); wrong-content CNFs skipped, not failed. Positive: `_assert_valid_parm_cnf` checks **every** Annex F CNF template field — the most complete field check in the suite |
| CMN_002 | **DEVIATES** | Annex C sets `vc_state := C` *before* the StateB precondition — the initial plug-in transition is A→C. Test always plugs in at B, waits for MATCHING under B, then steps B→C: a SUT that only starts SLAC on B passes wrongly |
| CMN_003 | **DEVIATES** | Same with D: A→D never exercised |
| CMN_004 | WEAKENED (minor) | Dwell anchored to pinned SUT config (22 s) instead of par_TT_EVSE_SLAC_init_max (50 s) — strict-side, disclosed; but only CM_SLAC_PARM.CNF monitored where the ATS fails on any A.9-set message in both windows (catch-all verified in this TC's behavior function alongside its TT_EVSE_SLAC_init timeout branch) |
| CMN_005/006 | WEAKENED (minor) | Invalid stimuli byte-correct (0xFF types per Annex F invalid templates); CNF-to-invalid-REQ caught only via kernel socket buffering across a 22 s blind sleep (fragile); non-CNF frames unchecked |
| CMN_007 | WEAKENED (minor) | 0.3 s settle inserted between CP-A and the REQ (ATS sends immediately — the race is the point); only CNF mmtype monitored |
| CMN_008 | **DEVIATES** | The sleep phase (`par_SECC_waitForPlugin`, ATS default 600 s — an ATS "non-standardised" modulepar whose *purpose* is to outlast the SUT's sleep-entry, so the exact value is rig-tunable but the SUT-asleep precondition is not) is replaced by a 2 s dwell that establishes no sleep at all; the REQ probe-loop "as long as par_T_conn_max_comm is running" replaced by white-box readiness gating (30 s) + one REQ; the 8 s bound never asserted. Annex B runs 008/009 `if (true)` — `pics.py`'s "wait-for-plugin TCs are N/A" claim is false |
| CMN_009 | **DEVIATES** | Identical body to 008; the "5 % duty within par_T_conn_max_comm" bound not asserted |
| AC_001 | WEAKENED (xfail) | T_step_EF **min** bound relaxed by −1 s margin; nominal window 8–97 % vs ATS 10–96 %; the required post-nominal chain (full CNF template → AttenChar → SlacMatch → SetKey/TT_match_join → PLCLinkStatus) reduced to a run_id-only PARM check. The xfail reason itself (no EIM→E/F→nominal fallback) matches what the standard requires, i.e. an honestly recorded deviation — provided the report renders xfail as FAIL (it does) |
| AC_002 | **DEVIATES** (xfail) | The oscillator-shutdown assert is structurally unsatisfiable: `final_duty` is sampled immediately after the test itself awaited the 5 % return, so `final_duty in (100.0, 0.0)` can never hold even on a conformant SUT — `xfail(strict=False)` hides this test bug permanently. Also: no lower bound on the first fallback time (a fallback at 5 s < TT_EVSE_SLAC_init min = 20 s would pass), min-side margin on T_step_EF |
| AC_003 | WEAKENED (xfail) | Same weaknesses as AC_001; the dc100 config is a legitimate Table-12 row-2 configuration — the module docstring's "AC_003 N/A (dc100)" is stale and contradicted by the file itself |
| AC_004 | WEAKENED (**green**) | Nominal duty awaited within 15 s vs the ATS's par_T_conn_max_comm = 8 s; a transient 5 % period the ATS listener would fail is tolerated; "successful SLAC matching process afterwards" reduced to a run_id-only CNF check (no sounding, match, set-key/TT_match_join, link check). A green row whose normative content is mostly unverified |

---

## 4. §8.3.2 AttenuationCharacterization (20 TCs) — `test_secc_atten_char.py`

Annex B executes all 20 unconditionally; the suite implements all 20 — the
only group with complete, ungated coverage, and the only one with FAITHFUL
rows. Stimuli are byte-exact against the TTCN literals throughout (17-byte
`…01` station IDs, countdown 9..0, TC003's 9-of-10 sounds).

| TC | Verdict | Reason |
|---|---|---|
| 001 | WEAKENED | IND checked for run_id/src/num_sounds/num_groups/AAG only; template-fixed applicationType/securityType/SOURCE_ID/RESP_ID (=0, -3 Table A.4) unchecked; TT_EV_atten_results enforced only at 1.2 s + 1.5 s, tautologically (assert bound == expect timeout); pure budget report-only |
| 002 | **DEVIATES** | `good_case(up_to="atten_char")` sends CM_ATTEN_CHAR.RSP before the new CM_SLAC_PARM.REQ; `f_..._002` sends **no RSP** — on IND receipt it immediately regenerates the runID and sends the new PARM.REQ, so the restart-from-awaiting-RSP state ([V2G3-A09-16]) is what's under test. A SUT restarting only from match-wait passes wrongly. CNF checks also reduced to run_id + forwarding_sta |
| 003 | WEAKENED | Same field gaps; response window ~2.6 s from the first START vs the PDF's 1.2 s |
| 004–011 | WEAKENED | Retry count asserted exactly (=2 ✓); but per-retry deadline 0.8 s vs ATS 0.45 s (0.2 + 0.25), retransmissions matched by run_id only, and the mandatory post-retry tail — valid RSP + CM_SLAC_MATCH.REQ ⇒ **no CNF** ([V2G3-A09-46] matching-FAILED verification, in `f_..._004/005`) — omitted in all eight |
| 012 | WEAKENED | Stimulus sent 1.2 s after the CNF instead of at TT_match_sequence expiry (400 ms): a SUT whose timer is anywhere in (0.4 s, 1.2 s] passes |
| 013–019 | **FAITHFUL** | Invalid-START negative TCs and the CP-A case match the TTCN stimuli and silence windows |
| 020 | WEAKENED | The sim-attenuation stand-in is equivalent-in-kind to the ATS's own TX-power emulation (`f_SECC_CMN_setTXPower(10)`) — legitimate; but the verdict is two-sided 10±2 dB instead of one-sided ≥ `par_SECC_attenuationDeviation` (PIXIT value not in extract: UNVERIFIABLE which threshold applies; the added upper bound is over-strict, not green-washing); per-run IND checks minimal |

Group-specific harness gaps: `slac_parm()` precondition never checks the CNF
beyond run_id (ATS template fixes msound_target/num_sounds/time_out/
resp_type); STARTs carry constants 10/0x06 instead of echoing the SUT's CNF
values as the ATS does (`vc_Num_sounds`/`vc_Time_out`); CM_ATTEN_CHAR.IND
unicast addressing never asserted; `len(aag)==58` is tautological (fixed-size
codec field).

---

## 5. §8.3.3 CmValidate (13 TCs) — `test_secc_cm_validate.py`

Selection ground truth (verified): §8.3.3 TC tables + Annex B guards select
001–009/013 only for `PIXIT_SECC_CMN_CmValidate := cmValidate`, 011/012
additionally require `ArchitectureValidationNotRequired := true`, and **010
only** for `:= none_`. `none_` is a valid SECC declaration (Tables 12–15).
The README claim ("010 pass, rest N/A") does not match the code: all 13 run
unconditionally; nothing consults `SUT_PICS["cm_validate"]`. The uncommitted
diff adds `slac_impl`-keyed xfail gates on 010/011/012.

| TC | Verdict | Reason |
|---|---|---|
| 001 | WEAKENED | Body = one step-1 probe. PDF (Table 66 + `f_..._001`) demands: step-2 REQ with encoded pilotTimer, C_vald_nb_toggles B↔C toggles of TP_EV_vald_state_duration each, step-2 CNF with result=0x02 **and** toggle-count == C_vald_nb_toggles — all absent |
| 002 | WEAKENED | Repetition objective (second step-1 REQ → repeated CNF) unimplemented; body identical to 001 |
| 003 | WEAKENED | Retry-limit counting over TT_match_sequence absent; **docstring inverts the PDF** ("by sending" vs "without sending" step 2) |
| 004 | WEAKENED | Invalid signalType='FF'H step-2 stimulus + retry-limit never sent/asserted |
| 005–008 | WEAKENED | Step-2 REQ with result 0x00/0x02/0x03/0x04 and the "no CNF until TT_match_sequence" window ([V2G3-A09-84]) unimplemented; bodies identical to 001 |
| 009 | WEAKENED | Parallel-blocking not established (instance 1 idles instead of proceeding its validation per `f_..._007`); instance-1 result only `record_value`'d; docstring claims an xfail that does not exist |
| 010 | WEAKENED + gating inconsistent | Asserts only result==0x03 (correct code per [V2G3-A09-80]); template-fixed signalType/toggleNum unchecked (`md_CMN_CMN_CmValidateCnf_001` pins both, verified); single-shot 1.0 s acceptance without the ATS's retry procedure (see H-3); the new Neo xfail gate encodes the correct Annex B expression **but** the PIXIT claim lives in comments, contradicts `pics.py`, and removes the only test that measured Neo's CM_VALIDATE behavior |
| 011 | WEAKENED | "Furthermore … validation can be finished" (step-2 + BCB + success) absent; run-to-fail on EvseSlac is a non-ISO verdict for a deselected TC |
| 012 | WEAKENED | The CM_SLAC_MATCH continuation (valid REQ → CNF with runID/NID/NMK/MACs) absent; body identical to 011 |
| 013 | WEAKENED (minor) | Core CP-A/no-CNF check faithful; 0.3 s settle + `drain()` before the REQ is SUT-favoring grace the ATS (`f_..._010`: state A then REQ immediately) does not grant |

**Net effect of the uncommitted diff**: the Annex B selection logic it encodes
is the standard's own, but (a) `pytest.xfail()` at the top of the body
misreports N/A as "expected failure" and never runs the body, (b) the PIXIT
claim is keyed on a module name and contradicted by `pics.py` and by
`test_secc_cm_slac_match.py`'s recorded 0x03 expectation, and (c) after the
diff the suite contains **no test anywhere** exercising the full cmValidate
capability (step 2, toggle counting, retry limits) used to justify the gates
— because 001–008 are hollow.

---

## 6. §8.3.4 CmSlacMatch (24 TCs) — `test_secc_cm_slac_match.py`

| TC | Verdict | Reason |
|---|---|---|
| 001 | WEAKENED | CNF checks omit template-fixed pevid/evseid/res0/res1 (Annex F `md_CMN_CMN_CmSlacMatchCnf_001` pins all four as zeros); single-shot 1.0 s acceptance without the ATS's REQ+2-retry procedure (effective ATS acceptance ≈0.6–0.85 s, then FAILED — see H-3; a hard 200 ms assert would be over-strict, but the retry stimulus is missing and the 0.85–1.0 s tail is looser). Positive: NMK non-zero + NID-from-NMK derivation checks are *stricter* than the template (defensible via the TC objective's "valid NID and NMK") |
| 003 | WEAKENED | First CNF content unvalidated (`assert cnf1 is not None`; ATS template-matches it); retransmission pass contingent on the pinned `link_status_detection: true` (H-5); cnf2 shares 001's gaps |
| 005 | WEAKENED | Correct shape (full 10 s dwell + post-expiry REQ + silence) — but `drain()` discards the 10 s window in which the ATS fails on any A.9-set message (catch-all verified in `f_..._003`'s session-window alt); silence filtered to the CNF mmtype |
| 007/009/011/013/015/017/019/021 (odd) | **DEVIATES** | Each sends only the invalid REQ + a ~1.3 s CNF-silence check. The PDF (Table 85 + `f_..._004`, verified verbatim) requires: fail on any CNF during the full TT_EVSE_match_session(+0.25 s) window, then **after expiry send a fully valid REQ** and pass only on TT_match_response silence — [V2G3-A09-96] is never exercised; an SUT that answers the invalid REQ at 2 s, or a valid REQ after session expiry, passes all eight. Invalid-field stimuli themselves are byte-correct. `doc/tc_catalog_cmvalidate_cmslacmatch.md` describes the correct 3-step procedure the code does not run |
| 023 | WEAKENED | Faithful shape (CP A → valid REQ → full ≥TT_match_response silence) minus a 0.3 s settle + `drain()` grace |
| 002–024 (even) | **DEVIATES / MIS-LABELED** | Annex B deselects all even TCs for `PIXIT CmValidate = none_` (guards verified). They run anyway, with a **failed** CM_VALIDATE (result 0x03, only `record_value`'d) standing in for the "with SLAC validation process" precondition — which per Annex C must return **pass** for the behavior to execute — and report PASS under the standard TC ids. 006–022 even additionally use the 10 s session timer where the cmValidate branch of `f_..._003/004` prescribes TT_match_sequence = 400 ms. README/catalog simultaneously claim these are N/A — code and documentation contradict each other |

---

## 7. §8.3.5 PLCLinkStatus (24 TCs) — `test_secc_plc_link_status.py`, `test_secc_ac_plc_link_status.py`

README/catalog claims (DC not implemented, AC mostly not implemented) are
stale: all 24 TCs have executable bodies. No TC in this group is FAITHFUL.
Systemic issue: **link status is never observed on the wire** (F-1 below).

| TC | Verdict | Reason |
|---|---|---|
| CMN_001 | WEAKENED | Link establishment = SUT MQTT `slac state` proxy, not an observation at the Test System's PLC node |
| CMN_002 | WEAKENED | Same proxy; TP_match_leave budget 1.25 s widened to 6.0 s, margin justified from an SUT-internal polling constant |
| CMN_003 | WEAKENED | Silence asserted only for CM_SLAC_PARM.CNF; `f_..._003` fails on ANY SLAC frame in the window |
| CMN_004 | WEAKENED | 5 parallel sessions quantitatively correct (5 MACs/runIDs, 5 CNFs, 5 INDs, only first completes — matches C_EVSE_match_parallel); template fields unchecked; link-up by proxy; **passes on Neo only because conftest raised max_matching_sessions to 5** (H-6) |
| CMN_005 | WEAKENED | The PDF's decisive step — restore the OLD key, then verify the SUT's node is absent from the network (`f_..._009`: set old NID/NMK → CmSetKey → checkLeavingLogicalNetwork) — is absent: `set_key(old)` is the literally last statement, nothing asserted after it |
| AC_001 | WEAKENED | Transition chain asserted, but nominal-duty window 15 s vs the ATS's 3 s (`par_SECC_change_to_Nominal` — an ATS processing allowance from the normative Annex A "non-standardised" group, not a -3 timer; still the ATS's verdict window); TT_match_join via state proxy |
| AC_002 | WEAKENED | par_T_conn_resume (6 s) never enforced (30 s wait, no timestamp); the simulated link never drops in sleep, so "data link detection" is vacuous; +12 V unobserved |
| AC_003 | **DEVIATES** | PDF: the **SUT** self-initiates the B1/B2 wake after PIXIT_WakeUp (Test System only waits); test drives the wake itself with tester CP pulses — a SUT with a broken wake timer passes |
| AC_004 | UNVERIFIABLE | The stimulus (failed link detection at resume) cannot occur on this rig (link stays MATCHED across pause); CP E/F + new-matching checks absent; verdict cannot separate conformant from non-conformant |
| AC_005 | WEAKENED | Connection-loss E/F cycle: X2→X1(100 %) intermediate step unchecked; E/F min accepts 3.2 s (margin subtracted from a 4 s hard minimum); no SLAC-silence during E/F; TP_match_leave unchecked |
| AC_006 | **DEVIATES** | Byte-identical to _005; the TC's nominal-duty precondition is never established (SUT kept at 5 %) and the CmValidate/AC-CmSlacParm steps of the expected chain are absent — adds a green row, zero coverage |
| AC_007 | **DEVIATES / MIS-HANDLED** | Annex B selects it only for `ConnectionLossHandling == optionB`; against this Option-A SUT the honest outcome is N/A, not a designed-in FAIL; the Option-B content (stay X2 positively checked, network-leave within TP_match_leave, driven new matching) is also incomplete |
| AC_008 | WEAKENED | CM_NW_STATS sequence replaced by the state proxy; leave time recorded **without any bound** (budget_name=None ⇒ passed=True; 6.9 s = 6.9× TP_match_leave passes silently); SessionStopRes SessionID never compared |
| AC_009 | **MIS-GATED** | Runs under the dc5 config asserting duty≈100 %, which can never hold there — a structurally guaranteed `xfail(strict=False)` forever, although the rig demonstrably boots a dc100 config (used by AC_011) and has duringSlac EIM injection. Honest: run under dc100+duringSlac, or N/A with the PIXIT declared |
| AC_010 | WEAKENED | Duty confirmation after BCB has no par_T_conn_max_comm (8 s) bound (30 s); +12 V unobserved |
| AC_011 | **DEVIATES** | dc100 config used, but at connection loss the SUT is at nominal PWM, not X1 — the TC's defining "X1 → E/F" premise is not reproduced (test's own comment concedes it); same E/F-cycle weaknesses |
| AC_012 | WEAKENED | The TC's sole distinctive requirement — B1/B2 signaled **not earlier** than par_SECC_T_step_X1 = 3.0 s (`f_..._012` fails if duty appears while the timer runs) — entirely unchecked (no timestamps); **the docstring drops the "not"**, inverting the recorded objective |
| DC_001 | WEAKENED | As AC_002 (no T_conn_resume timing, vacuous re-detection, +12 V unobserved) |
| DC_002 | **DEVIATES** | As AC_003: SUT-initiated 5 %-duty wake replaced by tester-driven pulses |
| DC_003 | UNVERIFIABLE | As AC_004 |
| DC_004 | WEAKENED | X2→X1 step unchecked; post-E/F duty accepts ANY non-zero duty where DC must return to 3–7 % or exactly 100 % (a 50 % duty passes); E/F min bound loosened |
| DC_005 | WEAKENED | CM_NW_STATS by proxy; SessionStop sent straight from the CurrentDemand loop (no PowerDelivery(Stop)/WeldingDetection — not the "after successful charging process" the TC presumes; exact required stop point UNVERIFIABLE from extracts); SessionID unchecked |
| DC_006 | WEAKENED | "5 % duty detection" accepts any PWM in [4, 97] % (a nominal 50 % passes a 5 %-specific check); no timing bound; +12 V unobserved |
| DC_007 | WEAKENED | As AC_012: the "not earlier than par_SECC_T_step_X1" requirement entirely unchecked (this docstring has the "not" right) |

Additional group note: every pause TC pauses immediately after
PaymentServiceSelection — the earliest possible point — where the TC
narratives presume a GoodCase charging session; the exact required stop point
(`f_SECC_AC/DC_PR_SessionStop_*`) is not in the extracts (UNVERIFIABLE, but
likely deviating).

---

## 8. §8.3.6 CmAmpMap (8 TCs) — `test_secc_cm_amp_map.py`

README claim ("001–008 N/A, PIXIT CmAmpMap=false") does not match the code:
all 8 run; the uncommitted diff enables the SUT feature for Neo
(`initiate_amp_map: True`) and converts EvseSlac to setup-time xfails.

| TC | Verdict | Reason |
|---|---|---|
| 001 | **DEVIATES** | "Valid" REQ is `amlen=0x0002` + 1 byte, not the Annex F template (`amlen='0395'H` + full 917-entry AMDATA). Per -3 Table A.9/[V2G3-A09-113] a conformant SUT shall *ignore* non-Table-A.9 content — the test rewards accepting it. CNF `result` byte never checked (0x01 "failure" passes); no retry logic; RF/TX-power measurement omitted (documented, SIL-honest) |
| 002 | WEAKENED | Only MMTYPE 0x601C awaited — no payload validation of the SUT's REQ; no CNF answered (ATS answers result=00); 0.8 s margin voids the 200 ms TT_amp_map_exchange bound |
| 003 | **DEVIATES** | Retry-limit objective (count repetitions, limit = 2, per-gap TT_match_response, no extra REQ) entirely unasserted — waits for ONE REQ; body ≡ 002 |
| 004 | **DEVIATES** | The defining stimulus — CM_AMP_MAP.CNF with result='FF'H after each REQ ([V2G3-A09-114]) — never sent; body ≡ 003 |
| 005 | **DEVIATES** | Invalid REQ should be `amlen='0000'H` **with the full valid AMDATA** (template Req_003), sent 3× (initial + 2 retries); test sends `amlen=0, no data` 2×; also a vacuous green PASS on the PIXIT-deselected EvseSlac variant |
| 006 | **DEVIATES** | The second valid REQ answered "again" ([V2G3-A09-116]) — the TC's distinguishing behavior — untested; result unchecked; non-template stimulus |
| 007 | WEAKENED | 3 REQs sent, only 1 CNF awaited; ATS requires a result='00'H CNF per request within per-CNF TT_match_response windows |
| 008 | WEAKENED | Precondition `f_SECC_CMN_PR_CmAmpMap_001` (completed, CONFIRMED amp-map exchange, else inconc) reduced to a fire-and-forget REQ with the CNF ignored; SDP security/transport bytes unchecked; vacuous PASS on EvseSlac |

**Gating audit**: with `PIXIT_CMN_CMN_CmAmpMap := false` (still what
`harness/pics.py:41` declares) the standard deselects all eight — honest
disposition N/A, not setup-time xfails (001–004/006–007) plus vacuous passes
(005/008). For Neo, Tables 12–15 require an explicit
`PICS_CMN_CMN_InitiateCmAmpMap` selection — §8.3.6 assigns 002/003/004 to
initiator=false and 001/005/006/007 to initiator=true; one campaign selects
one set; the suite runs both against one configuration with no PICS
declaration. (The standard itself is internally inconsistent for 007/008 —
tables say PICS:=true, Annex B executes under `not PICS` — flagged.)
Direction of the uncommitted diff: **toward** the PDF (the new feature is now
really exercised on Neo and failures would surface), but the PIXIT
record/docstrings are now false, and the Neo-green results are far below ATS
assertion depth. The stimulus shape (2-nibble AMLEN accepted by the SUT
instead of the Table-A.9 fixed map) is exactly what a test looks like when
written to what the implementation answers rather than to the standard.

---

## 9. Priority fix list (highest leverage first)

1. Give observation windows ATS-equivalent watch semantics: fail on
   unexpected ISO 15118-3 A.9-set frames **only in windows whose Annex E
   function carries the catch-all** (each finding above names it); ignore
   vendor-category MMEs (mirroring `a_SECC_processPLCLinkNotifications_001`)
   and the per-window `repeat`-ignored types; map precondition-window hits to
   an inconclusive/error outcome (the ATS's `inconc`), not a failure
   assertion; remove `drain()` from normative windows.
2. CmSlacMatch odd 007–021: add the full-session-window CNF watch, the
   post-expiry **valid** REQ, and its silence window ([V2G3-A09-96]).
3. Even CmSlacMatch 002–024 + CmValidate/CmAmpMap gating: make the PICS/PIXIT
   record in `pics.py` per-variant and authoritative; deselected TCs become
   N/A skips citing the Annex B expression — never green rows, never
   setup-time xfails.
4. CmValidate 001–008 (for the cmValidate-declaring variant): implement
   step 2, the BCB toggle sequence, result-0x02 + toggle-count, retry limits
   — currently the declared capability is untested anywhere.
5. Fix margin polarity and response-time procedure: never subtract margins
   from hard minima (T_step_EF); for CNF response times, implement the ATS's
   retry procedure (REQ + C_EV_match_retry retries at TT_match_response
   intervals, fail on exhaustion) rather than either a single-shot 1.0 s
   window (looser than the ATS) or a hard 200 ms assert (stricter than the
   ATS); assert genuine single-window bounds (TT_EV_atten_results,
   TP_match_leave, retransmission gaps) at the -3 value + the ATS's 0.25 s
   transmission delay; make failing `record_measurement` rows fail pytest.
6. AttenChar 004–011: add the post-retry matching-FAILED tail; 002: withhold
   the RSP; 012: stimulate at 400 ms.
7. CmAmpMap: send the Annex F template map; assert result bytes and retry
   counts; answer REQs as the ATS does.
8. PLCLinkStatus: observe the network on the wire (CM_NW_STATS against the
   virtual modem, or a sim-side membership query); enforce
   TP_match_leave/T_conn_resume/T_conn_max_comm/par_SECC_T_step_X1 with
   timestamps; make the sim drop the link across pause so the wake TCs test
   something; re-home AC_009 to the dc100 config; fix the AC_012 and
   CmValidate_003 docstrings.
9. Fix AC_CmSlacParm_002's unsatisfiable final-duty assertion (wait out one
   further TT_EVSE_SLAC_init window before sampling), and re-examine every
   `xfail(strict=False)` — structural test bugs currently hide behind them.
10. Align the Test System's own stimulus timing with Annex A
    (TP_EV_batch_msg_interval 30 ms) and update README/tc_catalog coverage
    claims to match the code.
