// SPDX-License-Identifier: Apache-2.0
// Copyright 2020 - 2026 Pionix GmbH and Contributors to EVerest
#pragma once

#include <chrono>
#include <cstdint>
#include <functional>
#include <string>

#include <everest/io/event/fd_event_register_interface.hpp>
#include <everest/io/event/timer_fd.hpp>
#include <everest/io/mqtt/mqtt_client.hpp>

#include <everest_api_types/ev_board_support/API.hpp>
#include <everest_api_types/evse_board_support/API.hpp>
#include <everest_api_types/utilities/Topics.hpp>

namespace cb_tandem_sim {

namespace API_EVSE_BSP = everest::lib::API::V1_0::types::evse_board_support;
namespace API_EV_BSP = everest::lib::API::V1_0::types::ev_board_support;

struct bsp_bridge_config {
    std::string mqtt_host;
    std::uint16_t mqtt_port;
    std::string evse_module_id; // e.g. cb_bsp
    std::string ev_module_id;   // e.g. ev_bsp
    // Runtime control hook: invoked with the integer dB value received on the
    // attenuation control topic (see bsp_bridge.cpp). Wired to
    // plc_modem::set_attenuation_db in main.cpp. May be empty (no-op).
    std::function<void(int)> on_attenuation_db;
    // Runtime control hook: invoked with the EV PLC-coupling state whenever the EV control pilot
    // changes -- true while plugged (B/C/D), false when unplugged (A) or in CP error (E/F). Wired to
    // plc_modem::set_cp_connected in main.cpp so the PLC wire only carries frames while coupled.
    std::function<void(bool)> on_cp_connected;
};

/**
 * Trivial control-pilot wire model that couples the EVSE side and the EV side.
 * The EV drives the discrete CP state (via set_cp_state / diode_fail), the EVSE drives the PWM.
 */
struct cp_wire {
    enum class EvseCpMode {
        X1,       // static +12V, no PWM (initial / cp_state_X1)
        PwmActive // nominal PWM present (pwm_on)
    };

    API_EV_BSP::EvCpState ev_cp_state{API_EV_BSP::EvCpState::A}; // EV commanded CP state (unplugged = A)
    bool ev_diode_fail{false};
    EvseCpMode evse_mode{EvseCpMode::X1};
    bool evse_cp_state_f{false}; // EVSE forced fault (cp_state_F)
    double pwm_duty_pct{0.0};    // duty cycle in percent as seen on the EV side
    bool evse_allow_power_on{false};
};

/**
 * Hardware-side clients of the evse_board_support and ev_board_support EVerest external MQTT APIs.
 *
 * This mirrors what the Pionix ChargeBridge daemon does (see the pionix_chargebridge everest_api
 * clients), but instead of forwarding to CB firmware it is backed by the cp_wire model above.
 */
class bsp_bridge : public everest::lib::io::event::fd_event_register_interface {
public:
    explicit bsp_bridge(bsp_bridge_config const& config);
    ~bsp_bridge() override = default;

    bool register_events(everest::lib::io::event::fd_event_handler& handler) override;
    bool unregister_events(everest::lib::io::event::fd_event_handler& handler) override;

private:
    void on_mqtt_connect();
    void on_sync_timer();

    void dispatch_evse(std::string const& var, std::string const& payload);
    void dispatch_ev(std::string const& var, std::string const& payload);

    // Runtime attenuation control topic handler (SIL-only): parse the plain
    // integer payload and forward it to m_config.on_attenuation_db.
    void on_attenuation_ctl(std::string const& payload);

    // EVSE side publishers (m2e).
    void publish_evse_event(API_EVSE_BSP::Event event);
    void publish_evse_capabilities();
    void publish_evse_raise_error(API_EVSE_BSP::ErrorEnum type, std::string const& message);
    void publish_evse_clear_error(API_EVSE_BSP::ErrorEnum type);

    // EV side publishers (m2e).
    void publish_ev_bsp_event(API_EVSE_BSP::Event event);
    void publish_ev_bsp_measurement();

    void refresh_evse_cp_event(); // publish the EVSE event that matches the current CP wire state

    everest::lib::io::mqtt::mqtt_client m_mqtt;
    everest::lib::io::event::timer_fd m_sync_timer;

    bsp_bridge_config m_config;

    everest::lib::API::Topics m_evse_topics;
    everest::lib::API::Topics m_ev_topics;
    std::string m_evse_recv_base; // everest -> extern (e2m)
    std::string m_evse_send_base; // extern -> everest (m2e)
    std::string m_ev_recv_base;
    std::string m_ev_send_base;

    API_EVSE_BSP::HardwareCapabilities m_capabilities;
    cp_wire m_cp;

    bool m_evse_enabled{true};
    bool m_connected{false};

    std::chrono::steady_clock::time_point m_last_evse_heartbeat{};
    std::chrono::steady_clock::time_point m_last_ev_heartbeat{};
    int m_sync_count{0};
};

} // namespace cb_tandem_sim
