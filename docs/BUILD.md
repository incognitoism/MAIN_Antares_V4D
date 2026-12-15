# Building Vega-4D

Two things get built: the **Geant4 application** (`sim/` → `vega4d_sim`) and
the **Python package** (`src/vega4d`, pure Python — no build to speak of).
If you only need the fast engine, skip straight to §3.

## 1. Docker (recommended for the Geant4 leg)

```bash
docker build -f docker/Dockerfile -t vega4d:latest .   # context = repo root
```

30–60+ min (Geant4 compiled from source + ~2 GB datasets downloaded), final
image ~6–8 GB. Everything — flags, stages, run examples — in
`docker/README.md`. The same image runs on AWS Batch (`docs/AWS.md`).

## 2. Native Geant4 build

### 2.1 Install Geant4 11.2.x

Vega-4D pins **v11.3.2**. Match the Docker flags (no GUI, no GDML,
multithreaded, datasets installed):

```bash
wget https://gitlab.cern.ch/geant4/geant4/-/archive/v11.3.2/geant4-v11.3.2.tar.gz \
  || wget -O geant4-v11.3.2.tar.gz https://github.com/Geant4/geant4/archive/refs/tags/v11.3.2.tar.gz
mkdir g4src && tar xzf geant4-v11.3.2.tar.gz -C g4src --strip-components=1

cmake -S g4src -B g4build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX="$HOME/opt/geant4-11.3.2" \
  -DGEANT4_INSTALL_DATA=ON \
  -DGEANT4_USE_GDML=OFF \
  -DGEANT4_BUILD_MULTITHREADED=ON \
  -DGEANT4_USE_QT=OFF \
  -DGEANT4_USE_OPENGL_X11=OFF
cmake --build g4build -j"$(nproc)" && cmake --install g4build
```

Build deps (Ubuntu/Debian): `build-essential cmake ninja-build libexpat1-dev
zlib1g-dev ca-certificates wget python3`. `libxerces-c-dev` only if you flip
GDML ON (Vega-4D does not use GDML). An existing 11.2.x install (e.g. from
CVMFS or Spack) works too — any build with datasets present.

### 2.2 Build `vega4d_sim`

```bash
cmake -S sim -B sim/build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH="$HOME/opt/geant4-11.3.2"
cmake --build sim/build -j"$(nproc)"
# binary: sim/build/**/vega4d_sim
```

`CMAKE_PREFIX_PATH` (or `-DGeant4_DIR=<prefix>/lib/cmake/Geant4-…`) is how
`find_package(Geant4)` locates the install.

### 2.3 Runtime environment

The binary needs the `G4*DATA` dataset variables. Never set them by hand —
source the generated script (it also extends `PATH`/`LD_LIBRARY_PATH`):

```bash
source "$HOME/opt/geant4-11.3.2/bin/geant4.sh"
vega4d_sim --scene data/scenes/traj_0001_t05.json \
  --out data/hits/hits_traj_0001_t05_w000.csv.gz --nmuons 5000 --seed 7
```

### 2.4 Geant4-free C++ tests

Scene parsing lives in a Geant4-free translation unit (CONTRACTS.md §11);
`scripts/test_cpp.sh` compiles and runs those checks with plain `g++` — no
Geant4 required. CI runs it in the `cpp-lite` job.

## 3. Python package

```bash
python3 -m venv .venv && source .venv/bin/activate   # optional but sane
pip install -e ".[dev]"
pytest -q
scripts/run_demo.sh        # full fastsim pipeline end-to-end
```

Python ≥ 3.10; deps: numpy, scipy, h5py, pyyaml, pandas (+pytest).

## 4. Troubleshooting

| symptom | cause / fix |
|---|---|
| crash at startup: `G4ENSDFSTATEDATA environment variable not set` (or any `G4…DATA`) | Dataset env vars missing. `source <prefix>/bin/geant4.sh`. If the dataset itself is absent, rebuild Geant4 with `-DGEANT4_INSTALL_DATA=ON` or download datasets to `<prefix>/share/**/data` and point the variable at them. In Docker the entrypoint sources the script for you. |
| dataset downloads time out during the Geant4 build | cern.ch throttling / slow link: for a native build add `-DGEANT4_INSTALL_DATA_TIMEOUT=3000` and rebuild; the Docker build instead fetches `docker/g4datasets.txt` with `wget -c` (resumable, MD5-verified) before compiling, so just re-run `docker build`. |
| `find_package(Geant4)` fails configuring `sim/` | Pass `-DCMAKE_PREFIX_PATH=<geant4 install prefix>`; check the prefix contains `lib/cmake/Geant4*` or `lib/Geant4*`. |
| link errors about `zlib`/`gzopen`, or `.csv.gz` outputs cannot be written | `zlib1g-dev` missing at build time (Geant4 and the app both use zlib for gzip output). Install it and re-run cmake from a clean build dir. |
| `expat` errors configuring Geant4 | `libexpat1-dev` missing (required by Geant4 even with GDML OFF). |
| compiler errors mentioning `std::…` features or ABI mismatch linking `sim/` | C++ standard mismatch: Geant4 11.2 is built as C++17; build the app as C++17 too, with the same compiler family used for Geant4. Do not mix a C++14 app against C++17 Geant4. |
| identical seeds give differently *ordered* hit rows in MT builds | Multithreaded event scheduling changes row order, not physics. For strict byte-level determinism run single-threaded (`G4FORCENUMBEROFTHREADS=1`) — the contract requires same-seed equality of *contents* (CONTRACTS.md §11). |
| Docker build dies late with "no space left on device" | The build needs ~30 GB scratch; enlarge the Docker VM disk (macOS/Windows) or prune (`docker system prune`). |
| `vega4d-*` CLI not found after `pip install --user` | `~/.local/bin` not on `PATH`. Either add it, or use `scripts/run_demo.sh`, which invokes the entry points through the interpreter. |
