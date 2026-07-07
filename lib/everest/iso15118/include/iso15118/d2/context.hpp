// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <any>
#include <memory>
#include <optional>
#include <tuple>

#include <iso15118/io/sdp.hpp>
#include <iso15118/io/stream_view.hpp>
#include <iso15118/message_2/payload_type.hpp>
#include <iso15118/message_2/type.hpp>
#include <iso15118/message_2/variant.hpp>

namespace iso15118::d2 {

// Message exchange for ISO 15118-2, mirroring d20::MessageExchange but over the message_2 types. The
// EV side stages an outgoing request in the response slot and stores the incoming decoded message in
// the request slot.
class MessageExchange {
public:
    explicit MessageExchange(io::StreamOutputView);

    void set_request(std::unique_ptr<message_2::Variant> new_request);
    std::unique_ptr<message_2::Variant> pull_request();
    message_2::Type peek_request_type() const;

    template <typename MessageType> void set_response(const MessageType& msg) {
        response_size = message_2::serialize(msg, response);
        response_available = true;
        payload_type = message_2::PayloadTypeTrait<MessageType>::type;
        response_type = message_2::TypeTrait<MessageType>::type;
        response_message = msg;
    }

    template <typename Msg> std::optional<Msg> get_response() {
        static_assert(message_2::TypeTrait<Msg>::type != message_2::Type::None, "Unhandled type!");
        if (message_2::TypeTrait<Msg>::type != response_type) {
            return std::nullopt;
        }
        try {
            return std::any_cast<Msg>(response_message);
        } catch (const std::bad_any_cast&) {
            return std::nullopt;
        }
    }

    std::tuple<bool, size_t, io::v2gtp::PayloadType, message_2::Type> check_and_clear_response();
    bool has_response() const {
        return response_available;
    }

private:
    // input
    std::unique_ptr<message_2::Variant> request{nullptr};

    // output
    const io::StreamOutputView response;
    size_t response_size{0};
    bool response_available{false};
    io::v2gtp::PayloadType payload_type{io::v2gtp::PayloadType::SAP};
    message_2::Type response_type{message_2::Type::None};
    std::any response_message;
};

} // namespace iso15118::d2
