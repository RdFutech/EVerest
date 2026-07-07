// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <optional>
#include <string>
#include <vector>

#include <iso15118/message/common_types.hpp>
#include <iso15118/message/supported_app_protocol.hpp>

namespace iso15118::d20::ev::state {

namespace dt = message_20::datatypes;

constexpr auto ISO20_DC_NAMESPACE = "urn:iso:std:iso:15118:-20:DC";
constexpr auto ISO20_AC_NAMESPACE = "urn:iso:std:iso:15118:-20:AC";

// Per-state nested namespace to avoid ambiguity of the (identically named) create_request overloads.
namespace supported_app_protocol {

message_20::SupportedAppProtocolRequest create_request(const std::vector<dt::ServiceCategory>& supported_energy_services,
                                                       const std::optional<std::string>& custom_protocol);

struct Result {
    bool negotiated{false};
    std::optional<uint8_t> schema_id{std::nullopt};
};

Result handle_response(const message_20::SupportedAppProtocolResponse& res);

} // namespace supported_app_protocol

} // namespace iso15118::d20::ev::state
