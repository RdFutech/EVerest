// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <iso15118/session/protocol.hpp>

#include <algorithm>
#include <vector>

#include <iso15118/detail/d20/ev/state/supported_app_protocol.hpp>

namespace iso15118 {

std::optional<ProtocolId> protocol_id_from_namespace(const std::string& protocol_namespace) {
    if (protocol_namespace == ISO20_DC_PROTOCOL_NAMESPACE or protocol_namespace == ISO20_AC_PROTOCOL_NAMESPACE) {
        return ProtocolId::ISO15118_20;
    }
    if (protocol_namespace == ISO2_NAMESPACE) {
        return ProtocolId::ISO15118_2;
    }
    if (protocol_namespace == DIN70121_NAMESPACE) {
        return ProtocolId::DIN70121;
    }
    return std::nullopt;
}

} // namespace iso15118

namespace iso15118::d20::ev::state {

using ResponseCode = message_20::SupportedAppProtocolResponse::ResponseCode;

namespace supported_app_protocol {

message_20::SupportedAppProtocolRequest create_request(const std::vector<dt::ServiceCategory>& supported_energy_services,
                                                       const std::optional<std::string>& custom_protocol) {
    message_20::SupportedAppProtocolRequest req;

    std::vector<std::string> namespaces;
    uint8_t counter = 1; // schema_id and priority both start at 1

    const auto add_namespace = [&](const std::string& ns) {
        if (std::find(namespaces.begin(), namespaces.end(), ns) != namespaces.end()) {
            return;
        }
        namespaces.push_back(ns);
        req.app_protocol.push_back({ns, 1, 0, counter, counter});
        ++counter;
    };

    for (const auto service : supported_energy_services) {
        switch (service) {
        case dt::ServiceCategory::AC:
        case dt::ServiceCategory::AC_BPT:
        case dt::ServiceCategory::AC_DER_IEC:
        case dt::ServiceCategory::AC_DER_SAE:
            add_namespace(ISO20_AC_NAMESPACE);
            break;
        case dt::ServiceCategory::DC:
        case dt::ServiceCategory::DC_BPT:
        case dt::ServiceCategory::MCS:
        case dt::ServiceCategory::MCS_BPT:
            add_namespace(ISO20_DC_NAMESPACE);
            break;
        default:
            break;
        }
    }

    if (custom_protocol.has_value()) {
        add_namespace(custom_protocol.value());
    }

    return req;
}

Result handle_response(const message_20::SupportedAppProtocolResponse& res) {
    const bool negotiated = (res.response_code == ResponseCode::OK_SuccessfulNegotiation) or
                            (res.response_code == ResponseCode::OK_SuccessfulNegotiationWithMinorDeviation);
    return {negotiated, res.schema_id};
}

} // namespace supported_app_protocol

} // namespace iso15118::d20::ev::state
