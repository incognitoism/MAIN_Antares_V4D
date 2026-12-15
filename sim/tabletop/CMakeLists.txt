# sim/tabletop — standalone Geant4 check of scripts/tabletop_predict.py.
#
#   cmake -S sim/tabletop -B build-tabletop -DCMAKE_BUILD_TYPE=Release
#   cmake --build build-tabletop -j
#   ./build-tabletop/vega4d_tabletop --steel-cm 10 --nmuons 1000000 --seed 1 --out plate10.json
#
# Shares only the Geant4-free muon sampler with the main application.
cmake_minimum_required(VERSION 3.16)
project(vega4d_tabletop LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
find_package(Geant4 REQUIRED)
include(${Geant4_USE_FILE})
add_executable(vega4d_tabletop tabletop.cc ../src/MuonSampler.cc)
target_include_directories(vega4d_tabletop PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/../include)
target_link_libraries(vega4d_tabletop PRIVATE ${Geant4_LIBRARIES})
target_compile_options(vega4d_tabletop PRIVATE -Wall -Wextra)
