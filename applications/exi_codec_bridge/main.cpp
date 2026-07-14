// SPDX-License-Identifier: Apache-2.0
// Copyright Pionix GmbH and Contributors to EVerest
//
// exi_codec_bridge -- a stdin/stdout JSON<->EXI helper for the ISO 15118-4
// conformance test EV. It links the same cbexigen-generated codec the SUT
// stacks use (cbv2g::iso2 + the app-handshake codec compiled into it), so the
// bytes it produces/accepts are byte-identical to what EvseV2G / libiso15118
// emit and accept. See tests/iso15118_conformance_tests/doc/design_v2g_test_ev.md.
//
// Protocol (line-delimited JSON, one object per line):
//   request  on stdin:
//     {"op":"encode","proto":"apphand","msg":{"supportedAppProtocolReq":{...}}}
//     {"op":"encode","proto":"iso2","msg":{"Header":{...},"Body":{...}}}
//     {"op":"decode","proto":"apphand","hex":"8000..."}
//     {"op":"decode","proto":"iso2","hex":"8098..."}
//     {"op":"ping"}
//   response on stdout:
//     {"ok":true,"hex":"8098..."}                              (encode)
//     {"ok":true,"name":"...","msg":{...},"session_id":"..."}  (decode)
//     {"ok":false,"error":"...","rc":-42}                      (either)
//
// A --selftest CLI mode roundtrips every supported message and exits 0/1.
//
// CRITICAL gotcha (design doc 2.3, risk 4): init_*_exiDocument() does NOT clear
// the union _isUsed choice flags, so every exiDocument MUST be value-initialized
// ("struct X doc{};") before filling fields and setting the one intended
// _isUsed. Otherwise the encoder emits the wrong body element.

#include <cstdint>
#include <cstring>
#include <functional>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

#include <cbv2g/app_handshake/appHand_Datatypes.h>
#include <cbv2g/app_handshake/appHand_Decoder.h>
#include <cbv2g/app_handshake/appHand_Encoder.h>
#include <cbv2g/common/exi_basetypes.h>
#include <cbv2g/common/exi_bitstream.h>
#include <cbv2g/common/exi_error_codes.h>
#include <cbv2g/iso_2/iso2_msgDefDatatypes.h>
#include <cbv2g/iso_2/iso2_msgDefDecoder.h>
#include <cbv2g/iso_2/iso2_msgDefEncoder.h>

#include <openssl/bn.h>
#include <openssl/ec.h>
#include <openssl/ecdsa.h>
#include <openssl/evp.h>
#include <openssl/pem.h>

using json = nlohmann::json;

namespace {

// Large enough for a signed CertificateInstallationRes: two full certificate
// chains (SA provisioning + contract, leaf + sub-CAs) plus the four-reference
// xmldsig signature can exceed 4 KiB. The ResponseExiStreamStatus.exi_response
// schema cap is 5600 base64 chars (~4200 raw bytes); 8 KiB leaves headroom.
constexpr std::size_t EXI_BUFFER_SIZE = 8192;

// -- hex helpers ------------------------------------------------------------
std::string to_hex(const std::uint8_t* data, std::size_t len) {
    static const char* digits = "0123456789abcdef";
    std::string out;
    out.reserve(len * 2);
    for (std::size_t i = 0; i < len; ++i) {
        out.push_back(digits[data[i] >> 4]);
        out.push_back(digits[data[i] & 0x0F]);
    }
    return out;
}

std::vector<std::uint8_t> from_hex(const std::string& hex) {
    if (hex.size() % 2 != 0) {
        throw std::runtime_error("hex string has odd length");
    }
    std::vector<std::uint8_t> out;
    out.reserve(hex.size() / 2);
    for (std::size_t i = 0; i < hex.size(); i += 2) {
        out.push_back(static_cast<std::uint8_t>(std::stoi(hex.substr(i, 2), nullptr, 16)));
    }
    return out;
}

// -- enum name maps ---------------------------------------------------------
// ISO 15118-2 responseCodeType: string name (WITHOUT the "iso2_responseCodeType_"
// prefix) <-> numeric value. Only the names the TCs assert against are strictly
// required, but the full table keeps decode informative.
const char* iso2_response_code_name(iso2_responseCodeType code) {
    switch (code) {
    case iso2_responseCodeType_OK: return "OK";
    case iso2_responseCodeType_OK_NewSessionEstablished: return "OK_NewSessionEstablished";
    case iso2_responseCodeType_OK_OldSessionJoined: return "OK_OldSessionJoined";
    case iso2_responseCodeType_OK_CertificateExpiresSoon: return "OK_CertificateExpiresSoon";
    case iso2_responseCodeType_FAILED: return "FAILED";
    case iso2_responseCodeType_FAILED_SequenceError: return "FAILED_SequenceError";
    case iso2_responseCodeType_FAILED_ServiceIDInvalid: return "FAILED_ServiceIDInvalid";
    case iso2_responseCodeType_FAILED_UnknownSession: return "FAILED_UnknownSession";
    case iso2_responseCodeType_FAILED_ServiceSelectionInvalid: return "FAILED_ServiceSelectionInvalid";
    case iso2_responseCodeType_FAILED_PaymentSelectionInvalid: return "FAILED_PaymentSelectionInvalid";
    case iso2_responseCodeType_FAILED_CertificateExpired: return "FAILED_CertificateExpired";
    case iso2_responseCodeType_FAILED_SignatureError: return "FAILED_SignatureError";
    case iso2_responseCodeType_FAILED_NoCertificateAvailable: return "FAILED_NoCertificateAvailable";
    case iso2_responseCodeType_FAILED_CertChainError: return "FAILED_CertChainError";
    case iso2_responseCodeType_FAILED_ChallengeInvalid: return "FAILED_ChallengeInvalid";
    case iso2_responseCodeType_FAILED_ContractCanceled: return "FAILED_ContractCanceled";
    case iso2_responseCodeType_FAILED_WrongChargeParameter: return "FAILED_WrongChargeParameter";
    case iso2_responseCodeType_FAILED_PowerDeliveryNotApplied: return "FAILED_PowerDeliveryNotApplied";
    case iso2_responseCodeType_FAILED_TariffSelectionInvalid: return "FAILED_TariffSelectionInvalid";
    case iso2_responseCodeType_FAILED_ChargingProfileInvalid: return "FAILED_ChargingProfileInvalid";
    case iso2_responseCodeType_FAILED_MeteringSignatureNotValid: return "FAILED_MeteringSignatureNotValid";
    case iso2_responseCodeType_FAILED_NoChargeServiceSelected: return "FAILED_NoChargeServiceSelected";
    case iso2_responseCodeType_FAILED_WrongEnergyTransferMode: return "FAILED_WrongEnergyTransferMode";
    case iso2_responseCodeType_FAILED_ContactorError: return "FAILED_ContactorError";
    case iso2_responseCodeType_FAILED_CertificateNotAllowedAtThisEVSE: return "FAILED_CertificateNotAllowedAtThisEVSE";
    case iso2_responseCodeType_FAILED_CertificateRevoked: return "FAILED_CertificateRevoked";
    }
    return "UNKNOWN";
}

// String -> responseCode parse (only the values the CPS-side CertificateInstallationRes
// encoder needs; the SUT relays the raw stream so OK is the common case).
iso2_responseCodeType iso2_response_code_from(const std::string& s) {
    if (s == "OK") return iso2_responseCodeType_OK;
    if (s == "OK_CertificateExpiresSoon") return iso2_responseCodeType_OK_CertificateExpiresSoon;
    if (s == "FAILED") return iso2_responseCodeType_FAILED;
    if (s == "FAILED_NoCertificateAvailable") return iso2_responseCodeType_FAILED_NoCertificateAvailable;
    if (s == "FAILED_CertChainError") return iso2_responseCodeType_FAILED_CertChainError;
    if (s == "FAILED_CertificateExpired") return iso2_responseCodeType_FAILED_CertificateExpired;
    if (s == "FAILED_SequenceError") return iso2_responseCodeType_FAILED_SequenceError;
    throw std::runtime_error("unknown iso2 ResponseCode '" + s + "'");
}

const char* apphand_response_code_name(appHand_responseCodeType code) {
    switch (code) {
    case appHand_responseCodeType_OK_SuccessfulNegotiation: return "OK_SuccessfulNegotiation";
    case appHand_responseCodeType_OK_SuccessfulNegotiationWithMinorDeviation:
        return "OK_SuccessfulNegotiationWithMinorDeviation";
    case appHand_responseCodeType_Failed_NoNegotiation: return "Failed_NoNegotiation";
    }
    return "UNKNOWN";
}

// -- Wave-3 enum name/parse helpers -----------------------------------------
// serviceCategoryType
const char* iso2_service_category_name(iso2_serviceCategoryType v) {
    switch (v) {
    case iso2_serviceCategoryType_EVCharging: return "EVCharging";
    case iso2_serviceCategoryType_Internet: return "Internet";
    case iso2_serviceCategoryType_ContractCertificate: return "ContractCertificate";
    case iso2_serviceCategoryType_OtherCustom: return "OtherCustom";
    }
    return "UNKNOWN";
}
iso2_serviceCategoryType iso2_service_category_from(const json& j) {
    if (j.is_number()) {
        return static_cast<iso2_serviceCategoryType>(j.get<int>());
    }
    const std::string s = j.get<std::string>();
    if (s == "EVCharging") return iso2_serviceCategoryType_EVCharging;
    if (s == "Internet") return iso2_serviceCategoryType_Internet;
    if (s == "ContractCertificate") return iso2_serviceCategoryType_ContractCertificate;
    if (s == "OtherCustom") return iso2_serviceCategoryType_OtherCustom;
    throw std::runtime_error("unknown serviceCategoryType '" + s + "'");
}

// paymentOptionType
const char* iso2_payment_option_name(iso2_paymentOptionType v) {
    switch (v) {
    case iso2_paymentOptionType_Contract: return "Contract";
    case iso2_paymentOptionType_ExternalPayment: return "ExternalPayment";
    }
    return "UNKNOWN";
}
iso2_paymentOptionType iso2_payment_option_from(const json& j) {
    if (j.is_number()) {
        return static_cast<iso2_paymentOptionType>(j.get<int>());
    }
    const std::string s = j.get<std::string>();
    if (s == "Contract") return iso2_paymentOptionType_Contract;
    if (s == "ExternalPayment") return iso2_paymentOptionType_ExternalPayment;
    throw std::runtime_error("unknown paymentOptionType '" + s + "'");
}

// EVSEProcessingType
const char* iso2_evse_processing_name(iso2_EVSEProcessingType v) {
    switch (v) {
    case iso2_EVSEProcessingType_Finished: return "Finished";
    case iso2_EVSEProcessingType_Ongoing: return "Ongoing";
    case iso2_EVSEProcessingType_Ongoing_WaitingForCustomerInteraction:
        return "Ongoing_WaitingForCustomerInteraction";
    }
    return "UNKNOWN";
}
iso2_EVSEProcessingType iso2_evse_processing_from(const json& j) {
    if (j.is_number()) {
        return static_cast<iso2_EVSEProcessingType>(j.get<int>());
    }
    const std::string s = j.get<std::string>();
    if (s == "Finished") return iso2_EVSEProcessingType_Finished;
    if (s == "Ongoing") return iso2_EVSEProcessingType_Ongoing;
    if (s == "Ongoing_WaitingForCustomerInteraction")
        return iso2_EVSEProcessingType_Ongoing_WaitingForCustomerInteraction;
    throw std::runtime_error("unknown EVSEProcessingType '" + s + "'");
}

// EnergyTransferModeType
const char* iso2_energy_transfer_mode_name(iso2_EnergyTransferModeType v) {
    switch (v) {
    case iso2_EnergyTransferModeType_AC_single_phase_core: return "AC_single_phase_core";
    case iso2_EnergyTransferModeType_AC_three_phase_core: return "AC_three_phase_core";
    case iso2_EnergyTransferModeType_DC_core: return "DC_core";
    case iso2_EnergyTransferModeType_DC_extended: return "DC_extended";
    case iso2_EnergyTransferModeType_DC_combo_core: return "DC_combo_core";
    case iso2_EnergyTransferModeType_DC_unique: return "DC_unique";
    }
    return "UNKNOWN";
}
iso2_EnergyTransferModeType iso2_energy_transfer_mode_from(const json& j) {
    if (j.is_number()) {
        return static_cast<iso2_EnergyTransferModeType>(j.get<int>());
    }
    const std::string s = j.get<std::string>();
    if (s == "AC_single_phase_core") return iso2_EnergyTransferModeType_AC_single_phase_core;
    if (s == "AC_three_phase_core") return iso2_EnergyTransferModeType_AC_three_phase_core;
    if (s == "DC_core") return iso2_EnergyTransferModeType_DC_core;
    if (s == "DC_extended") return iso2_EnergyTransferModeType_DC_extended;
    if (s == "DC_combo_core") return iso2_EnergyTransferModeType_DC_combo_core;
    if (s == "DC_unique") return iso2_EnergyTransferModeType_DC_unique;
    throw std::runtime_error("unknown EnergyTransferModeType '" + s + "'");
}

const char* iso2_unit_symbol_name(iso2_unitSymbolType v) {
    switch (v) {
    case iso2_unitSymbolType_h: return "h";
    case iso2_unitSymbolType_m: return "m";
    case iso2_unitSymbolType_s: return "s";
    case iso2_unitSymbolType_A: return "A";
    case iso2_unitSymbolType_V: return "V";
    case iso2_unitSymbolType_W: return "W";
    case iso2_unitSymbolType_Wh: return "Wh";
    }
    return "UNKNOWN";
}

// -- cbv2g string/bytes field helpers (fixed char[]/uint8_t[] + Len companion) --
template <typename Field>
void set_cb_string(Field& field, const std::string& s) {
    if (s.size() > sizeof(field.characters)) {
        throw std::runtime_error("string field too long");
    }
    std::memcpy(field.characters, s.data(), s.size());
    field.charactersLen = static_cast<std::uint16_t>(s.size());
}

template <typename Field>
void set_cb_bytes(Field& field, const std::vector<std::uint8_t>& b) {
    if (b.size() > sizeof(field.bytes)) {
        throw std::runtime_error("bytes field too long");
    }
    std::memcpy(field.bytes, b.data(), b.size());
    field.bytesLen = static_cast<std::uint16_t>(b.size());
}

iso2_unitSymbolType iso2_unit_symbol_from(const json& j) {
    if (j.is_number()) {
        return static_cast<iso2_unitSymbolType>(j.get<int>());
    }
    const std::string s = j.get<std::string>();
    if (s == "h") return iso2_unitSymbolType_h;
    if (s == "m") return iso2_unitSymbolType_m;
    if (s == "s") return iso2_unitSymbolType_s;
    if (s == "A") return iso2_unitSymbolType_A;
    if (s == "V") return iso2_unitSymbolType_V;
    if (s == "W") return iso2_unitSymbolType_W;
    if (s == "Wh") return iso2_unitSymbolType_Wh;
    throw std::runtime_error("unknown unitSymbolType '" + s + "'");
}

json physical_value_to_json(const iso2_PhysicalValueType& pv) {
    return json{
        {"Multiplier", pv.Multiplier},
        {"Unit", iso2_unit_symbol_name(pv.Unit)},
        {"Value", pv.Value},
    };
}

// -- Wave-4 DC helpers ------------------------------------------------------
// PhysicalValue JSON convention for the DC messages (design/task): a compact
// {"value": int, "multiplier": int, "unit": "V"} object.
json pv_to_json(const iso2_PhysicalValueType& pv) {
    return json{
        {"value", pv.Value},
        {"multiplier", pv.Multiplier},
        {"unit", iso2_unit_symbol_name(pv.Unit)},
    };
}
void pv_from_json(iso2_PhysicalValueType& pv, const json& j) {
    pv.Value = static_cast<std::int16_t>(j.at("value").get<int>());
    pv.Multiplier = static_cast<std::int8_t>(j.at("multiplier").get<int>());
    pv.Unit = iso2_unit_symbol_from(j.at("unit"));
}

// DC_EVErrorCodeType
const char* iso2_dc_ev_error_code_name(iso2_DC_EVErrorCodeType v) {
    switch (v) {
    case iso2_DC_EVErrorCodeType_NO_ERROR: return "NO_ERROR";
    case iso2_DC_EVErrorCodeType_FAILED_RESSTemperatureInhibit: return "FAILED_RESSTemperatureInhibit";
    case iso2_DC_EVErrorCodeType_FAILED_EVShiftPosition: return "FAILED_EVShiftPosition";
    case iso2_DC_EVErrorCodeType_FAILED_ChargerConnectorLockFault: return "FAILED_ChargerConnectorLockFault";
    case iso2_DC_EVErrorCodeType_FAILED_EVRESSMalfunction: return "FAILED_EVRESSMalfunction";
    case iso2_DC_EVErrorCodeType_FAILED_ChargingCurrentdifferential: return "FAILED_ChargingCurrentdifferential";
    case iso2_DC_EVErrorCodeType_FAILED_ChargingVoltageOutOfRange: return "FAILED_ChargingVoltageOutOfRange";
    case iso2_DC_EVErrorCodeType_Reserved_A: return "Reserved_A";
    case iso2_DC_EVErrorCodeType_Reserved_B: return "Reserved_B";
    case iso2_DC_EVErrorCodeType_Reserved_C: return "Reserved_C";
    case iso2_DC_EVErrorCodeType_FAILED_ChargingSystemIncompatibility: return "FAILED_ChargingSystemIncompatibility";
    case iso2_DC_EVErrorCodeType_NoData: return "NoData";
    }
    return "UNKNOWN";
}
iso2_DC_EVErrorCodeType iso2_dc_ev_error_code_from(const json& j) {
    if (j.is_number()) {
        return static_cast<iso2_DC_EVErrorCodeType>(j.get<int>());
    }
    const std::string s = j.get<std::string>();
    if (s == "NO_ERROR") return iso2_DC_EVErrorCodeType_NO_ERROR;
    if (s == "FAILED_RESSTemperatureInhibit") return iso2_DC_EVErrorCodeType_FAILED_RESSTemperatureInhibit;
    if (s == "FAILED_EVShiftPosition") return iso2_DC_EVErrorCodeType_FAILED_EVShiftPosition;
    if (s == "FAILED_ChargerConnectorLockFault") return iso2_DC_EVErrorCodeType_FAILED_ChargerConnectorLockFault;
    if (s == "FAILED_EVRESSMalfunction") return iso2_DC_EVErrorCodeType_FAILED_EVRESSMalfunction;
    if (s == "FAILED_ChargingCurrentdifferential") return iso2_DC_EVErrorCodeType_FAILED_ChargingCurrentdifferential;
    if (s == "FAILED_ChargingVoltageOutOfRange") return iso2_DC_EVErrorCodeType_FAILED_ChargingVoltageOutOfRange;
    if (s == "FAILED_ChargingSystemIncompatibility") return iso2_DC_EVErrorCodeType_FAILED_ChargingSystemIncompatibility;
    if (s == "NoData") return iso2_DC_EVErrorCodeType_NoData;
    throw std::runtime_error("unhandled DC_EVErrorCodeType '" + s + "'");
}

const char* iso2_evse_notification_name(iso2_EVSENotificationType v) {
    switch (v) {
    case iso2_EVSENotificationType_None: return "None";
    case iso2_EVSENotificationType_StopCharging: return "StopCharging";
    case iso2_EVSENotificationType_ReNegotiation: return "ReNegotiation";
    }
    return "UNKNOWN";
}

const char* iso2_isolation_level_name(iso2_isolationLevelType v) {
    switch (v) {
    case iso2_isolationLevelType_Invalid: return "Invalid";
    case iso2_isolationLevelType_Valid: return "Valid";
    case iso2_isolationLevelType_Warning: return "Warning";
    case iso2_isolationLevelType_Fault: return "Fault";
    case iso2_isolationLevelType_No_IMD: return "No_IMD";
    }
    return "UNKNOWN";
}

const char* iso2_dc_evse_status_code_name(iso2_DC_EVSEStatusCodeType v) {
    switch (v) {
    case iso2_DC_EVSEStatusCodeType_EVSE_NotReady: return "EVSE_NotReady";
    case iso2_DC_EVSEStatusCodeType_EVSE_Ready: return "EVSE_Ready";
    case iso2_DC_EVSEStatusCodeType_EVSE_Shutdown: return "EVSE_Shutdown";
    case iso2_DC_EVSEStatusCodeType_EVSE_UtilityInterruptEvent: return "EVSE_UtilityInterruptEvent";
    case iso2_DC_EVSEStatusCodeType_EVSE_IsolationMonitoringActive: return "EVSE_IsolationMonitoringActive";
    case iso2_DC_EVSEStatusCodeType_EVSE_EmergencyShutdown: return "EVSE_EmergencyShutdown";
    case iso2_DC_EVSEStatusCodeType_EVSE_Malfunction: return "EVSE_Malfunction";
    case iso2_DC_EVSEStatusCodeType_Reserved_8: return "Reserved_8";
    case iso2_DC_EVSEStatusCodeType_Reserved_9: return "Reserved_9";
    case iso2_DC_EVSEStatusCodeType_Reserved_A: return "Reserved_A";
    case iso2_DC_EVSEStatusCodeType_Reserved_B: return "Reserved_B";
    case iso2_DC_EVSEStatusCodeType_Reserved_C: return "Reserved_C";
    }
    return "UNKNOWN";
}

// DC_EVStatus (EV -> SECC): fill from a JSON object, with valid defaults so the
// happy-case charge-loop requests need only override what a negative TC targets.
void dc_ev_status_from_json(iso2_DC_EVStatusType& s, const json& j) {
    s.EVReady = j.value("EVReady", true) ? 1 : 0;
    s.EVErrorCode = j.contains("EVErrorCode")
                        ? iso2_dc_ev_error_code_from(j.at("EVErrorCode"))
                        : iso2_DC_EVErrorCodeType_NO_ERROR;
    s.EVRESSSOC = static_cast<std::int8_t>(j.value("EVRESSSOC", 50));
}

json dc_evse_status_to_json(const iso2_DC_EVSEStatusType& s) {
    json m{
        {"NotificationMaxDelay", s.NotificationMaxDelay},
        {"EVSENotification", iso2_evse_notification_name(s.EVSENotification)},
        {"EVSEStatusCode", iso2_dc_evse_status_code_name(s.EVSEStatusCode)},
    };
    if (s.EVSEIsolationStatus_isUsed) {
        m["EVSEIsolationStatus"] = iso2_isolation_level_name(s.EVSEIsolationStatus);
    }
    return m;
}

json dc_evse_charge_parameter_to_json(const iso2_DC_EVSEChargeParameterType& p) {
    json m{
        {"DC_EVSEStatus", dc_evse_status_to_json(p.DC_EVSEStatus)},
        {"EVSEMaximumCurrentLimit", pv_to_json(p.EVSEMaximumCurrentLimit)},
        {"EVSEMaximumPowerLimit", pv_to_json(p.EVSEMaximumPowerLimit)},
        {"EVSEMaximumVoltageLimit", pv_to_json(p.EVSEMaximumVoltageLimit)},
        {"EVSEMinimumCurrentLimit", pv_to_json(p.EVSEMinimumCurrentLimit)},
        {"EVSEMinimumVoltageLimit", pv_to_json(p.EVSEMinimumVoltageLimit)},
        {"EVSEPeakCurrentRipple", pv_to_json(p.EVSEPeakCurrentRipple)},
    };
    if (p.EVSECurrentRegulationTolerance_isUsed) {
        m["EVSECurrentRegulationTolerance"] = pv_to_json(p.EVSECurrentRegulationTolerance);
    }
    if (p.EVSEEnergyToBeDelivered_isUsed) {
        m["EVSEEnergyToBeDelivered"] = pv_to_json(p.EVSEEnergyToBeDelivered);
    }
    return m;
}

// AC_EVSEStatus (SECC -> EV): NotificationMaxDelay + EVSENotification + RCD.
json ac_evse_status_to_json(const iso2_AC_EVSEStatusType& s) {
    return json{
        {"NotificationMaxDelay", s.NotificationMaxDelay},
        {"EVSENotification", iso2_evse_notification_name(s.EVSENotification)},
        {"RCD", static_cast<bool>(s.RCD)},
    };
}

// AC_EVSEChargeParameter (SECC -> EV in ChargeParameterDiscoveryRes, AC).
json ac_evse_charge_parameter_to_json(const iso2_AC_EVSEChargeParameterType& p) {
    return json{
        {"AC_EVSEStatus", ac_evse_status_to_json(p.AC_EVSEStatus)},
        {"EVSENominalVoltage", pv_to_json(p.EVSENominalVoltage)},
        {"EVSEMaxCurrent", pv_to_json(p.EVSEMaxCurrent)},
    };
}

// AC_EVChargeParameter (EV -> SECC in ChargeParameterDiscoveryReq, AC): EAmount,
// EVMaxVoltage, EVMaxCurrent, EVMinCurrent + an optional DepartureTime. Valid
// defaults so an AC happy-case CPD needs only its four PhysicalValues; a negative
// TC deep-merges an override (e.g. EVMaxCurrent -100 -> FAILED_WrongChargeParameter).
void ac_ev_charge_parameter_from_json(iso2_AC_EVChargeParameterType& p, const json& j) {
    if (j.contains("DepartureTime")) {
        p.DepartureTime = j.at("DepartureTime").get<std::uint32_t>();
        p.DepartureTime_isUsed = 1;
    }
    pv_from_json(p.EAmount, j.at("EAmount"));
    pv_from_json(p.EVMaxVoltage, j.at("EVMaxVoltage"));
    pv_from_json(p.EVMaxCurrent, j.at("EVMaxCurrent"));
    pv_from_json(p.EVMinCurrent, j.at("EVMinCurrent"));
}

// SAScheduleList (SASchedule negotiation): decode the SAScheduleTuple list with
// each tuple's PMaxSchedule entries (start + PMax); SalesTariff is not decoded
// (not asserted by the -4 DC TCs).
json sa_schedule_list_to_json(const iso2_SAScheduleListType& list) {
    json tuples = json::array();
    for (std::uint16_t i = 0; i < list.SAScheduleTuple.arrayLen; ++i) {
        const auto& t = list.SAScheduleTuple.array[i];
        json entries = json::array();
        for (std::uint16_t k = 0; k < t.PMaxSchedule.PMaxScheduleEntry.arrayLen; ++k) {
            const auto& e = t.PMaxSchedule.PMaxScheduleEntry.array[k];
            json ej{{"PMax", pv_to_json(e.PMax)}};
            if (e.RelativeTimeInterval_isUsed) {
                ej["start"] = e.RelativeTimeInterval.start;
                if (e.RelativeTimeInterval.duration_isUsed) {
                    ej["duration"] = e.RelativeTimeInterval.duration;
                }
            }
            entries.push_back(ej);
        }
        tuples.push_back({
            {"SAScheduleTupleID", t.SAScheduleTupleID},
            {"PMaxScheduleEntry", entries},
        });
    }
    return tuples;
}

// -- Wave-5 enum helpers (PowerDelivery / SessionStop) ----------------------
// chargeProgressType
const char* iso2_charge_progress_name(iso2_chargeProgressType v) {
    switch (v) {
    case iso2_chargeProgressType_Start: return "Start";
    case iso2_chargeProgressType_Stop: return "Stop";
    case iso2_chargeProgressType_Renegotiate: return "Renegotiate";
    }
    return "UNKNOWN";
}
iso2_chargeProgressType iso2_charge_progress_from(const json& j) {
    if (j.is_number()) {
        return static_cast<iso2_chargeProgressType>(j.get<int>());
    }
    const std::string s = j.get<std::string>();
    if (s == "Start") return iso2_chargeProgressType_Start;
    if (s == "Stop") return iso2_chargeProgressType_Stop;
    if (s == "Renegotiate") return iso2_chargeProgressType_Renegotiate;
    throw std::runtime_error("unknown chargeProgressType '" + s + "'");
}

// chargingSessionType
const char* iso2_charging_session_name(iso2_chargingSessionType v) {
    switch (v) {
    case iso2_chargingSessionType_Terminate: return "Terminate";
    case iso2_chargingSessionType_Pause: return "Pause";
    }
    return "UNKNOWN";
}
iso2_chargingSessionType iso2_charging_session_from(const json& j) {
    if (j.is_number()) {
        return static_cast<iso2_chargingSessionType>(j.get<int>());
    }
    const std::string s = j.get<std::string>();
    if (s == "Terminate") return iso2_chargingSessionType_Terminate;
    if (s == "Pause") return iso2_chargingSessionType_Pause;
    throw std::runtime_error("unknown chargingSessionType '" + s + "'");
}

// MeterInfo (SECC -> EV in the charge loop; EV -> SECC in MeteringReceiptReq).
json meter_info_to_json(const iso2_MeterInfoType& mi) {
    json m{{"MeterID", std::string(mi.MeterID.characters, mi.MeterID.charactersLen)}};
    if (mi.MeterReading_isUsed) m["MeterReading"] = mi.MeterReading;
    if (mi.SigMeterReading_isUsed)
        m["SigMeterReading"] = to_hex(mi.SigMeterReading.bytes, mi.SigMeterReading.bytesLen);
    if (mi.MeterStatus_isUsed) m["MeterStatus"] = mi.MeterStatus;
    if (mi.TMeter_isUsed) m["TMeter"] = mi.TMeter;
    return m;
}
void meter_info_from_json(iso2_MeterInfoType& mi, const json& j) {
    set_cb_string(mi.MeterID, j.value("MeterID", std::string("DEPNX0000000001")));
    if (j.contains("MeterReading")) {
        mi.MeterReading = j.at("MeterReading").get<std::uint64_t>();
        mi.MeterReading_isUsed = 1;
    }
    if (j.contains("SigMeterReading")) {
        set_cb_bytes(mi.SigMeterReading, from_hex(j.at("SigMeterReading").get<std::string>()));
        mi.SigMeterReading_isUsed = 1;
    }
    if (j.contains("MeterStatus")) {
        mi.MeterStatus = static_cast<std::int16_t>(j.at("MeterStatus").get<int>());
        mi.MeterStatus_isUsed = 1;
    }
    if (j.contains("TMeter")) {
        mi.TMeter = j.at("TMeter").get<std::int64_t>();
        mi.TMeter_isUsed = 1;
    }
}

// DC_EVPowerDeliveryParameter (EV -> SECC in PowerDeliveryReq, DC).
void dc_ev_power_delivery_parameter_from_json(iso2_DC_EVPowerDeliveryParameterType& p,
                                              const json& j) {
    dc_ev_status_from_json(p.DC_EVStatus,
                           j.contains("DC_EVStatus") ? j.at("DC_EVStatus") : json::object());
    p.ChargingComplete = j.value("ChargingComplete", false) ? 1 : 0;
    if (j.contains("BulkChargingComplete")) {
        p.BulkChargingComplete = j.at("BulkChargingComplete").get<bool>() ? 1 : 0;
        p.BulkChargingComplete_isUsed = 1;
    }
}

// ChargingProfile (EV -> SECC in PowerDeliveryReq(Start)).
void charging_profile_from_json(iso2_ChargingProfileType& cp, const json& j) {
    const auto& entries = j.at("ProfileEntry");
    if (entries.size() > iso2_ProfileEntryType_24_ARRAY_SIZE) {
        throw std::runtime_error("ProfileEntry list exceeds schema maximum (24)");
    }
    cp.ProfileEntry.arrayLen = static_cast<std::uint16_t>(entries.size());
    for (std::size_t i = 0; i < entries.size(); ++i) {
        const auto& e = entries[i];
        auto& out = cp.ProfileEntry.array[i];
        out.ChargingProfileEntryStart = e.at("ChargingProfileEntryStart").get<std::uint32_t>();
        pv_from_json(out.ChargingProfileEntryMaxPower, e.at("ChargingProfileEntryMaxPower"));
        if (e.contains("ChargingProfileEntryMaxNumberOfPhasesInUse")) {
            out.ChargingProfileEntryMaxNumberOfPhasesInUse =
                static_cast<std::int8_t>(e.at("ChargingProfileEntryMaxNumberOfPhasesInUse").get<int>());
            out.ChargingProfileEntryMaxNumberOfPhasesInUse_isUsed = 1;
        }
    }
}

// ===========================================================================
// ISO 15118-2 Plug-and-Charge signing (mirror of EvseV2G crypto_openssl.cpp
// check_iso2_signature, in the SIGN direction)
// ===========================================================================
// The SECC (modules/EVSE/EvseV2G) verifies a signed AuthorizationReq by (a)
// hashing the EXI fragment of the AuthorizationReq -> Reference[0].DigestValue,
// and (b) hashing the EXI xmldsigFragment of SignedInfo (with the [V2G2-771]
// optional fields cleared) and ECDSA-verifying it against the contract leaf's
// public key. We produce exactly those two hashes and sign the second with the
// MO contract leaf key, so the SECC's verification passes. SignedInfo field
// values follow modules/EVSE/EvseV2G/tests/openssl_test.cpp.

struct EvpPkeyDeleter {
    void operator()(EVP_PKEY* p) const {
        EVP_PKEY_free(p);
    }
};
using pkey_ptr = std::unique_ptr<EVP_PKEY, EvpPkeyDeleter>;

std::vector<std::uint8_t> sha256(const std::uint8_t* data, std::size_t len) {
    std::vector<std::uint8_t> out(EVP_MAX_MD_SIZE);
    unsigned int outlen = 0;
    EVP_MD_CTX* ctx = EVP_MD_CTX_new();
    if (ctx == nullptr) {
        throw std::runtime_error("EVP_MD_CTX_new failed");
    }
    const bool ok = EVP_DigestInit_ex(ctx, EVP_sha256(), nullptr) == 1 &&
                    EVP_DigestUpdate(ctx, data, len) == 1 &&
                    EVP_DigestFinal_ex(ctx, out.data(), &outlen) == 1;
    EVP_MD_CTX_free(ctx);
    if (!ok) {
        throw std::runtime_error("SHA-256 computation failed");
    }
    out.resize(outlen);
    return out;
}

pkey_ptr load_private_key(const std::string& path, const std::string& password) {
    BIO* bio = BIO_new_file(path.c_str(), "r");
    if (bio == nullptr) {
        throw std::runtime_error("cannot open private key file '" + path + "'");
    }
    // With a null callback, OpenSSL treats the 'u' argument as the passphrase.
    void* pw = password.empty() ? nullptr : const_cast<char*>(password.c_str());
    EVP_PKEY* pkey = PEM_read_bio_PrivateKey(bio, nullptr, nullptr, pw);
    BIO_free(bio);
    if (pkey == nullptr) {
        throw std::runtime_error("cannot load private key '" + path + "' (wrong password?)");
    }
    return pkey_ptr(pkey);
}

// ECDSA-sign an already-computed digest and return the raw 64-byte r||s form
// (each component 0-padded to 32 bytes), matching iso2_SignatureValue CONTENT.
std::vector<std::uint8_t> ecdsa_sign_rs(EVP_PKEY* pkey, const std::vector<std::uint8_t>& digest) {
    EVP_PKEY_CTX* ctx = EVP_PKEY_CTX_new(pkey, nullptr);
    if (ctx == nullptr) {
        throw std::runtime_error("EVP_PKEY_CTX_new failed");
    }
    std::size_t siglen = 0;
    std::vector<std::uint8_t> der;
    bool ok = EVP_PKEY_sign_init(ctx) == 1 &&
              EVP_PKEY_sign(ctx, nullptr, &siglen, digest.data(), digest.size()) == 1;
    if (ok) {
        der.resize(siglen);
        ok = EVP_PKEY_sign(ctx, der.data(), &siglen, digest.data(), digest.size()) == 1;
        der.resize(siglen);
    }
    EVP_PKEY_CTX_free(ctx);
    if (!ok) {
        throw std::runtime_error("ECDSA sign failed");
    }
    const unsigned char* p = der.data();
    ECDSA_SIG* sig = d2i_ECDSA_SIG(nullptr, &p, static_cast<long>(der.size()));
    if (sig == nullptr) {
        throw std::runtime_error("d2i_ECDSA_SIG failed");
    }
    const BIGNUM* r = nullptr;
    const BIGNUM* s = nullptr;
    ECDSA_SIG_get0(sig, &r, &s);
    std::vector<std::uint8_t> out(64, 0);
    const bool bn_ok = BN_bn2binpad(r, out.data(), 32) == 32 && BN_bn2binpad(s, out.data() + 32, 32) == 32;
    ECDSA_SIG_free(sig);
    if (!bn_ok) {
        throw std::runtime_error("BN_bn2binpad failed");
    }
    return out;
}

// Verify a raw r||s signature over a digest (used by the sign self-test).
bool ecdsa_verify_rs(EVP_PKEY* pkey, const std::vector<std::uint8_t>& digest,
                     const std::vector<std::uint8_t>& rs) {
    if (rs.size() != 64) {
        return false;
    }
    BIGNUM* r = BN_bin2bn(rs.data(), 32, nullptr);
    BIGNUM* s = BN_bin2bn(rs.data() + 32, 32, nullptr);
    ECDSA_SIG* sig = ECDSA_SIG_new();
    if (r == nullptr || s == nullptr || sig == nullptr || ECDSA_SIG_set0(sig, r, s) != 1) {
        BN_free(r);
        BN_free(s);
        ECDSA_SIG_free(sig);
        return false;
    }
    unsigned char* der = nullptr;
    const int derlen = i2d_ECDSA_SIG(sig, &der);
    bool ok = false;
    if (derlen > 0) {
        EVP_PKEY_CTX* ctx = EVP_PKEY_CTX_new(pkey, nullptr);
        if (ctx != nullptr && EVP_PKEY_verify_init(ctx) == 1) {
            ok = EVP_PKEY_verify(ctx, der, derlen, digest.data(), digest.size()) == 1;
        }
        EVP_PKEY_CTX_free(ctx);
    }
    OPENSSL_free(der);
    ECDSA_SIG_free(sig);
    return ok;
}

// SHA-256 over the EXI fragment of a filled AuthorizationReq (== the SECC's
// Reference[0].DigestValue input).
std::vector<std::uint8_t> auth_req_fragment_digest(const iso2_AuthorizationReqType& req) {
    iso2_exiFragment frag{}; // value-init clears the union _isUsed flags
    frag.AuthorizationReq_isUsed = 1;
    frag.AuthorizationReq = req;
    std::uint8_t buffer[EXI_BUFFER_SIZE];
    exi_bitstream_t stream;
    exi_bitstream_init(&stream, buffer, sizeof(buffer), 0, nullptr);
    if (encode_iso2_exiFragment(&stream, &frag) != EXI_ERROR__NO_ERROR) {
        throw std::runtime_error("encode_iso2_exiFragment(AuthorizationReq) failed");
    }
    return sha256(buffer, exi_bitstream_get_length(&stream));
}

// Build the SignedInfo for a given reference digest, apply the [V2G2-771]
// clearing exactly as check_iso2_signature does, encode the xmldsigFragment and
// return its SHA-256 (the value that gets ECDSA-signed). Also leaves the filled
// SignedInfo in `signed_info` for transmission.
std::vector<std::uint8_t> signed_info_digest(iso2_SignedInfoType& signed_info,
                                             const std::string& reference_uri,
                                             const std::vector<std::uint8_t>& ref_digest) {
    set_cb_string(signed_info.CanonicalizationMethod.Algorithm, "http://www.w3.org/TR/canonical-exi/");
    set_cb_string(signed_info.SignatureMethod.Algorithm, "http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256");
    signed_info.Reference.arrayLen = 1;
    auto& ref = signed_info.Reference.array[0];
    ref.URI_isUsed = 1;
    set_cb_string(ref.URI, reference_uri);
    ref.Transforms_isUsed = 1;
    set_cb_string(ref.Transforms.Transform.Algorithm, "http://www.w3.org/TR/canonical-exi/");
    set_cb_string(ref.DigestMethod.Algorithm, "http://www.w3.org/2001/04/xmlenc#sha256");
    set_cb_bytes(ref.DigestValue, ref_digest);

    // Encode SignedInfo with the [V2G2-771] optional fields cleared -- the exact
    // shape the SECC re-encodes before hashing (crypto_openssl.cpp).
    iso2_xmldsigFragment sigfrag{}; // value-init clears the union _isUsed flags
    sigfrag.SignedInfo_isUsed = 1;
    sigfrag.SignedInfo = signed_info;
    sigfrag.SignedInfo.Id_isUsed = 0;
    sigfrag.SignedInfo.CanonicalizationMethod.ANY_isUsed = 0;
    sigfrag.SignedInfo.SignatureMethod.HMACOutputLength_isUsed = 0;
    sigfrag.SignedInfo.SignatureMethod.ANY_isUsed = 0;
    for (std::uint16_t i = 0; i < sigfrag.SignedInfo.Reference.arrayLen; ++i) {
        auto& r = sigfrag.SignedInfo.Reference.array[i];
        r.Type_isUsed = 0;
        r.Transforms.Transform.ANY_isUsed = 0;
        r.Transforms.Transform.XPath_isUsed = 0;
        r.DigestMethod.ANY_isUsed = 0;
    }
    std::uint8_t buffer[EXI_BUFFER_SIZE];
    exi_bitstream_t stream;
    exi_bitstream_init(&stream, buffer, sizeof(buffer), 0, nullptr);
    if (encode_iso2_xmldsigFragment(&stream, &sigfrag) != EXI_ERROR__NO_ERROR) {
        throw std::runtime_error("encode_iso2_xmldsigFragment(SignedInfo) failed");
    }
    return sha256(buffer, exi_bitstream_get_length(&stream));
}

// Fill Header.Signature so a signed AuthorizationReq verifies at the SECC.
void sign_authorization_req(iso2_MessageHeaderType& header, const iso2_AuthorizationReqType& req,
                            const std::string& reference_id, EVP_PKEY* pkey, bool corrupt_digest = false) {
    auto& sig = header.Signature; // header struct already value-initialised (zeroed)
    auto ref_digest = auth_req_fragment_digest(req);
    // Negative tests (e.g. body tampered after signing): flip a digest byte so the SignedInfo
    // Reference no longer matches the transmitted element -> the SECC rejects the signature.
    if (corrupt_digest and not ref_digest.empty()) {
        ref_digest[0] ^= 0xFFU;
    }
    const auto si_digest = signed_info_digest(sig.SignedInfo, "#" + reference_id, ref_digest);
    const auto rs = ecdsa_sign_rs(pkey, si_digest);
    set_cb_bytes(sig.SignatureValue.CONTENT, rs);
    header.Signature_isUsed = 1;
}

// ---------------------------------------------------------------------------
// ISO 15118-2 PnC CertificateInstallation signing
// ---------------------------------------------------------------------------
// SHA-256 over an already-populated iso2_exiFragment (the value that becomes a
// SignedInfo Reference DigestValue).
std::vector<std::uint8_t> exi_fragment_digest(iso2_exiFragment frag) {
    std::uint8_t buffer[EXI_BUFFER_SIZE];
    exi_bitstream_t stream;
    exi_bitstream_init(&stream, buffer, sizeof(buffer), 0, nullptr);
    if (encode_iso2_exiFragment(&stream, &frag) != EXI_ERROR__NO_ERROR) {
        throw std::runtime_error("encode_iso2_exiFragment failed");
    }
    return sha256(buffer, exi_bitstream_get_length(&stream));
}

// Build a multi-reference SignedInfo (one Reference per signed element) and
// return its canonical-EXI SHA-256 (the value that gets ECDSA-signed). Mirrors
// signed_info_digest but for the CertificateInstallationRes signature, which
// covers four elements. refs is a list of (reference_uri, fragment_digest).
std::vector<std::uint8_t> signed_info_digest_multi(
    iso2_SignedInfoType& signed_info,
    const std::vector<std::pair<std::string, std::vector<std::uint8_t>>>& refs) {
    if (refs.empty() || refs.size() > iso2_ReferenceType_4_ARRAY_SIZE) {
        throw std::runtime_error("signed_info_digest_multi: bad reference count");
    }
    set_cb_string(signed_info.CanonicalizationMethod.Algorithm, "http://www.w3.org/TR/canonical-exi/");
    set_cb_string(signed_info.SignatureMethod.Algorithm, "http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256");
    signed_info.Reference.arrayLen = static_cast<std::uint16_t>(refs.size());
    for (std::size_t i = 0; i < refs.size(); ++i) {
        auto& ref = signed_info.Reference.array[i];
        ref.URI_isUsed = 1;
        set_cb_string(ref.URI, refs[i].first);
        ref.Transforms_isUsed = 1;
        set_cb_string(ref.Transforms.Transform.Algorithm, "http://www.w3.org/TR/canonical-exi/");
        set_cb_string(ref.DigestMethod.Algorithm, "http://www.w3.org/2001/04/xmlenc#sha256");
        set_cb_bytes(ref.DigestValue, refs[i].second);
    }

    iso2_xmldsigFragment sigfrag{}; // value-init clears the union _isUsed flags
    sigfrag.SignedInfo_isUsed = 1;
    sigfrag.SignedInfo = signed_info;
    sigfrag.SignedInfo.Id_isUsed = 0;
    sigfrag.SignedInfo.CanonicalizationMethod.ANY_isUsed = 0;
    sigfrag.SignedInfo.SignatureMethod.HMACOutputLength_isUsed = 0;
    sigfrag.SignedInfo.SignatureMethod.ANY_isUsed = 0;
    for (std::uint16_t i = 0; i < sigfrag.SignedInfo.Reference.arrayLen; ++i) {
        auto& r = sigfrag.SignedInfo.Reference.array[i];
        r.Type_isUsed = 0;
        r.Transforms.Transform.ANY_isUsed = 0;
        r.Transforms.Transform.XPath_isUsed = 0;
        r.DigestMethod.ANY_isUsed = 0;
    }
    std::uint8_t buffer[EXI_BUFFER_SIZE];
    exi_bitstream_t stream;
    exi_bitstream_init(&stream, buffer, sizeof(buffer), 0, nullptr);
    if (encode_iso2_xmldsigFragment(&stream, &sigfrag) != EXI_ERROR__NO_ERROR) {
        throw std::runtime_error("encode_iso2_xmldsigFragment(SignedInfo, multi) failed");
    }
    return sha256(buffer, exi_bitstream_get_length(&stream));
}

// SHA-256 over the EXI fragment of a filled CertificateInstallationReq (the
// SECC's Reference[0].DigestValue input when verifying the OEM-prov signature).
std::vector<std::uint8_t> cert_install_req_fragment_digest(const iso2_CertificateInstallationReqType& req) {
    iso2_exiFragment frag{};
    frag.CertificateInstallationReq_isUsed = 1;
    frag.CertificateInstallationReq = req;
    return exi_fragment_digest(frag);
}

// Fill Header.Signature so a signed CertificateInstallationReq verifies (signed
// with the OEM provisioning leaf key -- same one-reference scheme as the signed
// AuthorizationReq).
void sign_certificate_installation_req(iso2_MessageHeaderType& header,
                                       const iso2_CertificateInstallationReqType& req,
                                       const std::string& reference_id, EVP_PKEY* pkey) {
    auto& sig = header.Signature;
    const auto ref_digest = cert_install_req_fragment_digest(req);
    const auto si_digest = signed_info_digest(sig.SignedInfo, "#" + reference_id, ref_digest);
    const auto rs = ecdsa_sign_rs(pkey, si_digest);
    set_cb_bytes(sig.SignatureValue.CONTENT, rs);
    header.Signature_isUsed = 1;
}

// Fill Header.Signature for a CertificateInstallationRes as a CPS/SA would: the
// signature covers four elements (ContractSignatureCertChain,
// ContractSignatureEncryptedPrivateKey, DHpublickey, eMAID), each hashed as its
// own exiFragment and referenced by its Id, signed with the CPS/provisioning
// leaf key.
void sign_certificate_installation_res(iso2_MessageHeaderType& header,
                                       const iso2_CertificateInstallationResType& res, EVP_PKEY* pkey) {
    std::vector<std::pair<std::string, std::vector<std::uint8_t>>> refs;
    {
        iso2_exiFragment f{};
        f.ContractSignatureCertChain_isUsed = 1;
        f.ContractSignatureCertChain = res.ContractSignatureCertChain;
        refs.emplace_back("#" + std::string(res.ContractSignatureCertChain.Id.characters,
                                            res.ContractSignatureCertChain.Id.charactersLen),
                          exi_fragment_digest(f));
    }
    {
        iso2_exiFragment f{};
        f.ContractSignatureEncryptedPrivateKey_isUsed = 1;
        f.ContractSignatureEncryptedPrivateKey = res.ContractSignatureEncryptedPrivateKey;
        refs.emplace_back("#" + std::string(res.ContractSignatureEncryptedPrivateKey.Id.characters,
                                            res.ContractSignatureEncryptedPrivateKey.Id.charactersLen),
                          exi_fragment_digest(f));
    }
    {
        iso2_exiFragment f{};
        f.DHpublickey_isUsed = 1;
        f.DHpublickey = res.DHpublickey;
        refs.emplace_back("#" + std::string(res.DHpublickey.Id.characters, res.DHpublickey.Id.charactersLen),
                          exi_fragment_digest(f));
    }
    {
        iso2_exiFragment f{};
        f.eMAID_isUsed = 1;
        f.eMAID = res.eMAID;
        refs.emplace_back("#" + std::string(res.eMAID.Id.characters, res.eMAID.Id.charactersLen),
                          exi_fragment_digest(f));
    }
    auto& sig = header.Signature;
    const auto si_digest = signed_info_digest_multi(sig.SignedInfo, refs);
    const auto rs = ecdsa_sign_rs(pkey, si_digest);
    set_cb_bytes(sig.SignatureValue.CONTENT, rs);
    header.Signature_isUsed = 1;
}

// -- CertificateInstallation JSON<->cbv2g field helpers ---------------------
std::vector<std::uint8_t> cert_update_req_fragment_digest(const iso2_CertificateUpdateReqType& req) {
    iso2_exiFragment frag{};
    frag.CertificateUpdateReq_isUsed = 1;
    frag.CertificateUpdateReq = req;
    return exi_fragment_digest(frag);
}

// Fill Header.Signature so a signed CertificateUpdateReq verifies (signed with the contract leaf key --
// same one-reference scheme as the signed CertificateInstallationReq/AuthorizationReq).
void sign_certificate_update_req(iso2_MessageHeaderType& header, const iso2_CertificateUpdateReqType& req,
                                 const std::string& reference_id, EVP_PKEY* pkey) {
    auto& sig = header.Signature;
    const auto ref_digest = cert_update_req_fragment_digest(req);
    const auto si_digest = signed_info_digest(sig.SignedInfo, "#" + reference_id, ref_digest);
    const auto rs = ecdsa_sign_rs(pkey, si_digest);
    set_cb_bytes(sig.SignatureValue.CONTENT, rs);
    header.Signature_isUsed = 1;
}

// Fill Header.Signature for a CertificateUpdateRes exactly as for CertificateInstallationRes: the
// signature covers the same four elements, each hashed as its own exiFragment and referenced by its Id.
void sign_certificate_update_res(iso2_MessageHeaderType& header, const iso2_CertificateUpdateResType& res,
                                 EVP_PKEY* pkey) {
    std::vector<std::pair<std::string, std::vector<std::uint8_t>>> refs;
    {
        iso2_exiFragment f{};
        f.ContractSignatureCertChain_isUsed = 1;
        f.ContractSignatureCertChain = res.ContractSignatureCertChain;
        refs.emplace_back("#" + std::string(res.ContractSignatureCertChain.Id.characters,
                                            res.ContractSignatureCertChain.Id.charactersLen),
                          exi_fragment_digest(f));
    }
    {
        iso2_exiFragment f{};
        f.ContractSignatureEncryptedPrivateKey_isUsed = 1;
        f.ContractSignatureEncryptedPrivateKey = res.ContractSignatureEncryptedPrivateKey;
        refs.emplace_back("#" + std::string(res.ContractSignatureEncryptedPrivateKey.Id.characters,
                                            res.ContractSignatureEncryptedPrivateKey.Id.charactersLen),
                          exi_fragment_digest(f));
    }
    {
        iso2_exiFragment f{};
        f.DHpublickey_isUsed = 1;
        f.DHpublickey = res.DHpublickey;
        refs.emplace_back("#" + std::string(res.DHpublickey.Id.characters, res.DHpublickey.Id.charactersLen),
                          exi_fragment_digest(f));
    }
    {
        iso2_exiFragment f{};
        f.eMAID_isUsed = 1;
        f.eMAID = res.eMAID;
        refs.emplace_back("#" + std::string(res.eMAID.Id.characters, res.eMAID.Id.charactersLen),
                          exi_fragment_digest(f));
    }
    auto& sig = header.Signature;
    const auto si_digest = signed_info_digest_multi(sig.SignedInfo, refs);
    const auto rs = ecdsa_sign_rs(pkey, si_digest);
    set_cb_bytes(sig.SignatureValue.CONTENT, rs);
    header.Signature_isUsed = 1;
}

std::vector<std::uint8_t> metering_receipt_req_fragment_digest(const iso2_MeteringReceiptReqType& req) {
    iso2_exiFragment frag{};
    frag.MeteringReceiptReq_isUsed = 1;
    frag.MeteringReceiptReq = req;
    return exi_fragment_digest(frag);
}

// Fill Header.Signature so a signed MeteringReceiptReq verifies (PnC; signed with the contract leaf key
// over the MeteringReceiptReq fragment -- same one-reference scheme as the signed AuthorizationReq).
void sign_metering_receipt_req(iso2_MessageHeaderType& header, const iso2_MeteringReceiptReqType& req,
                               const std::string& reference_id, EVP_PKEY* pkey, bool corrupt_digest = false) {
    auto& sig = header.Signature;
    auto ref_digest = metering_receipt_req_fragment_digest(req);
    // Negative tests (body tampered / invalid MeterReading after signing): flip a digest byte so the
    // SignedInfo Reference no longer matches the transmitted MeteringReceiptReq -> FAILED_MeteringSignatureNotValid.
    if (corrupt_digest and not ref_digest.empty()) {
        ref_digest[0] ^= 0xFFU;
    }
    const auto si_digest = signed_info_digest(sig.SignedInfo, "#" + reference_id, ref_digest);
    const auto rs = ecdsa_sign_rs(pkey, si_digest);
    set_cb_bytes(sig.SignatureValue.CONTENT, rs);
    header.Signature_isUsed = 1;
}

void fill_cert_chain(iso2_CertificateChainType& out, const json& j) {
    if (j.contains("Id")) {
        set_cb_string(out.Id, j.at("Id").get<std::string>());
        out.Id_isUsed = 1;
    }
    set_cb_bytes(out.Certificate, from_hex(j.at("Certificate").get<std::string>()));
    if (j.contains("SubCertificates")) {
        const auto& subs = j.at("SubCertificates");
        if (subs.size() > iso2_certificateType_4_ARRAY_SIZE) {
            throw std::runtime_error("SubCertificates exceeds schema maximum (4)");
        }
        auto& sub = out.SubCertificates;
        sub.Certificate.arrayLen = static_cast<std::uint16_t>(subs.size());
        for (std::size_t i = 0; i < subs.size(); ++i) {
            set_cb_bytes(sub.Certificate.array[i], from_hex(subs[i].get<std::string>()));
        }
        out.SubCertificates_isUsed = 1;
    }
}

void fill_root_cert_ids(iso2_ListOfRootCertificateIDsType& out, const json& arr) {
    if (arr.size() > iso2_X509IssuerSerialType_5_ARRAY_SIZE) {
        throw std::runtime_error("ListOfRootCertificateIDs exceeds schema maximum (5)");
    }
    out.RootCertificateID.arrayLen = static_cast<std::uint16_t>(arr.size());
    for (std::size_t i = 0; i < arr.size(); ++i) {
        auto& id = out.RootCertificateID.array[i];
        set_cb_string(id.X509IssuerName, arr[i].at("X509IssuerName").get<std::string>());
        const std::int64_t serial = arr[i].value("X509SerialNumber", std::int64_t{0});
        exi_basetypes_convert_64_to_signed(&id.X509SerialNumber, serial);
    }
}

// ===========================================================================
// app-handshake (SupportedAppProtocol)
// ===========================================================================
json encode_apphand(const json& msg) {
    appHand_exiDocument doc{}; // value-init: clears the union _isUsed flags

    if (msg.contains("supportedAppProtocolReq")) {
        const auto& req = msg.at("supportedAppProtocolReq");
        init_appHand_supportedAppProtocolReq(&doc.supportedAppProtocolReq);
        auto& ap = doc.supportedAppProtocolReq.AppProtocol;
        const auto& protocols = req.at("AppProtocol");
        if (protocols.size() > appHand_AppProtocolType_5_ARRAY_SIZE) {
            throw std::runtime_error("AppProtocol list exceeds schema maximum (5)");
        }
        ap.arrayLen = static_cast<std::uint16_t>(protocols.size());
        for (std::size_t i = 0; i < protocols.size(); ++i) {
            const auto& p = protocols[i];
            auto& out = ap.array[i];
            const std::string ns = p.at("ProtocolNamespace").get<std::string>();
            if (ns.size() > sizeof(out.ProtocolNamespace.characters)) {
                throw std::runtime_error("ProtocolNamespace too long");
            }
            std::memcpy(out.ProtocolNamespace.characters, ns.data(), ns.size());
            out.ProtocolNamespace.charactersLen = static_cast<std::uint16_t>(ns.size());
            out.VersionNumberMajor = p.at("VersionNumberMajor").get<std::uint32_t>();
            out.VersionNumberMinor = p.at("VersionNumberMinor").get<std::uint32_t>();
            out.SchemaID = p.at("SchemaID").get<std::uint8_t>();
            out.Priority = p.at("Priority").get<std::uint8_t>();
        }
        doc.supportedAppProtocolReq_isUsed = 1;
    } else if (msg.contains("supportedAppProtocolRes")) {
        const auto& res = msg.at("supportedAppProtocolRes");
        doc.supportedAppProtocolRes.ResponseCode =
            static_cast<appHand_responseCodeType>(res.at("ResponseCode").get<int>());
        if (res.contains("SchemaID")) {
            doc.supportedAppProtocolRes.SchemaID = res.at("SchemaID").get<std::uint8_t>();
            doc.supportedAppProtocolRes.SchemaID_isUsed = 1;
        }
        doc.supportedAppProtocolRes_isUsed = 1;
    } else {
        throw std::runtime_error("apphand encode: no known message in 'msg'");
    }

    std::uint8_t buffer[EXI_BUFFER_SIZE];
    exi_bitstream_t stream;
    exi_bitstream_init(&stream, buffer, sizeof(buffer), 0, nullptr);
    const int rc = encode_appHand_exiDocument(&stream, &doc);
    if (rc != EXI_ERROR__NO_ERROR) {
        return json{{"ok", false}, {"error", "encode_appHand_exiDocument failed"}, {"rc", rc}};
    }
    return json{{"ok", true}, {"hex", to_hex(buffer, exi_bitstream_get_length(&stream))}};
}

json decode_apphand(const std::string& hex) {
    auto bytes = from_hex(hex);
    appHand_exiDocument doc{};
    exi_bitstream_t stream;
    exi_bitstream_init(&stream, bytes.data(), bytes.size(), 0, nullptr);
    const int rc = decode_appHand_exiDocument(&stream, &doc);
    if (rc != EXI_ERROR__NO_ERROR) {
        return json{{"ok", false}, {"error", "decode_appHand_exiDocument failed"}, {"rc", rc}};
    }

    json out{{"ok", true}, {"proto", "apphand"}};
    if (doc.supportedAppProtocolReq_isUsed) {
        json protocols = json::array();
        const auto& ap = doc.supportedAppProtocolReq.AppProtocol;
        for (std::uint16_t i = 0; i < ap.arrayLen; ++i) {
            const auto& p = ap.array[i];
            protocols.push_back({
                {"ProtocolNamespace", std::string(p.ProtocolNamespace.characters, p.ProtocolNamespace.charactersLen)},
                {"VersionNumberMajor", p.VersionNumberMajor},
                {"VersionNumberMinor", p.VersionNumberMinor},
                {"SchemaID", p.SchemaID},
                {"Priority", p.Priority},
            });
        }
        out["name"] = "supportedAppProtocolReq";
        out["msg"] = {{"AppProtocol", protocols}};
    } else if (doc.supportedAppProtocolRes_isUsed) {
        const auto& res = doc.supportedAppProtocolRes;
        json m{
            {"ResponseCode", apphand_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
        };
        if (res.SchemaID_isUsed) {
            m["SchemaID"] = res.SchemaID;
        }
        out["name"] = "supportedAppProtocolRes";
        out["msg"] = m;
    } else {
        out["ok"] = false;
        out["error"] = "apphand decode: no known message present";
    }
    return out;
}

// ===========================================================================
// ISO 15118-2 (Header + Body)
// ===========================================================================
void fill_iso2_header(const json& msg, iso2_MessageHeaderType& header) {
    // SessionID: 8-byte hexBinary. Default: all-zero (SessionSetupReq convention).
    std::vector<std::uint8_t> session_id(iso2_sessionIDType_BYTES_SIZE, 0);
    if (msg.contains("Header") && msg.at("Header").contains("SessionID")) {
        session_id = from_hex(msg.at("Header").at("SessionID").get<std::string>());
    }
    if (session_id.size() > sizeof(header.SessionID.bytes)) {
        throw std::runtime_error("SessionID too long");
    }
    std::memcpy(header.SessionID.bytes, session_id.data(), session_id.size());
    header.SessionID.bytesLen = static_cast<std::uint16_t>(session_id.size());
}

json encode_iso2(const json& msg) {
    iso2_exiDocument doc{}; // value-init: clears the union _isUsed flags
    fill_iso2_header(msg, doc.V2G_Message.Header);
    auto& body = doc.V2G_Message.Body;
    const auto& body_in = msg.at("Body");

    if (body_in.contains("SessionSetupReq")) {
        const auto& req = body_in.at("SessionSetupReq");
        auto evcc = from_hex(req.at("EVCCID").get<std::string>());
        if (evcc.size() > sizeof(body.SessionSetupReq.EVCCID.bytes)) {
            throw std::runtime_error("EVCCID too long");
        }
        std::memcpy(body.SessionSetupReq.EVCCID.bytes, evcc.data(), evcc.size());
        body.SessionSetupReq.EVCCID.bytesLen = static_cast<std::uint16_t>(evcc.size());
        body.SessionSetupReq_isUsed = 1;
    } else if (body_in.contains("ServiceDiscoveryReq")) {
        // Optional ServiceScope / ServiceCategory (both left unused by default:
        // a valid, minimal ServiceDiscoveryReq, also used out-of-sequence by
        // SessionSetup_002). Overrides may set either.
        const auto& req = body_in.at("ServiceDiscoveryReq");
        if (req.contains("ServiceScope")) {
            set_cb_string(body.ServiceDiscoveryReq.ServiceScope,
                          req.at("ServiceScope").get<std::string>());
            body.ServiceDiscoveryReq.ServiceScope_isUsed = 1;
        }
        if (req.contains("ServiceCategory")) {
            body.ServiceDiscoveryReq.ServiceCategory =
                iso2_service_category_from(req.at("ServiceCategory"));
            body.ServiceDiscoveryReq.ServiceCategory_isUsed = 1;
        }
        body.ServiceDiscoveryReq_isUsed = 1;
    } else if (body_in.contains("ServiceDetailReq")) {
        const auto& req = body_in.at("ServiceDetailReq");
        body.ServiceDetailReq.ServiceID = req.at("ServiceID").get<std::uint16_t>();
        body.ServiceDetailReq_isUsed = 1;
    } else if (body_in.contains("PaymentServiceSelectionReq")) {
        const auto& req = body_in.at("PaymentServiceSelectionReq");
        body.PaymentServiceSelectionReq.SelectedPaymentOption =
            iso2_payment_option_from(req.at("SelectedPaymentOption"));
        auto& list = body.PaymentServiceSelectionReq.SelectedServiceList.SelectedService;
        const auto& services = req.at("SelectedServiceList");
        if (services.size() > iso2_SelectedServiceType_16_ARRAY_SIZE) {
            throw std::runtime_error("SelectedServiceList exceeds schema maximum (16)");
        }
        list.arrayLen = static_cast<std::uint16_t>(services.size());
        for (std::size_t i = 0; i < services.size(); ++i) {
            const auto& s = services[i];
            list.array[i].ServiceID = s.at("ServiceID").get<std::uint16_t>();
            if (s.contains("ParameterSetID")) {
                list.array[i].ParameterSetID = s.at("ParameterSetID").get<std::int16_t>();
                list.array[i].ParameterSetID_isUsed = 1;
            }
        }
        body.PaymentServiceSelectionReq_isUsed = 1;
    } else if (body_in.contains("PaymentDetailsReq")) {
        // PnC (contract cert chain): eMAID + the ContractSignatureCertChain,
        // which carries the contract leaf certificate and, for a real chain, the
        // MO sub-CA certificates in SubCertificates (leaf-nearest first). The
        // SECC verifies leaf + SubCertificates against its MO/V2G trust anchors.
        const auto& req = body_in.at("PaymentDetailsReq");
        set_cb_string(body.PaymentDetailsReq.eMAID, req.at("eMAID").get<std::string>());
        auto& chain = body.PaymentDetailsReq.ContractSignatureCertChain;
        if (req.contains("Id")) {
            set_cb_string(chain.Id, req.at("Id").get<std::string>());
            chain.Id_isUsed = 1;
        }
        set_cb_bytes(chain.Certificate,
                     from_hex(req.at("Certificate").get<std::string>()));
        if (req.contains("SubCertificates")) {
            const auto& subs = req.at("SubCertificates");
            if (subs.size() > iso2_certificateType_4_ARRAY_SIZE) {
                throw std::runtime_error("SubCertificates exceeds schema maximum (4)");
            }
            auto& sub = chain.SubCertificates;
            sub.Certificate.arrayLen = static_cast<std::uint16_t>(subs.size());
            for (std::size_t i = 0; i < subs.size(); ++i) {
                set_cb_bytes(sub.Certificate.array[i], from_hex(subs[i].get<std::string>()));
            }
            chain.SubCertificates_isUsed = 1;
        }
        body.PaymentDetailsReq_isUsed = 1;
    } else if (body_in.contains("AuthorizationReq")) {
        // eIM: empty AuthorizationReq (no Id, no GenChallenge). PnC sets both and
        // a "Sign" block (contract-leaf key path + password); the bridge then
        // fills Header.Signature over the AuthorizationReq (see
        // sign_authorization_req). Overrides may add any of these.
        const auto& req = body_in.at("AuthorizationReq");
        if (req.contains("Id")) {
            set_cb_string(body.AuthorizationReq.Id, req.at("Id").get<std::string>());
            body.AuthorizationReq.Id_isUsed = 1;
        }
        if (req.contains("GenChallenge")) {
            set_cb_bytes(body.AuthorizationReq.GenChallenge,
                         from_hex(req.at("GenChallenge").get<std::string>()));
            body.AuthorizationReq.GenChallenge_isUsed = 1;
        }
        body.AuthorizationReq_isUsed = 1;
        if (req.contains("Sign")) {
            const auto& s = req.at("Sign");
            const std::string ref_id =
                body.AuthorizationReq.Id_isUsed
                    ? std::string(body.AuthorizationReq.Id.characters, body.AuthorizationReq.Id.charactersLen)
                    : std::string("ID1");
            auto pkey = load_private_key(s.at("key_path").get<std::string>(),
                                         s.value("key_password", std::string("")));
            sign_authorization_req(doc.V2G_Message.Header, body.AuthorizationReq, ref_id, pkey.get(),
                                   s.value("corrupt_digest", false));
        }
    } else if (body_in.contains("CertificateInstallationReq")) {
        // PnC provisioning (EV side): OEMProvisioningCert + ListOfRootCertificateIDs,
        // Header.Signature over the CertificateInstallationReq fragment signed with
        // the OEM provisioning leaf key (Sign block). The SECC relays this request
        // to its provisioning backend (CPS) verbatim.
        const auto& req = body_in.at("CertificateInstallationReq");
        auto& ci = body.CertificateInstallationReq;
        const std::string id = req.value("Id", std::string("id1"));
        set_cb_string(ci.Id, id);
        set_cb_bytes(ci.OEMProvisioningCert, from_hex(req.at("OEMProvisioningCert").get<std::string>()));
        fill_root_cert_ids(ci.ListOfRootCertificateIDs, req.at("ListOfRootCertificateIDs"));
        body.CertificateInstallationReq_isUsed = 1;
        if (req.contains("Sign")) {
            const auto& s = req.at("Sign");
            auto pkey = load_private_key(s.at("key_path").get<std::string>(),
                                         s.value("key_password", std::string("")));
            sign_certificate_installation_req(doc.V2G_Message.Header, ci, id, pkey.get());
        }
    } else if (body_in.contains("CertificateInstallationRes")) {
        // PnC provisioning (CPS/SA side, used by the SIL provisioning responder):
        // the full CertificateInstallationRes the SECC relays back to the EV.
        // Optional Sign block signs it with the CPS/provisioning leaf key.
        const auto& res = body_in.at("CertificateInstallationRes");
        auto& ci = body.CertificateInstallationRes;
        ci.ResponseCode = iso2_response_code_from(res.value("ResponseCode", std::string("OK")));
        fill_cert_chain(ci.SAProvisioningCertificateChain, res.at("SAProvisioningCertificateChain"));
        fill_cert_chain(ci.ContractSignatureCertChain, res.at("ContractSignatureCertChain"));
        {
            const auto& k = res.at("ContractSignatureEncryptedPrivateKey");
            set_cb_string(ci.ContractSignatureEncryptedPrivateKey.Id,
                          k.value("Id", std::string("contractkey")));
            set_cb_bytes(ci.ContractSignatureEncryptedPrivateKey.CONTENT,
                         from_hex(k.at("CONTENT").get<std::string>()));
        }
        {
            const auto& d = res.at("DHpublickey");
            set_cb_string(ci.DHpublickey.Id, d.value("Id", std::string("dhpublickey")));
            set_cb_bytes(ci.DHpublickey.CONTENT, from_hex(d.at("CONTENT").get<std::string>()));
        }
        {
            const auto& e = res.at("eMAID");
            set_cb_string(ci.eMAID.Id, e.value("Id", std::string("emaid")));
            set_cb_string(ci.eMAID.CONTENT, e.at("CONTENT").get<std::string>());
        }
        body.CertificateInstallationRes_isUsed = 1;
        if (res.contains("Sign")) {
            const auto& s = res.at("Sign");
            auto pkey = load_private_key(s.at("key_path").get<std::string>(),
                                         s.value("key_password", std::string("")));
            sign_certificate_installation_res(doc.V2G_Message.Header, ci, pkey.get());
        }
    } else if (body_in.contains("CertificateUpdateReq")) {
        // PnC contract renewal (EV side): eMAID + the existing ContractSignatureCertChain +
        // ListOfRootCertificateIDs, Header.Signature over the CertificateUpdateReq fragment signed with
        // the contract leaf key (Sign block). The SECC relays this request to its backend verbatim.
        const auto& req = body_in.at("CertificateUpdateReq");
        auto& cu = body.CertificateUpdateReq;
        const std::string id = req.value("Id", std::string("id1"));
        set_cb_string(cu.Id, id); // Id is a mandatory attribute on CertificateUpdateReq (no _isUsed)
        set_cb_string(cu.eMAID, req.at("eMAID").get<std::string>());
        fill_cert_chain(cu.ContractSignatureCertChain, req.at("ContractSignatureCertChain"));
        fill_root_cert_ids(cu.ListOfRootCertificateIDs, req.at("ListOfRootCertificateIDs"));
        body.CertificateUpdateReq_isUsed = 1;
        if (req.contains("Sign")) {
            const auto& s = req.at("Sign");
            auto pkey = load_private_key(s.at("key_path").get<std::string>(),
                                         s.value("key_password", std::string("")));
            sign_certificate_update_req(doc.V2G_Message.Header, cu, id, pkey.get());
        }
    } else if (body_in.contains("CertificateUpdateRes")) {
        // PnC contract renewal response (CPS/SA side, used by the SIL provisioning responder): same
        // shape as CertificateInstallationRes plus an optional RetryCounter.
        const auto& res = body_in.at("CertificateUpdateRes");
        auto& cu = body.CertificateUpdateRes;
        cu.ResponseCode = iso2_response_code_from(res.value("ResponseCode", std::string("OK")));
        fill_cert_chain(cu.SAProvisioningCertificateChain, res.at("SAProvisioningCertificateChain"));
        fill_cert_chain(cu.ContractSignatureCertChain, res.at("ContractSignatureCertChain"));
        {
            const auto& k = res.at("ContractSignatureEncryptedPrivateKey");
            set_cb_string(cu.ContractSignatureEncryptedPrivateKey.Id, k.value("Id", std::string("contractkey")));
            set_cb_bytes(cu.ContractSignatureEncryptedPrivateKey.CONTENT, from_hex(k.at("CONTENT").get<std::string>()));
        }
        {
            const auto& d = res.at("DHpublickey");
            set_cb_string(cu.DHpublickey.Id, d.value("Id", std::string("dhpublickey")));
            set_cb_bytes(cu.DHpublickey.CONTENT, from_hex(d.at("CONTENT").get<std::string>()));
        }
        {
            const auto& e = res.at("eMAID");
            set_cb_string(cu.eMAID.Id, e.value("Id", std::string("emaid")));
            set_cb_string(cu.eMAID.CONTENT, e.at("CONTENT").get<std::string>());
        }
        if (res.contains("RetryCounter")) {
            cu.RetryCounter = res.at("RetryCounter").get<std::int16_t>();
            cu.RetryCounter_isUsed = 1;
        }
        body.CertificateUpdateRes_isUsed = 1;
        if (res.contains("Sign")) {
            const auto& s = res.at("Sign");
            auto pkey = load_private_key(s.at("key_path").get<std::string>(),
                                         s.value("key_password", std::string("")));
            sign_certificate_update_res(doc.V2G_Message.Header, cu, pkey.get());
        }
    } else if (body_in.contains("ChargeParameterDiscoveryReq")) {
        // DC ChargeParameterDiscoveryReq: RequestedEnergyTransferMode (mandatory)
        // + an optional DC_EVChargeParameter. A negative TC may omit the
        // DC_EVChargeParameter (FAILED_WrongChargeParameter) or set a wrong/AC
        // RequestedEnergyTransferMode (FAILED_WrongEnergyTransferMode).
        const auto& req = body_in.at("ChargeParameterDiscoveryReq");
        auto& cpd = body.ChargeParameterDiscoveryReq;
        if (req.contains("MaxEntriesSAScheduleTuple")) {
            cpd.MaxEntriesSAScheduleTuple = req.at("MaxEntriesSAScheduleTuple").get<std::uint16_t>();
            cpd.MaxEntriesSAScheduleTuple_isUsed = 1;
        }
        cpd.RequestedEnergyTransferMode =
            iso2_energy_transfer_mode_from(req.at("RequestedEnergyTransferMode"));
        if (req.contains("AC_EVChargeParameter")) {
            ac_ev_charge_parameter_from_json(cpd.AC_EVChargeParameter,
                                             req.at("AC_EVChargeParameter"));
            cpd.AC_EVChargeParameter_isUsed = 1;
        }
        if (req.contains("DC_EVChargeParameter")) {
            const auto& dc = req.at("DC_EVChargeParameter");
            auto& out = cpd.DC_EVChargeParameter;
            dc_ev_status_from_json(out.DC_EVStatus,
                                   dc.contains("DC_EVStatus") ? dc.at("DC_EVStatus") : json::object());
            pv_from_json(out.EVMaximumCurrentLimit, dc.at("EVMaximumCurrentLimit"));
            pv_from_json(out.EVMaximumVoltageLimit, dc.at("EVMaximumVoltageLimit"));
            if (dc.contains("EVMaximumPowerLimit")) {
                pv_from_json(out.EVMaximumPowerLimit, dc.at("EVMaximumPowerLimit"));
                out.EVMaximumPowerLimit_isUsed = 1;
            }
            if (dc.contains("EVEnergyCapacity")) {
                pv_from_json(out.EVEnergyCapacity, dc.at("EVEnergyCapacity"));
                out.EVEnergyCapacity_isUsed = 1;
            }
            if (dc.contains("EVEnergyRequest")) {
                pv_from_json(out.EVEnergyRequest, dc.at("EVEnergyRequest"));
                out.EVEnergyRequest_isUsed = 1;
            }
            if (dc.contains("FullSOC")) {
                out.FullSOC = static_cast<std::int8_t>(dc.at("FullSOC").get<int>());
                out.FullSOC_isUsed = 1;
            }
            if (dc.contains("BulkSOC")) {
                out.BulkSOC = static_cast<std::int8_t>(dc.at("BulkSOC").get<int>());
                out.BulkSOC_isUsed = 1;
            }
            if (dc.contains("DepartureTime")) {
                out.DepartureTime = dc.at("DepartureTime").get<std::uint32_t>();
                out.DepartureTime_isUsed = 1;
            }
            cpd.DC_EVChargeParameter_isUsed = 1;
        }
        body.ChargeParameterDiscoveryReq_isUsed = 1;
    } else if (body_in.contains("CableCheckReq")) {
        const auto& req = body_in.at("CableCheckReq");
        dc_ev_status_from_json(body.CableCheckReq.DC_EVStatus,
                               req.contains("DC_EVStatus") ? req.at("DC_EVStatus") : json::object());
        body.CableCheckReq_isUsed = 1;
    } else if (body_in.contains("PreChargeReq")) {
        const auto& req = body_in.at("PreChargeReq");
        dc_ev_status_from_json(body.PreChargeReq.DC_EVStatus,
                               req.contains("DC_EVStatus") ? req.at("DC_EVStatus") : json::object());
        pv_from_json(body.PreChargeReq.EVTargetVoltage, req.at("EVTargetVoltage"));
        pv_from_json(body.PreChargeReq.EVTargetCurrent, req.at("EVTargetCurrent"));
        body.PreChargeReq_isUsed = 1;
    } else if (body_in.contains("PowerDeliveryReq")) {
        // ChargeProgress (Start/Stop/Renegotiate) + SAScheduleTupleID (mandatory)
        // + optional ChargingProfile + optional DC_EVPowerDeliveryParameter.
        const auto& req = body_in.at("PowerDeliveryReq");
        auto& pd = body.PowerDeliveryReq;
        pd.ChargeProgress = iso2_charge_progress_from(req.at("ChargeProgress"));
        pd.SAScheduleTupleID = static_cast<std::uint8_t>(req.value("SAScheduleTupleID", 1));
        if (req.contains("ChargingProfile")) {
            charging_profile_from_json(pd.ChargingProfile, req.at("ChargingProfile"));
            pd.ChargingProfile_isUsed = 1;
        }
        if (req.contains("DC_EVPowerDeliveryParameter")) {
            dc_ev_power_delivery_parameter_from_json(
                pd.DC_EVPowerDeliveryParameter, req.at("DC_EVPowerDeliveryParameter"));
            pd.DC_EVPowerDeliveryParameter_isUsed = 1;
        }
        body.PowerDeliveryReq_isUsed = 1;
    } else if (body_in.contains("CurrentDemandReq")) {
        // DC charge-loop demand: DC_EVStatus + EVTargetVoltage/Current + mandatory
        // ChargingComplete + a set of optional limits / SoC-time fields.
        const auto& req = body_in.at("CurrentDemandReq");
        auto& cd = body.CurrentDemandReq;
        dc_ev_status_from_json(cd.DC_EVStatus,
                               req.contains("DC_EVStatus") ? req.at("DC_EVStatus") : json::object());
        pv_from_json(cd.EVTargetCurrent, req.at("EVTargetCurrent"));
        pv_from_json(cd.EVTargetVoltage, req.at("EVTargetVoltage"));
        cd.ChargingComplete = req.value("ChargingComplete", false) ? 1 : 0;
        if (req.contains("BulkChargingComplete")) {
            cd.BulkChargingComplete = req.at("BulkChargingComplete").get<bool>() ? 1 : 0;
            cd.BulkChargingComplete_isUsed = 1;
        }
        if (req.contains("EVMaximumVoltageLimit")) {
            pv_from_json(cd.EVMaximumVoltageLimit, req.at("EVMaximumVoltageLimit"));
            cd.EVMaximumVoltageLimit_isUsed = 1;
        }
        if (req.contains("EVMaximumCurrentLimit")) {
            pv_from_json(cd.EVMaximumCurrentLimit, req.at("EVMaximumCurrentLimit"));
            cd.EVMaximumCurrentLimit_isUsed = 1;
        }
        if (req.contains("EVMaximumPowerLimit")) {
            pv_from_json(cd.EVMaximumPowerLimit, req.at("EVMaximumPowerLimit"));
            cd.EVMaximumPowerLimit_isUsed = 1;
        }
        if (req.contains("RemainingTimeToFullSoC")) {
            pv_from_json(cd.RemainingTimeToFullSoC, req.at("RemainingTimeToFullSoC"));
            cd.RemainingTimeToFullSoC_isUsed = 1;
        }
        if (req.contains("RemainingTimeToBulkSoC")) {
            pv_from_json(cd.RemainingTimeToBulkSoC, req.at("RemainingTimeToBulkSoC"));
            cd.RemainingTimeToBulkSoC_isUsed = 1;
        }
        body.CurrentDemandReq_isUsed = 1;
    } else if (body_in.contains("WeldingDetectionReq")) {
        const auto& req = body_in.at("WeldingDetectionReq");
        dc_ev_status_from_json(body.WeldingDetectionReq.DC_EVStatus,
                               req.contains("DC_EVStatus") ? req.at("DC_EVStatus") : json::object());
        body.WeldingDetectionReq_isUsed = 1;
    } else if (body_in.contains("ChargingStatusReq")) {
        // AC charge-loop status request: an empty body (no fields).
        body.ChargingStatusReq_isUsed = 1;
    } else if (body_in.contains("SessionStopReq")) {
        const auto& req = body_in.at("SessionStopReq");
        body.SessionStopReq.ChargingSession = iso2_charging_session_from(req.at("ChargingSession"));
        body.SessionStopReq_isUsed = 1;
    } else if (body_in.contains("MeteringReceiptReq")) {
        // eIM: unsigned MeteringReceipt (no XML signature -- structural fault
        // territory). Carries its own SessionID (separate from the Header),
        // optional SAScheduleTupleID + Id, and a mandatory MeterInfo.
        const auto& req = body_in.at("MeteringReceiptReq");
        auto& mr = body.MeteringReceiptReq;
        if (req.contains("Id")) {
            set_cb_string(mr.Id, req.at("Id").get<std::string>());
            mr.Id_isUsed = 1;
        }
        set_cb_bytes(mr.SessionID, from_hex(req.at("SessionID").get<std::string>()));
        if (req.contains("SAScheduleTupleID")) {
            mr.SAScheduleTupleID = static_cast<std::uint8_t>(req.at("SAScheduleTupleID").get<int>());
            mr.SAScheduleTupleID_isUsed = 1;
        }
        meter_info_from_json(mr.MeterInfo,
                             req.contains("MeterInfo") ? req.at("MeterInfo") : json::object());
        body.MeteringReceiptReq_isUsed = 1;
        if (req.contains("Sign")) {
            // PnC: sign the whole MeteringReceiptReq element with the contract leaf key, referenced by
            // its Id (defaulted if the caller didn't provide one).
            const auto& s = req.at("Sign");
            if (not mr.Id_isUsed) {
                set_cb_string(mr.Id, std::string("id1"));
                mr.Id_isUsed = 1;
            }
            const std::string ref_id(mr.Id.characters, mr.Id.charactersLen);
            auto pkey = load_private_key(s.at("key_path").get<std::string>(),
                                         s.value("key_password", std::string("")));
            sign_metering_receipt_req(doc.V2G_Message.Header, mr, ref_id, pkey.get(),
                                      s.value("corrupt_digest", false));
        }
    } else {
        throw std::runtime_error("iso2 encode: no known Body message");
    }

    std::uint8_t buffer[EXI_BUFFER_SIZE];
    exi_bitstream_t stream;
    exi_bitstream_init(&stream, buffer, sizeof(buffer), 0, nullptr);
    const int rc = encode_iso2_exiDocument(&stream, &doc);
    if (rc != EXI_ERROR__NO_ERROR) {
        return json{{"ok", false}, {"error", "encode_iso2_exiDocument failed"}, {"rc", rc}};
    }
    return json{{"ok", true}, {"hex", to_hex(buffer, exi_bitstream_get_length(&stream))}};
}

json decode_iso2(const std::string& hex) {
    auto bytes = from_hex(hex);
    iso2_exiDocument doc{};
    exi_bitstream_t stream;
    exi_bitstream_init(&stream, bytes.data(), bytes.size(), 0, nullptr);
    const int rc = decode_iso2_exiDocument(&stream, &doc);
    if (rc != EXI_ERROR__NO_ERROR) {
        return json{{"ok", false}, {"error", "decode_iso2_exiDocument failed"}, {"rc", rc}};
    }

    const auto& header = doc.V2G_Message.Header;
    json out{
        {"ok", true},
        {"proto", "iso2"},
        {"session_id", to_hex(header.SessionID.bytes, header.SessionID.bytesLen)},
    };
    const auto& body = doc.V2G_Message.Body;

    if (body.SessionSetupRes_isUsed) {
        const auto& res = body.SessionSetupRes;
        json m{
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"EVSEID", std::string(res.EVSEID.characters, res.EVSEID.charactersLen)},
        };
        if (res.EVSETimeStamp_isUsed) {
            m["EVSETimeStamp"] = res.EVSETimeStamp;
        }
        out["name"] = "SessionSetupRes";
        out["msg"] = m;
    } else if (body.SessionSetupReq_isUsed) {
        out["name"] = "SessionSetupReq";
        out["msg"] = {{"EVCCID", to_hex(body.SessionSetupReq.EVCCID.bytes, body.SessionSetupReq.EVCCID.bytesLen)}};
    } else if (body.ServiceDiscoveryRes_isUsed) {
        const auto& res = body.ServiceDiscoveryRes;
        // PaymentOptionList
        json payment_options = json::array();
        for (std::uint16_t i = 0; i < res.PaymentOptionList.PaymentOption.arrayLen; ++i) {
            payment_options.push_back(
                iso2_payment_option_name(res.PaymentOptionList.PaymentOption.array[i]));
        }
        // ChargeService (base ServiceType + SupportedEnergyTransferMode)
        const auto& cs = res.ChargeService;
        json transfer_modes = json::array();
        for (std::uint16_t i = 0; i < cs.SupportedEnergyTransferMode.EnergyTransferMode.arrayLen; ++i) {
            transfer_modes.push_back(iso2_energy_transfer_mode_name(
                cs.SupportedEnergyTransferMode.EnergyTransferMode.array[i]));
        }
        json charge_service{
            {"ServiceID", cs.ServiceID},
            {"ServiceCategory", iso2_service_category_name(cs.ServiceCategory)},
            {"FreeService", static_cast<bool>(cs.FreeService)},
            {"SupportedEnergyTransferMode", transfer_modes},
        };
        if (cs.ServiceName_isUsed) {
            charge_service["ServiceName"] =
                std::string(cs.ServiceName.characters, cs.ServiceName.charactersLen);
        }
        json m{
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"PaymentOptionList", payment_options},
            {"ChargeService", charge_service},
        };
        // Optional ServiceList (VAS services beyond the ChargeService)
        if (res.ServiceList_isUsed) {
            json services = json::array();
            for (std::uint16_t i = 0; i < res.ServiceList.Service.arrayLen; ++i) {
                const auto& s = res.ServiceList.Service.array[i];
                json sj{
                    {"ServiceID", s.ServiceID},
                    {"ServiceCategory", iso2_service_category_name(s.ServiceCategory)},
                    {"FreeService", static_cast<bool>(s.FreeService)},
                };
                if (s.ServiceName_isUsed) {
                    sj["ServiceName"] =
                        std::string(s.ServiceName.characters, s.ServiceName.charactersLen);
                }
                services.push_back(sj);
            }
            m["ServiceList"] = services;
        }
        out["name"] = "ServiceDiscoveryRes";
        out["msg"] = m;
    } else if (body.ServiceDiscoveryReq_isUsed) {
        const auto& req = body.ServiceDiscoveryReq;
        json m = json::object();
        if (req.ServiceScope_isUsed) {
            m["ServiceScope"] =
                std::string(req.ServiceScope.characters, req.ServiceScope.charactersLen);
        }
        if (req.ServiceCategory_isUsed) {
            m["ServiceCategory"] = iso2_service_category_name(req.ServiceCategory);
        }
        out["name"] = "ServiceDiscoveryReq";
        out["msg"] = m;
    } else if (body.ServiceDetailRes_isUsed) {
        const auto& res = body.ServiceDetailRes;
        json m{
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"ServiceID", res.ServiceID},
        };
        if (res.ServiceParameterList_isUsed) {
            json parameter_sets = json::array();
            const auto& psl = res.ServiceParameterList.ParameterSet;
            for (std::uint16_t i = 0; i < psl.arrayLen; ++i) {
                const auto& ps = psl.array[i];
                json params = json::array();
                for (std::uint16_t k = 0; k < ps.Parameter.arrayLen; ++k) {
                    const auto& p = ps.Parameter.array[k];
                    json pj{{"Name", std::string(p.Name.characters, p.Name.charactersLen)}};
                    if (p.boolValue_isUsed) pj["boolValue"] = static_cast<bool>(p.boolValue);
                    if (p.byteValue_isUsed) pj["byteValue"] = p.byteValue;
                    if (p.shortValue_isUsed) pj["shortValue"] = p.shortValue;
                    if (p.intValue_isUsed) pj["intValue"] = p.intValue;
                    if (p.stringValue_isUsed)
                        pj["stringValue"] = std::string(p.stringValue.characters,
                                                        p.stringValue.charactersLen);
                    if (p.physicalValue_isUsed)
                        pj["physicalValue"] = physical_value_to_json(p.physicalValue);
                    params.push_back(pj);
                }
                parameter_sets.push_back({
                    {"ParameterSetID", ps.ParameterSetID},
                    {"Parameter", params},
                });
            }
            m["ServiceParameterList"] = parameter_sets;
        }
        out["name"] = "ServiceDetailRes";
        out["msg"] = m;
    } else if (body.ServiceDetailReq_isUsed) {
        out["name"] = "ServiceDetailReq";
        out["msg"] = {{"ServiceID", body.ServiceDetailReq.ServiceID}};
    } else if (body.PaymentServiceSelectionRes_isUsed) {
        const auto& res = body.PaymentServiceSelectionRes;
        out["name"] = "PaymentServiceSelectionRes";
        out["msg"] = {
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
        };
    } else if (body.PaymentServiceSelectionReq_isUsed) {
        const auto& req = body.PaymentServiceSelectionReq;
        json services = json::array();
        for (std::uint16_t i = 0; i < req.SelectedServiceList.SelectedService.arrayLen; ++i) {
            const auto& s = req.SelectedServiceList.SelectedService.array[i];
            json sj{{"ServiceID", s.ServiceID}};
            if (s.ParameterSetID_isUsed) sj["ParameterSetID"] = s.ParameterSetID;
            services.push_back(sj);
        }
        out["name"] = "PaymentServiceSelectionReq";
        out["msg"] = {
            {"SelectedPaymentOption", iso2_payment_option_name(req.SelectedPaymentOption)},
            {"SelectedServiceList", services},
        };
    } else if (body.PaymentDetailsRes_isUsed) {
        const auto& res = body.PaymentDetailsRes;
        out["name"] = "PaymentDetailsRes";
        out["msg"] = {
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"GenChallenge", to_hex(res.GenChallenge.bytes, res.GenChallenge.bytesLen)},
            {"EVSETimeStamp", res.EVSETimeStamp},
        };
    } else if (body.PaymentDetailsReq_isUsed) {
        const auto& req = body.PaymentDetailsReq;
        out["name"] = "PaymentDetailsReq";
        out["msg"] = {
            {"eMAID", std::string(req.eMAID.characters, req.eMAID.charactersLen)},
            {"Certificate", to_hex(req.ContractSignatureCertChain.Certificate.bytes,
                                   req.ContractSignatureCertChain.Certificate.bytesLen)},
        };
    } else if (body.AuthorizationRes_isUsed) {
        const auto& res = body.AuthorizationRes;
        out["name"] = "AuthorizationRes";
        out["msg"] = {
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"EVSEProcessing", iso2_evse_processing_name(res.EVSEProcessing)},
        };
    } else if (body.AuthorizationReq_isUsed) {
        const auto& req = body.AuthorizationReq;
        json m = json::object();
        if (req.Id_isUsed) m["Id"] = std::string(req.Id.characters, req.Id.charactersLen);
        if (req.GenChallenge_isUsed)
            m["GenChallenge"] = to_hex(req.GenChallenge.bytes, req.GenChallenge.bytesLen);
        out["name"] = "AuthorizationReq";
        out["msg"] = m;
    } else if (body.CertificateInstallationRes_isUsed) {
        // PnC provisioning response (EV side): the installed contract cert chain,
        // the encrypted private key, DH public key and eMAID. The test EV checks
        // ResponseCode; the crypto material is opaque to it (the SUT relayed it).
        const auto& res = body.CertificateInstallationRes;
        json m{
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"eMAID", std::string(res.eMAID.CONTENT.characters, res.eMAID.CONTENT.charactersLen)},
            {"ContractCertificate", to_hex(res.ContractSignatureCertChain.Certificate.bytes,
                                           res.ContractSignatureCertChain.Certificate.bytesLen)},
        };
        out["name"] = "CertificateInstallationRes";
        out["msg"] = m;
    } else if (body.CertificateInstallationReq_isUsed) {
        // PnC provisioning request (CPS side, decoded by the SIL provisioning
        // responder): the OEM provisioning cert + the roots the EV trusts.
        const auto& req = body.CertificateInstallationReq;
        json ids = json::array();
        for (std::uint16_t i = 0; i < req.ListOfRootCertificateIDs.RootCertificateID.arrayLen; ++i) {
            const auto& id = req.ListOfRootCertificateIDs.RootCertificateID.array[i];
            std::int64_t serial = 0;
            exi_basetypes_convert_64_from_signed(&id.X509SerialNumber, &serial);
            ids.push_back({
                {"X509IssuerName", std::string(id.X509IssuerName.characters, id.X509IssuerName.charactersLen)},
                {"X509SerialNumber", serial},
            });
        }
        out["name"] = "CertificateInstallationReq";
        out["msg"] = {
            {"Id", std::string(req.Id.characters, req.Id.charactersLen)},
            {"OEMProvisioningCert", to_hex(req.OEMProvisioningCert.bytes, req.OEMProvisioningCert.bytesLen)},
            {"ListOfRootCertificateIDs", ids},
        };
    } else if (body.CertificateUpdateRes_isUsed) {
        // PnC contract renewal response (EV side): same shape as CertificateInstallationRes plus an
        // optional RetryCounter. The test EV checks ResponseCode; the crypto material is opaque.
        const auto& res = body.CertificateUpdateRes;
        json m{
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"eMAID", std::string(res.eMAID.CONTENT.characters, res.eMAID.CONTENT.charactersLen)},
            {"ContractCertificate", to_hex(res.ContractSignatureCertChain.Certificate.bytes,
                                           res.ContractSignatureCertChain.Certificate.bytesLen)},
        };
        if (res.RetryCounter_isUsed) {
            m["RetryCounter"] = res.RetryCounter;
        }
        out["name"] = "CertificateUpdateRes";
        out["msg"] = m;
    } else if (body.CertificateUpdateReq_isUsed) {
        // PnC contract renewal request (CPS side, decoded by the SIL provisioning responder): the
        // existing contract cert + eMAID + the roots the EV trusts.
        const auto& req = body.CertificateUpdateReq;
        json ids = json::array();
        for (std::uint16_t i = 0; i < req.ListOfRootCertificateIDs.RootCertificateID.arrayLen; ++i) {
            const auto& id = req.ListOfRootCertificateIDs.RootCertificateID.array[i];
            std::int64_t serial = 0;
            exi_basetypes_convert_64_from_signed(&id.X509SerialNumber, &serial);
            ids.push_back({
                {"X509IssuerName", std::string(id.X509IssuerName.characters, id.X509IssuerName.charactersLen)},
                {"X509SerialNumber", serial},
            });
        }
        out["name"] = "CertificateUpdateReq";
        out["msg"] = {
            {"Id", std::string(req.Id.characters, req.Id.charactersLen)},
            {"eMAID", std::string(req.eMAID.characters, req.eMAID.charactersLen)},
            {"ContractCertificate", to_hex(req.ContractSignatureCertChain.Certificate.bytes,
                                           req.ContractSignatureCertChain.Certificate.bytesLen)},
            {"ListOfRootCertificateIDs", ids},
        };
    } else if (body.ChargeParameterDiscoveryRes_isUsed) {
        const auto& res = body.ChargeParameterDiscoveryRes;
        json m{
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"EVSEProcessing", iso2_evse_processing_name(res.EVSEProcessing)},
        };
        if (res.SAScheduleList_isUsed) {
            m["SAScheduleList"] = sa_schedule_list_to_json(res.SAScheduleList);
        }
        if (res.DC_EVSEChargeParameter_isUsed) {
            m["DC_EVSEChargeParameter"] =
                dc_evse_charge_parameter_to_json(res.DC_EVSEChargeParameter);
        }
        if (res.AC_EVSEChargeParameter_isUsed) {
            m["AC_EVSEChargeParameter"] =
                ac_evse_charge_parameter_to_json(res.AC_EVSEChargeParameter);
        }
        out["name"] = "ChargeParameterDiscoveryRes";
        out["msg"] = m;
    } else if (body.ChargeParameterDiscoveryReq_isUsed) {
        const auto& req = body.ChargeParameterDiscoveryReq;
        json m{{"RequestedEnergyTransferMode",
                iso2_energy_transfer_mode_name(req.RequestedEnergyTransferMode)}};
        m["DC_EVChargeParameter_isUsed"] = static_cast<bool>(req.DC_EVChargeParameter_isUsed);
        out["name"] = "ChargeParameterDiscoveryReq";
        out["msg"] = m;
    } else if (body.CableCheckRes_isUsed) {
        const auto& res = body.CableCheckRes;
        out["name"] = "CableCheckRes";
        out["msg"] = {
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"EVSEProcessing", iso2_evse_processing_name(res.EVSEProcessing)},
            {"DC_EVSEStatus", dc_evse_status_to_json(res.DC_EVSEStatus)},
        };
    } else if (body.CableCheckReq_isUsed) {
        out["name"] = "CableCheckReq";
        out["msg"] = json::object();
    } else if (body.PreChargeRes_isUsed) {
        const auto& res = body.PreChargeRes;
        out["name"] = "PreChargeRes";
        out["msg"] = {
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"DC_EVSEStatus", dc_evse_status_to_json(res.DC_EVSEStatus)},
            {"EVSEPresentVoltage", pv_to_json(res.EVSEPresentVoltage)},
        };
    } else if (body.PreChargeReq_isUsed) {
        const auto& req = body.PreChargeReq;
        out["name"] = "PreChargeReq";
        out["msg"] = {
            {"EVTargetVoltage", pv_to_json(req.EVTargetVoltage)},
            {"EVTargetCurrent", pv_to_json(req.EVTargetCurrent)},
        };
    } else if (body.PowerDeliveryRes_isUsed) {
        const auto& res = body.PowerDeliveryRes;
        json m{
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
        };
        if (res.DC_EVSEStatus_isUsed) {
            m["DC_EVSEStatus"] = dc_evse_status_to_json(res.DC_EVSEStatus);
        }
        out["name"] = "PowerDeliveryRes";
        out["msg"] = m;
    } else if (body.PowerDeliveryReq_isUsed) {
        const auto& req = body.PowerDeliveryReq;
        json m{
            {"ChargeProgress", iso2_charge_progress_name(req.ChargeProgress)},
            {"SAScheduleTupleID", req.SAScheduleTupleID},
            {"ChargingProfile_isUsed", static_cast<bool>(req.ChargingProfile_isUsed)},
            {"DC_EVPowerDeliveryParameter_isUsed",
             static_cast<bool>(req.DC_EVPowerDeliveryParameter_isUsed)},
        };
        out["name"] = "PowerDeliveryReq";
        out["msg"] = m;
    } else if (body.CurrentDemandRes_isUsed) {
        const auto& res = body.CurrentDemandRes;
        json m{
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"DC_EVSEStatus", dc_evse_status_to_json(res.DC_EVSEStatus)},
            {"EVSEPresentVoltage", pv_to_json(res.EVSEPresentVoltage)},
            {"EVSEPresentCurrent", pv_to_json(res.EVSEPresentCurrent)},
            {"EVSECurrentLimitAchieved", static_cast<bool>(res.EVSECurrentLimitAchieved)},
            {"EVSEVoltageLimitAchieved", static_cast<bool>(res.EVSEVoltageLimitAchieved)},
            {"EVSEPowerLimitAchieved", static_cast<bool>(res.EVSEPowerLimitAchieved)},
            {"EVSEID", std::string(res.EVSEID.characters, res.EVSEID.charactersLen)},
            {"SAScheduleTupleID", res.SAScheduleTupleID},
        };
        if (res.EVSEMaximumVoltageLimit_isUsed)
            m["EVSEMaximumVoltageLimit"] = pv_to_json(res.EVSEMaximumVoltageLimit);
        if (res.EVSEMaximumCurrentLimit_isUsed)
            m["EVSEMaximumCurrentLimit"] = pv_to_json(res.EVSEMaximumCurrentLimit);
        if (res.EVSEMaximumPowerLimit_isUsed)
            m["EVSEMaximumPowerLimit"] = pv_to_json(res.EVSEMaximumPowerLimit);
        if (res.MeterInfo_isUsed) m["MeterInfo"] = meter_info_to_json(res.MeterInfo);
        if (res.ReceiptRequired_isUsed)
            m["ReceiptRequired"] = static_cast<bool>(res.ReceiptRequired);
        out["name"] = "CurrentDemandRes";
        out["msg"] = m;
    } else if (body.CurrentDemandReq_isUsed) {
        const auto& req = body.CurrentDemandReq;
        out["name"] = "CurrentDemandReq";
        out["msg"] = {
            {"EVTargetVoltage", pv_to_json(req.EVTargetVoltage)},
            {"EVTargetCurrent", pv_to_json(req.EVTargetCurrent)},
            {"ChargingComplete", static_cast<bool>(req.ChargingComplete)},
        };
    } else if (body.ChargingStatusRes_isUsed) {
        // AC charge-loop status response: the AC analogue of CurrentDemandRes.
        const auto& res = body.ChargingStatusRes;
        json m{
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"EVSEID", std::string(res.EVSEID.characters, res.EVSEID.charactersLen)},
            {"SAScheduleTupleID", res.SAScheduleTupleID},
            {"AC_EVSEStatus", ac_evse_status_to_json(res.AC_EVSEStatus)},
        };
        if (res.EVSEMaxCurrent_isUsed)
            m["EVSEMaxCurrent"] = pv_to_json(res.EVSEMaxCurrent);
        if (res.MeterInfo_isUsed) m["MeterInfo"] = meter_info_to_json(res.MeterInfo);
        if (res.ReceiptRequired_isUsed)
            m["ReceiptRequired"] = static_cast<bool>(res.ReceiptRequired);
        out["name"] = "ChargingStatusRes";
        out["msg"] = m;
    } else if (body.ChargingStatusReq_isUsed) {
        out["name"] = "ChargingStatusReq";
        out["msg"] = json::object();
    } else if (body.WeldingDetectionRes_isUsed) {
        const auto& res = body.WeldingDetectionRes;
        out["name"] = "WeldingDetectionRes";
        out["msg"] = {
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
            {"DC_EVSEStatus", dc_evse_status_to_json(res.DC_EVSEStatus)},
            {"EVSEPresentVoltage", pv_to_json(res.EVSEPresentVoltage)},
        };
    } else if (body.WeldingDetectionReq_isUsed) {
        out["name"] = "WeldingDetectionReq";
        out["msg"] = json::object();
    } else if (body.SessionStopRes_isUsed) {
        out["name"] = "SessionStopRes";
        out["msg"] = {
            {"ResponseCode", iso2_response_code_name(body.SessionStopRes.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(body.SessionStopRes.ResponseCode)},
        };
    } else if (body.SessionStopReq_isUsed) {
        out["name"] = "SessionStopReq";
        out["msg"] = {
            {"ChargingSession",
             iso2_charging_session_name(body.SessionStopReq.ChargingSession)},
        };
    } else if (body.MeteringReceiptRes_isUsed) {
        const auto& res = body.MeteringReceiptRes;
        json m{
            {"ResponseCode", iso2_response_code_name(res.ResponseCode)},
            {"ResponseCodeValue", static_cast<int>(res.ResponseCode)},
        };
        if (res.DC_EVSEStatus_isUsed)
            m["DC_EVSEStatus"] = dc_evse_status_to_json(res.DC_EVSEStatus);
        out["name"] = "MeteringReceiptRes";
        out["msg"] = m;
    } else if (body.MeteringReceiptReq_isUsed) {
        const auto& req = body.MeteringReceiptReq;
        out["name"] = "MeteringReceiptReq";
        out["msg"] = {
            {"SessionID", to_hex(req.SessionID.bytes, req.SessionID.bytesLen)},
            {"MeterInfo", meter_info_to_json(req.MeterInfo)},
        };
    } else {
        // Any other -2 body: report only the fact that it decoded (name unknown
        // to this bridge). Extend as later waves add messages.
        out["name"] = "unknown";
        out["msg"] = json::object();
    }
    return out;
}

// ===========================================================================
// request dispatch
// ===========================================================================
json handle_request(const json& req) {
    const std::string op = req.value("op", "");
    if (op == "ping") {
        return json{{"ok", true}, {"pong", true}};
    }
    const std::string proto = req.value("proto", "");
    if (op == "encode") {
        const auto& msg = req.at("msg");
        if (proto == "apphand") {
            return encode_apphand(msg);
        }
        if (proto == "iso2") {
            return encode_iso2(msg);
        }
        throw std::runtime_error("encode: unknown proto '" + proto + "'");
    }
    if (op == "decode") {
        const std::string hex = req.at("hex").get<std::string>();
        if (proto == "apphand") {
            return decode_apphand(hex);
        }
        if (proto == "iso2") {
            return decode_iso2(hex);
        }
        throw std::runtime_error("decode: unknown proto '" + proto + "'");
    }
    throw std::runtime_error("unknown op '" + op + "'");
}

// ===========================================================================
// self-test: encode -> decode roundtrip of every Wave-2 message
// ===========================================================================
int run_selftest() {
    struct Check {
        const char* label;
        json request;
        std::function<bool(const json&)> verify;
    };

    const std::vector<Check> checks = {
        {"supportedAppProtocolReq",
         {{"op", "encode"}, {"proto", "apphand"},
          {"msg", {{"supportedAppProtocolReq",
                    {{"AppProtocol", json::array({{{"ProtocolNamespace", "urn:iso:15118:2:2013:MsgDef"},
                                                   {"VersionNumberMajor", 2},
                                                   {"VersionNumberMinor", 0},
                                                   {"SchemaID", 1},
                                                   {"Priority", 1}}})}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "supportedAppProtocolReq" &&
                    dec["msg"]["AppProtocol"].size() == 1 &&
                    dec["msg"]["AppProtocol"][0]["ProtocolNamespace"] == "urn:iso:15118:2:2013:MsgDef" &&
                    dec["msg"]["AppProtocol"][0]["SchemaID"] == 1;
         }},
        {"SessionSetupReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0000000000000000"}}},
                   {"Body", {{"SessionSetupReq", {{"EVCCID", "0a1b2c3d4e5f"}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "SessionSetupReq" &&
                    dec["msg"]["EVCCID"] == "0a1b2c3d4e5f";
         }},
        {"ServiceDiscoveryReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"ServiceDiscoveryReq", json::object()}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "ServiceDiscoveryReq" &&
                    dec.value("session_id", "") == "0102030405060708";
         }},
        {"ServiceDetailReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"ServiceDetailReq", {{"ServiceID", 2}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "ServiceDetailReq" &&
                    dec["msg"]["ServiceID"] == 2;
         }},
        {"PaymentServiceSelectionReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"PaymentServiceSelectionReq",
                              {{"SelectedPaymentOption", "ExternalPayment"},
                               {"SelectedServiceList",
                                json::array({{{"ServiceID", 1}}})}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "PaymentServiceSelectionReq" &&
                    dec["msg"]["SelectedPaymentOption"] == "ExternalPayment" &&
                    dec["msg"]["SelectedServiceList"].size() == 1 &&
                    dec["msg"]["SelectedServiceList"][0]["ServiceID"] == 1;
         }},
        {"AuthorizationReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"AuthorizationReq", json::object()}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "AuthorizationReq";
         }},
        {"PaymentDetailsReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"PaymentDetailsReq",
                              {{"eMAID", "DEABC1234567890"},
                               {"Certificate", "3082"}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "PaymentDetailsReq" &&
                    dec["msg"]["eMAID"] == "DEABC1234567890";
         }},
        {"CertificateInstallationReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"CertificateInstallationReq",
                              {{"Id", "id1"},
                               {"OEMProvisioningCert", "30820102"},
                               {"ListOfRootCertificateIDs",
                                json::array({{{"X509IssuerName", "CN=V2G Root CA"},
                                              {"X509SerialNumber", 12345}}})}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "CertificateInstallationReq" &&
                    dec["msg"]["OEMProvisioningCert"] == "30820102" &&
                    dec["msg"]["ListOfRootCertificateIDs"].size() == 1 &&
                    dec["msg"]["ListOfRootCertificateIDs"][0]["X509SerialNumber"] == 12345;
         }},
        {"CertificateInstallationRes",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"CertificateInstallationRes",
                              {{"ResponseCode", "OK"},
                               {"SAProvisioningCertificateChain",
                                {{"Certificate", "30820111"},
                                 {"SubCertificates", json::array({"30820222"})}}},
                               {"ContractSignatureCertChain",
                                {{"Id", "contractcert"},
                                 {"Certificate", "30820333"},
                                 {"SubCertificates", json::array({"30820444"})}}},
                               {"ContractSignatureEncryptedPrivateKey",
                                {{"Id", "contractkey"},
                                 {"CONTENT", "00112233445566778899aabbccddeeff"}}},
                               {"DHpublickey",
                                {{"Id", "dhpublickey"},
                                 {"CONTENT", "04"
                                  "0000000000000000000000000000000000000000000000000000000000000000"
                                  "1111111111111111111111111111111111111111111111111111111111111111"}}},
                               {"eMAID", {{"Id", "emaid"}, {"CONTENT", "DEABC1234567890"}}}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "CertificateInstallationRes" &&
                    dec["msg"]["ResponseCode"] == "OK" &&
                    dec["msg"]["eMAID"] == "DEABC1234567890";
         }},
        {"ChargeParameterDiscoveryReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"ChargeParameterDiscoveryReq",
                              {{"RequestedEnergyTransferMode", "DC_extended"},
                               {"DC_EVChargeParameter",
                                {{"EVMaximumVoltageLimit",
                                  {{"value", 900}, {"multiplier", 0}, {"unit", "V"}}},
                                 {"EVMaximumCurrentLimit",
                                  {{"value", 300}, {"multiplier", 0}, {"unit", "A"}}}}}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "ChargeParameterDiscoveryReq" &&
                    dec["msg"]["RequestedEnergyTransferMode"] == "DC_extended" &&
                    dec["msg"]["DC_EVChargeParameter_isUsed"] == true;
         }},
        {"ChargeParameterDiscoveryReq (AC)",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"ChargeParameterDiscoveryReq",
                              {{"RequestedEnergyTransferMode", "AC_three_phase_core"},
                               {"AC_EVChargeParameter",
                                {{"EAmount",
                                  {{"value", 20000}, {"multiplier", 0}, {"unit", "Wh"}}},
                                 {"EVMaxVoltage",
                                  {{"value", 230}, {"multiplier", 0}, {"unit", "V"}}},
                                 {"EVMaxCurrent",
                                  {{"value", 16}, {"multiplier", 0}, {"unit", "A"}}},
                                 {"EVMinCurrent",
                                  {{"value", 2}, {"multiplier", 0}, {"unit", "A"}}}}}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "ChargeParameterDiscoveryReq" &&
                    dec["msg"]["RequestedEnergyTransferMode"] == "AC_three_phase_core";
         }},
        {"ChargingStatusReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"ChargingStatusReq", json::object()}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "ChargingStatusReq";
         }},
        {"CableCheckReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"CableCheckReq", json::object()}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "CableCheckReq";
         }},
        {"PreChargeReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"PreChargeReq",
                              {{"EVTargetVoltage",
                                {{"value", 400}, {"multiplier", 0}, {"unit", "V"}}},
                               {"EVTargetCurrent",
                                {{"value", 10}, {"multiplier", 0}, {"unit", "A"}}}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "PreChargeReq" &&
                    dec["msg"]["EVTargetVoltage"]["value"] == 400 &&
                    dec["msg"]["EVTargetVoltage"]["unit"] == "V";
         }},
        {"PowerDeliveryReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"PowerDeliveryReq",
                              {{"ChargeProgress", "Start"},
                               {"SAScheduleTupleID", 1},
                               {"ChargingProfile",
                                {{"ProfileEntry",
                                  json::array({{{"ChargingProfileEntryStart", 0},
                                                {"ChargingProfileEntryMaxPower",
                                                 {{"value", 50000}, {"multiplier", 0}, {"unit", "W"}}}}})}}},
                               {"DC_EVPowerDeliveryParameter",
                                {{"ChargingComplete", false}}}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "PowerDeliveryReq" &&
                    dec["msg"]["ChargeProgress"] == "Start" &&
                    dec["msg"]["SAScheduleTupleID"] == 1 &&
                    dec["msg"]["ChargingProfile_isUsed"] == true &&
                    dec["msg"]["DC_EVPowerDeliveryParameter_isUsed"] == true;
         }},
        {"CurrentDemandReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"CurrentDemandReq",
                              {{"EVTargetVoltage",
                                {{"value", 400}, {"multiplier", 0}, {"unit", "V"}}},
                               {"EVTargetCurrent",
                                {{"value", 10}, {"multiplier", 0}, {"unit", "A"}}},
                               {"ChargingComplete", false}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "CurrentDemandReq" &&
                    dec["msg"]["EVTargetCurrent"]["value"] == 10 &&
                    dec["msg"]["ChargingComplete"] == false;
         }},
        {"WeldingDetectionReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"WeldingDetectionReq", json::object()}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "WeldingDetectionReq";
         }},
        {"SessionStopReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"SessionStopReq", {{"ChargingSession", "Terminate"}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "SessionStopReq" &&
                    dec["msg"]["ChargingSession"] == "Terminate";
         }},
        {"MeteringReceiptReq",
         {{"op", "encode"}, {"proto", "iso2"},
          {"msg", {{"Header", {{"SessionID", "0102030405060708"}}},
                   {"Body", {{"MeteringReceiptReq",
                              {{"SessionID", "0102030405060708"},
                               {"SAScheduleTupleID", 1},
                               {"MeterInfo",
                                {{"MeterID", "DEPNX0000000001"},
                                 {"MeterReading", 1234}}}}}}}}}},
         [](const json& dec) {
             return dec.value("name", "") == "MeteringReceiptReq" &&
                    dec["msg"]["SessionID"] == "0102030405060708" &&
                    dec["msg"]["MeterInfo"]["MeterReading"] == 1234;
         }},
    };

    // Sign + self-verify roundtrip (PnC): generate an ephemeral P-256 key, sign
    // an AuthorizationReq, then reproduce the SECC's check_iso2_signature steps
    // (Reference digest match + SignedInfo ECDSA verify) against it.
    bool sign_ok = true;
    {
        pkey_ptr pkey(EVP_EC_gen("P-256"));
        if (pkey == nullptr) {
            std::cerr << "selftest FAIL (PnC sign): EVP_EC_gen failed" << std::endl;
            sign_ok = false;
        } else {
            iso2_AuthorizationReqType req{};
            set_cb_string(req.Id, "ID1");
            req.Id_isUsed = 1;
            const std::vector<std::uint8_t> challenge(16, 0xAB);
            set_cb_bytes(req.GenChallenge, challenge);
            req.GenChallenge_isUsed = 1;

            iso2_MessageHeaderType header{};
            sign_authorization_req(header, req, "ID1", pkey.get());

            // Verify as the SECC would: recompute both hashes and check them.
            const auto ref_digest = auth_req_fragment_digest(req);
            const auto& sref = header.Signature.SignedInfo.Reference.array[0];
            const bool digest_match =
                header.Signature_isUsed == 1 && sref.DigestValue.bytesLen == ref_digest.size() &&
                std::memcmp(sref.DigestValue.bytes, ref_digest.data(), ref_digest.size()) == 0;
            iso2_SignedInfoType si_copy = header.Signature.SignedInfo;
            const auto si_digest = signed_info_digest(si_copy, "#ID1", ref_digest);
            const std::vector<std::uint8_t> rs(
                header.Signature.SignatureValue.CONTENT.bytes,
                header.Signature.SignatureValue.CONTENT.bytes + header.Signature.SignatureValue.CONTENT.bytesLen);
            const bool sig_ok = ecdsa_verify_rs(pkey.get(), si_digest, rs);
            if (digest_match && sig_ok) {
                std::cout << "selftest OK  (PnC sign+selfverify): AuthorizationReq signed and verified"
                          << std::endl;
            } else {
                std::cerr << "selftest FAIL (PnC sign+selfverify): digest_match=" << digest_match
                          << " sig_ok=" << sig_ok << std::endl;
                sign_ok = false;
            }
        }
    }

    // Sign + self-verify a CertificateInstallationReq (same one-reference xmldsig
    // scheme, signed with the OEM provisioning key).
    {
        pkey_ptr pkey(EVP_EC_gen("P-256"));
        if (pkey == nullptr) {
            std::cerr << "selftest FAIL (CertInstallReq sign): EVP_EC_gen failed" << std::endl;
            sign_ok = false;
        } else {
            iso2_CertificateInstallationReqType req{};
            set_cb_string(req.Id, "id1");
            set_cb_bytes(req.OEMProvisioningCert, from_hex("3082010203040506"));
            req.ListOfRootCertificateIDs.RootCertificateID.arrayLen = 1;
            set_cb_string(req.ListOfRootCertificateIDs.RootCertificateID.array[0].X509IssuerName,
                          "CN=V2G Root CA");
            exi_basetypes_convert_64_to_signed(
                &req.ListOfRootCertificateIDs.RootCertificateID.array[0].X509SerialNumber, 12345);

            iso2_MessageHeaderType header{};
            sign_certificate_installation_req(header, req, "id1", pkey.get());

            const auto ref_digest = cert_install_req_fragment_digest(req);
            const auto& sref = header.Signature.SignedInfo.Reference.array[0];
            const bool digest_match =
                header.Signature_isUsed == 1 && sref.DigestValue.bytesLen == ref_digest.size() &&
                std::memcmp(sref.DigestValue.bytes, ref_digest.data(), ref_digest.size()) == 0;
            iso2_SignedInfoType si_copy = header.Signature.SignedInfo;
            const auto si_digest = signed_info_digest(si_copy, "#id1", ref_digest);
            const std::vector<std::uint8_t> rs(
                header.Signature.SignatureValue.CONTENT.bytes,
                header.Signature.SignatureValue.CONTENT.bytes + header.Signature.SignatureValue.CONTENT.bytesLen);
            if (digest_match && ecdsa_verify_rs(pkey.get(), si_digest, rs)) {
                std::cout << "selftest OK  (PnC sign+selfverify): CertificateInstallationReq signed and verified"
                          << std::endl;
            } else {
                std::cerr << "selftest FAIL (CertInstallReq sign+selfverify): digest_match=" << digest_match
                          << std::endl;
                sign_ok = false;
            }
        }
    }

    bool all_ok = sign_ok;
    for (const auto& check : checks) {
        json enc = handle_request(check.request);
        if (!enc.value("ok", false)) {
            std::cerr << "selftest FAIL (" << check.label << "): encode: " << enc.dump() << std::endl;
            all_ok = false;
            continue;
        }
        const std::string proto = check.request.at("proto").get<std::string>();
        json dec = handle_request({{"op", "decode"}, {"proto", proto}, {"hex", enc.at("hex")}});
        if (!dec.value("ok", false) || !check.verify(dec)) {
            std::cerr << "selftest FAIL (" << check.label << "): roundtrip: enc=" << enc.at("hex")
                      << " dec=" << dec.dump() << std::endl;
            all_ok = false;
            continue;
        }
        std::cout << "selftest OK  (" << check.label << "): hex=" << enc.at("hex").get<std::string>() << std::endl;
    }
    return all_ok ? 0 : 1;
}

} // namespace

int main(int argc, char** argv) {
    if (argc > 1 && std::string(argv[1]) == "--selftest") {
        return run_selftest();
    }

    // Long-lived request/response loop: one JSON object per input line, one JSON
    // object per output line. Errors are reported in-band as {"ok":false,...}.
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) {
            continue;
        }
        json response;
        try {
            response = handle_request(json::parse(line));
        } catch (const std::exception& e) {
            response = json{{"ok", false}, {"error", e.what()}};
        }
        std::cout << response.dump() << "\n";
        std::cout.flush();
    }
    return 0;
}
