#!/usr/bin/env bash
# validate_scenes.sh — compile (g++, no Geant4) and run sim/tools/validate_scenes.cc
# over scene files or directories. Exit 1 if any scene is rejected by the C++
# validator that the Geant4 application applies before simulating.
#
#   scripts/validate_scenes.sh data_full/scenes
#   scripts/validate_scenes.sh data_full/scenes_calib data_full/scenes/traj_0001_t00.json
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${ROOT}/sim/build-tests"
BIN="${BUILD_DIR}/validate_scenes"
mkdir -p "${BUILD_DIR}"
if [ ! -x "${BIN}" ] || [ "${ROOT}/sim/src/SceneModel.cc" -nt "${BIN}" ] \
   || [ "${ROOT}/sim/tools/validate_scenes.cc" -nt "${BIN}" ]; then
  # GCC >= 13 raises a false-positive -Wdangling-reference on nlohmann::json
  # accessors in SceneModel.cc (the Docker image's GCC 11 does not); try with
  # the suppression first, fall back for compilers that do not know the flag.
  CXX="${CXX:-g++}"
  SRC=("${ROOT}/sim/src/SceneModel.cc" "${ROOT}/sim/tools/validate_scenes.cc")
  FLAGS=(-std=c++17 -O1 -Wall -Wextra -Werror -I"${ROOT}/sim/include" -I"${ROOT}/sim/vendor")
  "${CXX}" "${FLAGS[@]}" -Wno-dangling-reference "${SRC[@]}" -o "${BIN}" 2>/dev/null \
    || "${CXX}" "${FLAGS[@]}" "${SRC[@]}" -o "${BIN}"
fi
exec "${BIN}" "$@"
