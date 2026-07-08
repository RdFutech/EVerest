// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <iso15118/session/secc_sap.hpp>

#include <algorithm>
#include <array>
#include <map>

namespace iso15118::session::secc_sap {

using ResponseCode = message_20::SupportedAppProtocolResponse::ResponseCode;

namespace {

// The DC/AC -20 namespace literals have their single source in session/protocol.hpp; the DER variants
// are specific to this SECC handler (they run on the -20 engine).
constexpr auto ISO20_DER_IEC_NAMESPACE = "urn:iso:std:iso:15118:-20:AC-DER-IEC";
constexpr auto ISO20_DER_SAE_NAMESPACE = "urn:iso:std:iso:15118:-20:AC-DER-SAE";

constexpr std::array AcNamespaces = {ISO20_AC_PROTOCOL_NAMESPACE, ISO20_DER_IEC_NAMESPACE, ISO20_DER_SAE_NAMESPACE};

struct SupportedEnergyModes {
    bool ac{false};
    bool dc{false};
    bool acdp{false};
    bool wpt{false};
};

bool protocol_supported(ProtocolId id, const std::vector<ProtocolId>& supported_protocols) {
    return std::find(supported_protocols.begin(), supported_protocols.end(), id) != supported_protocols.end();
}

bool is_ac_namespace(const std::string& protocol_namespace) {
    return std::find(AcNamespaces.begin(), AcNamespaces.end(), protocol_namespace) != AcNamespaces.end();
}

} // namespace

HandleResult handle_request(const message_20::SupportedAppProtocolRequest& req,
                            const std::vector<ProtocolId>& supported_protocols,
                            const std::vector<dt::ServiceCategory>& supported_energy_services,
                            bool selecting_sap_based_on_energy_service,
                            const std::optional<std::string>& custom_protocol) {
    SupportedEnergyModes energy_modes{false, false, false, false};

    if (selecting_sap_based_on_energy_service) {
        for (const auto& service : supported_energy_services) {
            if (service == dt::ServiceCategory::AC or service == dt::ServiceCategory::AC_BPT) {
                energy_modes.ac = true;
            } else if (service == dt::ServiceCategory::DC or service == dt::ServiceCategory::DC_BPT or
                       service == dt::ServiceCategory::MCS or service == dt::ServiceCategory::MCS_BPT) {
                energy_modes.dc = true;
            } else if (service == dt::ServiceCategory::DC_ACDP or service == dt::ServiceCategory::DC_ACDP_BPT) {
                energy_modes.acdp = true;
            } else if (service == dt::ServiceCategory::WPT) {
                energy_modes.wpt = true;
            }
        }
    } else {
        energy_modes = SupportedEnergyModes{true, true, true, true};
    }

    const bool iso20_supported = protocol_supported(ProtocolId::ISO15118_20, supported_protocols);
    const bool iso2_supported = protocol_supported(ProtocolId::ISO15118_2, supported_protocols);
    const bool din_supported = protocol_supported(ProtocolId::DIN70121, supported_protocols);

    std::map<uint8_t, uint8_t> ev_supported_protocols{};   // key: priority, value: schema_id
    std::map<uint8_t, std::string> ev_supported_namespaces{}; // key: priority, value: namespace

    for (const auto& protocol : req.app_protocol) {
        const auto is_dc =
            iso20_supported and protocol.protocol_namespace == ISO20_DC_PROTOCOL_NAMESPACE and energy_modes.dc;
        const auto is_ac = iso20_supported and is_ac_namespace(protocol.protocol_namespace) and energy_modes.ac;
        // ISO 15118-2 covers both AC and DC under a single namespace.
        const auto is_iso2 =
            iso2_supported and protocol.protocol_namespace == ISO2_NAMESPACE and (energy_modes.ac or energy_modes.dc);
        // DIN SPEC 70121 is DC only.
        const auto is_din =
            din_supported and protocol.protocol_namespace == DIN70121_NAMESPACE and energy_modes.dc;
        const auto is_custom = custom_protocol.has_value() ? protocol.protocol_namespace == custom_protocol.value()
                                                           : false;

        if (is_dc or is_ac or is_iso2 or is_din or is_custom) {
            ev_supported_protocols[protocol.priority] = protocol.schema_id;
            ev_supported_namespaces[protocol.priority] = protocol.protocol_namespace;
        }
    }

    HandleResult result;

    if (ev_supported_protocols.empty()) {
        result.response.response_code = ResponseCode::Failed_NoNegotiation;
        return result;
    }

    // [V2G20-167] Highest Prio: 1, Lowest Prio: 20
    result.response.schema_id = ev_supported_protocols.begin()->second;
    result.response.response_code = ResponseCode::OK_SuccessfulNegotiation;
    result.selected_namespace = ev_supported_namespaces.begin()->second;
    return result;
}

std::optional<ProtocolId> protocol_id_from_selected_namespace(const std::string& selected_namespace,
                                                              const std::optional<std::string>& custom_protocol) {
    if (custom_protocol.has_value() and selected_namespace == custom_protocol.value()) {
        return ProtocolId::ISO15118_20;
    }
    if (is_ac_namespace(selected_namespace)) {
        // Covers the plain -20 AC namespace as well as the AC-DER-IEC / AC-DER-SAE variants.
        return ProtocolId::ISO15118_20;
    }
    return protocol_id_from_namespace(selected_namespace);
}

} // namespace iso15118::session::secc_sap
