// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <memory>
#include <optional>

#include <everest/util/fsm/fsm.hpp>

#include <iso15118/d20/context.hpp> // for d20::MessageExchange
#include <iso15118/d20/ev/config.hpp>
#include <iso15118/d20/ev/context.hpp>
#include <iso15118/d20/ev/control_event.hpp>
#include <iso15118/d20/ev/states.hpp>
#include <iso15118/d20/timeout.hpp>

#include <iso15118/io/connection_abstract.hpp>
#include <iso15118/io/sdp_packet.hpp>
#include <iso15118/io/time.hpp>

#include <iso15118/session/ev_feedback.hpp>
#include <iso15118/session/logger.hpp>

namespace iso15118 {

// EVCC-side session driver, the client-role mirror of iso15118::Session.
class EvSession {
public:
    EvSession(std::unique_ptr<io::IConnection>, d20::ev::EvSessionConfig, const session::ev::feedback::Callbacks&);
    ~EvSession();

    TimePoint const& poll();

    void push_control_event(const d20::ev::ControlEvent&);

    bool is_finished() const {
        return (ctx.session_stopped or ctx.session_paused) and not message_exchange.has_response();
    }

    void close();

private:
    struct State {
        bool connected{false};
        bool new_data{false};
        bool initial_request_sent{false};
        bool teardown_signaled{false};
    };

    std::unique_ptr<io::IConnection> connection;
    session::SessionLogger log;

    State state;

    // input buffer
    io::SdpPacket packet;

    // output buffer
    uint8_t request_buffer[1028];

    d20::MessageExchange message_exchange{{request_buffer + io::SdpPacket::V2GTP_HEADER_SIZE,
                                           sizeof(request_buffer) - io::SdpPacket::V2GTP_HEADER_SIZE}};

    d20::ev::ControlEventQueue control_event_queue;
    std::optional<d20::ev::ControlEvent> active_control_event{std::nullopt};

    d20::Timeouts timeouts;

    d20::ev::Context ctx;

    fsm::v2::FSM<d20::ev::StateBase> fsm;

    TimePoint next_session_event;

    void handle_connection_event(io::ConnectionEvent event);
    void send_request();

    std::optional<TimePoint> last_request_tx_time; // timestamp of the last request message sent
    std::optional<TimePoint> request_send_after;   // time point at which the next request may be sent
};

} // namespace iso15118
