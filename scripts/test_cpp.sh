#!/usr/bin/env bash
# test_cpp.sh — build and run the Geant4-FREE C++ unit tests with plain g++.
#
# Covers sim/src/SceneModel.cc and sim/src/MuonSampler.cc (scene JSON parsing,
# validation, and the Gaisser/Guan cosmic muon sampler). No Geant4, CMake, or
# zlib required — only g++ with C++17. The full application is built with
# sim/CMakeLists.txt inside the Geant4 Docker image (see docs/BUILD.md).

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${ROOT}/sim/build-tests"
BIN="${BUILD_DIR}/test_scene_and_sampler"

mkdir -p "${BUILD_DIR}"

echo "== compiling (g++ -std=c++17) =="
# GCC >= 13 emits a false-positive -Wdangling-reference on nlohmann::json
# accessors in SceneModel.cc (GCC 11 in the Docker image and clang do not); try
# with the suppression first, fall back for compilers that reject the flag.
CXX="${CXX:-g++}"
FLAGS=(-std=c++17 -O1 -Wall -Wextra -Werror -I"${ROOT}/sim/include" -I"${ROOT}/sim/vendor")
SRC=("${ROOT}/sim/src/SceneModel.cc" "${ROOT}/sim/src/MuonSampler.cc" "${ROOT}/sim/tests/test_scene_and_sampler.cc")
"${CXX}" "${FLAGS[@]}" -Wno-dangling-reference "${SRC[@]}" -o "${BIN}" 2>/dev/null \
  || "${CXX}" "${FLAGS[@]}" "${SRC[@]}" -o "${BIN}"

echo "== running =="
"${BIN}"
