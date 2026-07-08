// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <iso15118/d2/state/authorization.hpp>

#include <iso15118/d2/state/charge_parameter_discovery.hpp>

#include <iso15118/detail/d2/state/authorization.hpp>
#include <iso15118/detail/helper.hpp>

namespace iso15118::d2::state {

namespace {
constexpr uint32_t TIMEOUT_EIM_ONGOING_MS = 60000;
} // namespace

message_2::AuthorizationResponse handle_request([[maybe_unused]] const message_2::AuthorizationRequest& req,
                                                const dt::SessionId& session_id, bool authorized,
                                                bool timeout_reached) {
    message_2::AuthorizationResponse res;
    res.header.session_id = session_id;

    if (timeout_reached) {
        res.response_code = dt::ResponseCode::FAILED;
        res.evse_processing = dt::EVSEProcessing::Finished;
        return res;
    }

    res.response_code = dt::ResponseCode::OK;
    res.evse_processing = authorized ? dt::EVSEProcessing::Finished : dt::EVSEProcessing::Ongoing;
    return res;
}

void Authorization::enter() {
    m_ctx.log.enter_state("Authorization");
}

Result Authorization::feed(Event ev) {
    if (ev == Event::CONTROL_MESSAGE) {
        if (const auto* control = m_ctx.get_control_event<d20::AuthorizationResponse>()) {
            m_ctx.authorized = static_cast<bool>(*control);
        }
        return {};
    }

    if (ev == Event::TIMEOUT) {
        const auto* timeout = m_ctx.get_active_timeout();
        if (timeout and *timeout == d20::TimeoutType::ONGOING) {
            timeout_ongoing_reached = true;
        }
        return {};
    }

    if (ev != Event::V2GTP_MESSAGE) {
        return {};
    }

    const auto variant = m_ctx.pull_request();

    const auto req = variant->get_if<message_2::AuthorizationRequest>();
    if (req == nullptr) {
        m_ctx.log("expected AuthorizationReq! But code type id: %d", variant->get_type());
        m_ctx.session_stopped = true;
        return {};
    }

    if (first_req_msg) {
        m_ctx.feedback.signal(session::feedback::Signal::REQUIRE_AUTH_EIM);
        m_ctx.start_timeout(d20::TimeoutType::ONGOING, TIMEOUT_EIM_ONGOING_MS);
        first_req_msg = false;
    }

    const auto res = handle_request(*req, m_ctx.get_session_id(), m_ctx.authorized, timeout_ongoing_reached);
    m_ctx.respond(res);

    if (res.response_code >= dt::ResponseCode::FAILED) {
        m_ctx.session_stopped = true;
        return {};
    }

    if (res.evse_processing == dt::EVSEProcessing::Finished) {
        m_ctx.stop_timeout(d20::TimeoutType::ONGOING);
        return m_ctx.create_state<ChargeParameterDiscovery>();
    }

    return {};
}

} // namespace iso15118::d2::state
