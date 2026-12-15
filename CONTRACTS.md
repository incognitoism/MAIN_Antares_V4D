# Vega-4D Workbench — Interface Contracts (v0.1.0)

Single source of truth for every module. **Any change here requires bumping `schema_version` and updating all consumers.** All units: mm, MeV, ns, days, g/cm³ unless stated. Coordinate system: right-handed, **z vertical (up)**, origin at the center of the concrete block.

## 1. Geometry (mirrors paper 1, extended)

- Concrete block: 1 m³, x,y,z ∈ [−500, +500] mm.
- Rebar cage: 7×7 vertical bars (axis ∥ z), nominal radius **15 mm**, grid pitch **150 mm**, centered (bar centers at x,y ∈ {−450,−300,−150,0,150,300,450}), full height z ∈ [−500,+500].
- Tracking planes (ideal, thin scorers): 6 horizontal planes at z = **+800, +700, +600, −600, −700, −800**; half-extent 800 mm in x,y. plane_id 0,1,2 = upper station top→down; 3,4,5 = lower station top→down.
- Muon source: horizontal plane at z = **+2500 mm**, half-extent 1200 mm, downward-going cosmic spectrum (§5).
- Voxel grid for labels/features: **20×20×20**, 50 mm cubic voxels covering the block. Voxel (i,j,k): x ∈ [−500+50i, −450+50i), same for y(j), z(k); i,j,k ∈ [0,19]. Flat index = i·400 + j·20 + k.

## 2. Materials table (identical recipes in C++ and Python)

| name | density g/cm³ | composition | notes |
|---|---|---|---|
| `AIR` | 0.001205 | G4_AIR | |
| `CONCRETE` | 2.30 | G4_CONCRETE | X₀ ≈ 11.55 cm |
| `CONCRETE_WET` | 2.40 | 95.8% G4_CONCRETE + 4.2% G4_WATER (mass) | moisture ingress |
| `STEEL` | 7.87 | G4_Fe | rebar core; X₀ = 1.757 cm |
| `RUST` | 3.50 | hydrated ferric oxide Fe₂O₃·H₂O — mass fractions Fe 0.6285, O 0.3602, H 0.0113 | porous corrosion product |
| `WATER` | 1.00 | G4_WATER | |
| `CONCRETE_HONEY` | 1.38 | 60% CONCRETE + 40% AIR by volume (effective medium) | honeycombing |

Python `physics/materials.py` must expose for each: `density`, `X0_cm`, `Zeff` (Bragg additivity from PDG values); C++ uses NIST materials + explicit RUST/CONCRETE_HONEY/CONCRETE_WET mixtures with the same numbers.

## 3. Scene JSON (`schemas/scene.schema.json`)

One file per (trajectory, time step). Written by `vega4d.scenes`, read by BOTH the Geant4 app and the fast engine.

```json
{
  "schema_version": "0.1.0",
  "meta": {"trajectory_id": "traj_0001", "scene_id": "traj_0001_t05",
           "t_days": 730.0, "step_index": 5, "seed": 12345,
           "degradation_kind": "corrosion", "notes": ""},
  "world": {"block_half_mm": 500.0, "material": "CONCRETE",
            "moisture_saturation": 0.0, "chloride_front_mm": 32.1},
  "rebar": [
    {"bar_id": 0, "x_mm": -450.0, "y_mm": -450.0,
     "segments": [
       {"z0_mm": -500.0, "z1_mm": 500.0,
        "r_steel_mm": 15.0, "r_rust_mm": 15.0}
     ]}
  ],
  "defects": [
    {"defect_id": 0, "type": "delamination",
     "shape": "box", "material": "AIR",
     "center_mm": [0.0, 0.0, 120.0], "half_mm": [400.0, 400.0, 9.0],
     "rot_deg": [0, 0, 0]}
  ]
}
```

Rules:
- `segments` partition [−500,500] with no gaps/overlaps; `r_rust_mm ≥ r_steel_mm`; the annulus (r_steel < r ≤ r_rust) is `RUST`, the core `STEEL`. Corrosion evolves by shrinking `r_steel_mm` and growing `r_rust_mm` (§7).
- `defects[].shape` ∈ {`box`, `ellipsoid`}; `type` ∈ {`honeycomb`, `shear`, `corrosion_void`, `delamination`, `crack`, `moisture`}; `material` from §2.
- Geometry priority (innermost wins): STEEL core > RUST annulus > defect prims (later prims override earlier) > world.

## 4. Ground truth (written by `vega4d.scenes` next to each scene)

`{scene_id}_gt.npz`:
- `labels`: uint8 [20,20,20] — **presence-threshold rule (GT-v2, 2026-09-07)**: probe each voxel at 4³ sub-points; label = highest-priority non-concrete class whose sub-point fraction ≥ 0.05, priority delamination > corrosion > crack > shear > honeycomb > moisture > rebar; else concrete. (Replaces the earlier majority vote, which at 50 mm pitch never labelled 15 mm bars or thin layers; defect classes outrank rebar so corroding-bar voxels flip class while sound bars stay rebar. Matches paper-1 "geometric intersection" semantics.) Class map (8 classes): 0 concrete, 1 honeycomb, 2 shear, 3 corrosion (RUST or corrosion_void), 4 delamination, 5 rebar steel, 6 moisture/wet, 7 crack. Note: physically sub-resolution features (e.g. a 0.05 mm rust annulus) legitimately remain unlabelled — early degradation lives in the parametric truth (scene JSON r_steel/r_rust) and `frac_degraded`, not in voxel labels.
- `change_from_prev`: uint8 [20,20,20] — 1 where `labels` differs from the previous step of the same trajectory (zeros at step 0).
- `frac_degraded`: float32 [20,20,20] — fraction of subsamples not in {concrete, steel}.

## 5. Muon generation contract

`generator.type`:
- `gaisser_plane` (default, both engines): energy from the Gaisser 1990 sea-level parameterization with the Guan et al. 2015 low-energy modification, E ∈ [0.2, 500] GeV; zenith from the cosθ-weighted flux, θ ∈ [0°, 70°]; azimuth uniform; charge ratio μ⁺/μ⁻ = 1.27; position uniform on the source plane; direction downward.
- `mono4gev_vertical`: paper-1 compatibility mode.

These two are the only generators. `gaisser_plane` is the only cosmic generator in either engine; a targeted variant (`gaisser_targeted`, execution plan WP1.2) is not started and is reserved for schema 0.2.0.

Livetime bookkeeping (changed 2026-12-15): run metadata records `n_primaries`, `flux_window_per_cm2_min`, `thrown_per_day`, `site_normalisation` and `equivalent_livetime_days = n_primaries / thrown_per_day`. `flux_window_per_cm2_min` is the integral of the generated spectrum over the generated window through a horizontal surface, ∫dΩ cosθ ∫Φ dE = **0.7683 muon·cm⁻²·min⁻¹** for E ∈ [0.2, 500] GeV, θ ≤ 70° (`physics/flux.py`, twin in `MuonSampler::windowFluxPerCm2Min`), so the 2.4 m × 2.4 m source plane throws **6.37 × 10⁷ primaries per day**. Sidecars written before this date used the round number 1 muon·cm⁻²·min⁻¹ (8.29 × 10⁷ per day) and understate livetime by 23 %. `site_normalisation` (default 1.0) is the ratio of the true flux at a site to this parameterisation: a systematic, fixed by a baseline rate measurement, never folded into the generator.

## 6. Hits file (engine output → features input)

`hits_{scene_id}_w{window:03d}.csv.gz`, one row per (track, plane) crossing, planes 0–5 only:

```
event_id,plane_id,track_id,parent_id,pdg,is_primary,x_mm,y_mm,z_mm,px_MeV,py_MeV,pz_MeV,ekin_MeV,edep_MeV,t_ns
```

- `is_primary`=1 iff the primary muon (Geant4 track_id 1; fastsim: one primary per event, synthetic secondaries track_id > 1).
- Fastsim secondaries carry `pdg` ∈ {11, −11, 22} with approximate kinematics; identical column shape.
- The file is **truth, not detector response**: every particle that reaches a plane is written with `pdg` and `ekin_MeV`, including photons, neutrons and (Geant4) neutrinos from muon decay. Neither engine applies a detection threshold or kills a track; what counts as detected is the §8 detector response rule.
- Sidecar `hits_{scene_id}_w{window:03d}.meta.json`: `{"n_primaries": int, "seed": int, "engine": "geant4|fastsim", "generator": str, "equivalent_livetime_days": float, "flux_window_per_cm2_min": float, "thrown_per_day": float, "site_normalisation": float, "schema_version": "0.1.0"}`.

## 7. Degradation kinetics (defaults in `configs/degradation.yaml`; cite in docstrings)

- Chloride ingress: C(x,t) = Cs·erfc(x/(2√(D·t))), D_ref = 1×10⁻¹² m²/s (moisture-scaled); initiation when C ≥ 0.4 % wt cement at bar cover depth (Tuutti initiation phase).
- Propagation: radius loss from Faraday's law, 11.6 µm/yr per µA/cm², i_corr ∈ [0.1, 10] µA/cm²; rust volume expansion ratio r_v ∈ [2.0, 4.0] ⇒ `r_rust` from volume balance: π(r_rust²−r_s²) = (r_v−1)·π(r₀²−r_s²) per unit length (r₀ = original radius, r_s = current steel radius).
- Delamination onset: when rust annulus thickness exceeds a threshold (hoop-stress proxy), spawn a thin box defect at cover depth; lateral logistic growth.
- Honeycomb: present from t=0 (casting defect), static. Crack: linear→logistic half-length growth. Moisture: erfc front from an exposed face.
- Trajectory sampler: T steps (default 12) over `t_span_days` (default 3650); per-trajectory kinetics sampled deterministically from `seed`.

## 8. Feature tensors (`vega4d.features`) — paper-1 compatible

Per (scene, window): least-squares incoming line from planes 0–2 primary hits, outgoing from planes 3–5. Compute PoCA; drop events with PoCA outside the block or with missing planes (count in QC dict).

- **Stream 1 — scattering, float32 [9,20,20,20]**, accumulated at the PoCA voxel (mean over events unless noted): 0 θx, 1 θy, 2 θtotal, 3 Δx, 4 Δy (lateral displacement at z=0 between the two extrapolated lines), 5 ΔE (ekin in − out, 0 if unavailable), 6 track_length_ratio (path/chord proxy), 7 primary edep summed over planes, 8 event count (raw count).
- **Stream 2 — shower, float32 [40,20,20,20]**, per-event 40-vector mean-accumulated at the same PoCA voxel: for each plane p ∈ 0..5: [e⁻ count, γ count, e⁺ count, Σedep of secondaries, σxy of secondary hits, σt] (36); 37 shower asymmetry (upper−lower)/(upper+lower) secondary counts; 38 secondary/primary edep ratio; 39 total secondary count.
- Normalization stats from train split only; stored `norm_stats.json`.

**Detector response rule (set 2026-12-15; implemented in the featurizer, never in the engines).** The hits file is truth: both engines write every particle that reaches a plane, with `pdg` and `ekin_MeV`, and apply no detection threshold (§6). What a tracking plane *detects* is decided here:

- A **secondary track** is a non-primary particle that is **charged** (e±, μ±, π±, K±, p, ions) and whose kinetic energy at the plane is at least `secondary_ekin_min_mev`. The threshold is a config value (`features.secondary_ekin_min_mev`; default 1.0 MeV until the detector technology fixes it) and is recorded in the dataset attrs.
- **Neutrinos never count**, in any channel.
- **Photons do not count** until a conversion model exists: the γ-count channels of Stream 2 stay in the layout and are written as zero, and photons are excluded from Σedep, σxy, σt, the asymmetry, the edep ratio and the total secondary count.
- Neutral hadrons (n, K⁰, …) do not count.
- The same rule applies to both engines' files, so Geant4 and fast-engine tensors are comparable channel by channel.

Until the featurizer implements this (prompt A step 3), `vega4d-featurize` still counts every non-primary row, photons included.

## 9. Dataset (HDF5, one file per trajectory)

`traj_{id}.h5`: `features_s1 [T,W,9,20,20,20]`, `features_s2 [T,W,40,20,20,20]` (float32, gzip), `labels [T,20,20,20]`, `change [T,20,20,20]`, `frac [T,20,20,20]`; attrs: `schema_version`, seeds, config snapshot (JSON string), engine.

## 10. CLIs (entry points in pyproject)

- `vega4d-genscenes --config configs/campaign_demo.yaml --out data/scenes/`
- `vega4d-simulate --engine fastsim --scenes data/scenes --out data/hits [--windows K --muons N]`
- `vega4d-featurize --scenes data/scenes --hits data/hits --out data/datasets`
- Geant4 binary: `vega4d_sim --scene scene.json --out hits.csv.gz --nmuons N --seed S [--generator gaisser_plane]`

## 11. Quality bar

No stubs, no TODO-as-implementation. Docstrings with physics citations where applicable. Python ≥ 3.10; deps: numpy, scipy, h5py, pyyaml, pandas (+pytest). C++17; Geant4 11.x API confined to `sim/`; scene parsing must live in a Geant4-free translation unit testable with plain g++. Determinism: same seed ⇒ same outputs (within float tolerance).
