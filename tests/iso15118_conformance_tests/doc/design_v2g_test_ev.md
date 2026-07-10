# Design: V2G session layer for the ISO 15118-4 conformance test EV

Status: design proposal (no implementation yet).
Scope: extend the existing SLAC conformance "test EV" so it can additionally
drive the ISO 15118-2 (-2) message layer against the EVerest SECC, for the
ISO 15118-4 SECC message-conformance test cases (SDP -> TCP -> V2GTP ->
SupportedAppProtocol -> ISO-2 application messages), with the same
per-field-override philosophy the SLAC codec already uses for negative TCs.

This document decides the EXI codec, the SDP/V2GTP/TCP layer, how it integrates
with `ConformanceTestEv`, and the risks. It does not implement anything.

---

## 1. Context and constraints

The suite today (see `README.md`, `harness/plc_link.py`, `harness/test_ev.py`,
`conftest.py`) is a scripted EV that speaks raw SLAC/HomePlug frames on an
`AF_PACKET` socket bound to the `cb_plc_ev` TAP device, and controls the EV
control pilot through the `ev_bsp` module via a `ProbeModule`. It deliberately
does not use `EvManager`, so it can emit malformed / mis-sequenced frames. Every
SLAC message is a `PackedMessage` subclass with an explicit `_LAYOUT` and every
behaviour primitive accepts `**overrides` on the message fields.

For ISO 15118-4 (-2 message conformance) the test EV must additionally:

1. Do **IPv6 link-local SDP** (UDP multicast V2GTP discovery) on `cb_plc_ev` to
   learn the SECC's TCP endpoint.
2. Open a **TCP client** to that endpoint.
3. Frame application messages in **V2GTP** (8-byte header).
4. **Encode/decode ISO 15118-2 EXI** messages with per-field override capability
   for negative TCs.

Hard constraint from the task owner: the EXI codec **must be the same C
implementation the SUT stacks use** — the cbexigen-generated `libcbv2g`
(`lib/everest/cbv2g`), which both `EvseV2G` (`cbv2g::iso2`/`cbv2g::din`/
`cbv2g::tp`) and `libiso15118` link. **Josev must not be used in any way** — not
its EXI codec (it drags a Java `EXICodec.jar` via py4j), not its pydantic message
dataclasses, not its imports or vendored paths. Josev will be removed from the
tree. Every -2 message field definition / enum in this design comes from the
cbexigen-generated `libcbv2g` structs (`lib/everest/cbv2g/include/cbv2g/...`) or,
where a semantic constant is needed, from `libiso15118`'s own C++ message layer
(`lib/everest/iso15118/src/iso15118/message`). No ISO-2 XSD file is needed; the
generated structs are the authoritative field/enum source.

TLS: the SUT conformance configs run with TLS off (`ENFORCE_NO_TLS` for
`Evse15118D20`, `tls_security: prohibit` for `EvseV2G`). Plan for plain TCP
first; TLS is a later phase (section 6).

---

## 2. EXI codec decision: libcbv2g via a C++ "exi bridge" helper binary

### 2.1 Options evaluated

**(c) ctypes directly against the C structs — REJECTED.**
The cbexigen datatypes header (`iso2_msgDefDatatypes.h`, ~2300 lines) is a deep
tree of nested C structs containing unions (the `Body` choice), single-bit
bitfields (`SessionSetupReq_isUsed:1`, dozens of them), and fixed-size arrays
with companion length fields. Re-declaring this in `ctypes.Structure` is
enormous, and bitfield/union layout in ctypes is fragile and compiler-dependent.
Worse, it duplicates definitions that change whenever cbexigen regenerates —
exactly the drift we must avoid. Rejected.

**(b) pybind11 bindings — REJECTED for this use.**
A compiled extension still needs a hand-written per-message mapping from Python
values into the C structs (same cost as any approach), and additionally couples
the artifact to the venv's Python ABI (`build/venv` is CPython 3.13): the `.so`
must be rebuilt to match, and imported into the pytest process. That is more
coupling and a worse failure mode (ABI mismatch, symbol clashes) than a plain
subprocess, for no gain in field-override power. Rejected.

**(a) C++ "exi bridge" helper binary — CHOSEN.**
A standalone C++ executable, `exi_codec_bridge`, built by the suite's CMake
(exactly the pattern of `cb_tandem_sim`), links `cbv2g::iso2` (+ `cbv2g::din`
later) and `cbv2g::exi_codec`, and exposes the codec to pytest over a long-lived
stdin/stdout pipe using a line-delimited JSON protocol:

```
request  (one JSON object per line on stdin):
    {"op":"encode","proto":"iso2","msg":{...}}          -> JSON message tree
    {"op":"decode","proto":"iso2","hex":"809802..."}    -> EXI hex
    {"op":"encode","proto":"apphand","msg":{...}}
response (one JSON object per line on stdout):
    {"ok":true,"hex":"809802..."}                       (encode)
    {"ok":true,"msg":{...}}                              (decode)
    {"ok":false,"error":"...","rc":-42}                  (either)
```

The Python side (`harness/exi.py`) spawns the bridge once per session and does
synchronous request/response over the pipe. The message tree is a plain Python
`dict`, which is exactly where per-field overrides live (section 4).

### 2.2 Why (a) wins

- **Matches the established suite pattern.** `cb_tandem_sim` is already a
  CMake-built C++ helper the suite depends on; a second small helper is idiomatic
  and reuses the existing build/staging story (`ninja install` into `build/dist`).
- **No Python-ABI coupling.** Process boundary; the bridge is a normal binary,
  debuggable standalone (`echo '{...}' | ./exi_codec_bridge`).
- **The JSON tree is the override surface.** Negative TCs build a dict and
  omit/corrupt any field — the same ergonomics as the SLAC codec's `**overrides`,
  but for a tree instead of a flat struct (section 4).
- **Cheap, incremental growth.** One `convert()` pair (JSON<->struct) per message.
  These mirror the `convert()` functions that already exist in
  `libiso15118/src/iso15118/message/*.cpp` (e.g.
  `supported_app_protocol.cpp`), which can be cribbed nearly verbatim — they map
  the same cbv2g structs to/from C++ values; we map to/from a JSON object
  instead. **Wave 2 needs only two messages**: `supportedAppProtocolReq/Res` and
  `SessionSetupReq/Res`.
- **Byte-identical to the SUT.** Because it is literally the SUT's codec, encoded
  bytes are guaranteed to match what `EvseV2G`/`libiso15118` produce and accept
  (proven in 2.4).

### 2.3 The cbv2g encode/decode API (cribbed from libiso15118)

Confirmed against the headers and `libiso15118`:

- Targets: `cbv2g::iso2` (contains the ISO-2 codec **and** the app-handshake
  codec — `appHand_*.c` is compiled into `cbv2g_iso2`, `cbv2g_din`, and
  `cbv2g_iso20`), `cbv2g::din` (DIN + app-handshake), `cbv2g::exi_codec` (common
  bitstream/basetypes), `cbv2g::tp` (V2GTP helpers, not needed — we frame V2GTP
  in Python).
- Encode: `int encode_appHand_exiDocument(exi_bitstream_t*, struct
  appHand_exiDocument*)`, `int encode_iso2_exiDocument(exi_bitstream_t*, struct
  iso2_exiDocument*)`. Return 0 (`EXI_ERROR__NO_ERROR`) on success.
- Decode: `int decode_appHand_exiDocument(...)`, `int decode_iso2_exiDocument(...)`.
- Bitstream: `exi_bitstream_init(&s, buf, buf_size, /*offset*/0, /*cb*/nullptr)`;
  after encode, length = `exi_bitstream_get_length(&s)` (headers:
  `cbv2g/common/exi_bitstream.h`).
- String fields: `{ char characters[N]; uint16_t charactersLen; }` (see the
  `CPP2CB_STRING`/`CB2CPP_STRING` macros in
  `libiso15118/include/iso15118/detail/cb_exi.hpp`).
- hexBinary/bytes fields (e.g. `SessionID`, `EVCCID`): `{ uint8_t bytes[N];
  uint16_t bytesLen; }`.
- Choice presence: single-bit `<field>_isUsed` flags; set with `CB_SET_USED` /
  `field##_isUsed = 1`.

**Critical gotcha (must be documented in the bridge source).**
`init_iso2_exiDocument()` / `init_appHand_exiDocument()` are effectively
**no-ops** for the union `_isUsed` flags — the `Body` choice flags hold garbage
unless the document is value-initialized first. The bridge must
`struct iso2_exiDocument doc{};` (zero-init) **before** filling fields and
setting the one intended `_isUsed`. This was reproduced during this design: with
`init_..._exiDocument()` alone the encoder emitted the wrong body element and the
roundtrip decode did not recover `SessionSetupReq`; with `{}` value-init it was
correct (see 2.4). (This matches the project memory note on cbv2g init being a
no-op.)

### 2.4 Proof: spike encodes/decodes standalone via libcbv2g

A ~40-line C++ spike was compiled against the **prebuilt** static libs
(`build/lib/everest/cbv2g/lib/cbv2g/libcbv2g_iso2.a` +
`libcbv2g_exi_codec.a`) with only `-I lib/everest/cbv2g/include`. No Josev, no
Java, no Python.

`supportedAppProtocolReq` (one AppProtocol entry: ns
`urn:iso:15118:2:2013:MsgDef`, major 2, minor 0, schemaID 1, priority 1):

```
rc=0 len=36 hex=8000ebab9371d34b9b79d189a98989c1d191d191818999d26b9b3a232b30020000040040
decode rc=0 reqUsed=1 arrayLen=1 ns=urn:iso:15118:2:2013:MsgDef major=2 schema=1 prio=1
```

`SessionSetupReq` (SessionID `00..00` (8 bytes), EVCCID `0a1b2c3d4e5f`), after the
`{}` value-init fix:

```
SessionSetupReq rc=0 len=21 hex=809802000000000000000011d018286cb0f5397c00
decode rc=0 ssrUsed=1 evccLen=6 evcc=0a1b2c3d4e5f
```

Both encode, and the roundtrip decode recovers every field. This is the exact
codec the SECC uses, so these bytes are what the SUT will accept and emit.

### 2.5 Growth plan (per implementation wave)

Each message group adds one `encode_<msg>` and one `decode_<msg>` mapping in the
bridge (JSON object <-> cbv2g struct), cribbed from the corresponding
`libiso15118/src/iso15118/message/*.cpp` `convert()` functions.

- **Wave 2 (this work):** app-handshake (`supportedAppProtocolReq/Res`) +
  `SessionSetupReq/Res`. Enough for SDP -> TCP -> SAP -> SessionSetup, i.e. the
  handshake/transport -4 SECC TCs.
- Later waves: `ServiceDiscovery`, `PaymentServiceSelection`/`ServiceSelection`,
  `Authorization`, `ChargeParameterDiscovery`, the DC/AC charging loop, and
  `SessionStop` — added only as the corresponding -4 TCs are implemented.

---

## 3. SDP / V2GTP / TCP: hand-rolled in Python (`harness/v2g.py`)

All wire details below were confirmed from the `libiso15118` sources
(`lib/everest/iso15118/include/iso15118/io/sdp*.hpp`,
`src/iso15118/io/sdp_client.cpp`, `src/iso15118/io/sdp_packet.cpp`) and the
cbv2g V2GTP constants (`lib/everest/cbv2g/include/cbv2g/exi_v2gtp.h`).

### 3.1 V2GTP framing (8-byte header)

```
offset 0: 0x01                       protocol version
offset 1: 0xFE                       inverse protocol version
offset 2: uint16 BE  payload type
offset 4: uint32 BE  payload length  (bytes after the header)
offset 8: payload ...
```

Payload type IDs (`exi_v2gtp.h`):

| Name                        | Value  |
|-----------------------------|--------|
| SAP payload / ISO-2 & DIN V2G messages | `0x8001` |
| SDP request                 | `0x9000` |
| SDP response                | `0x9001` |

Confirmed: **all ISO-2 (and DIN) application messages, including the
SupportedAppProtocol handshake, use payload type `0x8001`** — the SECC read path
is protocol-context based, not payload-type based, for -2/DIN (see
`libiso15118/src/iso15118/session/iso.cpp`; the SECC `accepts_payload_type()` set
for the -2/DIN engine is SAP-only). ISO-20 uses `0x8002`+.

### 3.2 SDP (UDP/IPv6 link-local)

- Server port: **15118 UDP** (`SDP_SERVER_PORT`, `io/sdp.hpp`).
- Destination: **`ff02::1`** (link-local all-nodes multicast,
  `LINK_LOCAL_MULTICAST` in `sdp_client.cpp`), port 15118, scope = `cb_plc_ev`
  interface index.
- **SDP request** = V2GTP(type `0x9000`, len 2) + 2-byte payload
  `[security, transport]`:
  - `security`: `0x00` = TLS, `0x10` = no transport security.
  - `transport`: `0x00` = TCP, `0x10` = reserved/UDP.
  - For the plain-TCP SUT config, send `[0x10, 0x00]`.
- **SDP response** = V2GTP(type `0x9001`, len 20) + 20-byte payload:
  - bytes 0..15: SECC IPv6 address (16 bytes),
  - bytes 16..17: uint16 BE TCP port,
  - byte 18: security, byte 19: transport.
  (Layout from `SdpClient::handle_response()`.)

**Sockets — no `CAP_NET_RAW` needed for SDP/TCP.** Unlike the SLAC `AF_PACKET`
socket, SDP/TCP use ordinary `AF_INET6` sockets:

- SDP: `socket(AF_INET6, SOCK_DGRAM)`, set `IPV6_MULTICAST_IF` to the `cb_plc_ev`
  ifindex (unprivileged socket option), `sendto((ff02::1, 15118, scopeid))`,
  then `recvfrom` the unicast response. The SECC's `sdp_client` additionally uses
  `SO_BINDTODEVICE` (which does need `CAP_NET_RAW`); we avoid that by using
  `IPV6_MULTICAST_IF` + scope id instead, so SDP works even without the raw
  capability. (In practice the suite already runs with `CAP_NET_RAW` or as root
  for the PLC socket, so either path is available; `IPV6_MULTICAST_IF` keeps SDP
  independent of that.)
- TCP: `socket(AF_INET6, SOCK_STREAM)`, `connect((secc_addr, secc_port,
  0, scopeid))` where `scopeid` = `cb_plc_ev` ifindex (link-local addresses
  require the scope id).

### 3.3 `harness/v2g.py` module (new)

Three small classes, ~150 lines total, no external deps:

- **`SdpClient(ifname="cb_plc_ev")`**
  - `discover(security=NO_SECURITY, transport=TCP, timeout_s, retries) ->
    SdpResponse(addr, port, security, transport)`.
  - Sends the SDP request frame, waits for the `0x9001` response, parses the
    20-byte payload. `retries`/`timeout_s` so timing TCs can assert the SECC's
    SDP behaviour. Accepts `**overrides` to corrupt the request (wrong payload
    type, wrong version bytes, bad length, wrong security/transport) for negative
    SDP TCs.

- **`V2gtpConnection(addr, port, ifname)`**
  - `connect()` opens the scoped TCP socket.
  - `send(payload_type, payload_bytes)` prepends the 8-byte V2GTP header.
  - `recv(timeout_s) -> (payload_type, payload_bytes)` reads header then body,
    with monotonic rx timestamps (like `PlcLink`) for timer assertions.
  - `send_raw(bytes)` for byte-level fault injection (bad header/length).
  - Header build/parse accepts overrides (version bytes, payload type, declared
    length) so V2GTP-level negative TCs (mismatched length, illegal payload type
    -> the SECC must ignore, per the F-001 finding logic) are expressible in pure
    Python without touching EXI.

- **`Iso2Session(v2gtp_conn, exi_codec)`** — the -2 message driver (section 5).

---

## 4. Per-field overrides and negative TCs

Two complementary layers give full negative-TC coverage; be honest about which
faults live where:

1. **Grammar-valid-but-semantically-wrong (the common -4 TC shape).**
   The test builds the JSON message dict and sets any field to any value: wrong
   `SessionID`, out-of-range/duplicate enum, missing optional element, an
   unoffered service id, a value out of the physical range, etc. The bridge maps
   it through the real cbv2g encoder and the SECC answers with a `ResponseCode`
   (e.g. `FAILED_SequenceError`, `FAILED_UnknownSession`) or terminates — which
   is exactly what these TCs assert. This mirrors the SLAC codec's `**overrides`.
   Helpers accept `**overrides` that deep-merge into the message dict, and a
   sentinel (e.g. `OMIT`) to delete a field.

2. **Grammar-breaking / structural faults.**
   The cbexigen encoder enforces the EXI grammar, so a few faults it will not
   emit (truncated stream, illegal payload type, two body choices set, an array
   longer than the schema max, garbage EXI event codes). These are produced by
   **byte-level tampering** of a valid encoded message on the Python side
   (`V2gtpConnection.send_raw` / slicing / bit flips) and by V2GTP-header
   overrides. The bridge encodes a valid baseline; the test corrupts the bytes.
   This split is deliberate and sufficient: semantic faults via the JSON dict,
   structural faults via byte tampering.

Optionally, the bridge can expose an `"encode_fragment"`/permissive mode later if
a specific TC needs a struct the top-level encoder rejects; not needed for
wave 2.

---

## 5. Integration with `ConformanceTestEv`

The V2G layer is additive; SLAC behaviour is unchanged. It attaches after a
successful SLAC match, because the simulated HPGP link must be up first.

### 5.1 Fixtures / lifecycle

- A session-scoped `exi_codec` fixture (in `conftest.py`) spawns
  `exi_codec_bridge` (staged into `build/dist`, resolved via `--everest-prefix`
  like the modules) once and tears it down at session end. An environment gate
  (like `slac_environment`) skips the -4 tests with an instructive message if the
  bridge binary is missing.
- `conformance_ev` gains an optional handle to the codec so `ConformanceTestEv`
  can create an `Iso2Session`.

### 5.2 `good_case` extension

`ConformanceTestEv.good_case(up_to=...)` currently chains
`"state_b" -> "slac_parm" -> "atten_char" -> "matched"` and, at `"matched"`,
programs the EV modem NMK (`set_key`) so the HPGP link comes up. Extend the phase
chain past `"matched"`:

```
matched            (existing: SLAC match + set_key, link up)
  -> "sdp"         SdpClient.discover() on cb_plc_ev -> (secc_addr, port)
  -> "connected"   V2gtpConnection.connect() (plain TCP)
  -> "app_proto"   supportedAppProtocolReq offering urn:iso:15118:2:2013:MsgDef
                   -> expect supportedAppProtocolRes(OK, schemaID)
  -> "session"     SessionSetupReq(EVCCID=<ev mac>) -> expect SessionSetupRes(OK)
  -> ... later waves: service_discovery, authorization, charge_param, ...
```

New `ConformanceTestEv` primitives (each `async`, each `**overrides`-capable,
mirroring the SLAC primitives' shape and returning `(decoded_res, latency_s)` so
timing TCs can assert -4/-2 timers):

- `sdp_discover(**overrides)` -> `SdpResponse`
- `v2g_connect()` (uses the SDP result)
- `supported_app_protocol(protocols=[...], **overrides)` -> `SupportedAppProtocolRes`
- `session_setup(evcc_id=<mac>, **overrides)` -> `SessionSetupRes`
- generic `v2g_send(proto, msg_dict)` / `v2g_expect(expected_name, timeout_s)`
  that go through `Iso2Session` (encode dict -> V2GTP -> TCP; TCP -> V2GTP ->
  decode -> dict) for messages without a dedicated helper yet.

`Iso2Session` wraps the message-name <-> `{V2G_Message:{Header,Body}}` envelope
and the `SessionID` bookkeeping (learned from `SessionSetupRes`, echoed on
subsequent requests; a negative TC can override it to test
`FAILED_UnknownSession`). EVCCID defaults to the EV interface MAC (the SECC/EV
convention: `/sys/class/net/<dev>/address`), overridable.

### 5.3 What is measured

Reuse the `record_measurement` machinery already in `ConformanceTestEv`: add -2
timer budgets (V2G_SECC_SequenceTimeout / message-response times) so the -4
message-timing TCs report against the standard budget, exactly like the SLAC
timers do today.

---

## 6. TLS (later phase)

The conformance configs currently disable TLS on both stacks. Plan:

- Phase 1 (this work): plain TCP only. `SdpClient` requests
  `security = NO_TRANSPORT_SECURITY (0x10)`; `V2gtpConnection` is a plain socket.
- Phase 2: add a TLS variant. `SdpClient` requests `security = TLS (0x00)`;
  `V2gtpConnection` wraps the socket in `ssl` (Python `ssl` module) with the -2
  profile the SECC uses: **TLS 1.2, cipher `ECDHE-ECDSA-AES128-SHA256`, server
  auth only (no client cert for ISO-2 EIM)**. The SUT config would flip to a
  TLS-allowing `tls_negotiation_strategy` / `tls_security`, and the EV would need
  the SECC's CA to verify the server cert (EVerest `evse_security` PKI material).
  ISO-20 mTLS/TLS-1.3 is out of scope here.

No design change to the EXI/bridge or SDP-payload layout is needed for TLS; it is
purely a transport swap in `V2gtpConnection` plus the SDP `security` byte.

---

## 7. Relationship to the existing C++ -4 ATS (cross-reference)

`libiso15118` already contains a C++ ISO 15118-4 conformance suite under
`lib/everest/iso15118/test/iso15118/conformance/` (see project memory
"iso15118-4-conformance-suite"). It is a **different tier** and complementary,
not a replacement:

- It is a 2-tier **codec/socket-level peer** that tests `libiso15118`'s own -2
  stack in-process (Tier 1: `SeccFsmHelper`/`EvFsmHelper` over the real codec)
  and over real TCP on loopback (Tier 2: `RawV2gPeer` + a standalone `SeccSut`).
  It does **not** exercise the assembled EVerest module (`Evse15118D20` /
  `EvseV2G`) wiring, SLAC, SDP-on-a-real-interface, or the `EvseManager`
  integration — and it cannot test `EvseV2G` at all (it is `libiso15118`-only).
- This pytest test EV is the **system-level** peer: it runs against the fully
  wired EVerest DC/AC charger SUT over the `cb_plc_ev` virtual wire, and (like
  the SLAC suite) parametrizes over **both** SECC stacks (`Evse15118D20` and
  `EvseV2G`).

**Reusable cross-reference material** (do not depend on it at runtime, mine it for
correctness):
- Per-TC objective/expected-`ResponseCode` logic and the -4 TC-Id naming: the
  C++ ATS `TEST_CASE` names are verbatim -4 TC-Ids, and `conformance/FINDINGS.md`
  documents real SECC deviations (e.g. **F-001**: SECC did not validate V2GTP
  `payloadType` before dispatch — directly relevant to the V2GTP negative TCs in
  section 4).
- The `convert()` JSON<->struct mappings for the bridge are cribbed from
  `libiso15118/src/iso15118/message/*.cpp`.
- The PICS/PIXIT gating approach mirrors `harness/pics.py`.

---

## 8. New/changed files (summary, for the implementation task)

- `applications/exi_codec_bridge/` — new CMake C++ helper (mirrors
  `cb_tandem_sim`): `main.cpp` (stdin/stdout JSON loop), `convert_iso2.cpp`,
  `convert_apphand.cpp`; links `cbv2g::iso2` + `cbv2g::exi_codec`. Staged into
  `build/dist` by `ninja install`.
- `tests/iso15118_conformance_tests/harness/v2g.py` — `SdpClient`,
  `V2gtpConnection`, `Iso2Session`.
- `tests/iso15118_conformance_tests/harness/exi.py` — Python wrapper that spawns
  and talks to `exi_codec_bridge`.
- `tests/iso15118_conformance_tests/harness/test_ev.py` — new async primitives
  and the `good_case` phase extension.
- `tests/iso15118_conformance_tests/conftest.py` — `exi_codec` fixture +
  environment gate; hand the codec to `conformance_ev`.
- New test module(s) for the -4 SECC message TCs (e.g.
  `test_secc_dc_v2g_session.py`), plus wiring the previously-NOT-IMPLEMENTED DC
  `PLCLinkStatus` TCs that were deferred "with the -4 work" (README §8.3.5).

---

## 9. Risks

1. **L2 forwarding of IPv6 across the TAP pair (highest risk to de-risk first).**
   The design assumes `cb_tandem_sim`'s `plc_modem` forwards non-SLAC Ethernet
   frames (IPv6 `0x86DD`: NDP, SDP multicast, TCP) transparently between `cb_plc`
   and `cb_plc_ev`. The source says it does ("Everything else is forwarded
   transparently"; only `CM_SET_KEY`/vendor MMEs/SLAC are intercepted, gated on
   EtherType `0x88E1`). **Must be verified early** with a trivial IPv6 ping /
   UDP echo across the taps before building the layer. Sub-risks: the taps must
   be up with IPv6 link-local addresses; NDP must resolve across the bridge for
   link-local TCP; MTU. If forwarding turns out to be SLAC-only, `cb_tandem_sim`
   needs a (small) change to bridge all frames — flag to the sim owner.

2. **SECC SDP server actually listening on the SUT interface.** The conformance
   config points `iso15118_charger` `device` at `EVSE_IFACE` (`cb_plc`). Confirm
   both `Evse15118D20` and `EvseV2G` start their SDP server on that device in the
   TLS-off config and that it is enabled by default (no extra config knob).

3. **HIL parity.** On the real ChargeBridge rig the two ends are separate hosts
   with real PLC modems; IPv6/SDP/TCP flow over the real powerline. The
   `IPV6_MULTICAST_IF` + scope-id approach and plain sockets should behave
   identically, but link-local addressing and interface indices differ per host —
   keep interface names env-overridable (as the suite already does).

4. **cbexigen `{}` value-init gotcha** (section 2.3). If the bridge forgets to
   zero-init the exiDocument, encodes silently produce the wrong body element.
   Mitigate with a hard rule in the bridge (always `doc{}`), and a bridge
   self-test that encode->decode roundtrips each supported message at startup.

5. **Serial execution / port contention.** V2G adds a TCP connection but the
   suite already runs strictly serially (one `xdist_group`, owns the global
   TAPs). The bridge subprocess is session-scoped and stateless per request, so
   no added concurrency risk.

6. **Bridge staging / capabilities.** The bridge binary must be staged to
   `build/dist` and found via `--everest-prefix`; unlike `EvseSlac` it needs no
   file capabilities (no raw socket), so it is not subject to the PDEATHSIG /
   leftover-process pitfall documented for `EvseSlac`.

7. **Growth discipline.** Each new message group is a hand-written mapping; a
   mistake yields a mis-encoded field that a naive test might not catch. Mitigate
   by cribbing from `libiso15118`'s `convert()` and by roundtripping every
   message (encode in the bridge, decode, compare) in a codec self-test — the
   analogue of the existing `test_codec_selftest.py` for SLAC.
</content>
</invoke>
