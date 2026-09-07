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
g++ -std=c++17 -O1 -Wall -Wextra -Werror \
    -I"${ROOT}/sim/include" -I"${ROOT}/sim/vendor" \
    "${ROOT}/sim/src/SceneModel.cc" \
    "${ROOT}/sim/src/MuonSampler.cc" \
    "${ROOT}/sim/tests/test_scene_and_sampler.cc" \
    -o "${BIN}"

echo "== running =="
"${BIN}"
