// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <iso15118/d20/ev/state/supported_app_protocol.hpp>

#include <algorithm>
#include <vector>

#include <iso15118/d20/ev/state/session_setup.hpp>
#include <iso15118/d20/ev/timeouts.hpp>

#include <iso15118/detail/d20/ev/state/supported_app_protocol.hpp>
#include <iso15118/detail/helper.hpp>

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

using namespace supported_app_protocol;

void SupportedAppProtocol::enter() {
    m_ctx.log.enter_state("SupportedAppProtocol");
}

d20::ev::Result SupportedAppProtocol::feed(Event ev) {
    if (ev == Event::SEND_REQUEST) {
        const auto req = create_request(m_ctx.session_config.supported_energy_services,
                                        m_ctx.session_config.custom_protocol);
        m_ctx.send_request(req);
        m_ctx.start_timeout(d20::TimeoutType::SEQUENCE, MESSAGE_TIMEOUT_MS);
        return {};
    }

    if (ev == Event::TIMEOUT) {
        m_ctx.log("SupportedAppProtocol message timeout reached, terminating session");
        m_ctx.session_stopped = true;
        return {};
    }

    if (ev != Event::V2GTP_MESSAGE) {
        return {};
    }

    m_ctx.stop_timeout(d20::TimeoutType::SEQUENCE);

    const auto variant = m_ctx.pull_response();

    if (const auto res = variant->get_if<message_20::SupportedAppProtocolResponse>()) {
        const auto result = handle_response(*res);

        if (not result.negotiated) {
            m_ctx.log("SupportedAppProtocol negotiation failed, terminating session");
            m_ctx.session_stopped = true;
            return {};
        }

        // The selected protocol is derived from the EV's highest-priority offered service.
        const auto& services = m_ctx.session_config.supported_energy_services;
        const bool is_dc = std::any_of(services.begin(), services.end(), [](dt::ServiceCategory s) {
            return s == dt::ServiceCategory::DC or s == dt::ServiceCategory::DC_BPT or
                   s == dt::ServiceCategory::MCS or s == dt::ServiceCategory::MCS_BPT;
        });
        m_ctx.feedback.selected_protocol(is_dc ? "ISO15118-20:DC" : "ISO15118-20:AC");

        return m_ctx.create_state<SessionSetup>();
    }

    m_ctx.log("expected SupportedAppProtocolRes! But code type id: %d", variant->get_type());
    m_ctx.session_stopped = true;
    return {};
}

} // namespace iso15118::d20::ev::state
