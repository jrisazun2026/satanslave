cmake_minimum_required(VERSION 3.16)
project(satanslave_music_engine LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_BUILD_TYPE Release CACHE STRING "" FORCE)

find_package(Threads REQUIRED)
find_package(ZLIB REQUIRED)
find_package(nlohmann_json REQUIRED)

set(NOX_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/noxbeats")
set(NTG_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/third_party/ntgcalls")

add_executable(music-engine
    src/main.cpp
    noxbeats/core/log.cpp
    noxbeats/core/util.cpp
    noxbeats/mtp/client.cpp
    noxbeats/mtp/crypto.cpp
    noxbeats/mtp/session.cpp
    noxbeats/mtp/tl.cpp
    noxbeats/voice/assistant.cpp
    noxbeats/voice/media_common.cpp
    noxbeats/voice/media_ntg.cpp
)

target_include_directories(music-engine PRIVATE "${NOX_ROOT}" "${NOX_ROOT}/voice" "${NTG_ROOT}/include")
target_compile_definitions(music-engine PRIVATE WITH_NTGCALLS)
target_compile_options(music-engine PRIVATE -O3 -Wall -Wextra -Wno-unused-parameter)
target_link_libraries(music-engine PRIVATE Threads::Threads ZLIB::ZLIB nlohmann_json::nlohmann_json "${NTG_ROOT}/lib/libntgcalls.so")
set_target_properties(music-engine PROPERTIES BUILD_RPATH "${NTG_ROOT}/lib" INSTALL_RPATH "$ORIGIN")
