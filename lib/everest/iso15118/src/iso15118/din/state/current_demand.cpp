// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <iso15118/din/state/current_demand.hpp>

#include <iso15118/din/state/power_delivery.hpp>

#include <iso15118/detail/din/state/current_demand.hpp>
#include <iso15118/detail/din/state/state_helper.hpp>
#include <iso15118/detail/helper.hpp>

namespace iso15118::din::state {

message_din::CurrentDemandResponse handle_request(const message_din::CurrentDemandRequest& req,
                                                  const SessionConfig& config, float present_voltage,
                                                  float present_current, const dt::SessionId& session_id) {
    message_din::CurrentDemandResponse res;

    if (not validate_and_setup_header(res.header, session_id, req.header.session_id)) {
        return response_with_code(res, dt::ResponseCode::FAILED_UnknownSession);
    }

    res.dc_evse_status.evse_status_code = dt::DcEvseStatusCode::EVSE_Ready;
    res.dc_evse_status.evse_isolation_status = dt::IsolationLevel::Valid;
    res.dc_evse_status.evse_notification = dt::EvseNotification::None;

    res.evse_present_voltage = present_voltage;
    res.evse_present_current = present_current;

    res.evse_maximum_current_limit = config.evse_maximum_current_limit;
    res.evse_maximum_voltage_limit = config.evse_maximum_voltage_limit;
    res.evse_maximum_power_limit = config.evse_maximum_power_limit;

    res.evse_current_limit_achieved = present_current >= config.evse_maximum_current_limit;
    res.evse_voltage_limit_achieved = present_voltage >= config.evse_maximum_voltage_limit;
    res.evse_power_limit_achieved = false;

    return response_with_code(res, dt::ResponseCode::OK);
}

void CurrentDemand::enter() {
    m_ctx.log.enter_state("CurrentDemand");
}

Result CurrentDemand::feed(Event ev) {
    if (ev == Event::CONTROL_MESSAGE) {
        if (const auto* control_data = m_ctx.get_control_event<d20::PresentVoltageCurrent>()) {
            m_ctx.present_voltage = control_data->voltage;
            m_ctx.present_current = control_data->current;
        }
        return {};
    }

    if (ev != Event::V2GTP_MESSAGE) {
        return {};
    }

    // The EVCC ends charging by sending a PowerDeliveryReq(ready=false); defer it to the PowerDelivery
    // state without consuming the request (WAIT_FOR_CURRENTDEMAND_POWERDELIVERY).
    if (m_ctx.peek_request_type() == message_din::Type::PowerDeliveryReq) {
        return m_ctx.create_state<PowerDelivery>();
    }

    const auto variant = m_ctx.pull_request();

    if (const auto req = variant->get_if<message_din::CurrentDemandRequest>()) {
        if (not charge_loop_started) {
            m_ctx.feedback.signal(session::feedback::Signal::CHARGE_LOOP_STARTED);
            charge_loop_started = true;
        }

        const auto res = handle_request(*req, m_ctx.session_config, m_ctx.present_voltage, m_ctx.present_current,
                                        m_ctx.get_session_id());
        m_ctx.respond(res);

        if (res.response_code >= dt::ResponseCode::FAILED) {
            m_ctx.session_stopped = true;
        }
        return {};
    }

    m_ctx.log("expected CurrentDemandReq! But code type id: %d", variant->get_type());
    message_din::CurrentDemandResponse res;
    setup_header(res.header, m_ctx.get_session_id());
    m_ctx.respond(response_with_code(res, dt::ResponseCode::FAILED_SequenceError));
    m_ctx.session_stopped = true;
    return {};
}

} // namespace iso15118::din::state
