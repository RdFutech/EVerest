# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Self-tests for the SUT capability profile engine (harness/applicability.py).

Pure Python — no rig, no EVerest, no fixtures. Guards three invariants:
  1. every rule references existing profile fields with legal values, and
     every exact TC id in a rule exists in the suite's TC inventory (scanned
     from the test files' docstrings);
  2. the semantic behavior the web UI depends on (single-option exclusivity,
     twin flips, default selection) matches the ISO 15118-4 ATS selection;
  3. the catalog bundle is JSON-round-trippable (it is shipped to the
     browser verbatim).
"""

import json
import re
from pathlib import Path

from harness import applicability as ap

SUITE_DIR = Path(__file__).resolve().parent
_TC_RE = re.compile(r'"""(TC_SECC_[A-Z]+_VTB_[A-Za-z0-9]+_[0-9]{3})')
_TC_GROUP_RE = re.compile(r"^TC_SECC_[A-Z]+_VTB_(?P<group>[A-Za-z0-9]+?)_[0-9]{3}$")


def _tc_inventory() -> set:
    tcs = set()
    for path in sorted(SUITE_DIR.glob("test_secc_*.py")):
        tcs.update(_TC_RE.findall(path.read_text(encoding="utf-8")))
    return tcs


def _group_of(tc_id: str) -> str:
    m = _TC_GROUP_RE.match(tc_id)
    assert m, tc_id
    return m.group("group")


def _profile(**overrides) -> dict:
    return ap.normalize_profile(dict(ap.PROFILE_DEFAULTS, **overrides))


def _applicable(tc_id: str, profile: dict) -> bool:
    ok, _ = ap.is_applicable(tc_id, _group_of(tc_id), profile)
    return ok


# --------------------------------------------------------------------------
# 1. structural consistency
# --------------------------------------------------------------------------
def _leaf_conditions(cond):
    for op in ("all", "any"):
        if op in cond:
            for sub in cond[op]:
                yield from _leaf_conditions(sub)
            return
    if "not" in cond:
        yield from _leaf_conditions(cond["not"])
        return
    yield cond


def test_rules_reference_known_fields_and_values():
    fields = {f["key"]: f for f in ap.FIELDS}
    for rule in ap.RULES:
        for leaf in _leaf_conditions(rule["when"]):
            (op, (key, value)), = leaf.items()
            assert key in fields, f"rule references unknown field {key!r}"
            field = fields[key]
            if op in ("has", "only"):
                assert field["type"] == "multi", (key, op)
                assert value in field["options"], (key, value)
            elif op == "eq":
                if field["type"] == "bool":
                    assert isinstance(value, bool), (key, value)
                else:
                    assert value in field["options"], (key, value)
            else:
                raise AssertionError(f"unknown leaf op {op!r}")
        assert rule.get("pics"), "every rule needs an ATS citation"
        assert ("tcs" in rule) != ("group" in rule), \
            "rule must match by exactly one of tcs/group"


def test_rule_tc_ids_exist_in_suite():
    inventory = _tc_inventory()
    assert len(inventory) > 300, "TC inventory scan looks broken"
    for rule in ap.RULES:
        for tc_id in rule.get("tcs", ()):
            assert tc_id in inventory, f"rule references unknown TC {tc_id}"


def test_rule_groups_exist_in_suite():
    groups = {_group_of(tc) for tc in _tc_inventory()}
    for rule in ap.RULES:
        if "group" in rule:
            assert rule["group"] in groups, rule["group"]


def test_defaults_cover_every_field():
    assert set(ap.PROFILE_DEFAULTS) == {f["key"] for f in ap.FIELDS}
    for f in ap.FIELDS:
        assert f["type"] in ("multi", "choice", "bool", "text", "number"), f["key"]
        if f["type"] == "multi":
            assert isinstance(f["default"], list)
            assert set(f["default"]) <= set(f["options"])
        elif f["type"] == "choice":
            assert f["default"] in f["options"]
        elif f["type"] == "bool":
            assert isinstance(f["default"], bool)
        elif f["type"] == "text":
            assert isinstance(f["default"], str)
        else:
            assert isinstance(f["default"], (int, float))
        # non-declaration fields (SUT identity, sequencing) must not be
        # referenced by rules — they carry no PICS semantics.
        if not f.get("decl", True):
            for rule in ap.RULES:
                for leaf in _leaf_conditions(rule["when"]):
                    (_, (key, _v)), = leaf.items()
                    assert key != f["key"], \
                        f"rule references non-declaration field {f['key']}"


# --------------------------------------------------------------------------
# 2. semantic spot checks (mirror of the ATS selection)
# --------------------------------------------------------------------------
def test_single_option_exclusivity_pss_009():
    eim_only = _profile(payment_options=["ExternalPayment"])
    dual = _profile(payment_options=["ExternalPayment", "Contract"])
    tc = "TC_SECC_CMN_VTB_PaymentServiceSelection_009"
    assert _applicable(tc, eim_only)
    ok, reason = ap.is_applicable(tc, "PaymentServiceSelection", dual)
    assert not ok and "externalPayment" in reason


def test_pnc_groups_follow_contract_declaration():
    eim_only = _profile()
    pnc = _profile(payment_options=["ExternalPayment", "Contract"],
                   transport_security=["tcp", "tls"],
                   certificate_handling=["Install", "Update"])
    for tc in ("TC_SECC_CMN_VTB_PaymentDetails_001",
               "TC_SECC_CMN_VTB_PaymentDetails_002",
               "TC_SECC_CMN_VTB_Authorization_002",
               "TC_SECC_CMN_VTB_SDP_003"):
        assert not _applicable(tc, eim_only), tc
        assert _applicable(tc, pnc), tc
    # PSS_010 needs BOTH payment options.
    assert _applicable("TC_SECC_CMN_VTB_PaymentServiceSelection_010", pnc)
    assert not _applicable("TC_SECC_CMN_VTB_PaymentServiceSelection_010",
                           eim_only)


def test_tls_twin_selection():
    tcp_only = _profile(transport_security=["tcp"])
    tls_only = _profile(transport_security=["tls"])
    both = _profile(transport_security=["tcp", "tls"])
    assert _applicable("TC_SECC_CMN_VTB_SDP_001", tcp_only)
    assert not _applicable("TC_SECC_CMN_VTB_SDP_002", tcp_only)
    assert _applicable("TC_SECC_CMN_VTB_SDP_002", tls_only)
    assert not _applicable("TC_SECC_CMN_VTB_SDP_001", tls_only)
    # SDP_007 (TLS-requested fallback) only on a TCP-only SUT.
    assert _applicable("TC_SECC_CMN_VTB_SDP_007", tcp_only)
    assert not _applicable("TC_SECC_CMN_VTB_SDP_007", both)


def test_welding_flips_session_stop_twins():
    welding = _profile(welding_detection=True)
    no_welding = _profile(welding_detection=False)
    assert _applicable("TC_SECC_DC_VTB_SessionStop_002", welding)
    assert not _applicable("TC_SECC_DC_VTB_SessionStop_001", welding)
    assert _applicable("TC_SECC_DC_VTB_SessionStop_001", no_welding)
    assert not _applicable("TC_SECC_DC_VTB_SessionStop_002", no_welding)
    assert _applicable("TC_SECC_DC_VTB_WeldingDetection_001", welding)
    assert not _applicable("TC_SECC_DC_VTB_WeldingDetection_001", no_welding)
    # _006 (no CP-B SessionStop) is twin-independent.
    assert _applicable("TC_SECC_DC_VTB_SessionStop_006", welding)
    assert _applicable("TC_SECC_DC_VTB_SessionStop_006", no_welding)


def test_cm_validate_flips_slac_twins():
    plain = _profile(cm_validate=False)
    validate = _profile(cm_validate=True)
    assert _applicable("TC_SECC_CMN_VTB_CmSlacMatch_001", plain)
    assert not _applicable("TC_SECC_CMN_VTB_CmSlacMatch_002", plain)
    assert _applicable("TC_SECC_CMN_VTB_CmSlacMatch_002", validate)
    assert not _applicable("TC_SECC_CMN_VTB_CmSlacMatch_001", validate)
    assert _applicable("TC_SECC_CMN_VTB_CmValidate_010", plain)
    assert not _applicable("TC_SECC_CMN_VTB_CmValidate_001", plain)
    assert _applicable("TC_SECC_CMN_VTB_CmValidate_001", validate)
    assert not _applicable("TC_SECC_CMN_VTB_CmValidate_010", validate)
    # 011/012 additionally need the architecture declaration.
    assert not _applicable("TC_SECC_CMN_VTB_CmValidate_011", validate)
    arch = _profile(cm_validate=True,
                    architecture_validation_not_required=True)
    assert _applicable("TC_SECC_CMN_VTB_CmValidate_011", arch)


def test_defaults_yield_reasonable_selection():
    """The default profile (eIM-only DC charger) must keep the bread-and-
    butter TCs applicable and deselect the optional-feature families."""
    p = _profile()
    inventory = sorted(_tc_inventory())
    applicable = [tc for tc in inventory if _applicable(tc, p)]
    assert len(applicable) > 150
    for tc in ("TC_SECC_CMN_VTB_SessionSetup_001",
               "TC_SECC_DC_VTB_ChargeParameterDiscovery_001",
               "TC_SECC_CMN_VTB_CmSlacParm_001",
               "TC_SECC_DC_VTB_CableCheck_006",
               "TC_SECC_CMN_VTB_PaymentServiceSelection_009"):
        assert tc in applicable, tc
    for tc in ("TC_SECC_CMN_VTB_PaymentDetails_001",
               "TC_SECC_AC_VTB_MeteringReceipt_001",
               "TC_SECC_CMN_VTB_CmAmpMap_001",
               "TC_SECC_CMN_VTB_ServiceDetail_001",
               "TC_SECC_DC_VTB_SessionSetup_001",
               "TC_SECC_DC_VTB_ChargeParameterDiscovery_014"):
        assert tc not in applicable, tc


# --------------------------------------------------------------------------
# 3. serialization / plumbing helpers
# --------------------------------------------------------------------------
def test_catalog_meta_json_roundtrip():
    meta = ap.as_catalog_meta()
    decoded = json.loads(json.dumps(meta))
    assert decoded == meta
    assert decoded["version"] == ap.PROFILE_VERSION
    assert decoded["defaults"] == ap.PROFILE_DEFAULTS


def test_normalize_profile_defensive():
    assert ap.normalize_profile(None) == ap.PROFILE_DEFAULTS
    assert ap.normalize_profile({"bogus": 1}) == ap.PROFILE_DEFAULTS
    got = ap.normalize_profile({"payment_options": ["Contract", "Nonsense"],
                                "transfer_mode": "warp",
                                "welding_detection": 0,
                                "settle_s": "1200",
                                "sut_manufacturer": "  ACME  ",
                                "sut_notes": 42})
    assert got["payment_options"] == ["Contract"]
    assert got["transfer_mode"] == ap.PROFILE_DEFAULTS["transfer_mode"]
    assert got["welding_detection"] is False
    assert got["settle_s"] == 600          # clamped to the field max
    assert got["sut_manufacturer"] == "ACME"
    assert got["sut_notes"] == "42"        # coerced to text
    assert ap.normalize_profile({"settle_s": "nan-garbage"})["settle_s"] == \
        ap.PROFILE_DEFAULTS["settle_s"]


def test_to_pics_record_mapping():
    rec = ap.to_pics_record(_profile(cm_validate=True, cm_amp_map=True))
    assert rec["cm_validate"] == "cmValidate"
    assert rec["cm_amp_map"] is True
    assert rec["identification_mode"] == "eIM"
    assert rec["charging_mode"] == "DC"
    rec = ap.to_pics_record(_profile(payment_options=["Contract"],
                                     transfer_mode="ac"))
    assert rec["identification_mode"] == "pnC"
    assert rec["charging_mode"] == "AC"


def test_declaration_rows_cover_every_declaration_field():
    rows = ap.declaration_rows(_profile())
    decl_fields = [f for f in ap.FIELDS if f.get("decl", True)]
    assert [r["key"] for r in rows] == [f["key"] for f in decl_fields]
    assert all(r["pics"] and r["label"] and r["value"] for r in rows)
    # SUT identity / sequencing are documented elsewhere in the report.
    row_keys = {r["key"] for r in rows}
    assert "settle_s" not in row_keys
    assert "sut_manufacturer" not in row_keys
