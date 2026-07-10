cmake_minimum_required(VERSION 3.16)

# exi_codec_bridge -- a small stdin/stdout JSON<->EXI helper for the ISO 15118-4
# conformance test EV (tests/iso15118_conformance_tests). It links the SAME
# cbexigen-generated codec the SUT stacks use (cbv2g::iso2 + the app-handshake
# codec compiled into it, cbv2g::exi_codec), so the bytes it produces/accepts are
# byte-identical to what EvseV2G / libiso15118 emit. See
# tests/iso15118_conformance_tests/doc/design_v2g_test_ev.md.
#
# Message set (grows per conformance wave): supportedAppProtocolReq/Res,
# SessionSetupReq/Res (wave 2); ServiceDiscoveryReq/Res, ServiceDetailReq/Res,
# PaymentServiceSelectionReq/Res, PaymentDetailsReq/Res, AuthorizationReq/Res
# (wave 3).

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

add_executable(exi_codec_bridge
  main.cpp
)

target_link_libraries(exi_codec_bridge
  cbv2g::iso2
  cbv2g::exi_codec
  nlohmann_json::nlohmann_json
)

install(TARGETS exi_codec_bridge)
