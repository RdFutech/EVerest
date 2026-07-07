// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <iso15118/session/ev.hpp>

#include <cassert>
#include <chrono>
#include <cstring>

#include <arpa/inet.h>

#include <iso15118/d20/ev/state/supported_app_protocol.hpp>
#include <iso15118/d20/ev/timeouts.hpp>

#include <iso15118/detail/helper.hpp>

namespace iso15118 {

static constexpr auto SESSION_IDLE_TIMEOUT_MS = 5000;

namespace {

void log_packet_from_secc(const io::SdpPacket& packet, session::SessionLogger& logger) {
    logger.exi(static_cast<uint16_t>(packet.get_payload_type()), packet.get_payload_buffer(),
               packet.get_payload_length(), session::logging::ExiMessageDirection::TO_EV);
}

std::unique_ptr<message_20::Variant> make_variant_from_packet(const io::SdpPacket& packet) {
    return std::make_unique<message_20::Variant>(
        packet.get_payload_type(), io::StreamInputView{packet.get_payload_buffer(), packet.get_payload_length()});
}

void raise_invalid_packet_state(const io::SdpPacket& sdp_packet) {
    using PacketState = io::SdpPacket::State;

    auto error = std::string("Error while reading sdp packet: ");
    switch (sdp_packet.get_state()) {
    case PacketState::INVALID_HEADER:
        error += "invalid sdp packet header";
        break;
    case PacketState::PAYLOAD_TOO_LONG:
        error += "packet too large for buffer";
        break;
    default:
        assert(false);
    }

    log_and_throw(error.c_str());
}

// mirror of the SECC-side read_single_sdp_packet (iso.cpp); returns true if it would block.
bool read_packet(io::IConnection& connection, io::SdpPacket& sdp_packet) {
    using PacketState = io::SdpPacket::State;

    assert(sdp_packet.get_state() == PacketState::BUFFER_EMPTY || sdp_packet.get_state() == PacketState::HEADER_READ);

    const auto first_try =
        connection.read(sdp_packet.get_current_buffer_pos(), sdp_packet.get_remaining_bytes_to_read());
    sdp_packet.update_read_bytes(first_try.bytes_read);

    if (first_try.would_block) {
        return true;
    }

    if (sdp_packet.get_state() == PacketState::COMPLETE) {
        return false;
    }

    if (sdp_packet.get_state() != PacketState::HEADER_READ) {
        raise_invalid_packet_state(sdp_packet);
    }

    const auto second_try =
        connection.read(sdp_packet.get_current_buffer_pos(), sdp_packet.get_remaining_bytes_to_read());
    sdp_packet.update_read_bytes(second_try.bytes_read);

    if (second_try.would_block) {
        return true;
    }

    if (sdp_packet.get_state() != PacketState::COMPLETE) {
        raise_invalid_packet_state(sdp_packet);
    }

    return false;
}

size_t setup_request_header(uint8_t* buffer, io::v2gtp::PayloadType payload_type, size_t size) {
    buffer[0] = io::SDP_PROTOCOL_VERSION;
    buffer[1] = io::SDP_INVERSE_PROTOCOL_VERSION;

    const uint16_t request_payload_type =
        htons(static_cast<std::underlying_type_t<io::v2gtp::PayloadType>>(payload_type));
    std::memcpy(buffer + 2, &request_payload_type, sizeof(request_payload_type));

    const uint32_t tmp32 = htonl(size);
    std::memcpy(buffer + 4, &tmp32, sizeof(tmp32));

    return size + io::SdpPacket::V2GTP_HEADER_SIZE;
}

} // namespace

EvSession::EvSession(std::unique_ptr<io::IConnection> connection_, d20::ev::EvSessionConfig session_config,
                     const session::ev::feedback::Callbacks& callbacks) :
    connection(std::move(connection_)),
    log(this),
    ctx(callbacks, log, std::move(session_config), active_control_event, message_exchange, timeouts),
    fsm(ctx.create_state<d20::ev::state::SupportedAppProtocol>()) {

    next_session_event = offset_time_point_by_ms(get_current_time_point(), SESSION_IDLE_TIMEOUT_MS);
    connection->set_event_callback([this](io::ConnectionEvent event) { this->handle_connection_event(event); });
}

EvSession::~EvSession() = default;

void EvSession::push_control_event(const d20::ev::ControlEvent& event) {
    control_event_queue.push(event);
}

TimePoint const& EvSession::poll() {
    const auto now = get_current_time_point();
    next_session_event = offset_time_point_by_ms(now, SESSION_IDLE_TIMEOUT_MS);

    if (not state.connected) {
        return next_session_event;
    }

    if (state.new_data) {
        const bool would_block = read_packet(*connection, packet);
        if (would_block) {
            state.new_data = false;
        }
    }

    // deliver queued control events to the current state
    while ((active_control_event = control_event_queue.pop()) != std::nullopt) {
        [[maybe_unused]] const auto res = fsm.feed(d20::ev::Event::CONTROL_MESSAGE);
    }
    active_control_event.reset();

    // check timeouts
    const auto timeouts_reached = timeouts.check();
    if (timeouts_reached.has_value()) {
        for (const auto& timeout : timeouts_reached.value()) {
            ctx.set_active_timeout(timeout);
            [[maybe_unused]] const auto res = fsm.feed(d20::ev::Event::TIMEOUT);
            timeouts.reset_timeout(timeout);
        }
    }

    // handle a complete incoming packet
    if (packet.is_complete()) {
        log_packet_from_secc(packet, log);

        message_exchange.set_request(make_variant_from_packet(packet));
        packet = {};

        const auto response_msg_type = ctx.peek_response_type();
        ctx.feedback.v2g_message(response_msg_type);

        const auto res = fsm.feed(d20::ev::Event::V2GTP_MESSAGE);

        // The new state emits its request when fed SEND_REQUEST (enter() stays side-effect free).
        if (res.transitioned() and not is_finished()) {
            [[maybe_unused]] const auto send_res = fsm.feed(d20::ev::Event::SEND_REQUEST);
        }
    }

    // send a pending request, paced to at least MIN_REQUEST_INTERVAL_MS apart
    if (message_exchange.has_response()) {
        if (not request_send_after.has_value()) {
            request_send_after = now;
            if (last_request_tx_time.has_value()) {
                const auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
                    get_current_time_point() - last_request_tx_time.value());
                if (elapsed < std::chrono::milliseconds(d20::ev::MIN_REQUEST_INTERVAL_MS)) {
                    request_send_after =
                        offset_time_point_by_ms(last_request_tx_time.value(), d20::ev::MIN_REQUEST_INTERVAL_MS);
                }
            }
        }

        if (request_send_after.has_value() && now < request_send_after.value()) {
            next_session_event = request_send_after.value();
        } else {
            request_send_after.reset();
            send_request();
        }
    } else {
        request_send_after.reset();
    }

    if (is_finished() and not state.teardown_signaled) {
        state.teardown_signaled = true;
        // The SECC keeps the TCP connection open ~5 s after SessionStopRes [V2G20-1643]; closing from
        // our side after receiving the response is correct.
        connection->close();
        // Publish v2g_session_finished exactly once per session, on any termination path [flow spec §4.5].
        ctx.feedback.v2g_session_finished();
        const auto signal =
            ctx.session_paused ? session::ev::feedback::Signal::DLINK_PAUSE : session::ev::feedback::Signal::DLINK_TERMINATE;
        ctx.feedback.signal(signal);
    }

    return next_session_event;
}

void EvSession::send_request() {
    const auto [got_request, payload_size, stored_payload_type, stored_request_type] =
        message_exchange.check_and_clear_response();
    if (not got_request) {
        return;
    }

    const auto request_size = setup_request_header(request_buffer, stored_payload_type, payload_size);
    connection->write(request_buffer, request_size);
    last_request_tx_time = get_current_time_point();

    log.exi(static_cast<uint16_t>(stored_payload_type), request_buffer + io::SdpPacket::V2GTP_HEADER_SIZE, payload_size,
            session::logging::ExiMessageDirection::FROM_EV);

    ctx.feedback.v2g_message(stored_request_type);
}

void EvSession::handle_connection_event(io::ConnectionEvent event) {
    using Event = io::ConnectionEvent;
    switch (event) {
    case Event::ACCEPTED:
        state.connected = true;
        log("Connection accepted to SECC");
        return;

    case Event::OPEN:
        state.connected = true;
        if (not state.initial_request_sent) {
            state.initial_request_sent = true;
            // Kick off the handshake: the SupportedAppProtocol state emits its request.
            [[maybe_unused]] const auto res = fsm.feed(d20::ev::Event::SEND_REQUEST);
        }
        return;

    case Event::NEW_DATA:
        state.new_data = true;
        return;

    case Event::CLOSED:
        state.connected = false;
        logf_info("Connection is closed");
        return;
    }
}

void EvSession::close() {
    connection->close();
    ctx.feedback.signal(session::ev::feedback::Signal::DLINK_TERMINATE);
    ctx.session_stopped = true;
}

} // namespace iso15118
