# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Operator-declared SUT capability profile (PICS/PIXIT declaration).

ISO 15118-4 selects test cases through PICS/PIXIT declarations: the ATS
control part guards every TC with ``if (PICS/PIXIT == ...) execute(...)``
([V2G4-018]/[V2G4-019]) and the declarations are single-valued (e.g.
PIXIT_SECC_CMN_PaymentOption: "Only one payment option possible") — a charger
supporting several mutually exclusive capabilities is formally covered by one
ATS run per declaration. This module mirrors that mechanism operator-side with
a MULTI-SELECT capability profile: the operator declares what the black-box
DUT supports, and per-TC applicability is derived from it. A TC that requires
a single-capability SECC (e.g. TC_SECC_CMN_VTB_PaymentServiceSelection_009,
which expects FAILED_PaymentSelectionInvalid and is only meaningful against an
SECC offering ONLY ExternalPayment) becomes N/A when both are declared.

Three consumers, one source of truth:
  - the web UI renders its capability page from FIELDS and evaluates RULES in
    the browser (an identical ~25-line JS evaluator) to grey out N/A TCs;
  - the pytest layer (conftest) derives the -5 PIXIT record from the profile
    and annotates force-run TCs (metadata "declared_na");
  - the report renders the declaration table from declaration_rows().

HARD CONSTRAINT: stdlib-only, importable without pytest (webui/server.py
imports this module directly).

Condition mini-language (JSON-serializable; AND across matching rules):
    {"all": [c, ...]}          every sub-condition holds
    {"any": [c, ...]}          at least one holds
    {"not": c}                 negation
    {"has":  [key, value]}     value in profile[key]          (multi-select)
    {"only": [key, value]}     profile[key] == [value] exactly (exclusivity)
    {"eq":   [key, value]}     profile[key] == value          (bool/choice)
"""

from __future__ import annotations

PROFILE_VERSION = 1

# --------------------------------------------------------------------------
# Operator-facing declaration fields.
#
# Ordered; drives BOTH the web UI's capability page (sections/inputs are
# rendered from this list) and the report's "Declared capability profile"
# table. "pics" cites the ISO 15118-4 Table 6/7/9/10 (or 15118-5 Annex B)
# identifier the field shadows. Defaults describe a typical eIM-only DC
# charger without optional features.
# --------------------------------------------------------------------------
FIELDS = [
    # -- General ----------------------------------------------------------
    {"key": "transfer_mode", "label": "Energy transfer mode",
     "pics": "PICS_CMN_CMN_ChargingMode",
     "section": "General", "type": "choice", "options": ["ac", "dc"],
     "default": "dc",
     "hint": "One physical cabling per run; CMN TCs apply to both."},
    # Test sequencing: not a PICS/PIXIT ("decl": False keeps it out of the
    # report's declaration table — it is documented in Test Environment);
    # part of the profile so an exported dut-profile.json fully describes
    # how this DUT is tested.
    {"key": "settle_s", "label": "Pause between tests (s)",
     "pics": "", "section": "General", "type": "number",
     "default": 3, "min": 0, "max": 600, "decl": False,
     "hint": "Dwell after each test's unplug before the next plug-in — "
             "gives the charging station time to return to idle."},

    # -- Identification & payment -----------------------------------------
    {"key": "payment_options", "label": "Payment options offered",
     "pics": "PIXIT_SECC_CMN_PaymentOption / PICS_CMN_CMN_IdentificationMode",
     "section": "Identification & payment", "type": "multi",
     "options": ["ExternalPayment", "Contract"],
     "default": ["ExternalPayment"],
     "hint": "ExternalPayment = EIM; Contract = Plug & Charge (pnC). "
             "Declaring both marks single-option TCs "
             "(PaymentServiceSelection_009) as N/A."},
    {"key": "certificate_handling", "label": "Certificate services offered",
     "pics": "PIXIT_SECC_CMN_CertificateHandling",
     "section": "Identification & payment", "type": "multi",
     "options": ["Install", "Update"], "default": [],
     "hint": "PnC contract-certificate provisioning via the SECC "
             "(CertificateInstallation / CertificateUpdate)."},

    # -- Transport ---------------------------------------------------------
    {"key": "transport_security", "label": "Transport security accepted",
     "pics": "PIXIT_SECC_CMN_TLS",
     "section": "Transport", "type": "multi", "options": ["tcp", "tls"],
     "default": ["tcp"],
     "hint": "tcp = plain TCP (SDP Security 0x10); tls = TLS 1.2 "
             "(SDP Security 0x00). PnC requires TLS."},

    # -- Services ----------------------------------------------------------
    {"key": "vas_service_detail", "label": "Value-added service list (VAS)",
     "pics": "PIXIT_SECC_CMN_VAS == serviceDetail",
     "section": "Services", "type": "bool", "default": False,
     "hint": "SUT announces a ServiceList in ServiceDiscoveryRes "
             "(gates the ServiceDetail TCs)."},
    {"key": "internet_access", "label": "Internet access service",
     "pics": "PIXIT_SECC_CMN_InternetAccess == internetAccess",
     "section": "Services", "type": "bool", "default": False},

    # -- Metering ----------------------------------------------------------
    {"key": "receipt_required", "label": "Metering receipts requested",
     "pics": "PIXIT_SECC_CMN_ReceiptRequired",
     "section": "Metering", "type": "bool", "default": False,
     "hint": "SECC sets ReceiptRequired=true in the charge loop (PnC only) "
             "and expects signed MeteringReceiptReq messages."},
    {"key": "meter_info", "label": "MeterInfo in charge-loop responses",
     "pics": "PIXIT_SECC_CMN_MeterInfo == meterInfo",
     "section": "Metering", "type": "bool", "default": False},

    # -- Scheduling --------------------------------------------------------
    {"key": "sales_tariff", "label": "SalesTariff in schedules",
     "pics": "PIXIT_SECC_CMN_SalesTariff == salesTariff",
     "section": "Scheduling", "type": "bool", "default": False},
    {"key": "departure_time", "label": "DepartureTime considered",
     "pics": "PICS_SECC_CMN_DepartureTime",
     "section": "Scheduling", "type": "bool", "default": True},
    {"key": "max_entries_sa_schedule_tuple", "label": "MaxEntriesSAScheduleTuple considered",
     "pics": "PICS_SECC_CMN_MaxEntriesSAScheduleTuple",
     "section": "Scheduling", "type": "bool", "default": True},

    # -- Charging features -------------------------------------------------
    {"key": "renegotiation", "label": "Renegotiation supported",
     "pics": "PICS_CMN_CMN_Renegotiation",
     "section": "Charging features", "type": "bool", "default": False},
    {"key": "pause_resume", "label": "Pause / resume supported",
     "pics": "PICS_SECC_CMN_Pause",
     "section": "Charging features", "type": "bool", "default": False,
     "hint": "SessionStop(Pause) with a later wake-up and session resume."},
    {"key": "welding_detection", "label": "Welding detection supported",
     "pics": "PICS_SECC_DC_WeldingDetection",
     "section": "Charging features", "type": "bool", "default": True,
     "hint": "DC only. Selects the WeldingDetection TCs and the "
             "post-welding SessionStop twins; when off, the non-welding "
             "SessionStop twins apply instead."},

    # -- Ongoing declarations ----------------------------------------------
    {"key": "cable_check_ongoing", "label": "CableCheck answers Ongoing",
     "pics": "PIXIT_SECC_DC_CableCheckOngoing == ongoing",
     "section": "Ongoing declarations", "type": "bool", "default": True,
     "hint": "DC cable check takes time on real hardware: the SECC repeats "
             "EVSEProcessing 'Ongoing' before 'Finished'."},
    {"key": "authorization_ongoing", "label": "Authorization answers Ongoing",
     "pics": "PIXIT_SECC_CMN_AuthorizationOngoing == ongoing",
     "section": "Ongoing declarations", "type": "bool", "default": False,
     "hint": "The SECC dwells in EVSEProcessing 'Ongoing' until its "
             "V2G_SECC_Ongoing_Timer expires (e.g. waiting for EIM)."},
    {"key": "cpd_ongoing", "label": "ChargeParameterDiscovery answers Ongoing",
     "pics": "PIXIT_SECC_CMN_ChargeParameterDiscoveryOngoing == ongoing",
     "section": "Ongoing declarations", "type": "bool", "default": False,
     "hint": "Cannot be stimulated from the EV side; declare only if the "
             "SUT has such an operating condition (see the *_014 TCs)."},

    # -- SLAC (ISO 15118-3 / -5) --------------------------------------------
    {"key": "cm_validate", "label": "CM_VALIDATE (BCB-toggle validation)",
     "pics": "PIXIT_SECC_CMN_CmValidate == cmValidate",
     "section": "SLAC (-5)", "type": "bool", "default": False,
     "hint": "Also flips the CmSlacMatch twins between the with-validation "
             "and no-validation variants."},
    {"key": "architecture_validation_not_required",
     "label": "Architecture makes validation unnecessary",
     "pics": "PIXIT_SECC_CMN_ArchitectureValidationNotRequired",
     "section": "SLAC (-5)", "type": "bool", "default": False,
     "hint": "Selects CmValidate_011/012 (CM_VALIDATE.CNF result 0x04)."},
    {"key": "cm_amp_map", "label": "CM_AMP_MAP supported",
     "pics": "PIXIT_CMN_CMN_CmAmpMap",
     "section": "SLAC (-5)", "type": "bool", "default": False},
    {"key": "initiate_cm_amp_map", "label": "SECC initiates CM_AMP_MAP",
     "pics": "PICS_CMN_CMN_InitiateCmAmpMap",
     "section": "SLAC (-5)", "type": "bool", "default": False},
    {"key": "self_initiated_wakeup", "label": "Self-initiated wake-up from pause",
     "pics": "PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp",
     "section": "SLAC (-5)", "type": "bool", "default": False,
     "hint": "The SUT wakes up from a paused session by itself before the "
             "test system does."},
    {"key": "connection_loss_handling", "label": "AC connection-loss handling",
     "pics": "PIXIT_SECC_AC_ConnectionLossHandling",
     "section": "SLAC (-5)", "type": "choice",
     "options": ["optionA", "optionB"], "default": "optionA"},

    # -- SUT identification (report) ----------------------------------------
    # Free-text identification of the black-box DUT for the report's "System
    # Under Test" section (rendered there, hence "decl": False). Kept in the
    # profile so one exported dut-profile.json describes the charger
    # completely: capabilities + identity + sequencing.
    {"key": "sut_manufacturer", "label": "Manufacturer",
     "pics": "", "section": "SUT identification (report)", "type": "text",
     "default": "", "decl": False},
    {"key": "sut_model", "label": "Model / type",
     "pics": "", "section": "SUT identification (report)", "type": "text",
     "default": "", "decl": False},
    {"key": "sut_software_version", "label": "Software / firmware version",
     "pics": "", "section": "SUT identification (report)", "type": "text",
     "default": "", "decl": False},
    {"key": "sut_serial", "label": "Serial / identification",
     "pics": "", "section": "SUT identification (report)", "type": "text",
     "default": "", "decl": False},
    {"key": "sut_notes", "label": "Notes",
     "pics": "", "section": "SUT identification (report)", "type": "text",
     "default": "", "decl": False,
     "hint": "Free text; appears verbatim in the report's SUT section."},
]

PROFILE_DEFAULTS = {f["key"]: f["default"] for f in FIELDS}

_FIELD_BY_KEY = {f["key"]: f for f in FIELDS}


# --------------------------------------------------------------------------
# Applicability rules.
#
# A rule matches a TC either by exact id ("tcs") or by procedure group
# ("group", the token the catalog/report use, e.g. "PaymentServiceSelection").
# ALL matching rules must hold for the TC to be applicable; a TC with no
# matching rule is always applicable. "pics" cites the ATS selection the rule
# mirrors (shown as tooltip / N/A reason).
#
# Condition helpers (module-private; the stored values are plain dicts).
# --------------------------------------------------------------------------
def _has(key, value):
    return {"has": [key, value]}


def _only(key, value):
    return {"only": [key, value]}


def _eq(key, value):
    return {"eq": [key, value]}


def _all(*conds):
    return {"all": list(conds)}

_EP = _has("payment_options", "ExternalPayment")
_CONTRACT = _has("payment_options", "Contract")
_TLS = _has("transport_security", "tls")
_TCP = _has("transport_security", "tcp")
_PAUSE = _eq("pause_resume", True)
_RENEG = _eq("renegotiation", True)
_ST = _eq("sales_tariff", True)
_DT = _eq("departure_time", True)
_ME = _eq("max_entries_sa_schedule_tuple", True)
_RECEIPT = _all(_CONTRACT, _eq("receipt_required", True))
_METER = _eq("meter_info", True)

def _tc(ids, when, pics):
    return {"tcs": ids if isinstance(ids, list) else [ids],
            "when": when, "pics": pics}


def _grp(group, when, pics):
    return {"group": group, "when": when, "pics": pics}


RULES = [
    # ---- SDP / transport --------------------------------------------------
    _tc(["TC_SECC_CMN_VTB_SDP_001", "TC_SECC_CMN_VTB_SDP_004"], _TCP,
        "plain-TCP SDP path (PIXIT_SECC_CMN_TLS == false run)"),
    _tc(["TC_SECC_CMN_VTB_SDP_002", "TC_SECC_CMN_VTB_SDP_005"], _TLS,
        "PIXIT_SECC_CMN_TLS == true"),
    _tc(["TC_SECC_CMN_VTB_SDP_003", "TC_SECC_CMN_VTB_SDP_006"],
        _all(_TLS, _CONTRACT),
        "PIXIT_SECC_CMN_TLS + PICS_CMN_CMN_IdentificationMode == pnC"),
    _tc("TC_SECC_CMN_VTB_SDP_007", _only("transport_security", "tcp"),
        "TLS-requested fallback: only meaningful when the SUT offers ONLY "
        "no-transport-security (PIXIT_SECC_CMN_TLS == false)"),
    _tc("TC_SECC_CMN_VTB_SupportedAppProtocol_001", _TLS,
        "PIXIT_SECC_CMN_TLS == true"),
    _tc(["TC_SECC_CMN_VTB_SupportedAppProtocol_004",
         "TC_SECC_AC_VTB_SupportedAppProtocol_001"], _TCP,
        "plain-TCP (PIXIT_SECC_CMN_TLS == false run)"),

    # ---- SessionSetup / ServiceDiscovery pause-resume variants -----------
    _tc(["TC_SECC_AC_VTB_SessionSetup_00%d" % i for i in range(1, 7)] +
        ["TC_SECC_DC_VTB_SessionSetup_00%d" % i for i in range(1, 7)],
        _PAUSE, "PICS_SECC_CMN_Pause (pause/resume session setup)"),
    _tc(["TC_SECC_AC_VTB_ServiceDiscovery_001",
         "TC_SECC_AC_VTB_ServiceDiscovery_002",
         "TC_SECC_DC_VTB_ServiceDiscovery_001",
         "TC_SECC_DC_VTB_ServiceDiscovery_002"],
        _PAUSE, "PICS_SECC_CMN_Pause (pause/resume service re-discovery)"),

    # ---- ServiceDetail ----------------------------------------------------
    _grp("ServiceDetail", _eq("vas_service_detail", True),
         "PIXIT_SECC_CMN_VAS == serviceDetail"),
    _tc(["TC_SECC_CMN_VTB_ServiceDetail_0%02d" % i
         for i in (2, 4, 6, 8, 10, 12)], _CONTRACT,
        "PICS_CMN_CMN_IdentificationMode == pnC (PnC twins)"),
    _tc(["TC_SECC_CMN_VTB_ServiceDetail_011",
         "TC_SECC_CMN_VTB_ServiceDetail_012"],
        _eq("internet_access", True),
        "PIXIT_SECC_CMN_InternetAccess == internetAccess"),

    # ---- PaymentServiceSelection ------------------------------------------
    _tc("TC_SECC_CMN_VTB_PaymentServiceSelection_001", _EP,
        "eIM flow (ExternalPayment offered)"),
    _tc("TC_SECC_CMN_VTB_PaymentServiceSelection_002",
        _all(_EP, _eq("vas_service_detail", True)),
        "eIM + PIXIT_SECC_CMN_VAS == serviceDetail (ServiceDetail precondition)"),
    _tc("TC_SECC_CMN_VTB_PaymentServiceSelection_003", _CONTRACT,
        "PICS_CMN_CMN_IdentificationMode == pnC"),
    _tc("TC_SECC_CMN_VTB_PaymentServiceSelection_009",
        _only("payment_options", "ExternalPayment"),
        "PIXIT_SECC_CMN_PaymentOption == externalPayment: the EV selects "
        "Contract and the SECC must answer FAILED_PaymentSelectionInvalid — "
        "only meaningful against a single-option (EIM-only) SECC"),
    _tc("TC_SECC_CMN_VTB_PaymentServiceSelection_010",
        _all(_CONTRACT, _EP),
        "PnC SUT offering ExternalPayment as well (both options in "
        "PaymentOptionList over the TLS session)"),

    # ---- PaymentDetails ----------------------------------------------------
    _grp("PaymentDetails", _CONTRACT,
         "PICS_CMN_CMN_IdentificationMode == pnC"),
    _tc("TC_SECC_CMN_VTB_PaymentDetails_002",
        _has("certificate_handling", "Install"),
        "PIXIT_SECC_CMN_CertificateHandling == certInstall"),
    _tc("TC_SECC_CMN_VTB_PaymentDetails_003",
        _has("certificate_handling", "Update"),
        "PIXIT_SECC_CMN_CertificateHandling == certUpdate"),

    # ---- Authorization -----------------------------------------------------
    _tc(["TC_SECC_CMN_VTB_Authorization_001", "TC_SECC_CMN_VTB_Authorization_003",
         "TC_SECC_CMN_VTB_Authorization_005", "TC_SECC_CMN_VTB_Authorization_008"],
        _EP, "eIM authorization flow"),
    _tc(["TC_SECC_CMN_VTB_Authorization_0%02d" % i
         for i in (2, 4, 6, 7, 9, 10, 11)], _CONTRACT,
        "PICS_CMN_CMN_IdentificationMode == pnC (signed AuthorizationReq)"),
    _tc(["TC_SECC_CMN_VTB_Authorization_012", "TC_SECC_CMN_VTB_Authorization_016"],
        _all(_CONTRACT, _has("certificate_handling", "Install")),
        "pnC + PIXIT_SECC_CMN_CertificateHandling == certInstall"),
    _tc(["TC_SECC_CMN_VTB_Authorization_013", "TC_SECC_CMN_VTB_Authorization_017"],
        _all(_CONTRACT, _has("certificate_handling", "Update")),
        "pnC + PIXIT_SECC_CMN_CertificateHandling == certUpdate"),
    _tc("TC_SECC_CMN_VTB_Authorization_014",
        _all(_EP, _eq("authorization_ongoing", True)),
        "PIXIT_SECC_CMN_AuthorizationOngoing == ongoing"),
    _tc(["TC_SECC_CMN_VTB_Authorization_015", "TC_SECC_CMN_VTB_Authorization_016",
         "TC_SECC_CMN_VTB_Authorization_017"],
        _eq("authorization_ongoing", True),
        "PIXIT_SECC_CMN_AuthorizationOngoing == ongoing"),

    # ---- ChargeParameterDiscovery ------------------------------------------
    # Feature combos per TC (DepartureTime / MaxEntries / SalesTariff).
    _tc("TC_SECC_DC_VTB_ChargeParameterDiscovery_006", _DT,
        "PICS_SECC_CMN_DepartureTime"),
    _tc("TC_SECC_AC_VTB_ChargeParameterDiscovery_006", _all(_DT, _ST),
        "PICS_SECC_CMN_DepartureTime + PIXIT_SECC_CMN_SalesTariff"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_008",
         "TC_SECC_AC_VTB_ChargeParameterDiscovery_008"], _ST,
        "PIXIT_SECC_CMN_SalesTariff == salesTariff"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_010",
         "TC_SECC_AC_VTB_ChargeParameterDiscovery_010"], _all(_DT, _ST),
        "PICS_SECC_CMN_DepartureTime + PIXIT_SECC_CMN_SalesTariff"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_012",
         "TC_SECC_AC_VTB_ChargeParameterDiscovery_012"], _ME,
        "PICS_SECC_CMN_MaxEntriesSAScheduleTuple"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_013",
         "TC_SECC_AC_VTB_ChargeParameterDiscovery_013"], _all(_ME, _ST),
        "MaxEntries + SalesTariff"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_015",
         "TC_SECC_AC_VTB_ChargeParameterDiscovery_015"], _all(_ME, _DT, _ST),
        "MaxEntries + DepartureTime + SalesTariff"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_016",
         "TC_SECC_AC_VTB_ChargeParameterDiscovery_016"], _all(_ME, _DT),
        "MaxEntries + DepartureTime"),
    # Renegotiation set.
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_005",
         "TC_SECC_AC_VTB_ChargeParameterDiscovery_002"], _RENEG,
        "PICS_CMN_CMN_Renegotiation"),
    _tc("TC_SECC_DC_VTB_ChargeParameterDiscovery_009", _all(_RENEG, _ST),
        "Renegotiation + SalesTariff"),
    _tc("TC_SECC_DC_VTB_ChargeParameterDiscovery_023", _all(_RENEG, _DT),
        "Renegotiation + DepartureTime"),
    _tc("TC_SECC_DC_VTB_ChargeParameterDiscovery_024", _all(_RENEG, _DT, _ST),
        "Renegotiation + DepartureTime + SalesTariff"),
    _tc("TC_SECC_DC_VTB_ChargeParameterDiscovery_025", _all(_RENEG, _ME),
        "Renegotiation + MaxEntries"),
    _tc("TC_SECC_DC_VTB_ChargeParameterDiscovery_026", _all(_RENEG, _ME, _ST),
        "Renegotiation + MaxEntries + SalesTariff"),
    _tc("TC_SECC_DC_VTB_ChargeParameterDiscovery_027",
        _all(_RENEG, _ME, _DT, _ST),
        "Renegotiation + MaxEntries + DepartureTime + SalesTariff"),
    _tc("TC_SECC_DC_VTB_ChargeParameterDiscovery_028", _all(_RENEG, _ME, _DT),
        "Renegotiation + MaxEntries + DepartureTime"),
    # Pause/resume set (BCB-toggle wake 007/011/017-022; B1/B2 wake 029-036).
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_007",
         "TC_SECC_DC_VTB_ChargeParameterDiscovery_017",
         "TC_SECC_DC_VTB_ChargeParameterDiscovery_029",
         "TC_SECC_DC_VTB_ChargeParameterDiscovery_030",
         "TC_SECC_DC_VTB_ChargeParameterDiscovery_032"], _PAUSE,
        "PICS_SECC_CMN_Pause"),
    _tc("TC_SECC_DC_VTB_ChargeParameterDiscovery_011", _all(_PAUSE, _ST),
        "Pause + SalesTariff"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_018",
         "TC_SECC_DC_VTB_ChargeParameterDiscovery_031"], _all(_PAUSE, _DT),
        "Pause + DepartureTime"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_019",
         "TC_SECC_DC_VTB_ChargeParameterDiscovery_033"], _all(_PAUSE, _ME),
        "Pause + MaxEntries"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_020",
         "TC_SECC_DC_VTB_ChargeParameterDiscovery_034"], _all(_PAUSE, _ME, _ST),
        "Pause + MaxEntries + SalesTariff"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_021",
         "TC_SECC_DC_VTB_ChargeParameterDiscovery_036"], _all(_PAUSE, _ME, _DT),
        "Pause + MaxEntries + DepartureTime"),
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_022",
         "TC_SECC_DC_VTB_ChargeParameterDiscovery_035"],
        _all(_PAUSE, _ME, _DT, _ST),
        "Pause + MaxEntries + DepartureTime + SalesTariff"),
    # SECC Ongoing-timer expiry.
    _tc(["TC_SECC_DC_VTB_ChargeParameterDiscovery_014",
         "TC_SECC_AC_VTB_ChargeParameterDiscovery_014"],
        _eq("cpd_ongoing", True),
        "PIXIT_SECC_CMN_ChargeParameterDiscoveryOngoing == ongoing"),

    # ---- CableCheck / PowerDelivery ----------------------------------------
    _tc(["TC_SECC_DC_VTB_CableCheck_006", "TC_SECC_DC_VTB_CableCheck_007"],
        _eq("cable_check_ongoing", True),
        "PIXIT_SECC_DC_CableCheckOngoing == ongoing"),
    _tc(["TC_SECC_DC_VTB_PowerDelivery_011", "TC_SECC_DC_VTB_PowerDelivery_012",
         "TC_SECC_AC_VTB_PowerDelivery_003", "TC_SECC_AC_VTB_PowerDelivery_004"],
        _RENEG, "PICS_CMN_CMN_Renegotiation"),

    # ---- Charge loop: ChargingStatus (AC) / CurrentDemand (DC) -------------
    _tc(["TC_SECC_AC_VTB_ChargingStatus_001", "TC_SECC_DC_VTB_CurrentDemand_001"],
        _EP, "eIM charge loop (ReceiptRequired must be false)"),
    _tc(["TC_SECC_AC_VTB_ChargingStatus_006", "TC_SECC_AC_VTB_ChargingStatus_008",
         "TC_SECC_DC_VTB_CurrentDemand_006", "TC_SECC_DC_VTB_CurrentDemand_008"],
        _all(_EP, _METER),
        "eIM charge loop + PIXIT_SECC_CMN_MeterInfo == meterInfo"),
    _tc(["TC_SECC_AC_VTB_ChargingStatus_002", "TC_SECC_DC_VTB_CurrentDemand_002"],
        _RECEIPT, "pnC + PIXIT_SECC_CMN_ReceiptRequired"),
    _tc(["TC_SECC_AC_VTB_ChargingStatus_007", "TC_SECC_AC_VTB_ChargingStatus_009",
         "TC_SECC_DC_VTB_CurrentDemand_007", "TC_SECC_DC_VTB_CurrentDemand_009"],
        _all(_RECEIPT, _METER),
        "pnC + ReceiptRequired + MeterInfo"),

    # ---- MeteringReceipt ----------------------------------------------------
    _grp("MeteringReceipt", _RECEIPT,
         "PIXIT_SECC_CMN_ReceiptRequired (PnC session with signed receipts)"),

    # ---- WeldingDetection / SessionStop twins --------------------------------
    _grp("WeldingDetection", _eq("welding_detection", True),
         "PICS_SECC_DC_WeldingDetection"),
    _tc(["TC_SECC_DC_VTB_SessionStop_001", "TC_SECC_DC_VTB_SessionStop_003",
         "TC_SECC_DC_VTB_SessionStop_004", "TC_SECC_DC_VTB_SessionStop_005"],
        _eq("welding_detection", False),
        "not PICS_SECC_DC_WeldingDetection (non-welding SessionStop twins; "
        "with welding detection the _002/_007/_008/_009 twins apply)"),
    _tc(["TC_SECC_DC_VTB_SessionStop_002", "TC_SECC_DC_VTB_SessionStop_007",
         "TC_SECC_DC_VTB_SessionStop_008", "TC_SECC_DC_VTB_SessionStop_009"],
        _eq("welding_detection", True),
        "PICS_SECC_DC_WeldingDetection (post-welding SessionStop twins)"),

    # ---- SLAC (-5): CmValidate / CmSlacMatch twins ---------------------------
    _tc(["TC_SECC_CMN_VTB_CmValidate_0%02d" % i
         for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 13)],
        _eq("cm_validate", True),
        "PIXIT_SECC_CMN_CmValidate == cmValidate"),
    _tc("TC_SECC_CMN_VTB_CmValidate_010", _eq("cm_validate", False),
        "PIXIT_SECC_CMN_CmValidate == none_"),
    _tc(["TC_SECC_CMN_VTB_CmValidate_011", "TC_SECC_CMN_VTB_CmValidate_012"],
        _all(_eq("cm_validate", True),
             _eq("architecture_validation_not_required", True)),
        "cmValidate + PIXIT_SECC_CMN_ArchitectureValidationNotRequired"),
    # CmSlacMatch: odd = without validation, even = with validation.
    _tc(["TC_SECC_CMN_VTB_CmSlacMatch_0%02d" % i for i in range(1, 25, 2)],
        _eq("cm_validate", False),
        "no-validation CmSlacMatch twins (PIXIT_SECC_CMN_CmValidate == none_)"),
    _tc(["TC_SECC_CMN_VTB_CmSlacMatch_0%02d" % i for i in range(2, 25, 2)],
        _eq("cm_validate", True),
        "with-validation CmSlacMatch twins (PIXIT_SECC_CMN_CmValidate == cmValidate)"),

    # ---- SLAC (-5): CmAmpMap / PLCLinkStatus ---------------------------------
    _grp("CmAmpMap", _eq("cm_amp_map", True), "PIXIT_CMN_CMN_CmAmpMap"),
    _tc(["TC_SECC_CMN_VTB_CmAmpMap_002", "TC_SECC_CMN_VTB_CmAmpMap_003",
         "TC_SECC_CMN_VTB_CmAmpMap_004"],
        _eq("initiate_cm_amp_map", True),
        "PICS_CMN_CMN_InitiateCmAmpMap (SECC-initiated exchange)"),
    _tc("TC_SECC_CMN_VTB_PLCLinkStatus_001", _eq("cm_amp_map", False),
        "not PIXIT_CMN_CMN_CmAmpMap"),
    _tc(["TC_SECC_DC_VTB_PLCLinkStatus_001", "TC_SECC_DC_VTB_PLCLinkStatus_002",
         "TC_SECC_DC_VTB_PLCLinkStatus_003", "TC_SECC_DC_VTB_PLCLinkStatus_006",
         "TC_SECC_DC_VTB_PLCLinkStatus_007",
         "TC_SECC_AC_VTB_PLCLinkStatus_002", "TC_SECC_AC_VTB_PLCLinkStatus_003",
         "TC_SECC_AC_VTB_PLCLinkStatus_004", "TC_SECC_AC_VTB_PLCLinkStatus_010",
         "TC_SECC_AC_VTB_PLCLinkStatus_012"],
        _PAUSE, "PICS_SECC_CMN_Pause (paused-session link behavior)"),
    _tc(["TC_SECC_DC_VTB_PLCLinkStatus_002", "TC_SECC_AC_VTB_PLCLinkStatus_003"],
        _eq("self_initiated_wakeup", True),
        "PIXIT_CMN_CMN_WakeUp < PICS_CMN_CMN_WakeUp (self-initiated wake-up)"),
    _tc("TC_SECC_AC_VTB_PLCLinkStatus_006",
        _eq("connection_loss_handling", "optionA"),
        "PIXIT_SECC_AC_ConnectionLossHandling == optionA"),
    _tc("TC_SECC_AC_VTB_PLCLinkStatus_007",
        _eq("connection_loss_handling", "optionB"),
        "PIXIT_SECC_AC_ConnectionLossHandling == optionB"),
]


# --------------------------------------------------------------------------
# Evaluator (keep in sync with the JS mirror in webui/static/app.js)
# --------------------------------------------------------------------------
def evaluate(cond, profile) -> bool:
    """Evaluate a condition dict against a (normalized) profile."""
    if "all" in cond:
        return all(evaluate(c, profile) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, profile) for c in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], profile)
    if "has" in cond:
        key, value = cond["has"]
        got = profile.get(key, PROFILE_DEFAULTS.get(key))
        return isinstance(got, list) and value in got
    if "only" in cond:
        key, value = cond["only"]
        got = profile.get(key, PROFILE_DEFAULTS.get(key))
        return isinstance(got, list) and got == [value]
    if "eq" in cond:
        key, value = cond["eq"]
        return profile.get(key, PROFILE_DEFAULTS.get(key)) == value
    raise ValueError("unknown condition: %r" % (cond,))


def matching_rules(tc_id: str, group: str = "") -> list:
    return [r for r in RULES
            if tc_id in r.get("tcs", ()) or
            (r.get("group") and r["group"] == group)]


def is_applicable(tc_id: str, group: str, profile: dict):
    """(applicable, reason): reason cites the first failing rule's ATS
    selection when not applicable, "" otherwise. Unmatched TCs apply."""
    for rule in matching_rules(tc_id, group):
        if not evaluate(rule["when"], profile):
            return False, rule["pics"]
    return True, ""


def normalize_profile(raw) -> dict:
    """Defaults + drop unknown keys + coerce types (defensive against old
    localStorage payloads / hand-edited import files)."""
    profile = dict(PROFILE_DEFAULTS)
    if not isinstance(raw, dict):
        return profile
    for key, value in raw.items():
        field = _FIELD_BY_KEY.get(key)
        if field is None:
            continue
        if field["type"] == "multi":
            if isinstance(value, list):
                profile[key] = [v for v in value if v in field["options"]]
        elif field["type"] == "choice":
            if value in field["options"]:
                profile[key] = value
        elif field["type"] == "bool":
            profile[key] = bool(value)
        elif field["type"] == "text":
            profile[key] = str(value).strip()[:400]
        elif field["type"] == "number":
            try:
                num = float(value)
            except (TypeError, ValueError):
                continue
            lo = field.get("min", float("-inf"))
            hi = field.get("max", float("inf"))
            profile[key] = min(max(num, lo), hi)
    return profile


def to_pics_record(profile: dict) -> dict:
    """Derive the -5 SLAC PICS/PIXIT record for pics.register_dut_profile
    (same keys/values as the SIL SUT_PICS_BY_VARIANT records)."""
    return {
        "charging_mode": profile["transfer_mode"].upper(),
        "identification_mode":
            "pnC" if profile["payment_options"] == ["Contract"] else "eIM",
        "cm_validate": "cmValidate" if profile["cm_validate"] else "none_",
        "architecture_validation_not_required":
            bool(profile["architecture_validation_not_required"]),
        "cm_amp_map": bool(profile["cm_amp_map"]),
        "initiate_cm_amp_map": bool(profile["initiate_cm_amp_map"]),
        "self_initiated_wakeup": bool(profile["self_initiated_wakeup"]),
        "connection_loss_handling": profile["connection_loss_handling"],
    }


def _format_value(field, value) -> str:
    if field["type"] == "multi":
        return ", ".join(value) if value else "none"
    if field["type"] == "bool":
        return "yes" if value else "no"
    return str(value) if str(value).strip() else "-"


def declaration_rows(profile: dict) -> list:
    """Pre-rendered rows for the report's declaration table.

    Fields with "decl": False (SUT identity, test sequencing) are excluded —
    they are documented in the report's SUT / Test Environment sections."""
    return [{"key": f["key"], "label": f["label"], "pics": f["pics"],
             "value": _format_value(f, profile.get(f["key"], f["default"]))}
            for f in FIELDS if f.get("decl", True)]


def as_catalog_meta() -> dict:
    """The browser-facing bundle attached to /api/tests responses."""
    return {"version": PROFILE_VERSION, "fields": FIELDS,
            "defaults": PROFILE_DEFAULTS, "rules": RULES}
