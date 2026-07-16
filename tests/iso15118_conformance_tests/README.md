# ISO 15118-5 SLAC conformance tests

System-level conformance test cases for ISO 15118-3 SLAC (PLC pairing between
EV and EVSE), run against a complete EVerest DC charger acting as the System
Under Test (SUT). Test cases are driven by a scripted "test EV" implemented
directly in pytest -- raw SLAC/HomePlug frames on a virtual PLC wire plus
control-pilot manipulation -- rather than by EvManager/iso15118 EV-side
software. This is deliberate: EvManager always sends well-formed, correctly
sequenced SLAC traffic, whereas this suite must be able to send malformed or
mis-sequenced packets to exercise the SECC's negative/timeout paths.

Every test runs parametrized against **both** SECC ISO 15118 implementations
in the SUT config: the new `Evse15118D20` (libiso15118) and the legacy
`EvseV2G`. The SLAC integration under test does not depend on which HLC stack
is behind it, so both are exercised by every test case (see
`IsoImplementationStrategy` / the `iso_implementation` fixture in
`conftest.py`).

## Purpose

- Validate that the EVerest SECC-side SLAC implementation (`EvseSlac` /
  `libslac`) conforms to ISO 15118-3 / ISO 15118-5 §8.3 test case
  descriptions (VTB = "Vehicle Test Bench"/SECC-under-test test cases,
  `TC_SECC_CMN_VTB_*`).
- Cover the full SLAC state machine: `CM_SLAC_PARM`, attenuation
  characterization (`CM_START_ATTEN_CHAR` / `CM_MNBC_SOUND` /
  `CM_ATTEN_CHAR`), and `CM_SLAC_MATCH`.
- Do this against a real, fully wired EVerest DC-charger config
  (`config-test-conformance-dc.yaml`), not a unit-test harness, so that the
  actual `EvseManager` / `EvseSlac` / `iso15118_charger` module wiring is
  exercised end-to-end.

## Architecture

```
 pytest process (Test System / "test EV")            EVerest SUT (DC charger)
┌─────────────────────────────────────┐        ┌──────────────────────────────────┐
│ ConformanceTestEv (harness/test_ev) │        │ EvseManager (connector_1, DC)     │
│  - ProbeModule ─── MQTT ──────────────────────▶  ev_bsp / evse_manager /slac     │
│      controls CP via ev_bsp,        │        │  state observation               │
│      observes slac state,           │        │                                  │
│      session_event                  │        │  cb_bsp (evse_board_support_API) │
│                                      │        │  EvseSlac (module "slac")        │
│  - PlcLink (harness/plc_link)       │  raw    │      on device cb_plc            │
│      AF_PACKET socket on            │◀───────▶│                                  │
│      cb_plc_ev, EtherType 0x88E1    │  SLAC   │  iso15118_charger:               │
│      (harness/slac_messages codec)  │ frames  │   Evse15118D20 (libiso15118)     │
│                                      │         │   or EvseV2G   (parametrized)    │
└─────────────────────────────────────┘        │  simulated powersupply_DC / IMD   │
                    ▲            ▲              └──────────────────────────────────┘
                    │            │                     ▲                ▲
                    │ CP wire    │ SLAC (tap forward,   │ MQTT            │ MQTT
                    │ model      │ CM_SET_KEY, synth.    │ evse_board_     │ ev_board_
                    │            │ CM_ATTEN_PROFILE)     │ support API     │ support API
                    └────────────┴───────────────────────┴─────────────────┘
                                 cb_tandem_sim (root background process)
                    tap pair cb_plc <-> cb_plc_ev as virtual PLC wire;
                    virtual modem answers CM_SET_KEY.REQ and synthesizes
                    CM_ATTEN_PROFILE.IND per CM_MNBC_SOUND.IND;
                    bridges the two board-support MQTT APIs with a
                    trivial CP wire model.
```

The pytest process plays the EV side of both link layers used by SLAC/HLC
pairing:

- **Control pilot**: via `ProbeModule` -> `ev_bsp` (`ev_board_support_API`
  module), the same way `EvManager`/EV-side tests would, but driven directly
  from `harness/test_ev.py` primitives (`plug_in`, `unplug`, ...).
- **SLAC / PLC**: a raw `AF_PACKET` socket bound to the `cb_plc_ev` TAP
  device, filtered to EtherType `0x88E1` (HomePlug GreenPHY). Frames are
  built and parsed by the pure-Python codec in `harness/slac_messages.py`,
  which mirrors the packed C++ structs in `lib/everest/slac/include/slac/slac.hpp`
  byte for byte.

The SUT is a real EVerest DC-charger instance (`EvseManager` in `charge_mode:
DC`) using `config-test-conformance-dc.yaml`, with `EvseSlac` on device
`cb_plc` and `iso15118_charger` swapped between `Evse15118D20` and `EvseV2G`
per test parametrization.

`cb_tandem_sim` is the background process gluing the two ends together on
the wire level (see `applications/cb_tandem_sim/include/cb_tandem_sim/plc_modem.hpp`).
It owns the `cb_plc` / `cb_plc_ev` TAP pair (acting as the virtual PLC wire)
and provides the virtual PLC modem logic needed for the SLAC FSMs:

- Answers `CM_SET_KEY.REQ` locally with a `CM_SET_KEY.CNF` (success), and
  remembers the NMK programmed into each side's modem chip.
- Synthesizes a `CM_ATTEN_PROFILE.IND` towards the EVSE host for every
  `CM_MNBC_SOUND.IND` seen from the EV side.
- Simulates the HPGP logical-network link: the link is **UP** exactly when
  both sides have been programmed with the **same NMK**, DOWN otherwise. It
  answers the Qualcomm vendor MMEs that `EvseSlac`'s link detection relies on
  (both are answered locally and never forwarded to the other side):
  `OP_ATTR.REQ` -> `OP_ATTR.CNF` (so the SECC detects a Qualcomm modem and
  enables link detection at all), and `LINK_STATUS.REQ` -> `LINK_STATUS.CNF`
  carrying the current link-up/down state. Vendor MMEs use MMV `AV_1_0` (no
  fragmentation part), matching how the FSM encodes/parses them.
- Answers `CM_NW_STATS.REQ` locally per side (never forwarded): the CNF
  lists the stations sharing that side's logical network (the peer modem's
  MAC when the NMKs match and the CP coupling is closed, else an empty
  list). This is the ISO 15118-5 observable for logical-network membership
  at the Test System's node (`ev.nw_stats()` et al.) -- all PLC-link
  verdicts run on the wire, no MQTT state involved, identical with real
  PLC chips in the loop.

It also runs a trivial CP-wire model bridging the `evse_board_support`
(`cb_bsp`) and `ev_board_support` (`ev_bsp`) MQTT APIs (see
`applications/cb_tandem_sim/include/cb_tandem_sim/bsp_bridge.hpp`).

Because the link only comes up once both modems share an NMK, the test EV must
program its own modem after matching: `harness/test_ev.py`'s `set_key(nmk=...)`
sends `CM_SET_KEY.REQ` with the NMK from `CM_SLAC_MATCH.CNF`, and `good_case`
does this automatically after a successful match. With
`link_status_detection: true` in the SUT config, the SECC waits in
`WaitForLinkState` until the link is reported up before signalling
`d_link_ready` / entering `MATCHED`.

## SIL vs. HIL

`cb_tandem_sim` is a drop-in software stand-in for the later Hardware-in-the-Loop
(HIL) rig: two real Pionix ChargeBridge daemons (EVSE-side and EV-side), real
PLC modems wired together on an actual powerline, and real CP hardware. Both
setups expose the *same* TAP device names (`cb_plc` / `cb_plc_ev`) and the
*same* `everest_api/1/evse_board_support/...` / `everest_api/1/ev_board_support/...`
MQTT APIs, so this same pytest suite runs unchanged against either backend --
only the process providing those TAPs/MQTT topics differs.

The suite therefore has two usage modes:

- **SIL mode** (`./run.sh`, the default, `--conformance-mode=sil`): pytest
  boots the EVerest SUT itself (one instance per test via everest-testing),
  drives the EV control pilot through a ProbeModule into the SUT's
  `ev_board_support_API` module, and `cb_tandem_sim` provides the virtual
  PLC wire. A software-only integration test of everest-core.
- **Hardware mode** (`./run_interactive.sh`, `--conformance-mode=hw`): no
  EVerest is started at all. The DUT is a real, black-box charging station
  connected through real ChargeBridge hardware that exposes the same
  `cb_plc_ev` TAP and `everest_api/1/ev_board_support/<module-id>/...` MQTT
  API. The harness drives the EV board-support API directly over MQTT
  (`harness/ev_driver.py`; a 1 s heartbeat is mandatory -- real ChargeBridge
  forces CP to state A when it goes stale), SUT-internal observations degrade
  to wire-level evidence, and verdicts that genuinely require SUT internals
  report INCONCLUSIVE instead of FAIL. Test selection, live progress,
  operator prompts (e.g. "authorize at the DUT now") and the PDF report
  download happen in a web UI (`webui/`, default `http://127.0.0.1:15118`)
  styled after bench conformance testers. Authorization handling: the web UI
  always runs free-charging mode for now; `--dut-auth=operator` (web prompt
  to authorize at the station) remains available on the pytest CLI.

  **DUT capability profile (PICS/PIXIT declaration).** The web UI's
  "EDIT PROFILE" page is where the operator declares what the black-box
  charger supports (transfer mode AC/DC, payment options EIM/PnC, TLS,
  metering receipts, pause/resume, welding detection, the -5 SLAC features,
  ...). This mirrors the ISO 15118-4 ATS selection mechanism: the ATS
  control part executes each TC only under its PICS/PIXIT guard
  ([V2G4-018]/[V2G4-019]), so the declaration determines which TCs are
  applicable. Non-applicable TCs are greyed out ("N/A" badge with the ATS
  citation) and deselected by default but can still be force-run; runs send
  only the selected TCs. The single source of truth for fields and rules is
  `harness/applicability.py` (self-tested by
  `test_applicability_selftest.py`); the profile is persisted in the
  browser (localStorage), can be exported/imported as JSON, travels with
  each run as `--dut-profile-file`, feeds the -5 PIXIT record
  (`pics_for("dut")`), and is printed in full in the report's "Declared
  capability profile" table. `--dut-pics-file` remains as a low-level
  override of individual PIXIT values layered on top of the declaration.

Hardware mode can be exercised without real hardware: start `cb_tandem_sim`
plus one standalone `manager` from `build/dist` with a conformance config --
that manager then plays the black-box charging station.

## How to run (SIL)

1. **Build everest-core and the sim tool**, and stage configs into the
   install prefix (`build/dist`):

   ```bash
   cmake --build build --target cb_tandem_sim --parallel -j$(nproc)
   ninja -C build install
   ```

2. **MQTT broker**: by default the suite and `cb_tandem_sim` use the normal
   system mosquitto on `localhost:1883`.

   **Safety warning**: if a live ChargeBridge hardware rig (or any other
   EVerest/chargebridge process) is attached to the system broker,
   `cb_tandem_sim` and the tests will fight the real hardware for the same
   board-support MQTT topics. In that case run an isolated broker instead
   and point both the sim (`--mqtt-port`) and pytest (`MQTT_SERVER_PORT`)
   at it:

   ```bash
   /usr/sbin/mosquitto -p 1884 -d
   ```

3. **Start `cb_tandem_sim` as root** (it needs to create TAP devices):

   ```bash
   sudo ./build/applications/cb_tandem_sim/cb_tandem_sim
   ```

   Other CLI options (`cb_tandem_sim --help`):

   ```
   --mqtt-host <host>           MQTT broker host (default localhost)
   --mqtt-port <port>           MQTT broker port (default 1883)
   --evse-bsp-module <id>       evse_board_support module id (default cb_bsp)
   --ev-bsp-module <id>         ev_board_support module id (default ev_bsp)
   --tap-evse <name>            EVSE side TAP device (default cb_plc)
   --tap-ev <name>              EV side TAP device (default cb_plc_ev)
   --attenuation-db <n>         base attenuation for CM_ATTEN_PROFILE.IND (default 25)
   --attenuation-jitter <n>     deterministic per-group jitter, 0 = flat (default 0)
   --help                       print this help
   ```

4. **Grant the test EV raw-socket capability** (needed to open the
   `AF_PACKET` socket on `cb_plc_ev`), or simply run pytest as root:

   ```bash
   sudo setcap cap_net_raw+eip "$(readlink -f "$(which python3)")"
   ```

5. **Run the suite** — the wrapper script checks all prerequisites (broker,
   taps, capabilities) and prints instructive errors:

   ```bash
   tests/iso15118_conformance_tests/run.sh                # full suite
   tests/iso15118_conformance_tests/run.sh -k d20         # new stack only
   tests/iso15118_conformance_tests/run.sh test_secc_cm_slac_parm.py -q
   ```

   Manual equivalent:

   ```bash
   cd tests
   ../build/venv/bin/python -m pytest iso15118_conformance_tests -rA \
       --everest-prefix ../build/dist --log-cli-level=INFO
   ```

   The environment is auto-detected: if the `cb_plc`/`cb_plc_ev` TAP devices
   are missing, or `CAP_NET_RAW` is unavailable, tests are skipped (not
   failed) with an instructive message (see `slac_environment` in
   `conftest.py`).

   **Alternate interface names**: if the default tap names are already taken
   (e.g. a real ChargeBridge rig owns `cb_plc` on the same machine) or the
   HIL interfaces are named differently, override them consistently on both
   sides — the suite rewrites the SUT config (`slac` and `iso15118_charger`
   `device`) accordingly:

   ```bash
   sudo ./build/applications/cb_tandem_sim/cb_tandem_sim \
       --tap-evse cbt_plc --tap-ev cbt_plc_ev
   SLAC_CONFORMANCE_EVSE_IFACE=cbt_plc SLAC_CONFORMANCE_EV_IFACE=cbt_plc_ev \
       tests/iso15118_conformance_tests/run.sh
   ```

**Note**: the suite owns the global TAP devices and must run strictly
serially (all tests share one `xdist_group`, `iso15118_5_slac_conformance`;
do not pass `-n` workers > 1 for this directory). The codec self-test
(`test_codec_selftest.py`) is the one exception: it exercises only the
pure-Python SLAC message codec, needs neither root, TAP devices, nor a
running EVerest instance, and can run anywhere, in parallel, as part of any
suite.

### Known pitfall: file capabilities vs. module shutdown

EVerest modules terminate with the manager via `PR_SET_PDEATHSIG(SIGTERM)`
(everest-framework `system_unix.cpp`). Linux **clears** the parent-death
signal when exec'ing a binary with file capabilities — which `EvseSlac` is in
this suite. A capability-enhanced module whose FSM is parked in an untimed
wait (SLAC `MATCHED`/idle) therefore survives the manager, keeps the
manager's stderr pipe open, and stock `EverestCore.stop()` hangs forever in
`log_reader_thread.join()`. This suite's `conftest.py` installs a bounded
`stop()` (`_bounded_everest_stop`) that reaps such leftover module processes
(logged as a warning). If you ever see stray `slac:EvseSlac` processes after
aborted runs, kill them manually — note that modules rename their process to
`<module_id>:<ModuleName>`, so grep for `slac:EvseSlac`, not `manager`.

Capabilities are dropped on every reinstall: re-apply `cap_net_raw+eip` to
`libexec/everest/modules/EvseSlac/EvseSlac` (and the test python) after
`ninja install`.

## How to run (hardware mode, web UI)

Prerequisites: the ChargeBridge EV-side daemon is up (its `cb_plc_ev` TAP
exists and its `ev_board_support` API publishes `communication_check` on the
broker), the venv python carries CAP_NET_RAW (same pitfall as SIL), and the
DUT charging station is connected to the ChargeBridge's charging interface.

```bash
# defaults: broker 127.0.0.1:1883, EV TAP cb_plc_ev, web UI on :15118
./tests/iso15118_conformance_tests/run_interactive.sh
# then open http://127.0.0.1:15118/
```

In the UI: pick AC or DC (the test tree filters to CMN + that mode), select
groups or individual TCs, choose the authorization mode (free-charging DUT
vs. operator prompts), and press RUN. Live per-TC verdicts, the console log
and operator prompts stream over SSE; after the run the PDF/HTML report is
generated into `build/conformance-webui/runs/<timestamp>/` and offered for
download (run history stays available in the footer).

Headless (no web UI), e.g. for scripting:

```bash
cd tests
../build/venv/bin/python -m pytest \
    iso15118_conformance_tests/test_secc_cm_slac_parm.py \
    --conformance-mode=hw --dut-transfer-mode=dc --dut-auth=free \
    --event-log /tmp/events.jsonl \
    --json-report --json-report-file /tmp/hw-report/report.json \
    --everest-prefix ../build/dist -rA
```

Both modes serialize on the same suite lock
(`/tmp/iso15118_conformance_suite.lock`), so a web-UI run and a SIL `run.sh`
never fight over the shared TAP devices.

## Conformance report (HTML/PDF)

The suite can emit a test-lab style conformance report (a print-first HTML
document plus a paged-A4 PDF) summarising every test case with a per-ISO-stack
verdict, timing measurements against the ISO 15118-3 §8.3 timers, and the
precise failure reason for anything that did not conform.

**Automatic (via `run.sh`)**: unless `--no-report` is passed, `run.sh` runs
pytest with `--json-report` (only if the `pytest-json-report` plugin is
importable in the venv) and, after the run, invokes the generator
best-effort. The report is written to `REPORT_DIR`, which defaults to
`build/conformance-report/` and is env-overridable:

```bash
tests/iso15118_conformance_tests/run.sh                    # report in build/conformance-report/
REPORT_DIR=/tmp/myrun tests/iso15118_conformance_tests/run.sh
tests/iso15118_conformance_tests/run.sh --no-report        # skip JSON capture + report
```

The generator never masks pytest's exit code, and report generation failures
are warnings only. Report capture also produces `report.json` (raw
pytest-json-report) and, if the suite wrote one, `sut_info.json` (SUT
identification) in the same directory.

**Manual invocation**: run the generator against any directory that already
contains a `report.json` (and optionally `sut_info.json`):

```bash
build/venv/bin/python \
    tests/iso15118_conformance_tests/report/generate_report.py \
    --report-dir build/conformance-report

# HTML only (skip the PDF), custom output base name:
build/venv/bin/python \
    tests/iso15118_conformance_tests/report/generate_report.py \
    --report-dir build/conformance-report --html-only --out-name my-report
```

Outputs land next to the inputs as `conformance-report.html` and
`conformance-report.pdf` (or `<out-name>.{html,pdf}`).

**Dependencies**: the generator needs `jinja2` (HTML) and `weasyprint` (PDF),
both installed in the EVerest build venv (`build/venv`). `weasyprint` is
imported lazily: if it (or its native libs: pango/cairo/gdk-pixbuf/harfbuzz)
is missing, the generator prints an actionable hint, still writes the HTML,
and exits 0. It exits non-zero only on real errors (e.g. a missing/corrupt
`report.json`).

**Verdict semantics** (conformance-first — a red is never hidden):

| pytest outcome | Verdict | Note |
|---|---|---|
| passed | PASS (green) | |
| failed / error | FAIL (red) | |
| skipped | NOT RUN (grey) | e.g. TAP/capability unavailable |
| xfailed | **FAIL (red)** | annotated "known deviation" + the deviation note |
| xpassed | PASS (green) | annotated "unexpected pass" |

Known deviations (`xfail`) are reported as **FAIL with a note**: they are
genuine non-conformances and must not be presented as green. The **overall
verdict** is PASS only if no test case FAILs on any stack. Failing test cases
render a prominent, never-truncated "Failure reason" field carrying the
assertion's diagnostic payload (e.g. `run_id mismatch: cnf=... req=...` or a
`PlcLink` timeout's observed-mmtypes listing), with the truncated pytest
`longrepr` shown below as secondary detail.

For developing/testing the generator without hardware, synthetic fixtures live
in `report/example_report.json` and `report/example_sut_info.json` (copy them
into a scratch dir as `report.json` / `sut_info.json` and point the generator
at it).

## Test case naming and current coverage

Test case IDs follow ISO 15118-5:2018 §8.3 naming
(`TC_SECC_<CMN|AC|DC>_VTB_<Procedure>_<NNN>`; "VTB" = SECC-under-test /
"Vehicle Test Bench" test cases). The **complete §8.3 SECC test-case space
(102 TCs) is represented** — the authoritative per-TC catalogs (objective,
steps, expected results, applicability) live in `doc/tc_catalog_*.md`:

All 102 §8.3 SECC TCs have executable bodies. Applicability is decided at
runtime per SLAC-module variant from the per-variant PICS/PIXIT record in
`harness/pics.py` (`pics_for(slac_impl)` + `skip_unless_pics`, citing the
Annex B selection expression): TCs the standard deselects for a variant are
reported NOT APPLICABLE, never green. The strict review of this suite against
the -5 text (all findings + per-TC verdicts) lives in
`doc/review_vs_iso15118_5.md`; the fixes it mandated are implemented:

| Group (§) | File | Applicability per variant |
|---|---|---|
| CmSlacParm (§8.3.1) | `test_secc_cm_slac_parm.py` | CMN 001-009 run on both variants (008/009 run per Annex B `if (true)`; the SUT-sleep precondition is a documented rig deviation) |
| AttenuationCharacterization (§8.3.2) | `test_secc_atten_char.py` | 001-020 run on both variants (020 is SIL-only: sim attenuation control as RF-attenuator stand-in; one-sided ≥ `par_SECC_attenuationDeviation` verdict) |
| CmValidate (§8.3.3) | `test_secc_cm_validate.py` | 001-009/013 run on EvseSlacNeo (PIXIT cmValidate, full step-2/BCB-toggle procedures); 010 runs on EvseSlac (PIXIT none_); 011/012 N/A on both (ArchitectureValidationNotRequired=false) |
| CmSlacMatch (§8.3.4) | `test_secc_cm_slac_match.py` | odd 001-023 run on EvseSlac (no-validation); even 002-024 run on EvseSlacNeo with the REAL validation precondition (step-1 + BCB toggles + success); each N/A on the other variant |
| PLCLinkStatus (§8.3.5) | `test_secc_plc_link_status.py`, `test_secc_ac_plc_link_status.py` | CMN/AC/DC implemented with standard-exact timing bounds (TP_match_leave 1.25 s, TT_match_join 12 s, T_conn_resume 6 s, T_conn_max_comm 8 s, T_step_EF [4,8] s; the par_SECC_T_step_X1 check is dead code in the published -5 and recorded informationally). Link establish/terminate/leave observed ON THE WIRE via CM_NW_STATS at the Test System's PLC node; +12 V-during-sleep asserted from the EV-side CP state stream; failed-link-at-resume TCs (AC_004/DC_003) RUN via a random-NMK re-key of the tester's node during the pause; SUT-initiated-wake TCs N/A (no self-wake declared) |
| AC CmSlacParm (§8.3.1.2) | `test_secc_ac_cm_slac_parm.py` | 001-004 implemented with the full post-fallback matching chain; genuine SUT deviations are `xfail(strict=True)` (reported as FAIL with note) |
| CmAmpMap (§8.3.6) | `test_secc_cm_amp_map.py` | 001-008 run on EvseSlacNeo (PIXIT CmAmpMap=true; template-exact full amplitude map, result-byte and retry-limit checks); all N/A on EvseSlac (PIXIT false); RF/TX-power measurements documented as not instrumentable in SIL |

Verdict-semantics notes (mirroring the ISO 15118-5 ATS):

- Observation windows implement the Annex E catch-all exactly where the
  standard has it: any unexpected ISO 15118-3 A.9-set frame fails the window
  (`PlcLink.expect(strict=True)` / `expect_silence`); vendor MMEs (Qualcomm
  link telemetry etc.) and non-A.9 traffic are always tolerated, mirroring
  the `a_SECC_processPLCLinkNotifications_001` altstep; explicitly
  `repeat`-ignored messages (e.g. late `CM_ATTEN_CHAR.IND`) are tolerated per
  window.
- REQ->CNF response times are enforced procedurally like the ATS (initial
  REQ + `C_EV_match_retry` = 2 retransmissions, each with a
  `TT_match_response` + 0.25 s `par_CMN_Transmission_Delay` window;
  exhaustion = matching FAILED) — not via single-shot timeouts.
- Explicit ATS `repeat` branches are mirrored actively: a late
  `CM_ATTEN_CHAR.IND` retransmission during a CNF wait is ANSWERED with a
  fresh RSP and the response window restarts; a CM_VALIDATE step-1
  `notReady` answer is re-polled after 0.5 s (`f_checkResultFieldStep1`).
- Precondition failures raise `PreconditionInconclusive` (the ATS's `inconc`
  verdict), distinguishable from behavior FAILs; both are non-green — the
  report renders them as a distinct INCONCLUSIVE verdict (counted like
  NOT RUN, never green).
- Annex B deselection is applied at COLLECTION time
  (`@pics.requires_pics` markers + the conftest hook): N/A variants skip
  before fixture setup (no EVerest boot), and the report reconstructs their
  TC ids from the test node ids so every TC keeps its per-TC N/A row.
- The only latency allowance on acceptance windows is the ATS's own 0.25 s
  transmission delay; minimum-duration bounds carry no margin at all.

Notable conformance notes discovered by this suite:

- The **field-default** EvseSlac configuration deviates from ISO 15118-3 on
  purpose (`reset_instead_of_fail: true`, matching retries also for DC): it
  answers `CM_SLAC_PARM.REQ` after `TT_EVSE_SLAC_init` expiry. The
  conformance SUT config pins the spec-compliant values (see the comments in
  `config-test-conformance-dc.yaml`).
- `CM_SLAC_MATCH.CNF` retransmission on a repeated REQ only happens with
  `link_status_detection: true` (the SECC parks in `WaitForLinkState`); with
  link detection off the SECC ignores repeated REQs — a deviation if such a
  configuration is fielded.
- EvseSlacNeo's shipped `max_matching_sessions` default must satisfy
  [V2G3-M09-01] (`C_EVSE_match_parallel` = 5 parallel matching processes);
  the conformance config deliberately does NOT override it —
  PLCLinkStatus_004 tests the shipped default.

`test_codec_selftest.py` is not a conformance test case against the SUT; it
validates the SLAC codec itself (struct sizes, pack/unpack roundtrips,
frame building/parsing, MMTYPE constants, NID/NMK derivation) against the
packed C++ layout in `lib/everest/slac/include/slac/slac.hpp` AND against
standard-derived values transcribed from the PDFs (the A.9 MMTYPE set, MVF
lengths, Annex A stimulus constants, the CM_NW_STATS / CM_AMP_MAP record
layouts) — so a header and the codec drifting together away from the
standard is caught, breaking the circularity noted in the review (H-7).

## Adding test cases

- **EV-side behaviour primitives**: `harness/test_ev.py`'s
  `ConformanceTestEv` provides the building blocks used by every test:
  `plug_in`/`unplug` (CP state via `ev_bsp`), `slac_parm`, `sounding`
  (start-atten-char + N mnbc-sound), `atten_char_rsp`, `slac_match`, and the
  composite `good_case(up_to=...)` helper for chaining preconditions
  (`"state_b"` -> `"slac_parm"` -> `"atten_char"` -> `"matched"`). Every
  primitive accepts `**overrides` on the underlying message fields, so
  negative test cases can corrupt/omit any single field.
- **Message codec**: `harness/slac_messages.py` defines every SLAC message as
  a `PackedMessage` subclass with an explicit `_LAYOUT` mirroring the packed
  C++ structs; add new message types there if a test needs one not yet
  covered (see `MESSAGE_BY_MMTYPE` for the decode table).
- **PLC wire access**: `harness/plc_link.py`'s `PlcLink` gives raw
  `send`/`expect`/`expect_silence`/`expect_none`/`drain` primitives plus a
  background `silence_monitor()` context manager. A reader thread routes
  frames into per-destination-MAC queues (register a virtual EV session's
  MAC via `register_mac`; `VirtualEvSession` does this automatically), so
  parallel sessions never steal each other's frames, and receive timestamps
  are stamped at frame ARRIVAL — accurate for timing assertions even when a
  frame is consumed later.
- **Reference material**: ISO 15118-5 §8.3 gives the natural-language test
  case objectives/preconditions per procedure; Annex C.1 gives the formal
  (MSC/state-based) specification of each test case. The ISO 15118-3 timer
  and retry-count constants used throughout the harness
  (`TP_EV_BATCH_MSG_INTERVAL_MS`, `TT_EV_ATTEN_RESULTS_MS`,
  `TT_EVSE_MATCH_MNBC_MS`, `TT_MATCH_SEQUENCE_MS`, `TT_MATCH_RESPONSE_MS`,
  `TT_EVSE_MATCH_SESSION_MS`, `TT_EVSE_SLAC_INIT_MS`, `TT_MATCH_JOIN_MS`,
  `T_STEP_EF_MS`, `C_EV_START_ATTEN_CHAR_INDS`, `C_EV_MATCH_RETRY`,
  `C_EV_MATCH_MNBC`) are defined in `harness/slac_messages.py`'s `Defs`
  class -- use these instead of hardcoding new timeouts. For the -5 SLAC
  TCs the ONLY latency allowance permitted on top of a -3 timer is the
  ATS's own `par_CMN_Transmission_Delay` (0.25 s, `TRANSMISSION_DELAY_MS`);
  minimum-duration bounds carry no margin at all. (`SIL_TIMING_MARGIN_S`
  exists only in the -4/iso2 message-layer tests.)
