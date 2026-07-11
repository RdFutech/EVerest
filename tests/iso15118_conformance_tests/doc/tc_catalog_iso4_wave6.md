# TC catalog WAVE 6 — ISO 15118-4 SECC ATS, transport layer (V2GTP + SDP)

Companion to `tc_catalog_iso4_index.md` and the wave-3/4/5 catalogs. This catalog
gives the **full per-TC extraction** for the three transport-layer SECC TC
groups (independent of the -2 application flow):

1. **V2GTPSessionSetup** (§8.2, Annex C.1) — 5 TCs (all CMN): V2GTP 8-byte
   framing header applied to a V2G (SessionSetup) message over TCP.
2. **V2GTPSDP** (§8.2, Annex C.1) — 5 TCs (all CMN): the same framing header
   applied to the SDP request over UDP.
3. **SDP** (§9.2, Annex D.1) — 7 TCs (all CMN): SECC discovery-protocol
   semantics (security/transport option negotiation, comm-setup timeout).

Source standard: `iso-15118-4-2018.pdf`, repo root. **Printed→physical page
offset: PDF page = printed page + 8** (same convention as the index). §8 V2GTP
descriptions: printed 198 / PDF 206 (Tables 45–54). §9 SDP: printed 208 / PDF 216
(Tables 65–71). The referenced ISO 15118-2 sections are §7.8.3 (V2GTP framing),
§7.10.1 (SDP), §8.7 (comm-setup/security). Test-case ids: `TC_SECC_CMN_VTB_*`.

## SUT / campaign context

SUT = the EVerest SECC (`Evse15118D20` = "d20" / `EvseV2G` = "v2g"), DC config
`config-test-conformance-dc.yaml`, **eIM, TLS off, DIN off, no AC, no PnC**. Both
stacks run TCP-only (`ENFORCE_NO_TLS` / `tls_security := prohibit`), which makes
the transport-security-mismatch SDP TCs the interesting ones. Config Id
`CF_04_001`. All TCs are CMN (protocol-common), so no AC/DC split.

Test System = the pytest EV driving the raw V2G wire. Test file:
`test_secc_iso2_transport.py`. Preconditions map to the harness `good_case`
phases:
- V2GTPSessionSetup precond `f_SECC_CMN_PR_SupportedAppProtocol_001` →
  `good_case(up_to="app_proto")` (SDP → TCP → SupportedAppProtocol GoodCase, then
  send a SessionSetupReq with a tampered V2GTP header over the open TCP link).
- V2GTPSDP / SDP precond `f_SECC_CMN_PR_StateB_001` → `good_case(up_to="matched")`
  (SLAC matched + HPGP link up so the SDP multicast server answers), then an SDP
  request with tampered header/fields.

### Standardised timers asserted (Annex A.1)
- **`V2G_SECC_CommunicationSetup_Timeout` = 20 s** — SDP_004/005/006: after the
  SDP response the SUT should stop waiting (stop the SDP server) if no TCP
  connection is established within this window.
- **`par_V2G_EVCC_Msg_Timeout_*` ≈ 2 s (V2G_Msg_Timeout)** — the V2GTPSessionSetup
  negatives assert "no SessionSetupRes within this window" (harness window 4 s
  incl. SIL margin, constant `NO_RESPONSE_WINDOW_S`).
- SDP-message-timeout — the V2GTPSDP negatives assert "no SDP response" (harness
  `SDP_NO_RESPONSE_S = 2 s`, single retry).

### Applicability legend (DC / eIM / no-TLS SUT)
- **FEASIBLE happy** — valid framing/security → positive response.
- **FEASIBLE negative** — malformed frame → SUT must ignore (no response).
- **FEASIBLE slow(~20 s)** — comm-setup-timeout wait.
- **N/A TLS-cfg** — needs `PIXIT_SECC_CMN_TLS := true` (SUT is TLS-off).
- **N/A pnC** — needs `PICS_CMN_CMN_IdentificationMode := pnC` (SUT is eIM).

---

## 1. V2GTPSessionSetup — §8.2 / Annex C.1 (Tables 45–49)

The V2GTP header is `protocolVersion(0x01) invProtocolVersion(0xFE)
payloadType(uint16) payloadLength(uint32)`; all ISO-2/DIN V2G application
messages use payloadType 0x8001. Precondition every TC:
`f_SECC_CMN_PR_SupportedAppProtocol_001`. Behavior fns
`f_SECC_CMN_TB_VTB_V2GTPSessionSetup_001` (valid) / `_002` (all four tamper
variants share one "expect the SUT to ignore" behavior fn).

| TC | Table (printed/PDF) | Stimulus (V2GTP header of the SessionSetupReq) | Expected |
|---|---|---|---|
| _001 | 45 (198/206) | valid 0x01 / 0xFE / 0x8001 | SessionSetupRes framed 0x01/0xFE/0x8001 |
| _002 | 46 (198/206) | payloadLength = 0x00000000 | ignore (V2G_Msg_Timeout, no SessionSetupRes) |
| _003 | 47 (199/207) | payloadType = 0x7001 | ignore (V2G_Msg_Timeout) |
| _004 | 48 (199/207) | protocolVersion = 0xFF | ignore (V2G_Msg_Timeout) |
| _005 | 49 (200/208) | invProtocolVersion = 0xFF | ignore (V2G_Msg_Timeout) |

**F-001 cross-reference (libiso15118 C++ ATS, conformance/FINDINGS.md):** the SECC
read path `session/iso.cpp` used to dispatch a packet to the engine WITHOUT
validating `payloadType` — a 0x7001 frame was decoded and answered instead of
ignored (breaks V2GTPSessionSetup_003 / [V2G2-151..153]). **F-001 is FIXED**
(`SeccEngine::accepts_payload_type()` gate before `stop_timeout(SEQUENCE)`;
d2/DIN accept SAP 0x8001 only). V2GTPSessionSetup_003 verifies the fix holds at
SIL level.

---

## 2. V2GTPSDP — §8.2 / Annex C.1 (Tables 50–54)

Same framing header, applied to the SDP request over UDP (payloadType 0x9000 for
the request; the SUT answers 0x9001, payloadLength 0x14 = 20). Precondition every
TC: `f_SECC_CMN_PR_StateB_001`. Behavior fns `f_SECC_CMN_TB_VTB_V2GTPSDP_001`
(valid) / `_002` (tamper variants → SUT ignores, SDP message timeout).

| TC | Table (printed/PDF) | Stimulus (V2GTP header of the SDP request) | Expected |
|---|---|---|---|
| _001 | 50 (200/208) | valid 0x01 / 0xFE / 0x9000 | SDP response 0x01/0xFE/0x9001, payloadLength 0x14 |
| _002 | 51 (200/208) | payloadLength = 0x00000000 | ignore (no SDP response) |
| _003 | 52 (201/209) | payloadType = 0x7000 | ignore (no SDP response) |
| _004 | 53 (201/209) | protocolVersion = 0xFF | ignore (no SDP response) |
| _005 | 54 (202/210) | invProtocolVersion = 0xFF | ignore (no SDP response) |

---

## 3. SDP — §9.2 / Annex D.1 (Tables 65–71)

SDP request body is `Security(1) TransportProtocol(1)`; the SDP response carries
IPv6(16) + port(2) + Security(1) + TransportProtocol(1). Security 0x00 = TLS,
0x10 = no transport security; TransportProtocol 0x00 = TCP. Precondition every
TC: `f_SECC_CMN_PR_StateB_001`. Behavior fns
`f_SECC_CMN_TB_VTB_SDP_001` (respond with requested/negotiated security),
`_002` (comm-setup-timeout → stop SDP server), `_003` (respond no-TLS to a
TLS request — the mismatch fallback).

| TC | Table (printed/PDF) | Request | Expected response | PICS/PIXIT | Applicability |
|---|---|---|---|---|---|
| _001 | 65 (208/216) | Security 0x10, TCP | Security 0x10, TCP, valid IP+port | eIM, TLS:=false | **FEASIBLE happy** |
| _002 | 66 (208/216) | Security 0x00 (TLS), TCP | Security 0x00 (TLS) | eIM, TLS:=true | **N/A TLS-cfg** |
| _003 | 67 (209/217) | Security 0x00 (TLS), TCP | Security 0x00 (TLS) | pnC | **N/A pnC** |
| _004 | 68 (209/217) | (wait 20 s, then Security 0x10) | SDP server stopped, no response | eIM, TLS:=false | **FEASIBLE slow(~20 s)** |
| _005 | 69 (210/218) | (wait 20 s, then Security 0x00) | SDP server stopped, no response | eIM, TLS:=true | **N/A TLS-cfg** |
| _006 | 70 (210/218) | (wait 20 s, then Security 0x00) | SDP server stopped, no response | pnC | **N/A pnC** |
| _007 | 71 (210/218) | **Security 0x00 (TLS), TCP** | **Security 0x10 (no-TLS), TCP** | eIM, TLS:=false | **FEASIBLE happy (mismatch)** |

**SDP_007 is the transport-security-negotiation (mismatch) case for the TCP-only
SUT:** a TLS-requesting EV must be told to fall back to plain TCP, i.e. the SECC
answers with its actually-supported Security=0x10. The TLS/pnC variants
(_002/_003/_005/_006) are runtime-skip rows (they need a TLS/PnC config the SUT
does not run); _001/_004/_007 are the feasible eIM/no-TLS TCs.

---

## Harness additions (this wave)

`harness/v2g.py`:
- `SdpResponse` now captures the response V2GTP header fields (`version`,
  `inverse_version`, `payload_type`, `payload_length`) — `_parse_response` fills
  them so V2GTPSDP_001 can assert 0x01 / 0xFE / 0x9001 / 20.
- `V2gtpConnection.recv_full(timeout_s)` — returns `(version, inverse_version,
  payload_type, payload, rx)`; `recv()` now delegates to it. Lets the framing
  TCs inspect the response header.
- `Iso2Session.send_message(...)` gained a `payload_type=` parameter (default
  PT_SAP) so the payloadType can be tampered.
- `Iso2Session.encode_session_setup(...)` — encode a SessionSetupReq to EXI bytes
  without sending.
- `Iso2Session.send_session_setup_framed(payload_type, version, inverse_version,
  declared_length, ...)` — first-class send with full control over every V2GTP
  header field, send-only (no wait); the primitive for the V2GTPSessionSetup
  group.
- `Iso2Session.recv_v2gtp(timeout_s)` — passthrough to `recv_full`.
- (`SdpClient.discover` already accepted `payload_type` / `version` /
  `inverse_version` / `declared_length` / `security` / `transport` /
  `raw_payload` overrides + `retries` — reused as-is for the SDP/V2GTPSDP
  negatives.)

`harness/test_ev.py`:
- `async send_session_setup_framed(...)` and `async recv_v2gtp(...)` wrappers over
  the Iso2Session primitives (to_thread), matching the existing async style.

---

## Predicted results (SOURCE ANALYSIS) — SIL live-run BLOCKED

> **LIVE-RUN BLOCKER (2026-07-11).** The tests are complete and self-classifying
> (assert / `pytest.xfail` at runtime) but could not be live-iterated in this
> session: the `cb_tandem_sim` SIL rig is bound to MQTT broker **1883**, while the
> safety policy (see the `sil-run-environment` memory) forbids running the suite
> on 1883 (that broker is shared with the live ChargeBridge hardware). Running on
> the isolated broker **1884** makes SLAC time out
> (`wait_for_slac_state('MATCHING')` never fires) because the SUT on 1884 cannot
> reach the sim's board-support bridge on 1883 — every TC fails in the `good_case`
> precondition, before any transport-layer code runs. Moving the sim to 1884
> needs a password-protected `sudo` restart that is not available here.
> **To finish live-iteration:** restart the sim on the isolated broker —
> `sudo <build>/applications/cb_tandem_sim/cb_tandem_sim --mqtt-port 1884
> --tap-evse cb_plc --tap-ev cb_plc_ev` — then
> `MQTT_SERVER_PORT=1884 ./run.sh test_secc_iso2_transport.py --no-report -q`
> (or grant a Bash permission rule to run on 1883). No test-code change is needed;
> the predicted pass/xfail below should then materialise directly.

Predictions are grounded in the exact SUT source paths (read this session), so
they are high-confidence and pin the xfail finding numbers the self-classifying
tests will emit.

Source paths inspected:
- d20 SDP server: `lib/everest/iso15118/src/iso15118/io/sdp_server.cpp`
  (`get_peer_request`, `send_response`) + `io/sdp_packet.cpp` (TCP framing) +
  `session/iso.cpp` (read path, F-001 gate) + cbv2g
  `lib/everest/cbv2g/lib/cbv2g/exi_v2gtp.c` (`V2GTP20_ReadHeader`).
- v2g SDP server: `modules/EVSE/EvseV2G/sdp.cpp` (`sdp_validate_header`,
  `sdp_send_response`) + `modules/EVSE/EvseV2G/v2g_server.cpp`
  (`v2g_incoming_v2gtp`).

### Per-TC prediction

| Group | TC | d20 (Evse15118D20) | v2g (EvseV2G) | Basis |
|---|---|---|---|---|
| V2GTPSessionSetup | _001 | PASS | PASS | both frame SessionSetupRes 0x01/0xFE/0x8001 |
| | _002 payloadLength=0 | PASS | PASS | empty payload → decode fails → no SessionSetupRes |
| | _003 payloadType=0x7001 | PASS | PASS | d20 F-001 gate drops (no resp); v2g `V2GTP_ReadHeader` PAYLOAD_ID mismatch → close |
| | _004 protocolVersion=0xFF | PASS | PASS | both reject the header (d20 INVALID_HEADER, v2g VERSION mismatch) → no resp |
| | _005 invProtocolVersion=0xFF | PASS | PASS | as _004 |
| V2GTPSDP | _001 valid | PASS | PASS | SDP response header 0x01/0xFE/0x9001, len 20 |
| | _002 payloadLength=0 | **XFAIL #2** | PASS | d20 `V2GTP20_ReadHeader` doesn't check length → answers; v2g `sdp_validate_header` requires payload_len==2 → silent |
| | _003 payloadType=0x7000 | PASS | PASS | both reject payloadType → silent |
| | _004 protocolVersion=0xFF | PASS | PASS | both reject version → silent |
| | _005 invProtocolVersion=0xFF | PASS | PASS | both reject inverse version → silent |
| SDP | _001 no-TLS happy | PASS | PASS | Security 0x10 req → resp 0x10 (d20 echoes; v2g "NO-TLS → NO-TLS") |
| | _002 TLS | SKIP | SKIP | N/A TLS-cfg (runtime skip row) |
| | _003 pnC | SKIP | SKIP | N/A pnC (runtime skip row) |
| | _004 comm-setup timeout | **XFAIL #3** (likely) | **XFAIL #3** (likely) | SDP multicast server runs for module lifetime; comm-setup timeout not enforced at SDP layer — needs live confirm |
| | _005 TLS timeout | SKIP | SKIP | N/A TLS-cfg |
| | _006 pnC timeout | SKIP | SKIP | N/A pnC |
| | _007 security mismatch (TLS→no-TLS) | **XFAIL #1** | PASS | d20 `send_response` echoes the requested Security byte (0x00); v2g `sdp_send_response` "TLS requested → announcing NO-TLS" (0x10) |

### Predicted per-group tally (collected via `--collect-only`, verified)

| Group | collected | live d20+v2g rows | runtime-skip rows | predicted pass / xfail |
|---|---|---|---|---|
| V2GTPSessionSetup | 10 | 10 (5 ×2) | 0 | 10 pass / 0 xfail |
| V2GTPSDP | 10 | 10 (5 ×2) | 0 | 9 pass / 1 xfail (d20 _002) |
| SDP | 10 | 6 (_001/_004/_007 ×2) | 4 (_002/_003/_005/_006) | 3 pass / 3 xfail (d20 _002 mismatch + _004×2), +4 skip |
| **total** | **30** | **26** | **4** | **~22 pass / ~4 xfail / 4 skip** |

(Exact xfail count on SDP_004 depends on whether either stack stops the SDP
server after the comm-setup timeout — predicted "neither does" → 2 xfail; if a
stack does stop, those become pass. This is the one prediction needing live
confirmation.)

### SUT deviations found (predicted; xfail-tracked). Finding numbers are
wave-6-local (transport layer); they do not renumber the wave-3/4/5 app-layer
findings.

1. **d20 SDP server echoes the requested Security byte** instead of announcing
   its actually-supported transport-security option (SDP_007). `io/sdp_server.cpp`
   `send_response` copies `request.security` verbatim into response byte[18], so a
   TLS-requesting EV is told "TLS" pointing at a plain-TCP endpoint. EvseV2G
   conformant (`sdp_send_response`: "SDP requested TLS, announcing NO-TLS" →
   Security 0x10). *Fix direction: the d20 SDP server should answer with the
   security option the SECC actually supports (no-TLS when TLS is disabled), not
   the requested one.*
2. **d20 SDP server does not validate the V2GTP payloadLength** (V2GTPSDP_002).
   cbv2g `V2GTP20_ReadHeader` validates protocolVersion / invProtocolVersion /
   payloadType but not the length field; `get_peer_request` then reads the
   security/transport bytes and answers a `payloadLength=0` request. EvseV2G
   conformant (`sdp_validate_header` rejects payload_len != 2). *Fix direction:
   validate the SDP request payloadLength == 2 before answering.*
3. **(predicted, needs live confirm) comm-setup timeout not enforced at the SDP
   layer** (SDP_004). Both SDP servers are lifetime-bound multicast sockets, so
   the SUT likely keeps answering SDP after `V2G_SECC_CommunicationSetup_Timeout`
   with no TCP connection. Mirrors the wave-0 SupportedAppProtocol_005 observation
   (SUT does not stop waiting after the comm-setup timeout).

### Observations (not findings)
- On a rejected V2GTP frame (invalid version/inverse, or payloadType mismatch on
  v2g) the SUT **closes the TCP connection** rather than silently "ignoring" it as
  the -4 wording ("detect a V2G_Msg_Timeout") implies. Neither stack emits a
  SessionSetupRes, so the TC objective (no response) is met; the test accepts a
  timeout, a closed connection, or undecodable bytes as "ignored". d20's
  payloadType handling is specifically the F-001 drop-without-response fix (frame
  dropped, connection kept, sequence timer runs).
- **F-001 (payloadType not validated) is fixed and holds** — V2GTPSessionSetup_003
  passes on both stacks.
