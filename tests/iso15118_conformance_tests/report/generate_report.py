#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate an HTML/PDF conformance report for the ISO 15118-5 SLAC suite.

Reads the pytest-json-report output (``report.json``) and the optional SUT
identification file (``sut_info.json``) from a report directory and renders a
test-lab style conformance document (HTML, and by default PDF too).

Usage::

    generate_report.py --report-dir <dir> [--html-only] [--out-name conformance-report]

The input files are produced by::

    pytest --json-report --json-report-file <dir>/report.json

and (by the suite's conftest/run.sh) ``<dir>/sut_info.json``.

Dependencies: jinja2 (required) and weasyprint (only for PDF; imported lazily,
a missing/broken weasyprint downgrades to HTML-only with an actionable hint but
still exits 0).
"""
from __future__ import annotations

import argparse
import base64
import datetime as _dt
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import jinja2
except ImportError:  # pragma: no cover - jinja2 is a hard dependency
    sys.stderr.write(
        "ERROR: jinja2 is required but not importable. Install it into the "
        "EVerest build venv (build/venv):\n"
        "       build/venv/bin/pip install jinja2\n"
    )
    raise

GENERATOR_NAME = "iso15118_conformance report generator"

# EVerest logo shown on the report title page. Relative to the repo root
# (this file lives at tests/iso15118_conformance_tests/report/).
_LOGO_PATH = Path(__file__).resolve().parents[3] / "docs" / "images" / "everest_horizontal-color.svg"


def _logo_data_uri() -> str:
    """Return the EVerest logo as a self-contained base64 data URI.

    Embedding keeps both the standalone HTML and the weasyprint PDF fully
    self-contained (no external file reference). Returns "" if the logo cannot
    be read, so report generation never fails over a missing asset.
    """
    try:
        raw = _LOGO_PATH.read_bytes()
    except OSError:
        return ""
    encoded = base64.b64encode(raw).decode("ascii")
    return "data:image/svg+xml;base64,%s" % encoded

# --- verdict semantics -----------------------------------------------------
# Conformance semantics: never hide a red. A "known deviation" (xfail) is a
# real non-conformance and is reported as FAIL with an explanatory note.
VERDICT_PASS = "PASS"
VERDICT_FAIL = "FAIL"
VERDICT_NOT_RUN = "NOT RUN"
# A precondition that could not be established (the ATS's `inconc` verdict,
# raised as PreconditionInconclusive with an "INCONCLUSIVE (" message):
# neither conformant nor non-conformant — counted like NOT RUN, never green.
VERDICT_INCONCLUSIVE = "INCONCLUSIVE"


@dataclass
class Verdict:
    code: str  # PASS / FAIL / NOT RUN
    css_class: str  # verdict-pass / verdict-fail / verdict-notrun
    note: str = ""  # e.g. "known deviation", "unexpected pass"


def verdict_for_outcome(outcome: str) -> Verdict:
    """Map a pytest-json-report outcome to a conformance verdict.

    passed   -> PASS
    failed   -> FAIL
    error    -> FAIL
    skipped  -> NOT RUN
    xfailed  -> FAIL, annotated "known deviation" (do NOT hide the red)
    xpassed  -> PASS, annotated "unexpected pass"
    """
    mapping = {
        "passed": Verdict(VERDICT_PASS, "verdict-pass"),
        "failed": Verdict(VERDICT_FAIL, "verdict-fail"),
        "error": Verdict(VERDICT_FAIL, "verdict-fail"),
        "skipped": Verdict(VERDICT_NOT_RUN, "verdict-notrun"),
        "xfailed": Verdict(VERDICT_FAIL, "verdict-fail", "known deviation"),
        "xpassed": Verdict(VERDICT_PASS, "verdict-pass", "unexpected pass"),
    }
    return mapping.get(
        outcome,
        Verdict(VERDICT_FAIL, "verdict-fail", "unknown outcome: %s" % outcome),
    )


# --- TC grouping / ordering ------------------------------------------------
GROUP_ORDER = [
    # ISO 15118-5 SLAC groups
    "CmSlacParm",
    "AttenuationCharacterization",
    "CmValidate",
    "CmSlacMatch",
    "PLCLinkStatus",
    "CmAmpMap",
    # ISO 15118-4 (-2 message-level) groups, in message-sequence order
    "SupportedAppProtocol",
    "SessionSetup",
    "ServiceDiscovery",
    "ServiceDetail",
    "PaymentServiceSelection",
    "PaymentDetails",
    "Authorization",
    "ChargeParameterDiscovery",
    "CableCheck",
    "PreCharge",
    "PowerDelivery",
    "CurrentDemand",
    "ChargingStatus",
    "MeteringReceipt",
    "WeldingDetection",
    "SessionStop",
    # ISO 15118-4 transport layer, in document order: section 8 (V2GTP
    # framing over TCP, then over UDP/SDP), section 9 (SDP semantics).
    "V2GTPSessionSetup",
    "V2GTPSDP",
    "SDP",
]

# TC_SECC_CMN_VTB_<Group>_<NNN>
_TC_RE = re.compile(r"^TC_[A-Z]+_[A-Z]+_[A-Z]+_(?P<group>.+?)_(?P<num>\d+)$")

# --- test families (report column sets) ------------------------------------
# The suite runs two families, each parametrized over its own module axis:
#   slac (-5): HLC fixed to Evse15118D20; the SLAC module varies.
#   v2g  (-4): SLAC fixed to EvseSlacNeo; the HLC (iso15118_charger) varies.
FAMILY_ORDER = ["slac", "v2g"]
FAMILY_LABELS = {
    "slac": "ISO 15118-3 SLAC (-5) — HLC: Evse15118D20",
    "v2g": "ISO 15118-2 message layer (-4) — SLAC: EvseSlacNeo",
}
FAMILY_VARIANTS = {
    "slac": ["EvseSlac", "EvseSlacNeo"],
    "v2g": ["d20", "v2g"],
}
VARIANT_LABELS = {
    "EvseSlac": "EvseSlac",
    "EvseSlacNeo": "EvseSlacNeo",
    "d20": "Evse15118D20",
    "v2g": "EvseV2G",
    # HW mode: a single black-box DUT column per family.
    "dut": "DUT",
}


def _family_variants(sut_info: dict | None) -> dict[str, list[str]]:
    """Effective per-family variant columns.

    Prefers ``sut_info["families_tested"][fam]["variants"]`` (written by the
    conftest -- HW mode declares a single "dut" column) and falls back to the
    hard-coded SIL FAMILY_VARIANTS for any family the sut_info does not cover.
    SIL sut_info declares exactly the historical columns, so SIL output is
    unchanged."""
    variants = dict(FAMILY_VARIANTS)
    fams = (sut_info or {}).get("families_tested") or {}
    for fam, spec in fams.items():
        cols = (spec or {}).get("variants")
        if isinstance(cols, list) and cols:
            variants[fam] = list(cols)
    return variants


def _family_labels(sut_info: dict | None) -> dict[str, str]:
    """Effective per-family section labels.

    Prefers ``sut_info["families_tested"][fam]["label"]`` — HW mode writes
    labels WITHOUT module claims (a black-box DUT's SLAC/HLC modules are
    unknowable), SIL writes the historical module-annotated labels. Falls
    back to the hard-coded SIL FAMILY_LABELS for old sut_info files."""
    labels = dict(FAMILY_LABELS)
    fams = (sut_info or {}).get("families_tested") or {}
    for fam, spec in fams.items():
        label = (spec or {}).get("label")
        if not (isinstance(label, str) and label.strip()):
            continue
        label = label.strip()
        hw = (spec or {}).get("variants") == ["dut"]
        # Old SIL sut_info files wrote the bare label without the module
        # annotation; keep the (annotated) hard-coded label for those so
        # regenerated SIL reports do not lose information. HW always wins.
        if hw or not labels.get(fam, "").startswith(label):
            labels[fam] = label
    return labels
# Groups belonging to the SLAC (-5) family; anything else is a -2 message TC.
# Used only as a fallback when a test carries no explicit family metadata.
_SLAC_GROUPS = {
    "CmSlacParm", "AttenuationCharacterization", "CmValidate",
    "CmSlacMatch", "PLCLinkStatus", "CmAmpMap",
}

LONGREPR_MAX_LINES = 40

# Flat-lowercase group name -> canonical spelling, for reconstructing TC ids
# from test-function names (e.g. plc_link_status -> PLCLinkStatus).
# All known TC groups (both families): a v2g-family TC can also be skipped
# before its metadata fixture runs (e.g. the PIXIT-gated
# ChargeParameterDiscovery_014), so its id must be reconstructable too.
_GROUPS_BY_FLAT = {g.lower(): g for g in set(GROUP_ORDER) | _SLAC_GROUPS}

_NODEID_TC_RE = re.compile(
    r"^test_tc_([a-z0-9]+)_([a-z0-9]+)_([a-z0-9]+)_(.+)_(\d+)$")


def derive_tc_id_from_nodeid(nodeid: str) -> str:
    """Reconstruct the TC id from the canonical test-function name.

    Fallback for tests skipped at COLLECTION time (per-variant Annex B
    deselection): the report-metadata fixture never ran for them, so the
    json-report entry has no tc_id — but the function name is the exact
    snake-case of the TC id (test_tc_secc_dc_vtb_plc_link_status_003 ->
    TC_SECC_DC_VTB_PLCLinkStatus_003). Returns "" when the name does not
    follow the pattern (codec self-tests etc.)."""
    name = nodeid.rsplit("::", 1)[-1].split("[", 1)[0]
    m = _NODEID_TC_RE.match(name)
    if not m:
        return ""
    group = _GROUPS_BY_FLAT.get(m.group(4).replace("_", ""))
    if not group:
        return ""
    return (f"TC_{m.group(1).upper()}_{m.group(2).upper()}_"
            f"{m.group(3).upper()}_{group}_{m.group(5)}")


def parse_tc_id(tc_id: str) -> tuple[str, int]:
    """Return (group, number) derived from a tc_id string."""
    m = _TC_RE.match(tc_id)
    if not m:
        return ("Other", 0)
    try:
        num = int(m.group("num"))
    except ValueError:
        num = 0
    return (m.group("group"), num)


def group_sort_key(group: str) -> tuple[int, str]:
    try:
        return (GROUP_ORDER.index(group), group)
    except ValueError:
        return (len(GROUP_ORDER), group)


# The -4/-5 documents list a procedure's TCs in applicability-class blocks:
# common (CMN) first, then AC-specific, then DC-specific.
_SCOPE_ORDER = {"CMN": 0, "AC": 1, "DC": 2}
_SCOPE_RE = re.compile(r"^TC_[A-Z0-9]+_(?P<scope>[A-Z]+)_")


def scope_sort_key(tc_id: str) -> int:
    m = _SCOPE_RE.match(tc_id)
    return _SCOPE_ORDER.get(m.group("scope") if m else "", 3)


# --- data shaping ----------------------------------------------------------
@dataclass
class StackResult:
    stack: str
    stack_label: str
    outcome: str
    verdict: Verdict
    duration_s: float
    measurements: list[dict[str, Any]] = field(default_factory=list)
    deviation_note: str = ""
    failure_reason: str = ""  # full crash message, never truncated
    failure_location: str = ""  # path:lineno
    longrepr_excerpt: str = ""  # truncated
    longrepr_truncated: bool = False
    # HW mode: the operator's capability declaration marked this TC N/A but
    # it was force-run anyway; holds the failing rule's ATS citation.
    declared_na: str = ""


@dataclass
class TestCase:
    tc_id: str
    group: str
    number: int
    objective: str
    family: str = "slac"
    # keyed by variant id (family-specific: EvseSlac/EvseSlacNeo or d20/v2g)
    stacks: dict[str, StackResult] = field(default_factory=dict)

    @property
    def sort_key(self) -> tuple[tuple[int, str], int, int, str]:
        return (group_sort_key(self.group), scope_sort_key(self.tc_id),
                self.number, self.tc_id)

    def verdict_for(self, stack: str) -> Verdict | None:
        r = self.stacks.get(stack)
        return r.verdict if r else None


def _phase_total_duration(test: dict[str, Any]) -> float:
    total = 0.0
    for phase in ("setup", "call", "teardown"):
        p = test.get(phase)
        if isinstance(p, dict):
            total += float(p.get("duration", 0.0) or 0.0)
    return total


def _primary_phase(test: dict[str, Any]) -> dict[str, Any] | None:
    """Return the phase dict most relevant to a failure/diagnostic.

    Prefers the ``call`` phase, then ``teardown``, then ``setup`` -- picking
    the first that actually carries a crash or a non-passing outcome.
    """
    phases = [(name, test.get(name)) for name in ("call", "teardown", "setup")]
    # First: any phase carrying explicit crash info (call preferred).
    for _name, p in phases:
        if isinstance(p, dict) and p.get("crash"):
            return p
    # Otherwise: first non-passing phase with a longrepr.
    for _name, p in phases:
        if isinstance(p, dict) and p.get("outcome") != "passed" and p.get("longrepr"):
            return p
    # Fallback: the call phase if present.
    call = test.get("call")
    return call if isinstance(call, dict) else None


def _extract_failure(test: dict[str, Any]) -> tuple[str, str, str, bool]:
    """Return (failure_reason, failure_location, longrepr_excerpt, truncated).

    ``failure_reason`` is the full crash message (never truncated); it carries
    the diagnostic payload of our asserts. ``longrepr_excerpt`` is the raw
    representation truncated to LONGREPR_MAX_LINES lines as secondary detail.
    """
    phase = _primary_phase(test)
    reason = ""
    location = ""
    excerpt = ""
    truncated = False
    if phase:
        crash = phase.get("crash")
        if isinstance(crash, dict):
            reason = str(crash.get("message", "") or "")
            path = crash.get("path")
            lineno = crash.get("lineno")
            if path:
                location = str(path)
                if lineno is not None:
                    location += ":%s" % lineno
        longrepr = phase.get("longrepr")
        if longrepr:
            lines = str(longrepr).splitlines()
            if len(lines) > LONGREPR_MAX_LINES:
                excerpt = "\n".join(lines[:LONGREPR_MAX_LINES])
                truncated = True
            else:
                excerpt = "\n".join(lines)
    return reason, location, excerpt, truncated


def _family_variant_of(test: dict[str, Any], meta: dict[str, Any],
                       family_variants: dict[str, list[str]]) -> tuple[str, str]:
    """Return (family, variant) for a test.

    Prefers the explicit family/variant metadata written by the conftest. Falls
    back (for reports predating that metadata) to inferring the family from the
    TC group and the variant from iso_stack / the nodeid parametrization id.
    A variant that is not one of the family's known columns is returned as "?"
    (treated as a stack-independent result applying to every column)."""
    family = meta.get("family")
    variant = meta.get("variant")
    if family and variant:
        return str(family), str(variant)

    # --- fallback ---------------------------------------------------------
    tc_id = meta.get("tc_id", "") or ""
    group, _ = parse_tc_id(tc_id) if tc_id else ("Other", 0)
    fam = str(family) if family else ("slac" if group in _SLAC_GROUPS else "v2g")

    var = variant or meta.get("iso_stack")
    if not var:
        m = re.search(r"\[([^\]]+)\]", test.get("nodeid", ""))
        if m:
            token = m.group(1)
            for cand in family_variants.get(fam, []):
                if cand in token:
                    var = cand
                    break
    return fam, str(var) if var else "?"


def shape_data(report: dict[str, Any],
               family_variants: dict[str, list[str]] | None = None,
               family_labels: dict[str, str] | None = None) -> dict[str, Any]:
    """Transform a raw pytest-json-report dict into template context.

    Test cases are split into two families (slac / v2g), each rendered with its
    own set of variant columns. ``family_variants`` (from the sut_info, see
    _family_variants) selects those columns per family; it defaults to the SIL
    FAMILY_VARIANTS. ``family_labels`` (see _family_labels) selects the section
    labels — HW mode labels carry no module claims."""
    fam_variants = dict(FAMILY_VARIANTS) if family_variants is None \
        else family_variants
    fam_labels = dict(FAMILY_LABELS) if family_labels is None \
        else family_labels
    tests = report.get("tests", []) or []

    test_cases: dict[str, TestCase] = {}
    codec_tests: list[dict[str, Any]] = []
    # variants actually observed, per family (preserves discovery order)
    variants_seen: dict[str, list[str]] = {}

    for test in tests:
        meta = test.get("metadata") or {}
        tc_id = meta.get("tc_id")
        if not tc_id:
            # Collection-time N/A skips never ran the metadata fixture:
            # reconstruct their TC id from the test-function name so the TC
            # still appears as a per-TC N/A row.
            tc_id = derive_tc_id_from_nodeid(test.get("nodeid", ""))
        if not tc_id:
            # Codec self-tests (and anything without conformance metadata) are
            # summarised, not given per-TC pages.
            codec_tests.append(test)
            continue

        group, number = parse_tc_id(tc_id)
        family, variant = _family_variant_of(test, meta, fam_variants)
        tc = test_cases.get(tc_id)
        if tc is None:
            tc = TestCase(
                tc_id=tc_id,
                group=group,
                number=number,
                objective=str(meta.get("objective", "") or "").strip(),
                family=family,
            )
            test_cases[tc_id] = tc
        else:
            if not tc.objective and meta.get("objective"):
                tc.objective = str(meta.get("objective")).strip()

        fam_seen = variants_seen.setdefault(family, [])
        # A variant not among the family's known columns (e.g. an unparametrized
        # skip, "?") is stack-independent: apply it to every column of the family.
        known = fam_variants.get(family, [])
        if variant in known:
            targets = [variant]
        else:
            targets = list(known) if known else [variant]

        for target in targets:
            if target not in fam_seen:
                fam_seen.append(target)

            outcome = test.get("outcome", "failed")
            reason, location, excerpt, truncated = _extract_failure(test)
            verdict = verdict_for_outcome(outcome)
            # PreconditionInconclusive surfaces as a pytest error whose
            # message starts with "INCONCLUSIVE (" — map it to the ATS's
            # inconc verdict instead of FAIL (behavior asserts keep FAIL).
            if (outcome in ("failed", "error")
                    and "INCONCLUSIVE (" in (reason or excerpt or "")):
                verdict = Verdict(VERDICT_INCONCLUSIVE, "verdict-inconc",
                                  "precondition not established")
            # Annex B / PIXIT deselections skip with a "NOT APPLICABLE"
            # message — annotate the NOT RUN verdict so the report shows the
            # TC was deselected by the ATS selection rules, not left out.
            if (outcome == "skipped"
                    and "NOT APPLICABLE" in (reason or excerpt or "")):
                verdict = Verdict(VERDICT_NOT_RUN, "verdict-notrun",
                                  "not applicable (ATS selection)")
            result = StackResult(
                stack=target,
                stack_label=VARIANT_LABELS.get(target, target),
                outcome=outcome,
                verdict=verdict,
                duration_s=_phase_total_duration(test),
                measurements=list(meta.get("measurements", []) or []),
                deviation_note=str(meta.get("deviation_note", "") or "").strip(),
                failure_reason=reason,
                failure_location=location,
                longrepr_excerpt=excerpt,
                longrepr_truncated=truncated,
                declared_na=str(meta.get("declared_na", "") or ""),
            )
            # Never overwrite a real per-variant result with a stack-independent one.
            if target not in tc.stacks or variant in known:
                tc.stacks[target] = result

    ordered_tcs = sorted(test_cases.values(), key=lambda t: t.sort_key)

    # Build the family sections in FAMILY_ORDER (only families with TCs).
    families: list[dict[str, Any]] = []
    present = [f for f in FAMILY_ORDER if f in variants_seen]
    present += [f for f in variants_seen if f not in present]
    for fam in present:
        # Family columns: known order first, then any extras observed.
        cols = [v for v in fam_variants.get(fam, []) if v in variants_seen[fam]]
        cols += [v for v in variants_seen[fam] if v not in cols]

        fam_tcs = [tc for tc in ordered_tcs if tc.family == fam]

        grouped: list[dict[str, Any]] = []
        for tc in fam_tcs:
            if not grouped or grouped[-1]["group"] != tc.group:
                grouped.append({"group": tc.group, "tcs": []})
            grouped[-1]["tcs"].append(tc)

        totals: dict[str, dict[str, int]] = {}
        for col in cols:
            counts = {VERDICT_PASS: 0, VERDICT_FAIL: 0,
                      VERDICT_NOT_RUN: 0, VERDICT_INCONCLUSIVE: 0}
            for tc in fam_tcs:
                v = tc.verdict_for(col)
                if v is not None:
                    counts[v.code] = counts.get(v.code, 0) + 1
            totals[col] = counts

        families.append({
            "key": fam,
            "label": fam_labels.get(fam, fam),
            "variants": cols,
            "variant_labels": {c: VARIANT_LABELS.get(c, c) for c in cols},
            "grouped": grouped,
            "test_cases": fam_tcs,
            "totals": totals,
        })

    # Overall verdict: PASS only if there is no FAIL anywhere.
    any_fail = any(
        (r.verdict.code == VERDICT_FAIL)
        for tc in ordered_tcs
        for r in tc.stacks.values()
    )
    overall = Verdict(
        VERDICT_FAIL if any_fail else VERDICT_PASS,
        "verdict-fail" if any_fail else "verdict-pass",
    )

    # Codec self-test summary (count + outcome only).
    codec_summary = {"total": len(codec_tests), "outcomes": {}}
    for t in codec_tests:
        oc = t.get("outcome", "failed")
        codec_summary["outcomes"][oc] = codec_summary["outcomes"].get(oc, 0) + 1
    codec_summary["all_passed"] = (
        codec_summary["total"] > 0
        and set(codec_summary["outcomes"]) <= {"passed", "xpassed"}
    )

    return {
        "families": families,
        "test_cases": ordered_tcs,
        "overall": overall,
        "codec_summary": codec_summary,
    }


def build_context(
    report: dict[str, Any], sut_info: dict[str, Any] | None
) -> dict[str, Any]:
    ctx = shape_data(report, _family_variants(sut_info),
                     _family_labels(sut_info))

    # Toolchain / report metadata for the appendix.
    env = report.get("environment") or {}
    pytest_version = ""
    # pytest-metadata (if enabled) puts package versions under "Packages".
    pkgs = env.get("Packages") if isinstance(env, dict) else None
    if isinstance(pkgs, dict):
        pytest_version = pkgs.get("pytest", "")
    if not pytest_version and isinstance(env, dict):
        pytest_version = env.get("pytest", "")

    created = report.get("created")
    report_created = ""
    if created:
        try:
            report_created = _dt.datetime.fromtimestamp(
                float(created)
            ).strftime("%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError, OSError):
            report_created = str(created)

    summary = report.get("summary") or {}

    ctx.update(
        {
            "sut_info": sut_info,
            "logo_data_uri": _logo_data_uri(),
            "generated_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "generator_name": GENERATOR_NAME,
            "pytest_version": pytest_version or "unknown",
            "report_created": report_created,
            "report_exitcode": report.get("exitcode"),
            "raw_summary": summary,
        }
    )
    return ctx


# --- rendering -------------------------------------------------------------
def render_html(ctx: dict[str, Any]) -> str:
    template_dir = Path(__file__).resolve().parent / "templates"
    css_path = template_dir / "report.css"
    css = css_path.read_text(encoding="utf-8") if css_path.exists() else ""

    jenv = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(template_dir)),
        autoescape=jinja2.select_autoescape(["html", "xml", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )

    def fmt_ms(value: Any) -> str:
        if value is None or value == "":
            return "-"
        try:
            return "%.1f" % float(value)
        except (TypeError, ValueError):
            return str(value)

    def fmt_s(value: Any) -> str:
        try:
            return "%.2f s" % float(value)
        except (TypeError, ValueError):
            return "-"

    jenv.filters["fmt_ms"] = fmt_ms
    jenv.filters["fmt_s"] = fmt_s

    template = jenv.get_template("report.html.j2")
    return template.render(inline_css=css, **ctx)


def write_pdf(html: str, out_pdf: Path, base_url: str) -> bool:
    """Render ``html`` to ``out_pdf`` via weasyprint. Return True on success.

    weasyprint is imported lazily: a missing/broken install downgrades to
    HTML-only (a warning is printed, the caller keeps exit code 0).
    """
    try:
        import weasyprint  # noqa: WPS433 (lazy import by design)
    except (ImportError, OSError) as exc:
        sys.stderr.write(
            "WARNING: could not import weasyprint (%s).\n"
            "         PDF generation skipped; the HTML report was still "
            "written.\n"
            "         Install weasyprint and its native deps into the venv:\n"
            "           build/venv/bin/pip install weasyprint\n"
            "         (weasyprint needs system libs: pango, cairo, "
            "gdk-pixbuf, harfbuzz).\n" % exc
        )
        return False
    try:
        weasyprint.HTML(string=html, base_url=base_url).write_pdf(str(out_pdf))
    except Exception as exc:  # noqa: BLE001 - report and downgrade gracefully
        sys.stderr.write(
            "WARNING: weasyprint failed to render the PDF (%s).\n"
            "         The HTML report was still written.\n" % exc
        )
        return False
    return True


def load_json(path: Path, required: bool) -> dict[str, Any] | None:
    if not path.exists():
        if required:
            sys.stderr.write("ERROR: required input not found: %s\n" % path)
            raise SystemExit(2)
        return None
    try:
        with path.open(encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        if required:
            sys.stderr.write("ERROR: could not read %s: %s\n" % (path, exc))
            raise SystemExit(2)
        sys.stderr.write("WARNING: ignoring unreadable %s: %s\n" % (path, exc))
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate the ISO 15118-5 SLAC conformance HTML/PDF report."
    )
    parser.add_argument(
        "--report-dir",
        required=True,
        help="directory containing report.json (and optional sut_info.json); "
        "output is written here",
    )
    parser.add_argument(
        "--out-name",
        default="conformance-report",
        help="base name of the output files (default: conformance-report)",
    )
    parser.add_argument(
        "--html-only",
        action="store_true",
        help="write only the HTML report, skip the PDF",
    )
    args = parser.parse_args(argv)

    report_dir = Path(args.report_dir).resolve()
    if not report_dir.is_dir():
        sys.stderr.write("ERROR: --report-dir is not a directory: %s\n" % report_dir)
        return 2

    report = load_json(report_dir / "report.json", required=True)
    sut_info = load_json(report_dir / "sut_info.json", required=False)

    ctx = build_context(report, sut_info)
    html = render_html(ctx)

    out_html = report_dir / ("%s.html" % args.out_name)
    out_html.write_text(html, encoding="utf-8")
    print("wrote HTML report: %s" % out_html)

    if not args.html_only:
        out_pdf = report_dir / ("%s.pdf" % args.out_name)
        if write_pdf(html, out_pdf, base_url=str(report_dir)):
            print("wrote PDF report:  %s" % out_pdf)

    return 0


if __name__ == "__main__":
    sys.exit(main())
