// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <iso15118/din/state/charge_parameter_discovery.hpp>

#include <iso15118/din/state/cable_check.hpp>

#include <iso15118/detail/din/state/charge_parameter_discovery.hpp>
#include <iso15118/detail/din/state/state_helper.hpp>
#include <iso15118/detail/helper.hpp>

namespace iso15118::din::state {

message_din::ChargeParameterDiscoveryResponse handle_request(const message_din::ChargeParameterDiscoveryRequest& req,
                                                             const SessionConfig& config, bool processing_finished,
                                                             const dt::SessionId& session_id) {
    message_din::ChargeParameterDiscoveryResponse res;

    if (not validate_and_setup_header(res.header, session_id, req.header.session_id)) {
        return response_with_code(res, dt::ResponseCode::FAILED_UnknownSession);
    }

    // [V2G-DC-397] DIN 70121 is DC only.
    if (req.ev_requested_energy_transfer_type != dt::EnergyTransferMode::DC_core and
        req.ev_requested_energy_transfer_type != dt::EnergyTransferMode::DC_extended) {
        return response_with_code(res, dt::ResponseCode::FAILED_WrongEnergyTransferType);
    }

    dt::DcEvseChargeParameter param;
    param.dc_evse_status.evse_status_code = dt::DcEvseStatusCode::EVSE_Ready;
    param.dc_evse_status.evse_notification = dt::EvseNotification::None;
    param.evse_maximum_current_limit = config.evse_maximum_current_limit;
    param.evse_maximum_power_limit = config.evse_maximum_power_limit;
    param.evse_maximum_voltage_limit = config.evse_maximum_voltage_limit;
    param.evse_minimum_current_limit = config.evse_minimum_current_limit;
    param.evse_minimum_voltage_limit = config.evse_minimum_voltage_limit;
    param.evse_peak_current_ripple = config.evse_peak_current_ripple;
    param.evse_energy_to_be_delivered = config.evse_energy_to_be_delivered;
    res.dc_evse_charge_parameter = param;

    res.evse_processing = processing_finished ? dt::EvseProcessing::Finished : dt::EvseProcessing::Ongoing;

    // Note: the SAScheduleList EvseV2G advertises is not representable in the message_din type and is
    // omitted; the DIN EVCC does not require it.

    return response_with_code(res, dt::ResponseCode::OK);
}

void ChargeParameterDiscovery::enter() {
    m_ctx.log.enter_state("ChargeParameterDiscovery");
}

Result ChargeParameterDiscovery::feed(Event ev) {
    if (ev != Event::V2GTP_MESSAGE) {
        return {};
    }

    const auto variant = m_ctx.pull_request();

    if (const auto req = variant->get_if<message_din::ChargeParameterDiscoveryRequest>()) {
        // EIM/SIL: the DC parameters are available immediately, so EVSEProcessing finishes at once.
        const auto res = handle_request(*req, m_ctx.session_config, true, m_ctx.get_session_id());
        m_ctx.respond(res);

        if (res.response_code >= dt::ResponseCode::FAILED) {
            m_ctx.session_stopped = true;
            return {};
        }

        if (res.evse_processing == dt::EvseProcessing::Finished) {
            return m_ctx.create_state<CableCheck>();
        }
        return {};
    }

    m_ctx.log("expected ChargeParameterDiscoveryReq! But code type id: %d", variant->get_type());
    message_din::ChargeParameterDiscoveryResponse res;
    setup_header(res.header, m_ctx.get_session_id());
    m_ctx.respond(response_with_code(res, dt::ResponseCode::FAILED_SequenceError));
    m_ctx.session_stopped = true;
    return {};
}

} // namespace iso15118::din::state
