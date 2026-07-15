# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
pytest configuration for the ISO 15118-5 SLAC conformance suite.

This suite drives a full EVerest DC-charger SUT (config-test-conformance-dc.yaml)
via everest-testing, controls the EV control pilot through the ev_bsp module
(via the ProbeModule) and exchanges raw SLAC HomePlug frames on the cb_plc_ev
TAP device. It deliberately does NOT use EvManager, so malformed/mis-sequenced
packets can be produced for negative test cases.

The companion background tool ``cb_tandem_sim`` must be running (it provides the
cb_plc / cb_plc_ev TAP devices, the virtual PLC modem and the HW side of the
board-support MQTT APIs). Tests are skipped with an instructive message if the
environment is not present.
"""

import inspect
import json
import logging
import os
import platform
import re
import socket
import subprocess
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import pytest
import pytest_asyncio

# everest-testing fixtures (everest_core, test_controller, everest_config_strategies, ...)
from everest.testing.core_utils.common import Requirement
from everest.testing.core_utils.fixtures import *  # noqa: F401,F403
from everest.testing.core_utils.everest_core import EverestCore
from everest.testing.core_utils.probe_module import ProbeModule
from everest.testing.core_utils._configuration.everest_configuration_strategies.everest_configuration_strategy import \
    EverestConfigAdjustmentStrategy
import everest.testing.core_utils._configuration.everest_configuration_strategies.mqtt_configuration_strategy \
    as mqtt_configuration_strategy

from harness import pics as harness_pics
from harness.plc_link import PlcLink
from harness.test_ev import ConformanceTestEv
from harness.exi import ExiCodec, resolve_bridge_binary

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# --fast: deselect the long-running TCs for quick iteration
# ---------------------------------------------------------------------------
# A handful of TCs deliberately wait out the ~60 s V2G_SECC_Sequence_Timeout (or
# the ~75 s MeteringReceipt no-answer timeout) to observe the SUT closing the
# TCP connection. They are correct but slow. `--fast` (or -m "not slow")
# deselects them so a dev run only executes the quick TCs. Detection is by
# source inspection (no per-file marker upkeep): a test whose body references
# V2G_SEQUENCE_TIMEOUT_S or a >=70 s wait is auto-tagged `slow`.
_SLOW_TOKENS = ("V2G_SEQUENCE_TIMEOUT_S", "timeout_s=75", "timeout_s=70")


def pytest_addoption(parser):
    try:
        parser.addoption("--fast", action="store_true", default=False,
                         help="Skip the slow V2G-sequence-timeout TCs (quick dev run).")
    except ValueError:
        # Option already registered (e.g. by a parent conftest) -- ignore.
        pass


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "slow: TC that waits out a long V2G timeout (deselected by --fast).")
    config.addinivalue_line(
        "markers",
        "requires_pics(key, needed, annex_b): ISO 15118-5 Annex B selection "
        "gate; N/A variants skip at collection time (no EVerest boot).")


def pytest_collection_modifyitems(config, items):
    # Auto-tag slow TCs so `-m "not slow"` works too, and deselect them under --fast.
    slow_items = []
    for item in items:
        func = getattr(item, "function", None)
        if func is None:
            continue
        try:
            src = inspect.getsource(func)
        except (OSError, TypeError):
            continue
        if any(tok in src for tok in _SLOW_TOKENS):
            item.add_marker(pytest.mark.slow)
            slow_items.append(item)
    if config.getoption("--fast") and slow_items:
        remaining = [it for it in items if it not in slow_items]
        config.hook.pytest_deselected(items=slow_items)
        items[:] = remaining
        logger.info("--fast: deselected %d slow (long-timeout) TCs", len(slow_items))

    # Collection-time Annex B deselection: a TC marked
    # @pics.requires_pics(key, needed) skips BEFORE fixture setup for every
    # SLAC variant whose declared PICS/PIXIT record does not match — the
    # ~20 s EVerest boot never runs just to reach an N/A skip. The in-body
    # skip_unless_pics call stays as the authoritative runtime gate, and the
    # report generator reconstructs the TC id from the nodeid for these
    # never-run items (derive_tc_id_from_nodeid).
    for item in items:
        callspec = getattr(item, "callspec", None)
        variant = callspec.params.get("stack_variant") if callspec else None
        if variant is None or getattr(variant, "family", None) != "slac":
            continue
        for marker in item.iter_markers("requires_pics"):
            key, needed = marker.args[0], marker.args[1]
            actual = harness_pics.pics_for(variant.slac_impl).get(key)
            if actual != needed:
                annex_b = marker.args[2] if len(marker.args) > 2 else ""
                expr = f" [Annex B: {annex_b}]" if annex_b else ""
                item.add_marker(pytest.mark.skip(reason=(
                    f"NOT APPLICABLE: requires {key}={needed!r} "
                    f"(SUT variant {variant.slac_impl}: {actual!r}){expr}")))
                break

# The suite runs against two SUT configs, selected per test MODULE via a
# pytest.mark.everest_core_config(...) marker (everest-testing's core_config
# fixture honours the closest marker, so each TC file picks its own): the DC
# charger for the CMN/DC test cases and the AC charger for the AC-specific TCs
# (TC_SECC_AC_VTB_*). Both are reported in sut_info.json.
CONFORMANCE_CONFIG = "config-test-conformance-dc.yaml"
AC_CONFORMANCE_CONFIG = "config-test-conformance-ac.yaml"
CONFORMANCE_CONFIGS = [CONFORMANCE_CONFIG, AC_CONFORMANCE_CONFIG]
# ISO HLC (iso15118_charger) stacks the ISO 15118-4 (-2 message-level) TCs are
# exercised against (see IsoImplementationStrategy). These are the report
# column ids for the "v2g" test family.
ISO_STACKS = ["d20", "v2g"]
# SLAC module implementations the ISO 15118-5 (SLAC) TCs are exercised against
# (see SlacImplementationStrategy). Report column ids for the "slac" family.
SLAC_IMPLS = ["EvseSlac", "EvseSlacNeo"]
# Interface names are overridable so the suite can run against a differently
# named virtual wire (e.g. when the default names are taken by a real
# ChargeBridge rig on the same machine) or against real HIL interfaces.
EV_IFACE = os.environ.get("SLAC_CONFORMANCE_EV_IFACE", "cb_plc_ev")
EVSE_IFACE = os.environ.get("SLAC_CONFORMANCE_EVSE_IFACE", "cb_plc")

# Probe module connections shared by every SLAC test.
PROBE_CONNECTIONS = {
    "ev_bsp": [Requirement("ev_bsp", "main")],
    "slac": [Requirement("slac", "main")],
    "evse_manager": [Requirement("connector_1", "evse")],
}


# ---------------------------------------------------------------------------
# MQTT external-prefix neutralization
# ---------------------------------------------------------------------------
# everest-testing appends EverestMqttConfigurationAdjustmentStrategy LAST in
# EverestCore._write_temporary_config, forcing mqtt_external_prefix to
# "external_<uuid>". The cb_tandem_sim tool listens on the *unprefixed*
# everest_api/... topics, so we force the external prefix back to "" while
# keeping the internal everest_<uuid> prefix isolation intact.
@pytest.fixture(autouse=True)
def _neutralize_external_mqtt_prefix(monkeypatch):
    cls = mqtt_configuration_strategy.EverestMqttConfigurationAdjustmentStrategy
    original_adjust = cls.adjust_everest_configuration

    def patched(self, config):
        adjusted = original_adjust(self, config)
        adjusted.setdefault("settings", {})["mqtt_external_prefix"] = ""
        return adjusted

    monkeypatch.setattr(cls, "adjust_everest_configuration", patched)


# ---------------------------------------------------------------------------
# Robust EVerest shutdown
# ---------------------------------------------------------------------------
# EVerest modules rely on PR_SET_PDEATHSIG(SIGTERM) to die with the manager
# (everest-framework system_unix.cpp). Linux clears the parent-death signal
# when exec'ing a file-capability binary -- which EvseSlac is in this suite
# (setcap cap_net_raw for the raw HomePlug socket). A module in a state
# without pending FSM timeouts (e.g. SLAC MATCHED) then outlives the manager,
# keeps the manager's stderr pipe open and EverestCore.stop() blocks forever
# in log_reader_thread.join(). Make stop() bounded and reap such leftovers.
def _kill_leftover_module_processes(prefix):
    # Match on the resolved prefix: the suite may be invoked with a relative
    # --everest-prefix while module cmdlines carry the absolute path.
    prefix_resolved = str(Path(prefix).resolve())
    killed = []
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            cmdline = (proc / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        args = [a.decode(errors="ignore") for a in cmdline if a]
        if "--module" in args and any(a == prefix_resolved for a in args):
            try:
                os.kill(int(proc.name), 9)
                killed.append((proc.name, " ".join(args[:1])))
            except (OSError, ValueError):
                pass
    for pid, name in killed:
        logger.warning("killed leftover EVerest module process %s (%s) -- "
                       "it survived manager shutdown (PDEATHSIG cleared by "
                       "file capabilities)", pid, name)


@pytest.fixture(autouse=True)
def _bounded_everest_stop(monkeypatch):
    def patched_stop(self):
        logging.debug("CONTROLLER stop() function called... (bounded)")
        if self.process:
            self.process.send_signal(2)  # SIGINT
            try:
                self.process.wait(timeout=15)
            except Exception:
                logger.warning("manager did not exit on SIGINT, killing it")
                self.process.kill()
                self.process.wait()
        _kill_leftover_module_processes(self.prefix_path)
        if self.log_reader_thread:
            self.log_reader_thread.join(timeout=10)
            if self.log_reader_thread.is_alive():
                logger.warning("EVerest log reader thread stuck; leaving it "
                               "behind (pipe held open by a foreign process)")

    monkeypatch.setattr(EverestCore, "stop", patched_stop)


# ---------------------------------------------------------------------------
# Environment gate (raw PLC wire + CAP_NET_RAW)
# ---------------------------------------------------------------------------
def _raw_net_hint() -> str:
    return ("The suite needs CAP_NET_RAW to open an AF_PACKET socket on "
            f"{EV_IFACE}. Run pytest as root, or grant the interpreter the "
            "capability once, e.g.:\n"
            "  sudo setcap cap_net_raw+eip \"$(readlink -f \"$(which python3)\")\"")


@pytest.fixture(scope="session")
def slac_environment():
    """Skip the whole suite unless the virtual PLC wire and CAP_NET_RAW exist."""
    missing = [i for i in (EVSE_IFACE, EV_IFACE)
               if not Path(f"/sys/class/net/{i}").exists()]
    if missing:
        pytest.skip(
            f"SLAC conformance suite requires TAP devices {missing} in "
            f"/sys/class/net. Start the cb_tandem_sim background tool first.")

    try:
        s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW,
                          socket.htons(0x88E1))
        try:
            s.bind((EV_IFACE, 0x88E1))
        finally:
            s.close()
    except PermissionError:
        pytest.skip(f"SLAC conformance suite: {_raw_net_hint()}")
    except OSError as exc:
        pytest.skip(f"Cannot open AF_PACKET socket on {EV_IFACE}: {exc}")

    return True


# ---------------------------------------------------------------------------
# EXI codec bridge (ISO 15118-4 V2G message layer)
# ---------------------------------------------------------------------------
# A session-scoped exi_codec_bridge subprocess (applications/exi_codec_bridge):
# the SAME cbexigen codec the SUT stacks use, so EXI bytes are byte-identical.
# The ISO 15118-4 tests use this to build/parse SupportedAppProtocol and
# SessionSetup messages. Missing binary => fixture yields None and the -4 tests
# runtime-skip with an instructive message (they must not fail the SLAC suite).
@pytest.fixture(scope="session")
def exi_codec(request):
    everest_prefix = request.config.getoption("--everest-prefix")
    binary = resolve_bridge_binary(everest_prefix)
    if binary is None:
        logger.warning(
            "exi_codec_bridge binary not found (build target exi_codec_bridge "
            "or set EXI_CODEC_BRIDGE); ISO 15118-4 V2G tests will skip.")
        yield None
        return
    codec = ExiCodec(binary)
    try:
        yield codec
    finally:
        codec.close()


# ---------------------------------------------------------------------------
# Dual ISO implementation parametrization (SECC HLC module swap)
# ---------------------------------------------------------------------------
class IsoImplementationStrategy(EverestConfigAdjustmentStrategy):
    """Swap the iso15118_charger module between the new libiso15118 SECC
    (Evse15118D20, "d20") and the legacy EvseV2G SECC ("v2g"). Only the HLC
    module differs; the SLAC integration under test is identical for both."""

    def __init__(self, implementation: str):
        assert implementation in ("d20", "v2g")
        self.implementation = implementation

    def adjust_everest_configuration(self, everest_config: dict) -> dict:
        cfg = deepcopy(everest_config)
        module = cfg["active_modules"]["iso15118_charger"]
        security = {"security": [{"module_id": "evse_security",
                                  "implementation_id": "main"}]}
        # DIN SPEC 70121 is DC-only; never offer it on an AC SUT config
        # (config-test-conformance-ac.yaml). ISO 15118-2 covers AC and DC.
        connector_cfg = cfg["active_modules"]["connector_1"]["config_module"]
        is_ac = connector_cfg.get("charge_mode") == "AC"
        # PnC configs enable the Contract payment option; ISO 15118-2 PnC requires
        # TLS (EvseV2G only offers Contract over a TLS connection). The TLS knobs
        # differ per stack: EvseV2G uses tls_security; Evse15118D20 uses
        # tls_negotiation_strategy (+ enforce_tls_1_3=False for the -2 TLS 1.2
        # cipher). eIM configs keep TLS off (plain TCP).
        pnc = bool(connector_cfg.get("payment_enable_contract", False))
        if self.implementation == "d20":
            module["module"] = "Evse15118D20"
            module["config_module"] = {
                "device": EVSE_IFACE,
                "tls_negotiation_strategy": "ENFORCE_TLS" if pnc else "ENFORCE_NO_TLS",
                "enforce_tls_1_3": False,
                "supported_DIN70121": not is_ac,
                "supported_ISO15118_2": True,
            }
        else:  # v2g
            module["module"] = "EvseV2G"
            module["config_module"] = {
                "device": EVSE_IFACE,
                "tls_security": "allow" if pnc else "prohibit",
                "verify_contract_cert_chain": pnc,
                "supported_DIN70121": False,
            }
        module["connections"] = security
        return cfg


class SlacImplementationStrategy(EverestConfigAdjustmentStrategy):
    """Swap the ``slac`` module implementation and point it at the (possibly
    env-overridden) EVSE-side PLC device.

    Both implementations expose the same ``slac``/``main`` interface. EvseSlacNeo
    has a superset config, so the base config (tuned for EvseSlac) is reconciled
    for it: ``slac_init_timeout_ms`` is an EvseSlac-only key and is dropped.
    The set-key CNF success mode is left at each module's default -- the
    cb_tandem_sim virtual modem now reports the Qualcomm modem-compat success
    (result 0x01), which EvseSlacNeo's default (modem_compat_0x01) accepts and
    old EvseSlac ignores. The iso15118_charger device is set by
    IsoImplementationStrategy."""

    def __init__(self, slac_impl: str):
        assert slac_impl in ("EvseSlac", "EvseSlacNeo")
        self.slac_impl = slac_impl

    def adjust_everest_configuration(self, everest_config: dict) -> dict:
        cfg = deepcopy(everest_config)
        slac = cfg["active_modules"]["slac"]
        slac["module"] = self.slac_impl
        main = slac.setdefault("config_implementation", {}).setdefault("main", {})
        main["device"] = EVSE_IFACE
        # slac_init_timeout_ms exists in BOTH modules' manifests and governs the
        # TT_EVSE_SLAC_init matching window. The base config pins it to 20000 (the
        # ISO 15118-3 compliant minimum, kept in sync with SUT_TT_EVSE_SLAC_INIT_MS
        # in harness/pics.py) so the CmSlacParm_004/005/006 timeout TCs can dwell
        # just past it. EvseSlacNeo's default is 40000, so it MUST keep the 20000
        # override too -- dropping it made Neo answer CM_SLAC_PARM.REQ inside its
        # still-open 40 s window and fail 004/005/006 that EvseSlac passes.
        if self.slac_impl == "EvseSlacNeo":
            # NOTE: no max_matching_sessions override. ISO 15118-3
            # [V2G3-M09-01] requires the EVSE to handle at least
            # C_EVSE_match_parallel = 5 matching processes in parallel
            # (Table A.1); the conformance suite must test the module's
            # SHIPPED default. If PLCLinkStatus_004 fails with the default
            # (4), that is a genuine -3 non-conformance of the default
            # configuration — fix the module default, not the test config.
            # EvseSlacNeo implements CM_AMP_MAP (ISO 15118-3 A.9.6). Enable the
            # SECC-initiated transmit-power-limitation exchange so the CmAmpMap
            # initiator TCs (002/003/004) observe the CM_AMP_MAP.REQ; the built-in
            # all-maximum-TX default map is used (no amp_map_file). EvseSlac has no
            # such config key, so this is Neo-only. The single extra CM_AMP_MAP.REQ
            # after MATCHED does not affect the other SLAC TCs' assertions.
            main["initiate_amp_map"] = True
        return cfg


class ManualTokenProviderStrategy(EverestConfigAdjustmentStrategy):
    """Swap the AC SUT's ``token_provider`` module from DummyTokenProvider
    (auto-authorizes eIM at SessionStarted = afterPlugin) to
    DummyTokenProviderManual (no auto-auth; republishes a ProvidedIdToken only
    when one is posted on its inject topic ``everest_api/token_provider/cmd/
    provide``). Lets the EIM-timing TCs drive EIM authorization at a probe-chosen
    moment (beforePlugin / duringSlac) via ConformanceTestEv.inject_eim_token().

    Applied ONLY to the timing TCs via @pytest.mark.everest_config_adaptions so
    the shared config-test-conformance-ac.yaml auto-EIM behaviour the AC
    happy-path TCs rely on is left untouched. DummyTokenProviderManual has no
    ``token``/``timeout`` config and no ``evse`` requirement, so the DummyToken
    Provider config_implementation/connections are dropped."""

    def adjust_everest_configuration(self, everest_config: dict) -> dict:
        cfg = deepcopy(everest_config)
        tp = cfg["active_modules"]["token_provider"]
        tp["module"] = "DummyTokenProviderManual"
        tp["config_implementation"] = {"main": {}}
        tp["connections"] = {}
        return cfg


class StackVariant:
    """One parametrization of the SUT for a conformance test: which SLAC module
    and which HLC (iso15118_charger) module are active, plus the test family it
    belongs to (which fixes the report column set).

    - "slac" family (ISO 15118-5 SLAC TCs): the HLC is fixed to Evse15118D20 and
      the SLAC module varies -- these TCs must not depend on the -2 implementation.
    - "v2g" family (ISO 15118-4 / -2 message-level TCs): the SLAC module is fixed
      to EvseSlacNeo and the HLC varies (Evse15118D20 vs EvseV2G)."""

    def __init__(self, family: str, slac_impl: str, iso_impl: str):
        self.family = family        # "slac" | "v2g"
        self.slac_impl = slac_impl  # "EvseSlac" | "EvseSlacNeo"
        self.iso_impl = iso_impl    # "d20" | "v2g"

    def __repr__(self):
        return "StackVariant(%s,%s,%s)" % (self.family, self.slac_impl, self.iso_impl)


# ISO 15118-5 (SLAC): fix HLC=Evse15118D20, vary the SLAC module.
_SLAC_VARIANTS = [
    StackVariant("slac", "EvseSlac", "d20"),
    StackVariant("slac", "EvseSlacNeo", "d20"),
]
# ISO 15118-4 (-2 message-level): fix SLAC=EvseSlacNeo, vary the HLC module.
_V2G_VARIANTS = [
    StackVariant("v2g", "EvseSlacNeo", "d20"),
    StackVariant("v2g", "EvseSlacNeo", "v2g"),
]


def _is_v2g_family(module_name: str) -> bool:
    """ISO 15118-4 (-2 message-level) TCs live in test_secc_iso2_*.py."""
    return "iso2" in module_name


def pytest_generate_tests(metafunc):
    """Parametrize the per-test SUT variant differently per test family.

    Only tests that boot the SUT pull in ``stack_variant`` (via the
    everest_config_strategies -> conformance_ev chain); codec self-tests do not
    and are left unparametrized."""
    if "stack_variant" not in metafunc.fixturenames:
        return
    if _is_v2g_family(metafunc.module.__name__):
        metafunc.parametrize("stack_variant", _V2G_VARIANTS, ids=ISO_STACKS)
    else:
        metafunc.parametrize("stack_variant", _SLAC_VARIANTS, ids=SLAC_IMPLS)


@pytest.fixture
def iso_stack(stack_variant):
    """The SECC HLC stack active for this parametrization ("d20"|"v2g").

    Lets a -4 TC branch on the stack, e.g. the PnC happy-path TCs xfail on d20
    (libiso15118 PnC lands in part B) while asserting a pass on EvseV2G. For the
    SLAC family the HLC is always Evse15118D20 ("d20")."""
    return stack_variant.iso_impl


@pytest.fixture
def slac_impl(stack_variant):
    """The active SLAC module for this parametrization ("EvseSlac"|"EvseSlacNeo").

    Lets a CmValidate TC apply the ISO 15118-5 PIXIT gating: EvseSlacNeo is a
    cmValidate SUT that performs real BCB-toggle validation (answers step-1 with
    result 0x01 in-progress), whereas EvseSlac has no BCB-toggle support. TCs
    whose PIXIT selection is not satisfied for a given SUT (e.g. CmValidate_010
    requires PIXIT := none_, i.e. a SUT that cannot BCB-toggle) do not apply to
    that SUT."""
    return stack_variant.slac_impl


# ---------------------------------------------------------------------------
# PnC PKI material (contract chain + V2G root for TLS)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def pki(request):
    """Resolve the MO contract PKI + V2G root used by the ISO 15118-2 PnC TCs.

    Reads from the same installed certs dir the SUT (EvseSecurity) uses
    (<everest-prefix>/etc/everest/certs), falling back to the in-tree
    build/dist copy and repo config/certs. Skips PnC tests if unavailable."""
    from harness.pki import ContractChain, resolve_certs_dir
    everest_prefix = request.config.getoption("--everest-prefix")
    certs_dir = resolve_certs_dir(everest_prefix)
    if certs_dir is None:
        pytest.skip("PnC PKI material (MO contract chain) not found under the "
                    "everest prefix certs dir")
    return ContractChain(certs_dir)


# ---------------------------------------------------------------------------
# Override everest_config_strategies to inject the ISO-implementation swap
# ---------------------------------------------------------------------------
# This shadows the fixture imported from everest.testing...fixtures. It collects
# any everest_config_adaptions marker strategies and appends the parametrized
# SLAC + HLC module swaps for the current stack_variant.
@pytest.fixture
def everest_config_strategies(request, stack_variant):
    strategies = []
    marker = request.node.get_closest_marker("everest_config_adaptions")
    if marker:
        for v in marker.args:
            assert isinstance(v, EverestConfigAdjustmentStrategy), \
                "everest_config_adaptions args must be EverestConfigAdjustmentStrategy"
            strategies.append(v)
    strategies.append(SlacImplementationStrategy(stack_variant.slac_impl))
    strategies.append(IsoImplementationStrategy(stack_variant.iso_impl))
    return strategies


# ---------------------------------------------------------------------------
# Probe module + PLC link + conformance EV
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def conformance_ev(slac_environment, test_controller, everest_core: EverestCore,
                         exi_codec):
    """Boot the SUT, attach the ProbeModule and a raw PLC link, and hand back a
    ConformanceTestEv positioned to drive SLAC (and, once matched, the ISO
    15118-4 V2G layer via the exi_codec bridge). Tests own the (global) TAP
    devices, so they run strictly serially (single xdist_group)."""
    test_controller.start()

    probe = ProbeModule(everest_core.get_runtime_session())
    link = PlcLink(EV_IFACE)
    ev = ConformanceTestEv(probe, link, exi_codec=exi_codec, ev_iface=EV_IFACE)
    ev.setup_subscriptions()

    probe.start()
    await probe.wait_to_be_ready(timeout=10)

    # Start from a clean wire.
    link.drain()

    yield ev

    try:
        ev.v2g_close()
    except Exception as exc:  # best-effort teardown
        logger.info("teardown v2g_close failed: %s", exc)
    try:
        await ev.unplug()
    except Exception as exc:  # best-effort teardown
        logger.info("teardown unplug failed: %s", exc)
    finally:
        link.close()


# ---------------------------------------------------------------------------
# Machine-readable conformance record (pytest-json-report integration)
# ---------------------------------------------------------------------------
# The HTML/PDF report generator consumes report.json + sut_info.json produced
# by the two fixtures below. Both are no-ops on a plain run (no --json-report):
# the json_metadata fixture returns a throw-away dict in that case, and
# sut_info.json is only written when --json-report is active.

# First docstring line of a conformance test: "<TC id>." e.g.
# "TC_SECC_CMN_VTB_CmSlacParm_001.". Codec self-tests have no such line and are
# intentionally left without metadata.
_TC_ID_RE = re.compile(r"^(TC_[A-Za-z0-9_]+)\.")


@pytest.fixture(autouse=True)
def _conformance_metadata(request):
    """Fill pytest-json-report per-test metadata after each conformance test.

    Populates tc_id/iso_stack/objective/measurements (and deviation_note for
    xfailed known deviations). Tolerant by design: codec self-tests (no TC id
    in the docstring) and non-json-report runs produce nothing."""
    # Resolve json_metadata BEFORE the test runs (requesting a fixture during
    # teardown is deprecated). It is always available (plugin registered) and
    # returns a throw-away dict when the user did not pass --json-report.
    try:
        metadata = request.getfixturevalue("json_metadata")
    except Exception:
        metadata = None

    yield

    if metadata is None:
        return

    doc = inspect.getdoc(request.function) or ""
    first_line = doc.strip().splitlines()[0] if doc.strip() else ""
    m = _TC_ID_RE.match(first_line)
    if not m:
        # Not a conformance test (e.g. codec self-test): no metadata.
        return

    metadata["tc_id"] = m.group(1)
    metadata["objective"] = doc

    # Test family + report column id from the parametrized stack_variant.
    callspec = getattr(request.node, "callspec", None)
    if callspec is not None:
        variant = callspec.params.get("stack_variant")
        if variant is not None:
            metadata["family"] = variant.family
            # Report column id within the family: the varying module.
            metadata["variant"] = (variant.slac_impl if variant.family == "slac"
                                    else variant.iso_impl)
            # Back-compat: the HLC stack (consumed by -4 TC branching).
            metadata["iso_stack"] = variant.iso_impl

    # Measurements collected in the harness (only present when the test
    # requested the conformance_ev fixture).
    ev = request.node.funcargs.get("conformance_ev")
    if ev is not None:
        metadata["measurements"] = list(getattr(ev, "measurements", []))

    # Known-deviation note for xfailed tests.
    xfail = request.node.get_closest_marker("xfail")
    if xfail is not None:
        reason = xfail.kwargs.get("reason") or (
            xfail.args[0] if xfail.args else "")
        if reason:
            metadata["deviation_note"] = reason


def _git(prefix, *args):
    try:
        out = subprocess.run(("git", *args), cwd=prefix,
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            return out.stdout.strip()
    except Exception:
        pass
    return None


@pytest.fixture(scope="session", autouse=True)
def _write_sut_info(request):
    """Write sut_info.json once per session next to the JSON report.

    Only active when --json-report was requested; otherwise a no-op so plain
    runs are unaffected."""
    yield

    if not getattr(request.config.option, "json_report", False):
        return

    report_file = request.config.option.json_report_file
    out_dir = Path(report_file).resolve().parent
    everest_prefix = request.config.getoption("--everest-prefix")
    prefix_abs = str(Path(everest_prefix).resolve()) if everest_prefix else None

    # git info: run against this repository (the conftest location), not the
    # (possibly relative) --everest-prefix dist dir.
    repo = str(Path(__file__).resolve().parent)
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    describe = _git(repo, "describe", "--tags", "--always", "--dirty")
    sha = _git(repo, "rev-parse", "HEAD")
    dirty = bool(describe and describe.endswith("-dirty"))

    sut_info = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "everest": {
            "git_describe": describe,
            "git_sha": sha,
            "branch": branch,
            "dirty": dirty,
        },
        "config": "%s + %s (AC TCs)" % (CONFORMANCE_CONFIG,
                                        AC_CONFORMANCE_CONFIG),
        # Two test families, each parametrized over its own module axis:
        #   slac (-5): HLC fixed to Evse15118D20, SLAC module varies
        #   v2g  (-4): SLAC fixed to EvseSlacNeo, HLC module varies
        "families_tested": {
            "slac": {
                "label": "ISO 15118-3 SLAC (-5)",
                "variants": list(SLAC_IMPLS),
                "fixed": "Evse15118D20 (HLC)",
            },
            "v2g": {
                "label": "ISO 15118-2 message layer (-4)",
                "variants": list(ISO_STACKS),
                "fixed": "EvseSlacNeo (SLAC)",
            },
        },
        "environment": {
            "mode": "SIL (cb_tandem_sim)",
            "hostname": socket.gethostname(),
            "kernel": platform.release(),
            "taps": {"evse": EVSE_IFACE, "ev": EV_IFACE},
            "mqtt": "%s:%s" % (
                os.environ.get("MQTT_SERVER_ADDRESS", "127.0.0.1"),
                os.environ.get("MQTT_SERVER_PORT", "1883")),
            "everest_prefix": prefix_abs,
        },
        "suite": {"pytest_args_hint": None},
    }

    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "sut_info.json").write_text(
            json.dumps(sut_info, indent=2) + "\n")
    except OSError as exc:
        logger.warning("could not write sut_info.json: %s", exc)
