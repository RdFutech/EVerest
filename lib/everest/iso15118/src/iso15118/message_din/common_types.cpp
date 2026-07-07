// SPDX-License-Identifier: Apache-2.0
// Copyright 2024 Pionix GmbH and Contributors to EVerest
#include <cmath>

#include <iso15118/message_din/common_types.hpp>

#include <iso15118/detail/cb_exi.hpp>

#include <cbv2g/din/din_msgDefDatatypes.h>

namespace iso15118::message_din {

template <typename cb_HeaderType> void convert(const cb_HeaderType& in, Header& out) {
    std::copy(in.SessionID.bytes, in.SessionID.bytes + in.SessionID.bytesLen, out.session_id.begin());
    // notification and signature skipped
}

template void convert(const struct din_MessageHeaderType& in, Header& out);

template <> void convert(const Header& in, din_MessageHeaderType& out) {
    init_din_MessageHeaderType(&out);
    std::copy(in.session_id.begin(), in.session_id.end(), out.SessionID.bytes);
    out.SessionID.bytesLen = datatypes::SESSION_ID_LENGTH;
}

din_PhysicalValueType to_physical_value(double value, datatypes::Unit unit) {
    din_PhysicalValueType out;
    init_din_PhysicalValueType(&out);

    int8_t multiplier = 0;
    double scaled = value;
    while (std::fabs(scaled) > 32767.0 && multiplier < 3) {
        scaled /= 10.0;
        multiplier++;
    }

    out.Value = static_cast<int16_t>(std::lround(scaled));
    out.Multiplier = multiplier;
    out.Unit = static_cast<din_unitSymbolType>(unit);
    out.Unit_isUsed = 1;
    return out;
}

double from_physical_value(const din_PhysicalValueType& in) {
    return in.Value * std::pow(10.0, in.Multiplier);
}

template <> void convert(const struct din_DC_EVStatusType& in, datatypes::DcEvStatus& out) {
    out.ev_ready = in.EVReady;
    cb_convert_enum(in.EVErrorCode, out.ev_error_code);
    out.ev_ress_soc = in.EVRESSSOC;
    CB2CPP_ASSIGN_IF_USED(in.EVCabinConditioning, out.ev_cabin_conditioning);
    CB2CPP_ASSIGN_IF_USED(in.EVRESSConditioning, out.ev_ress_conditioning);
}

template <> void convert(const datatypes::DcEvStatus& in, struct din_DC_EVStatusType& out) {
    init_din_DC_EVStatusType(&out);
    out.EVReady = in.ev_ready;
    cb_convert_enum(in.ev_error_code, out.EVErrorCode);
    out.EVRESSSOC = in.ev_ress_soc;
    CPP2CB_ASSIGN_IF_USED(in.ev_cabin_conditioning, out.EVCabinConditioning);
    CPP2CB_ASSIGN_IF_USED(in.ev_ress_conditioning, out.EVRESSConditioning);
}

template <> void convert(const struct din_DC_EVSEStatusType& in, datatypes::DcEvseStatus& out) {
    if (in.EVSEIsolationStatus_isUsed) {
        cb_convert_enum(in.EVSEIsolationStatus, out.evse_isolation_status.emplace());
    }
    cb_convert_enum(in.EVSEStatusCode, out.evse_status_code);
    out.notification_max_delay = in.NotificationMaxDelay;
    cb_convert_enum(in.EVSENotification, out.evse_notification);
}

template <> void convert(const datatypes::DcEvseStatus& in, struct din_DC_EVSEStatusType& out) {
    init_din_DC_EVSEStatusType(&out);
    if (in.evse_isolation_status) {
        cb_convert_enum(in.evse_isolation_status.value(), out.EVSEIsolationStatus);
        CB_SET_USED(out.EVSEIsolationStatus);
    }
    cb_convert_enum(in.evse_status_code, out.EVSEStatusCode);
    out.NotificationMaxDelay = in.notification_max_delay;
    cb_convert_enum(in.evse_notification, out.EVSENotification);
}

template <> void convert(const struct din_AC_EVSEStatusType& in, datatypes::AcEvseStatus& out) {
    out.power_switch_closed = in.PowerSwitchClosed;
    out.rcd = in.RCD;
    out.notification_max_delay = in.NotificationMaxDelay;
    cb_convert_enum(in.EVSENotification, out.evse_notification);
}

template <> void convert(const datatypes::AcEvseStatus& in, struct din_AC_EVSEStatusType& out) {
    init_din_AC_EVSEStatusType(&out);
    out.PowerSwitchClosed = in.power_switch_closed;
    out.RCD = in.rcd;
    out.NotificationMaxDelay = in.notification_max_delay;
    cb_convert_enum(in.evse_notification, out.EVSENotification);
}

} // namespace iso15118::message_din
