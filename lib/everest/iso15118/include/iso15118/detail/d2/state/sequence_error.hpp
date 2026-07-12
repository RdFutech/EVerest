// SPDX-License-Identifier: Apache-2.0
// Copyright 2025 Pionix GmbH and Contributors to EVerest
#pragma once

#include <iso15118/d2/context.hpp>
#include <iso15118/message_2/variant.hpp>

namespace iso15118::d2::state {

// [V2G2-539]: when the SECC receives a valid but out-of-sequence request, it must answer with the
// response message *corresponding to the received request type*, carrying ResponseCode
// FAILED_SequenceError, and then terminate the session. This builds that received-type response with
// all schema-mandatory fields populated (so cbexigen actually EXI-encodes it) and stages it via
// ctx.respond(). If the received message is not a known request type, it logs and stages nothing (the
// caller still stops the session).
void respond_sequence_error(Context& ctx, const message_2::Variant& received);

} // namespace iso15118::d2::state
