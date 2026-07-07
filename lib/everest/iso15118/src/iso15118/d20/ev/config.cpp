// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#include <iso15118/d20/ev/config.hpp>

#include <utility>

namespace iso15118::d20::ev {

EvSessionConfig::EvSessionConfig(EvSetupConfig config) :
    evcc_id(std::move(config.evcc_id)),
    supported_energy_services(std::move(config.supported_energy_services)),
    preferred_control_mode(config.preferred_control_mode),
    supported_auth_options(std::move(config.supported_auth_options)),
    custom_protocol(std::move(config.custom_protocol)),
    dc_charge_parameters(std::move(config.dc_charge_parameters)),
    dc_bpt_charge_parameters(std::move(config.dc_bpt_charge_parameters)),
    ac_charge_parameters(std::move(config.ac_charge_parameters)) {

    if (supported_auth_options.empty()) {
        supported_auth_options = {dt::Authorization::EIM};
    }
}

} // namespace iso15118::d20::ev
