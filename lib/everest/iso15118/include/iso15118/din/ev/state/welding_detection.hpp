// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include "../states.hpp"

namespace iso15118::din::ev::state {

// Optional welding detection: poll for a few cycles (Josev parity: 3) then advance to SessionStop.
// Guarded by V2G_SECC_SequenceTimeout.
struct WeldingDetection : public StateBase {
    WeldingDetection(Context& ctx) : StateBase(ctx, StateID::WeldingDetection) {
    }

    void enter() final;
    Result feed(Event) final;

private:
    static constexpr int WELDING_DETECTION_CYCLES = 3;

    bool first_request{true};
    int cycles{0};
    bool finished{false};
    bool ongoing_timeout_reached{false};

    void send(Event ev);
};

} // namespace iso15118::din::ev::state
