// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <array>
#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include <iso15118/message/common_types.hpp>
#include <iso15118/message_2/common_types.hpp>
#include <iso15118/session/protocol.hpp>

namespace iso15118::d20::ev {

namespace dt = message_20::datatypes;

// DC charge parameters offered by the EV (see flow spec §0/§3, DC branch)
struct DcEvChargeParameters {
    dt::RationalNumber max_charge_power{};
    dt::RationalNumber min_charge_power{};
    dt::RationalNumber max_charge_current{};
    dt::RationalNumber min_charge_current{};
    dt::RationalNumber max_voltage{};
    dt::RationalNumber min_voltage{};
    dt::RationalNumber target_voltage{};
    dt::RationalNumber target_current{};
    dt::RationalNumber energy_capacity{};

    // Dynamic mode energy requests (optional)
    std::optional<dt::RationalNumber> target_energy_request{std::nullopt};
    std::optional<dt::RationalNumber> max_energy_request{std::nullopt};
    std::optional<dt::RationalNumber> min_energy_request{std::nullopt};
};

// DC bidirectional power transfer (BPT) charge parameters, extends the DC set
struct DcEvBptChargeParameters : DcEvChargeParameters {
    dt::RationalNumber max_discharge_power{};
    dt::RationalNumber min_discharge_power{};
    dt::RationalNumber max_discharge_current{};
    dt::RationalNumber min_discharge_current{};

    std::optional<uint8_t> min_soc{std::nullopt};
    std::optional<uint8_t> target_soc{std::nullopt};

    // V2X energy requests (optional, dynamic mode)
    std::optional<dt::RationalNumber> max_v2x_energy_request{std::nullopt};
    std::optional<dt::RationalNumber> min_v2x_energy_request{std::nullopt};
};

// AC charge parameters offered by the EV (see flow spec §3, AC branch)
struct AcEvChargeParameters {
    dt::RationalNumber max_charge_power{};
    dt::RationalNumber min_charge_power{};

    std::optional<dt::RationalNumber> max_charge_power_L2{std::nullopt};
    std::optional<dt::RationalNumber> max_charge_power_L3{std::nullopt};
    std::optional<dt::RationalNumber> min_charge_power_L2{std::nullopt};
    std::optional<dt::RationalNumber> min_charge_power_L3{std::nullopt};

    std::optional<dt::RationalNumber> present_active_power{std::nullopt};
    std::optional<dt::RationalNumber> present_active_power_L2{std::nullopt};
    std::optional<dt::RationalNumber> present_active_power_L3{std::nullopt};

    // BPT discharge limits (optional)
    std::optional<dt::RationalNumber> max_discharge_power{std::nullopt};
    std::optional<dt::RationalNumber> min_discharge_power{std::nullopt};

    // Present reactive power reported in the AC charge loop (optional, SIL default applied when unset)
    std::optional<dt::RationalNumber> present_reactive_power{std::nullopt};
};

// SECC-advertised AC limits received in AC_ChargeParameterDiscoveryRes, stored in EvseInfo. The AC
// counterpart to session::feedback::DcMaximumLimits (there is no AC feedback callback on the EV side).
struct AcMaximumLimits {
    float charge_power{0.0f};
    std::optional<float> charge_power_L2{std::nullopt};
    std::optional<float> charge_power_L3{std::nullopt};
    std::optional<float> discharge_power{std::nullopt};
};

// Session-independent EV setup configuration
struct EvSetupConfig {
    std::string evcc_id;

    // Prioritized list of the energy transfer services the EV wants to use.
    // Lower index == higher priority.
    std::vector<dt::ServiceCategory> supported_energy_services;

    // Preferred control mode. The mode actually used is derived from the selected parameter set.
    dt::ControlMode preferred_control_mode{dt::ControlMode::Dynamic};

    // Supported authorization options, defaults to EIM.
    std::vector<dt::Authorization> supported_auth_options{dt::Authorization::EIM};

    std::optional<std::string> custom_protocol{std::nullopt};

    // Priority-ordered list of protocol generations offered in the SupportedAppProtocol handshake.
    // Lower index == higher priority.
    std::vector<ProtocolId> supported_protocols{ProtocolId::ISO15118_20};

    // EVCCID / MAC used by the ISO 15118-2 and DIN SPEC 70121 SessionSetup.
    std::array<uint8_t, 6> evcc_mac{0x00, 0x00, 0x00, 0x00, 0x00, 0x00};

    // Requested energy transfer mode granularity for the pre-20 protocols (AC single vs three phase,
    // or DC_extended). Selects the AC/DC branch of the ISO-2 / DIN state machines.
    message_2::datatypes::EnergyTransferMode iso2_energy_transfer_mode{
        message_2::datatypes::EnergyTransferMode::DC_extended};

    // AC charge parameters for the ISO 15118-2 AC branch.
    float iso2_ac_e_amount{60000.0f};
    float iso2_ac_ev_max_voltage{400.0f};
    float iso2_ac_ev_max_current{32.0f};
    float iso2_ac_ev_min_current{10.0f};

    // When set, re-join a paused session of the negotiated protocol (the SAP offer is constrained to
    // that protocol). Only honored by the ISO-2 and DIN engines.
    std::optional<std::array<uint8_t, 8>> resumed_session_id{std::nullopt};

    DcEvChargeParameters dc_charge_parameters{};
    std::optional<DcEvBptChargeParameters> dc_bpt_charge_parameters{std::nullopt};
    AcEvChargeParameters ac_charge_parameters{};
};

// Session-scoped EV configuration. Constructed from EvSetupConfig at the start of a session.
struct EvSessionConfig {
    EvSessionConfig() = default;
    explicit EvSessionConfig(EvSetupConfig config);

    std::string evcc_id;

    std::vector<dt::ServiceCategory> supported_energy_services;
    dt::ControlMode preferred_control_mode{dt::ControlMode::Dynamic};
    std::vector<dt::Authorization> supported_auth_options{dt::Authorization::EIM};
    std::optional<std::string> custom_protocol{std::nullopt};

    std::vector<ProtocolId> supported_protocols{ProtocolId::ISO15118_20};
    std::array<uint8_t, 6> evcc_mac{0x00, 0x00, 0x00, 0x00, 0x00, 0x00};
    message_2::datatypes::EnergyTransferMode iso2_energy_transfer_mode{
        message_2::datatypes::EnergyTransferMode::DC_extended};
    float iso2_ac_e_amount{60000.0f};
    float iso2_ac_ev_max_voltage{400.0f};
    float iso2_ac_ev_max_current{32.0f};
    float iso2_ac_ev_min_current{10.0f};
    std::optional<std::array<uint8_t, 8>> resumed_session_id{std::nullopt};

    DcEvChargeParameters dc_charge_parameters{};
    std::optional<DcEvBptChargeParameters> dc_bpt_charge_parameters{std::nullopt};
    AcEvChargeParameters ac_charge_parameters{};
};

} // namespace iso15118::d20::ev
