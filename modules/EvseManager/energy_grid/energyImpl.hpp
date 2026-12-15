// SPDX-License-Identifier: Apache-2.0
// Copyright Pionix GmbH and Contributors to EVerest
#ifndef ENERGY_GRID_ENERGY_IMPL_HPP
#define ENERGY_GRID_ENERGY_IMPL_HPP

//
// AUTO GENERATED - MARKED REGIONS WILL BE KEPT
// template version 3
//

#include <generated/interfaces/energy/Implementation.hpp>

#include "../EvseManager.hpp"

// ev@75ac1216-19eb-4182-a85c-820f1fc2c091:v1
#include "utils/thread.hpp"
#include <mutex>
#include <optional>
// ev@75ac1216-19eb-4182-a85c-820f1fc2c091:v1

namespace module {
namespace energy_grid {

struct Conf {};

class energyImpl : public energyImplBase {
public:
    energyImpl() = delete;
    energyImpl(Everest::ModuleAdapter* ev, const Everest::PtrContainer<EvseManager>& mod, Conf& config) :
        energyImplBase(ev, "energy_grid"), mod(mod), config(config){};

    // ev@8ea32d28-373f-4c90-ae5e-b4fcc74e2a61:v1
    // insert your public definitions here
    // ev@8ea32d28-373f-4c90-ae5e-b4fcc74e2a61:v1

protected:
    // command handler functions (virtual)
    virtual void handle_enforce_limits(types::energy::EnforcedLimits& value) override;

    // ev@d2d1847a-7b88-41dd-ad07-92785f06f5c4:v1
    // insert your protected definitions here
    // ev@d2d1847a-7b88-41dd-ad07-92785f06f5c4:v1

private:
    const Everest::PtrContainer<EvseManager>& mod;
    const Conf& config;

    virtual void init() override;
    virtual void ready() override;

    // ev@3370e4dd-95f4-47a9-aaec-ea76f34a66c9:v1
    std::mutex energy_mutex;
    // types::energy_price_information::PricePerkWh price_limit;
    // types::energy::OptimizerTarget optimizer_target;
    types::energy::EnergyFlowRequest energy_flow_request;
    types::energy::LimitsRes last_enforced_limits;
    float last_target_voltage{-9999};
    float last_actual_voltage{-9999};
    // Protects last_enforced_limits, last_target_voltage, last_actual_voltage and last_root_limits.
    // Shared between handle_enforce_limits (energy_grid cmd thread) and the 1 s loop started in ready().
    // Never taken together with energy_mutex.
    std::mutex dc_limits_mutex;
    // Last root side limits received from the EnergyManager (DC only), re-used by the 1 s loop to recalculate the
    // HLC current limit when the EV target voltage or the actual voltage changes between two enforce_limits calls.
    std::optional<types::energy::LimitsRes> last_root_limits;
    // Caller must hold dc_limits_mutex.
    void update_dc_hlc_limits(const types::energy::LimitsRes& root_limits);
    void clear_import_request_schedule();
    void clear_export_request_schedule();
    void clear_request_schedules();
    // ev@3370e4dd-95f4-47a9-aaec-ea76f34a66c9:v1
};

// ev@3d7da0ad-02c2-493d-9920-0bbbd56b9876:v1
// insert other definitions here
// ev@3d7da0ad-02c2-493d-9920-0bbbd56b9876:v1

} // namespace energy_grid
} // namespace module

#endif // ENERGY_GRID_ENERGY_IMPL_HPP
