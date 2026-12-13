cmake_minimum_required(VERSION 3.16)
project(driver_iphonevr LANGUAGES CXX)

if(NOT DEFINED OPENVR_SDK_ROOT)
  message(FATAL_ERROR "Set OPENVR_SDK_ROOT to the root of a Valve OpenVR SDK checkout")
endif()
if(NOT EXISTS "${OPENVR_SDK_ROOT}/headers/openvr_driver.h")
  message(FATAL_ERROR "Could not find headers/openvr_driver.h under OPENVR_SDK_ROOT")
endif()

add_library(driver_iphonevr SHARED src/driver.cpp)
target_compile_features(driver_iphonevr PRIVATE cxx_std_17)
target_include_directories(driver_iphonevr PRIVATE "${OPENVR_SDK_ROOT}/headers")
target_link_libraries(driver_iphonevr PRIVATE pthread)
set_target_properties(driver_iphonevr PROPERTIES
  PREFIX ""
  OUTPUT_NAME "driver_iphonevr"
  LIBRARY_OUTPUT_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/bin/linux64")
