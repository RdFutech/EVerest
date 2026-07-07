// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <cstdint>
#include <optional>

#include <iso15118/message_2/charge_parameter_discovery.hpp>
#include <iso15118/message_2/power_delivery.hpp>

namespace iso15118::d2::ev::state {

namespace dt = message_2::datatypes;

namespace power_delivery {

// Builds a single-entry ChargingProfile from the selected PMaxSchedule entry (per Josev). The single
// entry echoes the schedule start and its PMax; the fallback power applies when no entry was captured.
dt::ChargingProfile build_charging_profile(const std::optional<dt::PMaxScheduleEntry>& pmax_entry,
                                           float fallback_max_power_w);

message_2::PowerDeliveryRequest create_dc_request(dt::ChargeProgress charge_progress, uint8_t sa_schedule_tuple_id,
                                                  bool charging_complete);

message_2::PowerDeliveryRequest create_ac_request(dt::ChargeProgress charge_progress, uint8_t sa_schedule_tuple_id,
                                                  std::optional<dt::ChargingProfile> charging_profile);

struct Result {
    bool valid{false};
};

Result handle_response(const message_2::PowerDeliveryResponse& res);

} // namespace power_delivery

} // namespace iso15118::d2::ev::state
