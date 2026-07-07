// SPDX-License-Identifier: Apache-2.0
// Copyright 2024 Pionix GmbH and Contributors to EVerest
#pragma once

#include <cassert>

#include <iso15118/message_din/variant.hpp>

#include "cb_exi.hpp"

struct din_MessageHeaderType;

namespace iso15118::message_din {

// In DIN SPEC 70121 the header lives at V2G_Message level and is shared by all message bodies.
// The header pointer is carried here so insert_type can populate the message's header member.
struct VariantAccess {
    // input
    exi_bitstream_t input_stream;
    const din_MessageHeaderType* header{nullptr};

    // output
    void*& data;
    iso15118::message_din::Type& type;
    iso15118::message_din::Variant::CustomDeleter& custom_deleter;
    std::string& error;

    template <typename MessageType, typename CbExiMessageType> void insert_type(const CbExiMessageType& in) {
        assert(data == nullptr);

        data = new MessageType;
        type = iso15118::message_din::TypeTrait<MessageType>::type;
        custom_deleter = [](void* ptr) { delete static_cast<MessageType*>(ptr); };

        auto& out = *static_cast<MessageType*>(data);
        convert(in, out);
        convert(*header, out.header);
    };
};

template <typename CbExiMessageType> void insert_type(VariantAccess& va, const CbExiMessageType&);

template <typename MessageType> int serialize_to_exi(const MessageType& in, exi_bitstream_t& out);

template <typename MessageType>
size_t serialize_helper(const MessageType& in, const io::StreamOutputView& stream_view) {
    auto out = get_exi_output_stream(stream_view);

    const auto error = serialize_to_exi(in, out);

    if (error != 0) {
        throw std::runtime_error("Could not encode exi: " + std::to_string(error));
    }

    return exi_bitstream_get_length(&out);
}

} // namespace iso15118::message_din
