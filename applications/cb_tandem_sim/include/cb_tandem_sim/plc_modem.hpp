// SPDX-License-Identifier: Apache-2.0
// Copyright 2020 - 2026 Pionix GmbH and Contributors to EVerest
#pragma once

#include <array>
#include <cstdint>
#include <string>
#include <vector>

#include <everest/io/event/fd_event_register_interface.hpp>
#include <everest/io/tun_tap/tap_client.hpp>

namespace cb_tandem_sim {

using mac_t = std::array<std::uint8_t, 6>;

struct plc_modem_config {
    std::string tap_evse;   // EVSE side tap, e.g. cb_plc
    std::string tap_ev;     // EV side tap, e.g. cb_plc_ev
    std::string ip_evse;    // e.g. 172.25.6.1
    std::string ip_ev;      // e.g. 172.25.6.2
    std::string netmask;    // e.g. 255.255.255.0
    int mtu;                // e.g. 1518
    int attenuation_db;     // base attenuation value used to fill CM_ATTEN_PROFILE.IND
    int attenuation_jitter; // deterministic per group jitter (0 = flat)
};

/**
 * PLC wire and virtual PLC modem emulation.
 *
 * Creates two TAP devices (EVSE side and EV side) that simulate two PLC modem chips connected by a
 * wire. Ethernet frames are forwarded between the two taps in both directions. On top of the plain
 * forwarding it emulates the parts of the modem firmware that the SLAC FSMs rely on:
 *   - CM_SET_KEY.REQ is answered locally with a CM_SET_KEY.CNF (success) and NOT forwarded. The NMK
 *     programmed per side is remembered so the HPGP logical-network link can be simulated.
 *   - For every CM_MNBC_SOUND.IND coming from the EV side, a synthetic CM_ATTEN_PROFILE.IND is
 *     injected towards the EVSE host (in addition to forwarding the sound).
 *   - The Qualcomm vendor MMEs used by EvseSlac's link detection are answered locally and NOT
 *     forwarded: OP_ATTR.REQ (modem vendor probe) -> OP_ATTR.CNF, LINK_STATUS.REQ -> LINK_STATUS.CNF.
 *     The reported link status models the real HPGP logical network: the link is UP exactly when
 *     both sides' modems have been programmed with the same NMK, DOWN otherwise.
 *   - CM_NW_STATS.REQ is answered locally per side and NOT forwarded: the CNF lists the stations
 *     currently sharing this side's logical network (the peer side's modem MAC when both NMKs match
 *     and the CP coupling is closed, else an empty list). This is the ISO 15118-5 observable for
 *     "the SUT's node has left the logical network" (f_SECC_CMN_TB_VTB_PLCLinkStatus_008 queries the
 *     Test System's own PLC node) and works identically with real PLC chips -- no MQTT involved.
 * Everything else is forwarded transparently.
 */
class plc_modem : public everest::lib::io::event::fd_event_register_interface {
public:
    explicit plc_modem(plc_modem_config const& config);
    ~plc_modem() override = default;

    bool register_events(everest::lib::io::event::fd_event_handler& handler) override;
    bool unregister_events(everest::lib::io::event::fd_event_handler& handler) override;

    // Runtime attenuation control (SIL stand-in for the RF attenuator ISO 15118-5 assumes):
    // update the base attenuation used to fill CM_ATTEN_PROFILE.IND. The value is clamped to
    // 0..255 dB; a change is logged. Safe to call from the MQTT callback (single event loop).
    void set_attenuation_db(int db);

    // Model the physical PLC coupling: the modems are only connected while the EV control pilot is
    // in a plugged state (B/C/D). When the CP is A (unplugged) or E/F (error), the coupling is open
    // and no HomePlug frames cross the wire in either direction -- exactly as on real hardware, where
    // dropping the CP tears the SLAC link down instantly. Fed from the bsp_bridge, which owns the CP.
    void set_cp_connected(bool connected);

private:
    using buffer_t = std::vector<std::uint8_t>;

    static constexpr int max_consecutive_tap_errors = 25;

    // NMK length (matches slac::defs::NMK_LEN; asserted in the .cpp).
    static constexpr std::size_t nmk_len = 16;
    using nmk_t = std::array<std::uint8_t, nmk_len>;

    // The fake modem MAC addresses per side (matches EvseSlacConfig::plc_peer_mac default on the EVSE side).
    static constexpr mac_t evse_modem_mac{0x00, 0xB0, 0x52, 0x00, 0x00, 0x01};
    static constexpr mac_t ev_modem_mac{0x00, 0xB0, 0x52, 0x00, 0x00, 0x02};

    // Per-side virtual modem state (the NMK the host has programmed into "its" modem chip).
    struct modem_side {
        nmk_t nmk{};
        bool has_nmk{false};
    };

    void handle_from_evse(buffer_t const& data);
    void handle_from_ev(buffer_t const& data);

    // Returns true if the frame was consumed (a CM_SET_KEY.CNF was injected and the REQ must not be forwarded).
    // Stores the programmed NMK into `side_state` and logs HPGP link transitions.
    bool try_handle_set_key_req(buffer_t const& data, everest::lib::io::tun_tap::tap_client& reply_tap,
                                mac_t const& modem_mac, const char* side, mac_t* captured_host_mac,
                                modem_side& side_state);
    // Answer the Qualcomm vendor MMEs EvseSlac uses for link detection (OP_ATTR.REQ, LINK_STATUS.REQ).
    // Returns true if the frame was consumed and must not be forwarded.
    bool try_handle_vendor_mme(buffer_t const& data, everest::lib::io::tun_tap::tap_client& reply_tap,
                               mac_t const& modem_mac, const char* side);
    // Answer CM_NW_STATS.REQ locally: report the stations sharing this side's logical network
    // (`peer_modem_mac` iff the NMKs match and the CP coupling is closed). Never forwarded.
    // Returns true if the frame was consumed.
    bool try_handle_nw_stats_req(buffer_t const& data, everest::lib::io::tun_tap::tap_client& reply_tap,
                                 mac_t const& modem_mac, mac_t const& peer_modem_mac, const char* side);
    // If the frame is a CM_MNBC_SOUND.IND, synthesize a CM_ATTEN_PROFILE.IND towards the EVSE host.
    void maybe_inject_atten_profile(buffer_t const& data);

    // The HPGP logical network is up iff both modems have been programmed with the same NMK.
    bool link_up() const;

    buffer_t build_set_key_cnf(buffer_t const& req, mac_t const& src_modem_mac) const;
    // CNF payload: numStas(1) + numStas x {mac(6), avgPHYDR_tx(1), avgPHYDR_rx(1)}; `member`
    // may be nullptr for the empty "node has left" answer (numStas = 0, list omitted).
    buffer_t build_nw_stats_cnf(buffer_t const& req, mac_t const& src_modem_mac, mac_t const* member) const;
    buffer_t build_atten_profile(mac_t const& pev_mac) const;
    buffer_t build_op_attr_cnf(buffer_t const& req, mac_t const& src_modem_mac) const;
    buffer_t build_link_status_cnf(buffer_t const& req, mac_t const& src_modem_mac) const;

    everest::lib::io::tun_tap::tap_client m_tap_evse;
    everest::lib::io::tun_tap::tap_client m_tap_ev;

    plc_modem_config m_config;

    // captured while intercepting the EVSE CM_SET_KEY.REQ, used as destination for the synthetic
    // CM_ATTEN_PROFILE.IND. Broadcast is used until the EVSE host MAC is known.
    mac_t m_evse_host_mac{0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

    // Programmed NMK per side; the simulated PLC link comes up when they match.
    modem_side m_evse_side;
    modem_side m_ev_side;

    // True while the EV CP is in a plugged state (B/C/D): the PLC coupling is closed and frames are
    // forwarded. False when unplugged (A) or in CP error (E/F): the coupling is open, frames dropped.
    bool m_cp_connected{false};

    // LINK_STATUS is polled every ~100ms; only log when the answer changes.
    mutable int m_last_logged_link_status{-1};
};

} // namespace cb_tandem_sim
