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

# --- verdict semantics -----------------------------------------------------
# Conformance semantics: never hide a red. A "known deviation" (xfail) is a
# real non-conformance and is reported as FAIL with an explanatory note.
VERDICT_PASS = "PASS"
VERDICT_FAIL = "FAIL"
VERDICT_NOT_RUN = "NOT RUN"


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
    "CmSlacParm",
    "AttenuationCharacterization",
    "CmValidate",
    "CmSlacMatch",
    "PLCLinkStatus",
    "CmAmpMap",
]

# TC_SECC_CMN_VTB_<Group>_<NNN>
_TC_RE = re.compile(r"^TC_[A-Z]+_[A-Z]+_[A-Z]+_(?P<group>.+?)_(?P<num>\d+)$")

STACK_ORDER = ["d20", "v2g"]
STACK_LABELS = {"d20": "Evse15118D20", "v2g": "EvseV2G"}

LONGREPR_MAX_LINES = 40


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


@dataclass
class TestCase:
    tc_id: str
    group: str
    number: int
    objective: str
    stacks: dict[str, StackResult] = field(default_factory=dict)

    @property
    def sort_key(self) -> tuple[tuple[int, str], int, str]:
        return (group_sort_key(self.group), self.number, self.tc_id)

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


def _stack_of(test: dict[str, Any], meta: dict[str, Any]) -> str:
    stack = meta.get("iso_stack")
    if stack:
        return str(stack)
    # Fallback: parse the parametrization id from the nodeid, e.g. "...[d20]".
    m = re.search(r"\[([^\]]+)\]", test.get("nodeid", ""))
    if m:
        token = m.group(1)
        for candidate in ("d20", "v2g"):
            if candidate in token:
                return candidate
    return "?"


def shape_data(report: dict[str, Any]) -> dict[str, Any]:
    """Transform a raw pytest-json-report dict into template context."""
    tests = report.get("tests", []) or []

    test_cases: dict[str, TestCase] = {}
    codec_tests: list[dict[str, Any]] = []
    stacks_seen: list[str] = []

    for test in tests:
        meta = test.get("metadata") or {}
        tc_id = meta.get("tc_id")
        if not tc_id:
            # Codec self-tests (and anything without conformance metadata) are
            # summarised, not given per-TC pages.
            codec_tests.append(test)
            continue

        group, number = parse_tc_id(tc_id)
        tc = test_cases.get(tc_id)
        if tc is None:
            tc = TestCase(
                tc_id=tc_id,
                group=group,
                number=number,
                objective=str(meta.get("objective", "") or "").strip(),
            )
            test_cases[tc_id] = tc
        elif not tc.objective and meta.get("objective"):
            tc.objective = str(meta.get("objective")).strip()

        stack = _stack_of(test, meta)
        # Stack-independent results (e.g. runtime PICS/PIXIT N/A skips are not
        # parametrized over the ISO stacks) apply to every stack column instead
        # of adding a bogus "?" column.
        targets = [stack] if stack != "?" else list(STACK_ORDER)
        for target in targets:
            if target not in stacks_seen:
                stacks_seen.append(target)

            outcome = test.get("outcome", "failed")
            reason, location, excerpt, truncated = _extract_failure(test)
            result = StackResult(
                stack=target,
                stack_label=STACK_LABELS.get(target, target),
                outcome=outcome,
                verdict=verdict_for_outcome(outcome),
                duration_s=_phase_total_duration(test),
                measurements=list(meta.get("measurements", []) or []),
                deviation_note=str(meta.get("deviation_note", "") or "").strip(),
                failure_reason=reason,
                failure_location=location,
                longrepr_excerpt=excerpt,
                longrepr_truncated=truncated,
            )
            # Never overwrite a real per-stack result with a stack-independent one.
            if target not in tc.stacks or stack != "?":
                tc.stacks[target] = result

    # Stable, spec-ordered stack columns: known stacks first, extras appended.
    stacks = [s for s in STACK_ORDER if s in stacks_seen]
    stacks += [s for s in stacks_seen if s not in stacks]
    if not stacks:
        stacks = list(STACK_ORDER)

    ordered_tcs = sorted(test_cases.values(), key=lambda t: t.sort_key)

    # Group the ordered TCs for the summary matrix sub-headers.
    grouped: list[dict[str, Any]] = []
    for tc in ordered_tcs:
        if not grouped or grouped[-1]["group"] != tc.group:
            grouped.append({"group": tc.group, "tcs": []})
        grouped[-1]["tcs"].append(tc)

    # Totals per stack.
    totals: dict[str, dict[str, int]] = {}
    for stack in stacks:
        counts = {VERDICT_PASS: 0, VERDICT_FAIL: 0, VERDICT_NOT_RUN: 0}
        for tc in ordered_tcs:
            v = tc.verdict_for(stack)
            if v is not None:
                counts[v.code] = counts.get(v.code, 0) + 1
        totals[stack] = counts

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
        "stacks": stacks,
        "stack_labels": STACK_LABELS,
        "grouped": grouped,
        "test_cases": ordered_tcs,
        "totals": totals,
        "overall": overall,
        "codec_summary": codec_summary,
    }


def build_context(
    report: dict[str, Any], sut_info: dict[str, Any] | None
) -> dict[str, Any]:
    ctx = shape_data(report)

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
