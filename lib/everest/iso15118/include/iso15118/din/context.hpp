// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <any>
#include <memory>
#include <optional>
#include <tuple>

#include <iso15118/io/sdp.hpp>
#include <iso15118/io/stream_view.hpp>
#include <iso15118/message_din/payload_type.hpp>
#include <iso15118/message_din/type.hpp>
#include <iso15118/message_din/variant.hpp>

namespace iso15118::din {

// DIN SPEC 70121 counterpart of d20::MessageExchange. Serializes an outgoing request into the shared
// output buffer and holds the last decoded incoming message.
class MessageExchange {
public:
    explicit MessageExchange(io::StreamOutputView);

    void set_request(std::unique_ptr<message_din::Variant> new_request);
    std::unique_ptr<message_din::Variant> pull_request();
    message_din::Type peek_request_type() const;

    template <typename MessageType> void set_response(const MessageType& msg) {
        response_size = message_din::serialize(msg, response);
        response_available = true;
        payload_type = message_din::PayloadTypeTrait<MessageType>::type;
        response_type = message_din::TypeTrait<MessageType>::type;
        response_message = msg;
    }

    template <typename Msg> std::optional<Msg> get_response() {
        static_assert(message_din::TypeTrait<Msg>::type != message_din::Type::None, "Unhandled type!");
        if (message_din::TypeTrait<Msg>::type != response_type) {
            return std::nullopt;
        }
        try {
            return std::any_cast<Msg>(response_message);
        } catch (const std::bad_any_cast&) {
            return std::nullopt;
        }
    }

    std::tuple<bool, size_t, io::v2gtp::PayloadType, message_din::Type> check_and_clear_response();
    bool has_response() const {
        return response_available;
    }

private:
    // input
    std::unique_ptr<message_din::Variant> request{nullptr};

    // output
    const io::StreamOutputView response;
    size_t response_size{0};
    bool response_available{false};
    io::v2gtp::PayloadType payload_type;
    message_din::Type response_type{message_din::Type::None};
    std::any response_message;
};

} // namespace iso15118::din
