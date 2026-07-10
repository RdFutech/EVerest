cmake_minimum_required(VERSION 3.16)

if(DEFINED EVEREST_IO_WITH_MQTT AND NOT EVEREST_IO_WITH_MQTT)
    message(FATAL_ERROR "cb_tandem_sim requires MQTT support in everest::io. "
            "Set EVEREST_IO_WITH_MQTT=ON or disable EVEREST_BUILD_APPLICATIONS.")
endif()

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

add_executable(cb_tandem_sim
  src/plc_modem.cpp
  src/bsp_bridge.cpp
  main.cpp
)

target_link_libraries(cb_tandem_sim
  everest::io
  everest::everest_api_types
  slac::slac
)

target_include_directories(cb_tandem_sim
  PRIVATE include
)

install(TARGETS cb_tandem_sim)
