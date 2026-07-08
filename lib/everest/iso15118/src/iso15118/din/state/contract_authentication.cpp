// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <iso15118/din/state/contract_authentication.hpp>

#include <iso15118/din/state/charge_parameter_discovery.hpp>

#include <iso15118/detail/din/state/contract_authentication.hpp>
#include <iso15118/detail/din/state/state_helper.hpp>
#include <iso15118/detail/helper.hpp>

namespace iso15118::din::state {

message_din::ContractAuthenticationResponse handle_request(bool authorized, const dt::SessionId& session_id) {
    message_din::ContractAuthenticationResponse res;
    setup_header(res.header, session_id);
    res.evse_processing = authorized ? dt::EvseProcessing::Finished : dt::EvseProcessing::Ongoing;
    return response_with_code(res, dt::ResponseCode::OK);
}

void ContractAuthentication::enter() {
    m_ctx.log.enter_state("ContractAuthentication");
}

Result ContractAuthentication::feed(Event ev) {
    if (ev == Event::CONTROL_MESSAGE) {
        if (const auto* control_data = m_ctx.get_control_event<d20::AuthorizationResponse>()) {
            m_ctx.authorized = static_cast<bool>(*control_data);
        }
        return {};
    }

    if (ev != Event::V2GTP_MESSAGE) {
        return {};
    }

    const auto variant = m_ctx.pull_request();

    if (const auto req = variant->get_if<message_din::ContractAuthenticationRequest>()) {
        // Signal the EIM authorization request once, when the first ContractAuthenticationReq arrives.
        if (not auth_requested) {
            m_ctx.feedback.signal(session::feedback::Signal::REQUIRE_AUTH_EIM);
            auth_requested = true;
        }

        if (req->header.session_id != m_ctx.get_session_id()) {
            message_din::ContractAuthenticationResponse res;
            setup_header(res.header, m_ctx.get_session_id());
            m_ctx.respond(response_with_code(res, dt::ResponseCode::FAILED_UnknownSession));
            m_ctx.session_stopped = true;
            return {};
        }

        const auto res = handle_request(m_ctx.authorized, m_ctx.get_session_id());
        m_ctx.respond(res);

        if (res.evse_processing == dt::EvseProcessing::Finished) {
            return m_ctx.create_state<ChargeParameterDiscovery>();
        }
        return {};
    }

    m_ctx.log("expected ContractAuthenticationReq! But code type id: %d", variant->get_type());
    message_din::ContractAuthenticationResponse res;
    setup_header(res.header, m_ctx.get_session_id());
    m_ctx.respond(response_with_code(res, dt::ResponseCode::FAILED_SequenceError));
    m_ctx.session_stopped = true;
    return {};
}

} // namespace iso15118::din::state
