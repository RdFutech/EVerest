// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <catch2/catch_test_macros.hpp>

#include <iso15118/detail/d2/ev/state/cable_check.hpp>

using namespace iso15118;
namespace dt = message_2::datatypes;

SCENARIO("EVCC ISO-2 CableCheck request/response handling") {

    GIVEN("A request") {
        const auto req = d2::ev::state::cable_check::create_request();
        THEN("The EV reports ready with no error") {
            REQUIRE(req.dc_ev_status.ev_ready);
            REQUIRE(req.dc_ev_status.ev_error_code == dt::DC_EVErrorCode::NO_ERROR);
        }
    }

    GIVEN("An Ongoing response") {
        message_2::CableCheckResponse res;
        res.response_code = dt::ResponseCode::OK;
        res.evse_processing = dt::EVSEProcessing::Ongoing;
        const auto result = d2::ev::state::cable_check::handle_response(res);
        THEN("It is valid but not finished") {
            REQUIRE(result.valid);
            REQUIRE(not result.finished);
        }
    }

    GIVEN("A Finished response") {
        message_2::CableCheckResponse res;
        res.response_code = dt::ResponseCode::OK;
        res.evse_processing = dt::EVSEProcessing::Finished;
        const auto result = d2::ev::state::cable_check::handle_response(res);
        THEN("It is finished") {
            REQUIRE(result.valid);
            REQUIRE(result.finished);
        }
    }

    GIVEN("A failed response") {
        message_2::CableCheckResponse res;
        res.response_code = dt::ResponseCode::FAILED;
        res.evse_processing = dt::EVSEProcessing::Finished;
        const auto result = d2::ev::state::cable_check::handle_response(res);
        THEN("It is invalid") {
            REQUIRE(not result.valid);
        }
    }
}
