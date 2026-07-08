// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <catch2/catch_test_macros.hpp>

#include <iso15118/detail/d2/state/power_delivery.hpp>

using namespace iso15118;
namespace dt = message_2::datatypes;

SCENARIO("ISO 15118-2 SECC PowerDelivery handling") {
    const dt::SessionId id{};

    GIVEN("A DC Start with a matching SAScheduleTupleID") {
        message_2::PowerDeliveryRequest req;
        req.charge_progress = dt::ChargeProgress::Start;
        req.sa_schedule_tuple_id = 1;
        const auto res = d2::state::handle_request(req, id, true, 1, true);
        THEN("OK with DC_EVSEStatus") {
            REQUIRE(res.response_code == dt::ResponseCode::OK);
            REQUIRE(res.dc_evse_status.has_value());
            REQUIRE(res.dc_evse_status->isolation_status.value() == dt::IsolationLevel::Valid);
        }
    }

    GIVEN("A mismatched SAScheduleTupleID") {
        message_2::PowerDeliveryRequest req;
        req.charge_progress = dt::ChargeProgress::Start;
        req.sa_schedule_tuple_id = 5;
        const auto res = d2::state::handle_request(req, id, true, 1, true);
        THEN("FAILED_TariffSelectionInvalid") {
            REQUIRE(res.response_code == dt::ResponseCode::FAILED_TariffSelectionInvalid);
        }
    }

    GIVEN("An AC Start without a ChargingProfile") {
        message_2::PowerDeliveryRequest req;
        req.charge_progress = dt::ChargeProgress::Start;
        req.sa_schedule_tuple_id = 1;
        const auto res = d2::state::handle_request(req, id, false, 1, false);
        THEN("FAILED_ChargingProfileInvalid") {
            REQUIRE(res.response_code == dt::ResponseCode::FAILED_ChargingProfileInvalid);
        }
    }

    GIVEN("An AC Start with a ChargingProfile") {
        message_2::PowerDeliveryRequest req;
        req.charge_progress = dt::ChargeProgress::Start;
        req.sa_schedule_tuple_id = 1;
        req.charging_profile.emplace();
        const auto res = d2::state::handle_request(req, id, false, 1, false);
        THEN("OK with AC_EVSEStatus") {
            REQUIRE(res.response_code == dt::ResponseCode::OK);
            REQUIRE(res.ac_evse_status.has_value());
        }
    }
}
