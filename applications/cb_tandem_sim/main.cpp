// SPDX-License-Identifier: Apache-2.0
// Copyright 2020 - 2026 Pionix GmbH and Contributors to EVerest
//
// cb_tandem_sim - SIL stand-in for a HIL rig of two Pionix ChargeBridge daemons (EVSE side + EV
// side) used by an ISO 15118-5 SLAC conformance pytest suite. It creates the same TAP devices and
// speaks the same MQTT board-support APIs as the real hardware path.

#include <atomic>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <string>

#include <unistd.h>

#include <everest/io/event/fd_event_handler.hpp>

#include <cb_tandem_sim/bsp_bridge.hpp>
#include <cb_tandem_sim/plc_modem.hpp>

namespace {

std::atomic<bool> g_run_application{true};

void signal_handler(int signum) {
    std::cout << "\nSignal " << signum << " received. Shutting down." << std::endl;
    g_run_application = false;
}

struct options {
    std::string mqtt_host{"localhost"};
    std::uint16_t mqtt_port{1883};
    std::string evse_bsp_module{"cb_bsp"};
    std::string ev_bsp_module{"ev_bsp"};
    std::string tap_evse{"cb_plc"};
    std::string tap_ev{"cb_plc_ev"};
    int attenuation_db{25};
    int attenuation_jitter{0};
};

void print_usage() {
    std::cout << "USAGE: cb_tandem_sim [options]\n"
              << "  --mqtt-host <host>           MQTT broker host (default localhost)\n"
              << "  --mqtt-port <port>           MQTT broker port (default 1883)\n"
              << "  --evse-bsp-module <id>       evse_board_support module id (default cb_bsp)\n"
              << "  --ev-bsp-module <id>         ev_board_support module id (default ev_bsp)\n"
              << "  --tap-evse <name>            EVSE side TAP device (default cb_plc)\n"
              << "  --tap-ev <name>              EV side TAP device (default cb_plc_ev)\n"
              << "  --attenuation-db <n>         base attenuation for CM_ATTEN_PROFILE.IND (default 25)\n"
              << "  --attenuation-jitter <n>     deterministic per-group jitter, 0 = flat (default 0)\n"
              << "  --help                       print this help\n";
}

bool need_value(int i, int argc, const char* flag) {
    if (i + 1 >= argc) {
        std::cerr << "Missing value for " << flag << std::endl;
        return false;
    }
    return true;
}

bool parse_args(int argc, char* argv[], options& opts) {
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--help" || arg == "-h") {
            print_usage();
            return false;
        } else if (arg == "--mqtt-host" && need_value(i, argc, "--mqtt-host")) {
            opts.mqtt_host = argv[++i];
        } else if (arg == "--mqtt-port" && need_value(i, argc, "--mqtt-port")) {
            opts.mqtt_port = static_cast<std::uint16_t>(std::stoi(argv[++i]));
        } else if (arg == "--evse-bsp-module" && need_value(i, argc, "--evse-bsp-module")) {
            opts.evse_bsp_module = argv[++i];
        } else if (arg == "--ev-bsp-module" && need_value(i, argc, "--ev-bsp-module")) {
            opts.ev_bsp_module = argv[++i];
        } else if (arg == "--tap-evse" && need_value(i, argc, "--tap-evse")) {
            opts.tap_evse = argv[++i];
        } else if (arg == "--tap-ev" && need_value(i, argc, "--tap-ev")) {
            opts.tap_ev = argv[++i];
        } else if (arg == "--attenuation-db" && need_value(i, argc, "--attenuation-db")) {
            opts.attenuation_db = std::stoi(argv[++i]);
        } else if (arg == "--attenuation-jitter" && need_value(i, argc, "--attenuation-jitter")) {
            opts.attenuation_jitter = std::stoi(argv[++i]);
        } else {
            std::cerr << "Unknown or incomplete argument: " << arg << std::endl;
            print_usage();
            return false;
        }
    }
    return true;
}

} // namespace

int main(int argc, char* argv[]) {
    std::cout << "PIONIX cb_tandem_sim (C) 2025-2026\n" << std::endl;

    options opts;
    if (!parse_args(argc, argv, opts)) {
        return EXIT_FAILURE;
    }

    if (geteuid() != 0) {
        std::cerr << "cb_tandem_sim must run as root: creating the TAP devices needs CAP_NET_ADMIN." << std::endl;
        return EXIT_FAILURE;
    }

    std::signal(SIGINT, signal_handler);
    std::signal(SIGHUP, signal_handler);
    std::signal(SIGTERM, signal_handler);

    everest::lib::io::event::fd_event_handler ev_handler;

    cb_tandem_sim::plc_modem_config plc_cfg;
    plc_cfg.tap_evse = opts.tap_evse;
    plc_cfg.tap_ev = opts.tap_ev;
    plc_cfg.ip_evse = "172.25.6.1";
    plc_cfg.ip_ev = "172.25.6.2";
    plc_cfg.netmask = "255.255.255.0";
    plc_cfg.mtu = 1518;
    plc_cfg.attenuation_db = opts.attenuation_db;
    plc_cfg.attenuation_jitter = opts.attenuation_jitter;

    cb_tandem_sim::plc_modem plc(plc_cfg);

    cb_tandem_sim::bsp_bridge_config bsp_cfg;
    bsp_cfg.mqtt_host = opts.mqtt_host;
    bsp_cfg.mqtt_port = opts.mqtt_port;
    bsp_cfg.evse_module_id = opts.evse_bsp_module;
    bsp_cfg.ev_module_id = opts.ev_bsp_module;
    // Route runtime attenuation-control messages (SIL stand-in for the -5 RF
    // attenuator) from the MQTT-owning bsp_bridge into the PLC modem.
    bsp_cfg.on_attenuation_db = [&plc](int db) { plc.set_attenuation_db(db); };
    // Open/close the PLC coupling as the EV control pilot leaves/enters a plugged state, so injected
    // SLAC frames are ignored in CP State A/E/F (models the modem link dropping with the pilot).
    bsp_cfg.on_cp_connected = [&plc](bool connected) { plc.set_cp_connected(connected); };

    cb_tandem_sim::bsp_bridge bsp(bsp_cfg);

    ev_handler.register_event_handler(&plc);
    ev_handler.register_event_handler(&bsp);

    ev_handler.run(g_run_application);
    return EXIT_SUCCESS;
}
