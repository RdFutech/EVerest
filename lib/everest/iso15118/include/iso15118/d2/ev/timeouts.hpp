// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <cstdint>

// EVCC ISO 15118-2 timeouts (Josev iso15118_2/timeouts.py + ISO 15118-2 Table 109).
namespace iso15118::d2::ev {

// Per-message response timeouts (armed when a request is sent, stopped on response).
constexpr uint32_t MESSAGE_TIMEOUT_MS = 2000;
constexpr uint32_t MESSAGE_TIMEOUT_SERVICE_DETAIL_MS = 5000;
constexpr uint32_t MESSAGE_TIMEOUT_POWER_DELIVERY_MS = 5000;
constexpr uint32_t MESSAGE_TIMEOUT_CURRENT_DEMAND_MS = 500;
constexpr uint32_t MESSAGE_TIMEOUT_CHARGING_STATUS_MS = 2000;

// Guard timeouts for the "Ongoing" polling loops.
constexpr uint32_t TIMEOUT_ONGOING_MS = 60000;          // V2G_EVCC_Ongoing_Timeout (Authorization/CPD)
constexpr uint32_t TIMEOUT_CABLE_CHECK_MS = 40000;      // V2G_EVCC_CableCheck_Timeout
constexpr uint32_t TIMEOUT_PRE_CHARGE_MS = 50000;       // V2G_EVCC_PreCharge_Timeout
constexpr uint32_t TIMEOUT_WELDING_DETECTION_MS = 20000;

// Minimum interval between two consecutive request messages (paces the Ongoing resend loops).
constexpr uint32_t MIN_REQUEST_INTERVAL_MS = 100;

// Number of WeldingDetection cycles before the EV sends the terminating request.
constexpr int WELDING_DETECTION_CYCLES = 3;

} // namespace iso15118::d2::ev
