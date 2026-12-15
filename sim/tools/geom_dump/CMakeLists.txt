# sim/tools/geom_dump — dump what the REAL Geant4 geometry holds at every
# ground-truth sub-sample point (tests/test_geometry_closure.py).
#
#   cmake -S sim/tools/geom_dump -B sim/build-tests/geom_dump && cmake --build sim/build-tests/geom_dump -j
cmake_minimum_required(VERSION 3.16)
project(vega4d_geom_dump LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
find_package(Geant4 REQUIRED)
include(${Geant4_USE_FILE})
set(SIM ${CMAKE_CURRENT_SOURCE_DIR}/../..)
add_executable(vega4d_geom_dump geom_dump.cc
  ${SIM}/src/SceneModel.cc ${SIM}/src/Materials.cc ${SIM}/src/DetectorConstruction.cc ${SIM}/src/PlaneSD.cc)
target_include_directories(vega4d_geom_dump PRIVATE ${SIM}/include ${SIM}/vendor)
target_link_libraries(vega4d_geom_dump PRIVATE ${Geant4_LIBRARIES})
target_compile_options(vega4d_geom_dump PRIVATE -Wall -Wextra)
