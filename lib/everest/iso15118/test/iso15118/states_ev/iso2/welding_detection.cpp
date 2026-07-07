// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <catch2/catch_test_macros.hpp>

#include <iso15118/detail/d2/ev/state/welding_detection.hpp>

using namespace iso15118;
namespace dt = message_2::datatypes;

SCENARIO("EVCC ISO-2 WeldingDetection request/response handling") {

    GIVEN("A request") {
        const auto req = d2::ev::state::welding_detection::create_request();
        THEN("The EV reports ready with no error") {
            REQUIRE(req.dc_ev_status.ev_ready);
            REQUIRE(req.dc_ev_status.ev_error_code == dt::DC_EVErrorCode::NO_ERROR);
        }
    }

    GIVEN("An OK response") {
        message_2::WeldingDetectionResponse res;
        res.response_code = dt::ResponseCode::OK;
        res.evse_present_voltage = dt::to_physical_value(400.0, dt::Unit::V);
        THEN("It is valid") {
            REQUIRE(d2::ev::state::welding_detection::handle_response(res).valid);
        }
    }

    GIVEN("A failed response") {
        message_2::WeldingDetectionResponse res;
        res.response_code = dt::ResponseCode::FAILED;
        res.evse_present_voltage = dt::to_physical_value(0.0, dt::Unit::V);
        THEN("It is invalid") {
            REQUIRE(not d2::ev::state::welding_detection::handle_response(res).valid);
        }
    }
}
