// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <iso15118/message_2/welding_detection.hpp>

namespace iso15118::d2::ev::state {

namespace dt = message_2::datatypes;

namespace welding_detection {

message_2::WeldingDetectionRequest create_request();

struct Result {
    bool valid{false};
};

Result handle_response(const message_2::WeldingDetectionResponse& res);

} // namespace welding_detection

} // namespace iso15118::d2::ev::state
