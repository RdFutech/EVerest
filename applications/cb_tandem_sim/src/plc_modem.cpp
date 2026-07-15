// SPDX-License-Identifier: Apache-2.0
// Copyright 2020 - 2026 Pionix GmbH and Contributors to EVerest
#include <cb_tandem_sim/plc_modem.hpp>

#include <cstring>
#include <iomanip>
#include <iostream>
#include <sstream>

#include <net/ethernet.h>

#include <everest/io/event/fd_event_handler.hpp>
#include <slac/slac.hpp>

namespace cb_tandem_sim {

namespace {

std::string mac_to_string(const std::uint8_t* mac) {
    std::stringstream ss;
    ss << std::hex << std::setfill('0');
    for (int i = 0; i < ETH_ALEN; ++i) {
        if (i) {
            ss << ':';
        }
        ss << std::setw(2) << static_cast<unsigned>(mac[i]);
    }
    return ss.str();
}

std::string bytes_to_hex(const std::uint8_t* data, std::size_t len) {
    std::stringstream ss;
    ss << std::hex << std::setfill('0');
    for (std::size_t i = 0; i < len; ++i) {
        ss << std::setw(2) << static_cast<unsigned>(data[i]);
    }
    return ss.str();
}

// Load raw bytes into a slac HomeplugMessage so we can reuse its mmv-aware payload accessor.
bool load_homeplug_message(std::vector<std::uint8_t> const& data, slac::messages::HomeplugMessage& out) {
    if (data.size() < ETH_HLEN + sizeof(std::uint8_t) + sizeof(std::uint16_t)) {
        return false;
    }
    auto* raw = reinterpret_cast<std::uint8_t*>(out.get_raw_message_ptr());
    const auto copy_len = std::min(data.size(), sizeof(slac::messages::homeplug_message));
    std::memset(raw, 0, sizeof(slac::messages::homeplug_message));
    std::memcpy(raw, data.data(), copy_len);
    return true;
}

bool is_homeplug_frame(std::vector<std::uint8_t> const& data) {
    if (data.size() < ETH_HLEN) {
        return false;
    }
    const auto* eth = reinterpret_cast<const ether_header*>(data.data());
    return ntohs(eth->ether_type) == slac::defs::ETH_P_HOMEPLUG_GREENPHY;
}

// CM_NW_STATS (HomePlug GreenPHY network statistics; ISO 15118-5 Annex F CM_NW_STATS_REQ/CNF).
// Not part of libslac's SLAC message set, so defined here.
constexpr std::uint16_t mmtype_cm_nw_stats = 0x6048;

} // namespace

plc_modem::plc_modem(plc_modem_config const& config) :
    m_tap_evse(config.tap_evse, config.ip_evse, config.netmask, config.mtu),
    m_tap_ev(config.tap_ev, config.ip_ev, config.netmask, config.mtu),
    m_config(config) {

    m_tap_evse.set_rx_handler([this](auto const& data, auto&) { handle_from_evse(data); });
    m_tap_ev.set_rx_handler([this](auto const& data, auto&) { handle_from_ev(data); });

    // Bounded retries: a persistent tap error (e.g. missing privileges, device deleted) must not
    // turn into a hot reset loop.
    m_tap_evse.set_error_handler([this, failures = 0](auto id, auto const& msg) mutable {
        std::cerr << "[PLC/" << m_config.tap_evse << "] (" << id << ") " << msg << std::endl;
        if (id != 0) {
            if (++failures > max_consecutive_tap_errors) {
                std::cerr << "[PLC/" << m_config.tap_evse << "] too many consecutive errors, giving up" << std::endl;
                std::exit(EXIT_FAILURE);
            }
            m_tap_evse.reset();
        }
    });
    m_tap_ev.set_error_handler([this, failures = 0](auto id, auto const& msg) mutable {
        std::cerr << "[PLC/" << m_config.tap_ev << "] (" << id << ") " << msg << std::endl;
        if (id != 0) {
            if (++failures > max_consecutive_tap_errors) {
                std::cerr << "[PLC/" << m_config.tap_ev << "] too many consecutive errors, giving up" << std::endl;
                std::exit(EXIT_FAILURE);
            }
            m_tap_ev.reset();
        }
    });

    std::cout << "[PLC] wire " << config.tap_evse << " (" << config.ip_evse << ") <-> " << config.tap_ev << " ("
              << config.ip_ev << "), attenuation base=" << config.attenuation_db
              << "dB jitter=" << config.attenuation_jitter << std::endl;
}

bool plc_modem::register_events(everest::lib::io::event::fd_event_handler& handler) {
    auto result = true;
    result = handler.register_event_handler(&m_tap_evse) && result;
    result = handler.register_event_handler(&m_tap_ev) && result;
    return result;
}

bool plc_modem::unregister_events(everest::lib::io::event::fd_event_handler& handler) {
    auto result = true;
    result = handler.unregister_event_handler(&m_tap_evse) && result;
    result = handler.unregister_event_handler(&m_tap_ev) && result;
    return result;
}

void plc_modem::set_cp_connected(bool connected) {
    if (connected != m_cp_connected) {
        std::cout << "[PLC] control pilot " << (connected ? "connected (B/C/D): coupling closed"
                                                          : "disconnected (A/E/F): coupling open")
                  << std::endl;
        m_cp_connected = connected;
    }
}

void plc_modem::handle_from_evse(buffer_t const& data) {
    // EVSE side modem: intercept CM_SET_KEY.REQ and the vendor MMEs, forward everything else.
    // The host<->modem management (SET_KEY, GET_VERSION/OP_ATTR/LINK_STATUS) is answered locally
    // REGARDLESS of the CP coupling -- the modem chip is always attached to its host, so the SECC's
    // startup chip detection must succeed even before plug-in.
    if (is_homeplug_frame(data)) {
        if (try_handle_set_key_req(data, m_tap_evse, evse_modem_mac, m_config.tap_evse.c_str(), &m_evse_host_mac,
                                   m_evse_side)) {
            return;
        }
        if (try_handle_vendor_mme(data, m_tap_evse, evse_modem_mac, m_config.tap_evse.c_str())) {
            return;
        }
        if (try_handle_nw_stats_req(data, m_tap_evse, evse_modem_mac, ev_modem_mac, m_config.tap_evse.c_str())) {
            return;
        }
    }
    // Only the modem<->modem PLC coupling is gated: while the CP is unplugged/in error, nothing
    // reaches the EV side (e.g. a late CM_*.CNF after a CP-A abort is not observed -- CmSlacParm_007,
    // CmValidate_013), just as a real EVSE loses the PLC link when the pilot drops.
    if (not m_cp_connected) {
        return;
    }
    m_tap_ev.tx(data);
}

void plc_modem::handle_from_ev(buffer_t const& data) {
    // EV side modem: intercept CM_SET_KEY.REQ and the vendor MMEs addressed to the EV modem.
    if (is_homeplug_frame(data)) {
        if (try_handle_set_key_req(data, m_tap_ev, ev_modem_mac, m_config.tap_ev.c_str(), nullptr, m_ev_side)) {
            return;
        }
        if (try_handle_vendor_mme(data, m_tap_ev, ev_modem_mac, m_config.tap_ev.c_str())) {
            return;
        }
        if (try_handle_nw_stats_req(data, m_tap_ev, ev_modem_mac, evse_modem_mac, m_config.tap_ev.c_str())) {
            return;
        }
    }
    // Forward towards the EVSE side ...
    m_tap_evse.tx(data);
    // ... and emulate the sounding measurement of the EVSE modem chip.
    if (is_homeplug_frame(data)) {
        maybe_inject_atten_profile(data);
    }
}

void plc_modem::set_attenuation_db(int db) {
    int clamped = db;
    if (clamped < 0) {
        clamped = 0;
    }
    if (clamped > 0xFF) {
        clamped = 0xFF;
    }
    if (clamped != db) {
        std::cout << "[PLC] attenuation control value " << db << " out of range, clamped to " << clamped
                  << std::endl;
    }
    if (clamped != m_config.attenuation_db) {
        std::cout << "[PLC] attenuation base " << m_config.attenuation_db << "dB -> " << clamped << "dB"
                  << std::endl;
        m_config.attenuation_db = clamped;
    }
}

bool plc_modem::link_up() const {
    return m_evse_side.has_nmk && m_ev_side.has_nmk && m_evse_side.nmk == m_ev_side.nmk;
}

bool plc_modem::try_handle_set_key_req(buffer_t const& data, everest::lib::io::tun_tap::tap_client& reply_tap,
                                       mac_t const& modem_mac, const char* side, mac_t* captured_host_mac,
                                       modem_side& side_state) {
    static_assert(nmk_len == static_cast<std::size_t>(slac::defs::NMK_LEN), "NMK length mismatch");
    slac::messages::HomeplugMessage msg;
    if (!load_homeplug_message(data, msg)) {
        return false;
    }
    // Intercept by MMTYPE regardless of destination MAC (the FSM sends to a configured peer MAC).
    if (msg.get_mmtype() != (slac::defs::MMTYPE_CM_SET_KEY | slac::defs::MMTYPE_MODE_REQ)) {
        return false;
    }

    const auto& req = msg.get_payload<slac::messages::cm_set_key_req>();
    const auto* host_mac = msg.get_src_mac();
    if (captured_host_mac != nullptr) {
        std::memcpy(captured_host_mac->data(), host_mac, ETH_ALEN);
    }

    std::cout << "[PLC/" << side << "] CM_SET_KEY.REQ from " << mac_to_string(host_mac)
              << " NMK=" << bytes_to_hex(req.new_key, slac::defs::NMK_LEN)
              << " NID=" << bytes_to_hex(req.nid, slac::defs::NID_LEN) << " -> replying CM_SET_KEY.CNF (success)"
              << std::endl;

    // Program the fake modem chip on this side and (re)evaluate the simulated HPGP link.
    const bool link_was_up = link_up();
    std::memcpy(side_state.nmk.data(), req.new_key, nmk_len);
    side_state.has_nmk = true;
    const bool link_is_up = link_up();
    if (link_is_up != link_was_up) {
        std::cout << "[PLC] logical network link " << (link_is_up ? "UP (NMK match)" : "DOWN") << std::endl;
    }

    reply_tap.tx(build_set_key_cnf(data, modem_mac));
    return true;
}

bool plc_modem::try_handle_vendor_mme(buffer_t const& data, everest::lib::io::tun_tap::tap_client& reply_tap,
                                      mac_t const& modem_mac, const char* side) {
    slac::messages::HomeplugMessage msg;
    if (!load_homeplug_message(data, msg)) {
        return false;
    }
    const auto mmtype = msg.get_mmtype();

    if (mmtype == (slac::defs::qualcomm::MMTYPE_OP_ATTR | slac::defs::MMTYPE_MODE_REQ)) {
        std::cout << "[PLC/" << side << "] OP_ATTR.REQ from " << mac_to_string(msg.get_src_mac())
                  << " -> replying OP_ATTR.CNF (Qualcomm)" << std::endl;
        reply_tap.tx(build_op_attr_cnf(data, modem_mac));
        return true;
    }

    if (mmtype == (slac::defs::qualcomm::MMTYPE_LINK_STATUS | slac::defs::MMTYPE_MODE_REQ)) {
        // The FSM polls this every ~100ms (also while MATCHED): log transitions only.
        const int status = link_up() ? 1 : 0;
        if (status != m_last_logged_link_status) {
            std::cout << "[PLC/" << side << "] LINK_STATUS.REQ from " << mac_to_string(msg.get_src_mac())
                      << " -> replying LINK_STATUS.CNF (link " << (status ? "up" : "down") << ")" << std::endl;
            m_last_logged_link_status = status;
        }
        reply_tap.tx(build_link_status_cnf(data, modem_mac));
        return true;
    }

    return false;
}

bool plc_modem::try_handle_nw_stats_req(buffer_t const& data, everest::lib::io::tun_tap::tap_client& reply_tap,
                                        mac_t const& modem_mac, mac_t const& peer_modem_mac, const char* side) {
    slac::messages::HomeplugMessage msg;
    if (!load_homeplug_message(data, msg)) {
        return false;
    }
    if (msg.get_mmtype() != (mmtype_cm_nw_stats | slac::defs::MMTYPE_MODE_REQ)) {
        return false;
    }

    // A station shares this side's logical network iff both modems hold the same NMK AND the
    // physical coupling is closed (CP in B/C/D) -- with the coupling open the AVLN cannot span the
    // wire, exactly as on real hardware. The query itself is host<->modem management and is
    // answered regardless of the coupling (then with an empty list).
    const bool member = link_up() && m_cp_connected;
    std::cout << "[PLC/" << side << "] CM_NW_STATS.REQ from " << mac_to_string(msg.get_src_mac())
              << " -> replying CM_NW_STATS.CNF (" << (member ? "1 station" : "no stations") << ")" << std::endl;

    reply_tap.tx(build_nw_stats_cnf(data, modem_mac, member ? &peer_modem_mac : nullptr));
    return true;
}

void plc_modem::maybe_inject_atten_profile(buffer_t const& data) {
    slac::messages::HomeplugMessage msg;
    if (!load_homeplug_message(data, msg)) {
        return;
    }
    if (msg.get_mmtype() != (slac::defs::MMTYPE_CM_MNBC_SOUND | slac::defs::MMTYPE_MODE_IND)) {
        return;
    }

    mac_t pev_mac{};
    std::memcpy(pev_mac.data(), msg.get_src_mac(), ETH_ALEN);
    std::cout << "[PLC/" << m_config.tap_evse << "] CM_MNBC_SOUND.IND from " << mac_to_string(pev_mac.data())
              << " -> injecting CM_ATTEN_PROFILE.IND (" << slac::defs::AAG_LIST_LEN << " groups)" << std::endl;

    m_tap_evse.tx(build_atten_profile(pev_mac));
}

plc_modem::buffer_t plc_modem::build_set_key_cnf(buffer_t const& req_bytes, mac_t const& src_modem_mac) const {
    slac::messages::HomeplugMessage req;
    load_homeplug_message(req_bytes, req);
    const auto& req_payload = req.get_payload<slac::messages::cm_set_key_req>();

    slac::messages::cm_set_key_cnf cnf{};
    // Emulate a real Qualcomm HPGP modem: it reports set-key success as result
    // 0x01, inverted from the formal HomePlug Green PHY 1.0 value 0x00 (which is
    // what old libslac's CM_SET_KEY_CNF_RESULT_SUCCESS constant carries). Real
    // modems in the field send 0x01, so both SLAC stacks are tuned for it:
    // EvseSlacNeo's default set_key_cnf_success_mode is modem_compat_0x01, and
    // old EvseSlac ignores the result field entirely. Sending 0x01 keeps the SIM
    // faithful to hardware and works with both stacks at their defaults.
    cnf.result = 0x01;
    // Mirror the nonce/protocol fields back to the sender.
    cnf.my_nonce = req_payload.my_nonce;
    cnf.your_nonce = req_payload.your_nonce;
    cnf.pid = req_payload.pid;
    cnf.prn = req_payload.prn;
    cnf.pmn = req_payload.pmn;
    cnf.cco_capability = req_payload.cco_capability;

    slac::messages::HomeplugMessage out;
    out.setup_payload(&cnf, sizeof(cnf), slac::defs::MMTYPE_CM_SET_KEY | slac::defs::MMTYPE_MODE_CNF,
                      slac::defs::MMV::AV_1_1);
    // Destination = original sender, source = the fake modem MAC for this side.
    out.setup_ethernet_header(req.get_src_mac(), src_modem_mac.data());

    const auto* raw = reinterpret_cast<const std::uint8_t*>(out.get_raw_message_ptr());
    return buffer_t(raw, raw + out.get_raw_msg_len());
}

plc_modem::buffer_t plc_modem::build_nw_stats_cnf(buffer_t const& req_bytes, mac_t const& src_modem_mac,
                                                  mac_t const* member) const {
    slac::messages::HomeplugMessage req;
    load_homeplug_message(req_bytes, req);

    // ISO 15118-5 Annex F CM_NW_STATS_CNF: numStas(1) + numStas x {macAddress(6), avgPHYDR_tx(1),
    // avgPHYDR_rx(1)}; the station list is omitted entirely when numStas == 0 (template
    // md_CMN_CMN_CmNwStatsCnf_002, the "node has left the logical network" answer).
    struct __attribute__((packed)) nw_stats_cnf_single_sta {
        std::uint8_t num_stas;
        std::uint8_t mac[ETH_ALEN];
        std::uint8_t avg_phydr_tx;
        std::uint8_t avg_phydr_rx;
    };
    nw_stats_cnf_single_sta cnf{};
    std::size_t payload_len = sizeof(cnf.num_stas);
    if (member != nullptr) {
        cnf.num_stas = 1;
        std::memcpy(cnf.mac, member->data(), ETH_ALEN);
        // Plausible HPGP PHY rate (~10 Mbit/s); the -5 templates only check presence.
        cnf.avg_phydr_tx = 10;
        cnf.avg_phydr_rx = 10;
        payload_len = sizeof(cnf);
    }

    slac::messages::HomeplugMessage out;
    // The -5 ATS sends/matches CM_NW_STATS with the common SLAC header (mmv '01'H + fmi/fmsn),
    // md_CMN_CMN_SlacMmeCmnHeader_001 -- so AV_1_1, like the other CM_* SLAC messages.
    out.setup_payload(&cnf, payload_len, mmtype_cm_nw_stats | slac::defs::MMTYPE_MODE_CNF,
                      slac::defs::MMV::AV_1_1);
    out.setup_ethernet_header(req.get_src_mac(), src_modem_mac.data());

    const auto* raw = reinterpret_cast<const std::uint8_t*>(out.get_raw_message_ptr());
    return buffer_t(raw, raw + out.get_raw_msg_len());
}

plc_modem::buffer_t plc_modem::build_atten_profile(mac_t const& pev_mac) const {
    slac::messages::cm_atten_profile_ind ap{};
    std::memcpy(ap.pev_mac, pev_mac.data(), ETH_ALEN);
    ap.num_groups = slac::defs::AAG_LIST_LEN;
    const int base = m_config.attenuation_db;
    const int modulo = m_config.attenuation_jitter + 1;
    for (int i = 0; i < slac::defs::AAG_LIST_LEN; ++i) {
        // Deterministic per-group pattern so tests can predict the averaged result.
        int value = base + (i % modulo);
        if (value < 0) {
            value = 0;
        }
        if (value > 0xFF) {
            value = 0xFF;
        }
        ap.aag[i] = static_cast<std::uint8_t>(value);
    }

    slac::messages::HomeplugMessage out;
    out.setup_payload(&ap, sizeof(ap), slac::defs::MMTYPE_CM_ATTEN_PROFILE | slac::defs::MMTYPE_MODE_IND,
                      slac::defs::MMV::AV_1_1);
    out.setup_ethernet_header(m_evse_host_mac.data(), evse_modem_mac.data());

    const auto* raw = reinterpret_cast<const std::uint8_t*>(out.get_raw_message_ptr());
    return buffer_t(raw, raw + out.get_raw_msg_len());
}

plc_modem::buffer_t plc_modem::build_op_attr_cnf(buffer_t const& req_bytes, mac_t const& src_modem_mac) const {
    slac::messages::HomeplugMessage req;
    load_homeplug_message(req_bytes, req);
    const auto& req_payload = req.get_payload<slac::messages::qualcomm::op_attr_req>();

    slac::messages::qualcomm::op_attr_cnf cnf{};
    // Qualcomm Vendor MME code.
    cnf.vendor_mme[0] = 0x00;
    cnf.vendor_mme[1] = 0xb0;
    cnf.vendor_mme[2] = 0x52;
    cnf.success = 0x0000;              // success
    cnf.cookie = req_payload.cookie;   // mirror the request cookie
    cnf.report_type = 0x00;            // binary report
    cnf.size = 118;                    // required so the requester trusts the following structure
    const auto set_string = [](auto& field, const char* value) {
        std::memset(field, 0, sizeof(field));
        std::strncpy(reinterpret_cast<char*>(field), value, sizeof(field));
    };
    set_string(cnf.hw_platform, "cb_tandem_sim");
    set_string(cnf.sw_platform, "virtual-modem");
    cnf.version_major = 1;
    cnf.version_minor = 0;
    cnf.version_pib = 0;
    cnf.version_build = 1;
    cnf.reserved = 0;
    set_string(cnf.build_date, "20260101");
    set_string(cnf.release_type, "virtual");
    cnf.sdram_type = 0;
    cnf.reserved2 = 0;
    cnf.line_freq_zc = 0x05; // ZC detected (0b01 << 2) + 50Hz (0b01)
    cnf.sdram_size = 0;
    cnf.authorization_mode = 0;

    slac::messages::HomeplugMessage out;
    // Vendor MMEs are sent as MMV AV_1_0 (no fragmentation part) -- must match how the FSM
    // parses them (HomeplugMessage::get_payload keys off the mmv byte).
    out.setup_payload(&cnf, sizeof(cnf), slac::defs::qualcomm::MMTYPE_OP_ATTR | slac::defs::MMTYPE_MODE_CNF,
                      slac::defs::MMV::AV_1_0);
    out.setup_ethernet_header(req.get_src_mac(), src_modem_mac.data());

    const auto* raw = reinterpret_cast<const std::uint8_t*>(out.get_raw_message_ptr());
    return buffer_t(raw, raw + out.get_raw_msg_len());
}

plc_modem::buffer_t plc_modem::build_link_status_cnf(buffer_t const& req_bytes, mac_t const& src_modem_mac) const {
    slac::messages::HomeplugMessage req;
    load_homeplug_message(req_bytes, req);

    slac::messages::qualcomm::link_status_cnf cnf{};
    // Qualcomm Vendor MME code.
    cnf.vendor_mme[0] = 0x00;
    cnf.vendor_mme[1] = 0xb0;
    cnf.vendor_mme[2] = 0x52;
    cnf.reserved = 0;
    cnf.link_status = link_up() ? 0x01 : 0x00;

    slac::messages::HomeplugMessage out;
    // Vendor MME: MMV AV_1_0 (no fragmentation part), see build_op_attr_cnf.
    out.setup_payload(&cnf, sizeof(cnf), slac::defs::qualcomm::MMTYPE_LINK_STATUS | slac::defs::MMTYPE_MODE_CNF,
                      slac::defs::MMV::AV_1_0);
    out.setup_ethernet_header(req.get_src_mac(), src_modem_mac.data());

    const auto* raw = reinterpret_cast<const std::uint8_t*>(out.get_raw_message_ptr());
    return buffer_t(raw, raw + out.get_raw_msg_len());
}

} // namespace cb_tandem_sim
