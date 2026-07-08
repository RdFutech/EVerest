// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <cstdint>

#include <iso15118/message_2/common_types.hpp>
#include <iso15118/message_2/power_delivery.hpp>

namespace iso15118::d2::state {

namespace dt = message_2::datatypes;

// Builds the PowerDeliveryRes, validating the echoed SAScheduleTupleID against the advertised one and
// (for an AC Start) the presence of a ChargingProfile (EvseV2G parity).
message_2::PowerDeliveryResponse handle_request(const message_2::PowerDeliveryRequest& req,
                                                const dt::SessionId& session_id, bool is_dc,
                                                uint8_t advertised_sa_schedule_tuple_id, bool cable_check_done);

} // namespace iso15118::d2::state
