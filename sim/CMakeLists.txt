# sim/CMakeLists.txt — Vega-4D Geant4 application (vega4d_sim)
#
# Requires Geant4 11.3.2 (batch only — no vis/ui driver components needed) and
# zlib. Build inside the project Docker image (see docs/BUILD.md):
#
#   cmake -S sim -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo
#   cmake --build build -j
#   ./build/vega4d_sim --scene scene.json --out hits.csv.gz --nmuons 100000 --seed 1
#
# The option VEGA4D_BUILD_TESTS additionally builds the Geant4-FREE unit test
# binary (scene parsing + muon sampler); the same tests can be built without
# CMake or Geant4 at all via scripts/test_cpp.sh.

cmake_minimum_required(VERSION 3.16)
project(vega4d_sim LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE RelWithDebInfo)
endif()

# Pinned to Geant4 11.3.2 (docker/Dockerfile GEANT4_VERSION, docs/BUILD.md): the
# calibration numbers are only valid for the release they were produced with (docs/GEANT4_SETTINGS.md).
find_package(Geant4 11.3.2 REQUIRED)
if(NOT Geant4_VERSION VERSION_EQUAL "11.3.2")
  message(WARNING "vega4d_sim is pinned to Geant4 11.3.2; found ${Geant4_VERSION}. "
                  "Physics results will not be comparable with the campaign's.")
endif()
include(${Geant4_USE_FILE})
find_package(ZLIB REQUIRED)

add_executable(vega4d_sim
  main.cc
  src/SceneModel.cc
  src/MuonSampler.cc
  src/Materials.cc
  src/DetectorConstruction.cc
  src/PlaneSD.cc
  src/PrimaryGeneratorAction.cc
  src/RunAction.cc
  src/EventAction.cc
  src/TrackingAction.cc
  src/ActionInitialization.cc
)
target_include_directories(vega4d_sim PRIVATE
  ${CMAKE_CURRENT_SOURCE_DIR}/include
  ${CMAKE_CURRENT_SOURCE_DIR}/vendor
)
target_link_libraries(vega4d_sim PRIVATE ${Geant4_LIBRARIES} ZLIB::ZLIB)
target_compile_options(vega4d_sim PRIVATE -Wall -Wextra)

install(TARGETS vega4d_sim RUNTIME DESTINATION bin)

# --- Geant4-free unit tests ---------------------------------------------------
option(VEGA4D_BUILD_TESTS
  "Build the Geant4-free unit test binary (scene model + muon sampler)" OFF)

if(VEGA4D_BUILD_TESTS)
  enable_testing()
  add_executable(vega4d_cpp_tests
    tests/test_scene_and_sampler.cc
    src/SceneModel.cc
    src/MuonSampler.cc
  )
  target_include_directories(vega4d_cpp_tests PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/include
    ${CMAKE_CURRENT_SOURCE_DIR}/vendor
  )
  target_compile_options(vega4d_cpp_tests PRIVATE -Wall -Wextra)
  # Deliberately no Geant4/zlib link: these translation units are G4-free.
  add_test(NAME scene_and_sampler COMMAND vega4d_cpp_tests)
endif()
