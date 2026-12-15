# `sim/` — Vega-4D Geant4 engine (`vega4d_sim`)

Batch Geant4 11.x application: reads one scene JSON (CONTRACTS.md §3), tracks
cosmic muons through the degraded 1 m³ concrete block and writes the
`hits_*.csv.gz` + `.meta.json` pair (CONTRACTS.md §6). Everything here follows
CONTRACTS.md — units mm/MeV/ns/days, z up, origin at block center.

## Build

Geant4 is not assumed on the host; the supported build environment is the
project Docker image — see **docs/BUILD.md**. Inside an environment with
Geant4 11.x + zlib + CMake ≥ 3.16:

```bash
cmake -S sim -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build -j
```

Options:

- `-DVEGA4D_BUILD_TESTS=ON` also builds `vega4d_cpp_tests`, the **Geant4-free**
  unit tests (scene parsing/validation + muon sampler; runnable via `ctest`).
- The same tests build with nothing but `g++`:
  `scripts/test_cpp.sh` (no CMake, no Geant4, no zlib).

## Run

```bash
vega4d_sim --scene data/scenes/traj_0001_t05.json \
           --out data/hits/hits_traj_0001_t05_w000.csv.gz \
           --nmuons 1000000 --seed 12345 \
           [--generator gaisser_plane|mono4gev_vertical] \
           [--physics FTFP_BERT|QGSP_BERT]
```

- `--scene/--out/--nmuons/--seed` are required; generator defaults to
  `gaisser_plane`, physics to `FTFP_BERT` (contract §10).
- Batch only: no visualization/UI, strictly serial run manager so the CSV event
  order (and content, for a fixed seed) is reproducible.
- Exit codes: 0 ok, 1 CLI error, 2 scene load/validation error.
- The meta sidecar path is derived from `--out` by replacing `.csv.gz` with
  `.meta.json`.

## Physics and sampling choices (documented decisions)

- **Spectrum** (§5): Gaisser 1990 sea-level parameterization with the
  Guan et al. 2015 (arXiv:1509.06176) low-energy + curved-Earth (`cos θ*`)
  modification; E_total ∈ [0.2, 500] GeV, θ ≤ 70°, azimuth uniform,
  μ⁺/μ⁻ = 1.27. Sampling weight is the flux **through the horizontal source
  plane** (extra cos θ), by rejection under a precomputed envelope. The sampled
  spectrum variable is the muon **total** energy; the gun receives the
  corresponding kinetic energy. `mono4gev_vertical` fixes E_kin = 4 GeV,
  direction (0,0,−1) (paper-1 compatibility), same charge ratio.
- **Livetime** (§5/§6): `equivalent_livetime_days = n_primaries / thrown_per_day`,
  `thrown_per_day = F·A·1440` with F = `MuonSampler::windowFluxPerCm2Min()` =
  0.7683 muon·cm⁻²·min⁻¹ (the generated spectrum integrated over θ ≤ 70°,
  E ∈ [0.2, 500] GeV through a horizontal surface) and A = (2×1200 mm)² =
  57 600 cm², i.e. 6.37 × 10⁷ per day. Same value as `physics/flux.py`; both
  are written to the sidecar with `site_normalisation` (1.0).
- **Wet block**: `world.material == "CONCRETE"` with
  `moisture_saturation ≥ 0.5` selects `CONCRETE_WET` (2.40 g/cm³, 95.8/4.2
  concrete/water by mass); otherwise the named §2 material is used as-is.
- **Overlap strategy** (§3 "innermost wins"): rebar segments (STEEL core tube +
  RUST annulus tube) are placed first as block daughters. Each defect solid is
  its box/ellipsoid primitive **minus** full-height cylinders (radius = the
  bar's max rust radius + 0.02 mm) of every bar whose footprint meets the
  defect's AABB — defects can never overlap bars. Later defects additionally
  carve themselves out of earlier ones ("later prims override earlier").
  Degenerate scenes that fully hollow out a defect are *not* silently fixed:
  Geant4 will complain, which is the desired failure mode.
- **Rotations**: `rot_deg = [rx, ry, rz]` is the active extrinsic rotation
  R = Rz·Ry·Rx about the block axes. All placements/boolean transforms use
  `G4Transform3D` (active-transform API), never the passive
  `(G4RotationMatrix*, translation)` variant.
- **Hit recording** (§6): one row per (track, plane); the row is created from
  pre-step kinematics at the track's first step inside the plane (entry, or
  creation vertex for the rare secondary born in the 0.1 mm volume) and
  `edep_MeV` accumulates over all of the track's steps in that plane.
  `is_primary = 1` iff Geant4 `track_id == 1`.

## File inventory

| path | role |
|---|---|
| `main.cc` | CLI, run manager, physics list selection (contract §10) |
| `include/Vega4DGeometry.hh` | contract §1 constants (mirror of `src/vega4d/__init__.py`) |
| `include/SceneModel.hh`, `src/SceneModel.cc` | **G4-free** scene JSON structs + `loadScene` + validation |
| `include/MuonSampler.hh`, `src/MuonSampler.cc` | **G4-free** Gaisser/Guan cosmic sampler + mono mode |
| `include/Materials.hh`, `src/Materials.cc` | contract §2 material table (NIST + RUST/HONEY/WET mixtures) |
| `include/DetectorConstruction.hh`, `src/DetectorConstruction.cc` | world/block/rebar/defects/planes, boolean carving |
| `include/PlaneSD.hh`, `src/PlaneSD.cc` | sensitive detector: per-(track, plane) rows |
| `include/HitRow.hh` | row struct + normative CSV header string |
| `include/PrimaryGeneratorAction.hh`, `src/…` | MuonSampler → G4ParticleGun |
| `include/RunAction.hh`, `src/RunAction.cc` | gzip CSV writer (zlib) + meta JSON + livetime |
| `include/EventAction.hh`, `src/EventAction.cc` | drains SD rows, stamps `event_id` |
| `include/ActionInitialization.hh`, `src/…` | wires the user actions (serial) |
| `tests/test_scene_and_sampler.cc` | G4-free unit tests (run: `scripts/test_cpp.sh`) |
| `vendor/nlohmann/json.hpp` | vendored JSON parser (see `vendor/README.md`) |
| `CMakeLists.txt` | app + optional `VEGA4D_BUILD_TESTS` target |

## Determinism

Same `(--scene, --nmuons, --seed, --generator, --physics, Geant4 version)` ⇒
identical outputs. Primaries come from a dedicated `std::mt19937_64` (uniform
doubles derived from raw 64-bit draws, independent of the C++ stdlib);
`G4Random` is seeded with the same value for the physics stream; the run
manager is serial-only.
