// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <iso15118/message_2/cable_check.hpp>

namespace iso15118::d2::ev::state {

namespace dt = message_2::datatypes;

namespace cable_check {

message_2::CableCheckRequest create_request();

struct Result {
    bool valid{false};
    bool finished{false};
};

Result handle_response(const message_2::CableCheckResponse& res);

} // namespace cable_check

} // namespace iso15118::d2::ev::state
