// SPDX-License-Identifier: Apache-2.0
// Copyright 2020 - 2026 Pionix GmbH and Contributors to EVerest
#include <cb_tandem_sim/bsp_bridge.hpp>

#include <iostream>
#include <stdexcept>
#include <string>

#include <everest/io/event/fd_event_handler.hpp>

#include <everest_api_types/ev_board_support/codec.hpp>
#include <everest_api_types/evse_board_support/codec.hpp>
#include <everest_api_types/generic/codec.hpp>
#include <everest_api_types/utilities/codec.hpp>

using namespace std::chrono_literals;

namespace cb_tandem_sim {

namespace API_GENERIC = everest::lib::API::V1_0::types::generic;
using everest::lib::API::deserialize;

namespace {

// SIL-only runtime attenuation control topic (unprefixed; the conformance suite
// publishes a plain integer dB value here, see harness set_sim_attenuation).
constexpr const char* attenuation_ctl_topic = "cb_tandem_sim/ctl/attenuation_db";

// Returns the remainder of topic after prefix, or empty if topic does not start with prefix.
std::string var_after(std::string_view topic, std::string const& prefix) {
    if (topic.size() > prefix.size() && topic.compare(0, prefix.size(), prefix) == 0) {
        return std::string(topic.substr(prefix.size()));
    }
    return {};
}

} // namespace

bsp_bridge::bsp_bridge(bsp_bridge_config const& config) : m_mqtt(1000), m_config(config) {
    m_evse_topics.setup(config.evse_module_id, "evse_board_support", 1);
    m_ev_topics.setup(config.ev_module_id, "ev_board_support", 1);

    m_evse_recv_base = m_evse_topics.everest_to_extern(""); // e2m: commands from EVerest
    m_evse_send_base = m_evse_topics.extern_to_everest(""); // m2e: status to EVerest
    m_ev_recv_base = m_ev_topics.everest_to_extern("");
    m_ev_send_base = m_ev_topics.extern_to_everest("");

    // Capabilities mirror the evse_bsp section of config-CB-EVAL-SIM.yaml.
    m_capabilities.max_current_A_import = 16;
    m_capabilities.min_current_A_import = 0;
    m_capabilities.max_phase_count_import = 3;
    m_capabilities.min_phase_count_import = 3;
    m_capabilities.max_current_A_export = 16;
    m_capabilities.min_current_A_export = 0;
    m_capabilities.max_phase_count_export = 3;
    m_capabilities.min_phase_count_export = 3;
    m_capabilities.supports_changing_phases_during_charging = false;
    m_capabilities.supports_cp_state_E = false;
    m_capabilities.connector_type = API_EVSE_BSP::Connector_type::IEC62196Type2Cable;

    m_sync_timer.set_timeout(1s);

    m_mqtt.set_error_handler([](int code, std::string const& msg) {
        std::cerr << "[BSP/MQTT] (" << code << ") " << msg << std::endl;
    });
    m_mqtt.set_callback_connect([this](auto&, auto, auto, auto const&) { on_mqtt_connect(); });
    m_mqtt.connect("", m_config.mqtt_host, m_config.mqtt_port, 5);

    std::cout << "[BSP] evse module '" << config.evse_module_id << "', ev module '" << config.ev_module_id
              << "', broker " << config.mqtt_host << ":" << config.mqtt_port << std::endl;
}

bool bsp_bridge::register_events(everest::lib::io::event::fd_event_handler& handler) {
    auto result = true;
    result = handler.register_event_handler(&m_mqtt) && result;
    result = handler.register_event_handler(&m_sync_timer, [this](auto&) { on_sync_timer(); }) && result;
    return result;
}

bool bsp_bridge::unregister_events(everest::lib::io::event::fd_event_handler& handler) {
    auto result = true;
    result = handler.unregister_event_handler(&m_mqtt) && result;
    result = handler.unregister_event_handler(&m_sync_timer) && result;
    return result;
}

void bsp_bridge::on_mqtt_connect() {
    std::cout << "[BSP] connected to broker, subscribing" << std::endl;
    m_mqtt.subscribe(m_evse_recv_base + "#", [this](auto&, auto const& topic, auto const& payload, auto, auto const&) {
        auto var = var_after(topic, m_evse_recv_base);
        if (!var.empty()) {
            dispatch_evse(var, std::string(payload));
        }
    });
    m_mqtt.subscribe(m_ev_recv_base + "#", [this](auto&, auto const& topic, auto const& payload, auto, auto const&) {
        auto var = var_after(topic, m_ev_recv_base);
        if (!var.empty()) {
            dispatch_ev(var, std::string(payload));
        }
    });
    // SIL-only runtime attenuation control (RF attenuator stand-in for -5).
    m_mqtt.subscribe(attenuation_ctl_topic,
                     [this](auto&, auto const&, auto const& payload, auto, auto const&) {
                         on_attenuation_ctl(std::string(payload));
                     });

    m_connected = true;
    // Announce the initial state, like a freshly connected board support would.
    publish_evse_capabilities();
    refresh_evse_cp_event();
    publish_ev_bsp_measurement();
}

void bsp_bridge::on_sync_timer() {
    // EVerest raises a communication error unless it keeps receiving communication_check.
    m_mqtt.publish(m_evse_send_base + "communication_check", API_GENERIC::serialize(true));
    m_mqtt.publish(m_ev_send_base + "communication_check", API_GENERIC::serialize(true));

    // Re-announce capabilities on every tick: a fresh EVerest instance (one per test)
    // must not wait long for them after subscribing.
    publish_evse_capabilities();
}

void bsp_bridge::on_attenuation_ctl(std::string const& payload) {
    int db = 0;
    try {
        db = std::stoi(payload);
    } catch (std::exception const& e) {
        std::cerr << "[BSP/CTL] bad attenuation payload '" << payload << "': " << e.what() << std::endl;
        return;
    }
    std::cout << "[BSP/CTL] attenuation_db=" << db << std::endl;
    if (m_config.on_attenuation_db) {
        m_config.on_attenuation_db(db);
    }
}

// --------------------------------------------------------------------------------------------
// EVSE side (evse_board_support)
// --------------------------------------------------------------------------------------------

void bsp_bridge::dispatch_evse(std::string const& var, std::string const& payload) {
    if (var == "enable") {
        bool value = true;
        if (deserialize(payload, value)) {
            m_evse_enabled = value;
            // A fresh EVerest instance enabling the BSP means a new session
            // context: reset the PWM to static +12V (X1) so the EV side does
            // not observe a stale 5% duty from a previous instance.
            if (value) {
                m_cp.evse_mode = cp_wire::EvseCpMode::X1;
                m_cp.evse_cp_state_f = false;
                m_cp.pwm_duty_pct = 100.0;
            }
            std::cout << "[BSP/EVSE] enable=" << std::boolalpha << value << std::endl;
            refresh_evse_cp_event();
            publish_ev_bsp_measurement();
        }
    } else if (var == "pwm_on") {
        double duty = 0;
        if (deserialize(payload, duty)) {
            m_cp.pwm_duty_pct = duty;
            m_cp.evse_mode = cp_wire::EvseCpMode::PwmActive;
            m_cp.evse_cp_state_f = false;
            std::cout << "[BSP/EVSE] pwm_on duty=" << duty << "%" << std::endl;
            publish_ev_bsp_measurement();
        }
    } else if (var == "cp_state_X1") {
        m_cp.evse_mode = cp_wire::EvseCpMode::X1;
        m_cp.evse_cp_state_f = false;
        m_cp.pwm_duty_pct = 100.0;
        std::cout << "[BSP/EVSE] cp_state_X1" << std::endl;
        publish_ev_bsp_measurement();
    } else if (var == "cp_state_F") {
        m_cp.evse_cp_state_f = true;
        m_cp.pwm_duty_pct = 0.0;
        std::cout << "[BSP/EVSE] cp_state_F" << std::endl;
        publish_ev_bsp_event(API_EVSE_BSP::Event::F);
        publish_ev_bsp_measurement();
    } else if (var == "cp_state_E") {
        m_cp.pwm_duty_pct = 0.0;
        std::cout << "[BSP/EVSE] cp_state_E" << std::endl;
        publish_ev_bsp_measurement();
    } else if (var == "allow_power_on") {
        API_EVSE_BSP::PowerOnOff obj;
        if (deserialize(payload, obj)) {
            m_cp.evse_allow_power_on = obj.allow_power_on;
            std::cout << "[BSP/EVSE] allow_power_on=" << std::boolalpha << obj.allow_power_on << std::endl;
            // A real BSP confirms the contactor state back on the EVSE side.
            publish_evse_event(obj.allow_power_on ? API_EVSE_BSP::Event::PowerOn : API_EVSE_BSP::Event::PowerOff);
        }
    } else if (var == "ac_switch_three_phases_while_charging" || var == "ac_overcurrent_limit") {
        std::cout << "[BSP/EVSE] " << var << " (ignored)" << std::endl;
    } else if (var == "heartbeat") {
        m_last_evse_heartbeat = std::chrono::steady_clock::now();
    } else {
        std::cout << "[BSP/EVSE] unhandled var '" << var << "'" << std::endl;
    }
}

void bsp_bridge::refresh_evse_cp_event() {
    using E = API_EVSE_BSP::Event;
    // The PLC coupling is closed only while the EV control pilot is plugged (B/C/D) and no diode
    // fault is present; otherwise (A unplugged, E, diode fault) the modems are physically apart.
    const bool cp_connected = not m_cp.ev_diode_fail and
                              (m_cp.ev_cp_state == API_EV_BSP::EvCpState::B or
                               m_cp.ev_cp_state == API_EV_BSP::EvCpState::C or
                               m_cp.ev_cp_state == API_EV_BSP::EvCpState::D);
    if (m_config.on_cp_connected) {
        m_config.on_cp_connected(cp_connected);
    }
    if (m_cp.ev_diode_fail) {
        publish_evse_event(E::E);
        publish_evse_raise_error(API_EVSE_BSP::ErrorEnum::DiodeFault, "Diode Fault");
        return;
    }
    E event = E::A;
    switch (m_cp.ev_cp_state) {
    case API_EV_BSP::EvCpState::A:
        event = E::A;
        break;
    case API_EV_BSP::EvCpState::B:
        event = E::B;
        break;
    case API_EV_BSP::EvCpState::C:
        event = E::C;
        break;
    case API_EV_BSP::EvCpState::D:
        event = E::D;
        break;
    case API_EV_BSP::EvCpState::E:
        event = E::E;
        break;
    }
    if (m_evse_enabled) {
        publish_evse_event(event);
    }
}

void bsp_bridge::publish_evse_event(API_EVSE_BSP::Event event) {
    API_EVSE_BSP::BspEvent msg{event};
    m_mqtt.publish(m_evse_send_base + "event", API_EVSE_BSP::serialize(msg));
}

void bsp_bridge::publish_evse_capabilities() {
    m_mqtt.publish(m_evse_send_base + "capabilities", API_EVSE_BSP::serialize(m_capabilities));
}

void bsp_bridge::publish_evse_raise_error(API_EVSE_BSP::ErrorEnum type, std::string const& message) {
    API_EVSE_BSP::Error err;
    err.type = type;
    err.sub_type = "";
    err.message = message;
    m_mqtt.publish(m_evse_send_base + "raise_error", API_EVSE_BSP::serialize(err));
}

void bsp_bridge::publish_evse_clear_error(API_EVSE_BSP::ErrorEnum type) {
    API_EVSE_BSP::Error err;
    err.type = type;
    err.sub_type = "";
    err.message = "";
    m_mqtt.publish(m_evse_send_base + "clear_error", API_EVSE_BSP::serialize(err));
}

// --------------------------------------------------------------------------------------------
// EV side (ev_board_support)
// --------------------------------------------------------------------------------------------

void bsp_bridge::dispatch_ev(std::string const& var, std::string const& payload) {
    if (var == "enable") {
        bool value = true;
        deserialize(payload, value);
        std::cout << "[BSP/EV] enable=" << std::boolalpha << value << std::endl;
    } else if (var == "set_cp_state") {
        API_EV_BSP::EvCpState cp;
        if (deserialize(payload, cp)) {
            m_cp.ev_cp_state = cp;
            if (cp == API_EV_BSP::EvCpState::A) {
                m_cp.ev_diode_fail = false;
                publish_evse_clear_error(API_EVSE_BSP::ErrorEnum::DiodeFault);
            }
            std::cout << "[BSP/EV] set_cp_state -> EVSE event" << std::endl;
            refresh_evse_cp_event();
            publish_ev_bsp_measurement();
        }
    } else if (var == "allow_power_on") {
        bool value = false;
        deserialize(payload, value);
        std::cout << "[BSP/EV] allow_power_on=" << std::boolalpha << value << std::endl;
    } else if (var == "diode_fail") {
        bool value = false;
        if (deserialize(payload, value)) {
            m_cp.ev_diode_fail = value;
            std::cout << "[BSP/EV] diode_fail=" << std::boolalpha << value << std::endl;
            if (value) {
                // EVSE observes the diode fault, mirrors what ChargeBridge sends for CpState_DF.
                publish_evse_event(API_EVSE_BSP::Event::E);
                publish_evse_raise_error(API_EVSE_BSP::ErrorEnum::DiodeFault, "Diode Fault");
            } else {
                publish_evse_clear_error(API_EVSE_BSP::ErrorEnum::DiodeFault);
                refresh_evse_cp_event();
            }
        }
    } else if (var == "set_ac_max_current" || var == "set_three_phases" || var == "set_rcd_error") {
        std::cout << "[BSP/EV] " << var << " (ignored)" << std::endl;
    } else if (var == "heartbeat") {
        m_last_ev_heartbeat = std::chrono::steady_clock::now();
    } else {
        std::cout << "[BSP/EV] unhandled var '" << var << "'" << std::endl;
    }
}

void bsp_bridge::publish_ev_bsp_event(API_EVSE_BSP::Event event) {
    API_EVSE_BSP::BspEvent msg{event};
    m_mqtt.publish(m_ev_send_base + "bsp_event", API_EVSE_BSP::serialize(msg));
}

void bsp_bridge::publish_ev_bsp_measurement() {
    API_EV_BSP::BspMeasurement meas;
    meas.cp_pwm_duty_cycle = static_cast<float>(m_cp.pwm_duty_pct);
    API_EVSE_BSP::ProximityPilot pp;
    pp.ampacity = API_EVSE_BSP::Ampacity::None;
    meas.proximity_pilot = pp;
    m_mqtt.publish(m_ev_send_base + "bsp_measurement", API_EV_BSP::serialize(meas));
}

} // namespace cb_tandem_sim
