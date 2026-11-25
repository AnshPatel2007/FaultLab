cmake_minimum_required(VERSION 3.24)
if(CMAKE_HOST_WIN32 AND "${CMAKE_SOURCE_DIR};${CMAKE_BINARY_DIR};$ENV{QNX_HOST};$ENV{QNX_TARGET}" MATCHES "[ \t\r\n]")
    message(FATAL_ERROR "QNX Windows builds require paths without whitespace. Use a source/build/SDK path such as C:/Work/FaultLab or C:/QNX800.")
endif()
project(FaultLab VERSION 0.1.0 LANGUAGES C)
message(STATUS "QNX toolchain: ${CMAKE_TOOLCHAIN_FILE}")

if(NOT CMAKE_SYSTEM_NAME STREQUAL "QNX")
    message(FATAL_ERROR "FaultLab target programs require the QNX toolchain.")
endif()
set(CMAKE_C_STANDARD 17)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
foreach(program ipc_server ipc_check storage)
    add_executable(faultlab_${program} src/${program}.c)
    target_compile_definitions(faultlab_${program} PRIVATE _QNX_SOURCE=1)
    target_compile_options(faultlab_${program} PRIVATE -Wall -Wextra -Wpedantic -Werror)
endforeach()
# faultlab_ipc_server is the fixed preflight server (scripts/preflight.ps1).
target_sources(faultlab_ipc_server PRIVATE examples/increment/service.c)
target_include_directories(faultlab_ipc_server PRIVATE src)

# Every contracts/services/<name>-vN.json + examples/<name>/service.c pair becomes
# faultlab_service_<name>. All adapters share the same transport and fault boundaries.
include(cmake/faultlab_services.cmake)

# Validation-only negative fixture: a real boundary defect behind the same transport.
add_executable(faultlab_temperature_boundary_bug EXCLUDE_FROM_ALL
    src/ipc_server.c tests/fixtures/temperature-boundary-bug.c)
target_include_directories(faultlab_temperature_boundary_bug PRIVATE src)
target_compile_definitions(faultlab_temperature_boundary_bug PRIVATE _QNX_SOURCE=1)
target_compile_options(faultlab_temperature_boundary_bug PRIVATE -Wall -Wextra -Wpedantic -Werror)

# Target-only regression for resource-manager snapshots and strict controls.
add_executable(faultlab_resmgr_check EXCLUDE_FROM_ALL tests/resmgr_check.c src/runner_resmgr.c)
target_include_directories(faultlab_resmgr_check PRIVATE src)
target_compile_definitions(faultlab_resmgr_check PRIVATE _QNX_SOURCE=1)
target_compile_options(faultlab_resmgr_check PRIVATE -Wall -Wextra -Wpedantic -Werror)

add_library(faultlab_conveyor STATIC src/conveyor_common.c)
option(FAULTLAB_DIAGNOSTIC_TRACE "Instrument diagnostic conveyor runs (not timing qualification)" OFF)
if(FAULTLAB_DIAGNOSTIC_TRACE)
    target_sources(faultlab_conveyor PRIVATE src/conveyor_trace.c)
    target_compile_definitions(faultlab_conveyor PUBLIC FAULTLAB_DIAGNOSTIC_TRACE=1)
endif()
target_compile_definitions(faultlab_conveyor PUBLIC _QNX_SOURCE=1)
target_compile_options(faultlab_conveyor PRIVATE -Wall -Wextra -Wpedantic -Werror)
foreach(program runner sensor controller plant load probe)
    add_executable(faultlab_${program} src/${program}.c)
    target_link_libraries(faultlab_${program} PRIVATE faultlab_conveyor)
    target_compile_options(faultlab_${program} PRIVATE -Wall -Wextra -Wpedantic -Werror)
endforeach()
# The runner also serves /dev/faultlab (QNX resource manager: status and control).
target_sources(faultlab_runner PRIVATE src/runner_resmgr.c)

# Codelab programs (docs/codelab/qnx-bounded-msgsend): built with -Werror so the tutorial stays honest.
foreach(program server client)
    add_executable(codelab_${program} docs/codelab/qnx-bounded-msgsend/${program}.c)
    target_compile_definitions(codelab_${program} PRIVATE _QNX_SOURCE=1)
    target_compile_options(codelab_${program} PRIVATE -Wall -Wextra -Wpedantic -Werror)
    set_target_properties(codelab_${program} PROPERTIES OUTPUT_NAME ${program} RUNTIME_OUTPUT_DIRECTORY codelab)
endforeach()
