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

### 4a. Extended ground truth (2026-12-15; `vega4d.scenes.labels`)

`{scene_id}_gtx.npz`, written by `vega4d-genscenes` beside the gt file and by `vega4d-relabel --scenes DIR --out DIR2` for a campaign that already exists. The `_gt.npz` file above is unchanged and stays the 5 % geometric label. All arrays [20,20,20]; "t0" is state 0 of the same trajectory.

- `change_since_t0`: uint8 — `labels(t) ≠ labels(t0)`, computed from the stored labels of the two states, never by OR-ing `change_from_prev` (a voxel that reverts is not changed).
- Continuous (float32). Bar volumes are integrated exactly (disc ∩ voxel column, closed form) because the 4³ lattice has no point inside a rust annulus; the remaining volume is shared among world and defect materials in their 4³-lattice proportions.
  - `rust_frac`: RUST volume fraction of the voxel.
  - `steel_loss_frac`: 1 − V_steel(t)/V_steel(t0); 0 where the voxel holds no steel.
  - `scat_density_per_cm`, `d_scat_density_per_cm`: Σ_m f_m/X0_m (inverse radiation length of the mixture, 1/cm; f_m volume fractions, X0 from `vega4d.physics.materials`) and its difference from t0.
  - `zeff`, `d_zeff`: Σ w_m (Z/A)_m Z_m / Σ w_m (Z/A)_m with mass weights w_m = f_m ρ_m (the mixture rule of `physics.materials`), and its difference from t0.
  - `dvol_frac`: ½ Σ_m |f_m(t) − f_m(t0)|, the volume fraction whose material differs from t0.
- Derived masks (uint8), thresholds in `configs/labels.yaml` (`labels:` block of a campaign YAML overrides):
  - `change_geometric`: `dvol_frac ≥ geometric_min_dvol_frac` (default 0.01).
  - `change_chemical`: `rust_frac(t) − rust_frac(t0) > chemical_min_rust_frac` (default 0: corrosion is active in the voxel).

Onset times come from the kinetics, not from a voxel threshold. Each trajectory entry of `campaign_manifest.json` (new campaigns) and of `labels_manifest.json` (relabelled campaigns) carries:

- `kinetics`: the sampled parameters (`icorr_uA_cm2`, `rv`, `D_m2_s`, `Cs_pct`, `t_init_days`, `L_max_mm`, `k_per_day`, `face`, …, `world_material`), kind-dependent.
- `onset_days`: `{corrosion_initiation, delamination, crack, moisture}` as applicable; `null` = never. Corrosion initiation is the Tuutti initiation time (chloride at cover depth reaches C_crit); delamination is the first time the rust annulus passes the thickness threshold; crack is its sampled start time; moisture is the time the wet layer reaches `min_depth_mm`.
- `onset_steps`: for each of those, the first state strictly later than the onset (`null` beyond the last state).
- `t_onset_days`, `onset_step`: the primary onset of the kind (corrosion → corrosion_initiation, delamination → delamination, crack → crack, moisture → moisture; `null` for `honeycomb_static` and `healthy`).

`vega4d-relabel` takes geometry from the scene JSON on disk, re-generates the trajectory from its manifest seed to recover the kinetics, and refuses a trajectory whose re-generated scenes differ from the files by more than 1e-9 relative (exit 2).

## 5. Muon generation contract

`generator.type`:
- `gaisser_plane` (default, both engines): energy from the Gaisser 1990 sea-level parameterization with the Guan et al. 2015 low-energy modification, E ∈ [0.2, 500] GeV; zenith from the cosθ-weighted flux, θ ∈ [0°, 70°]; azimuth uniform; charge ratio μ⁺/μ⁻ = 1.27; position uniform on the source plane; direction downward.
- `mono4gev_vertical`: paper-1 compatibility mode.
- `gaisser_targeted` (Geant4 only, sidecar schema **0.2.0**, added 2026-12-18; fast-engine twin not written): the same spectrum, zenith law, azimuth and charge ratio. **Candidates** are drawn with their crossing point uniform on the top tracking plane's footprint enlarged by 150 mm per side (z = +800 mm, |x|,|y| ≤ 950 mm, 36,100 cm²). A candidate is **kept** and tracked only if its straight line (a) crosses the lower station's footprint enlarged by the same 150 mm (|x|,|y| ≤ 950 mm at z = −800 mm, hence at every plane) and (b) comes through the source plane (|x|,|y| ≤ 1200 mm at z = +2500 mm). A kept primary starts at its source-plane point, so the kept primaries are exactly the `gaisser_plane` primaries that cross both enlarged footprints. `--nmuons` / `muons_per_window` count **candidates drawn**; the engine counts the kept ones with the same seeded sampler before the run and tracks those. Livetime is booked from the candidates drawn over the enlarged area (`equivalent_livetime_days = n_candidates / thrown_per_day`, `thrown_per_day` = flux × 36,100 cm² × 1440 = 3.99 × 10⁷), never from the number kept: no acceptance factor is estimated. What the selection leaves out: primaries that reach only the upper station, and primaries that scatter by more than 150 mm sideways between the stations.
- `gaisser_targeted_open` (Geant4 only, schema 0.2.0): as `gaisser_targeted` without condition (b) — the open sky above the top plane. The 2.4 m source plane of `gaisser_plane` cuts off 32 % of the straight lines that cross all six planes (the steep ones); this mode keeps them, starting each primary on its line at z = +2500 mm or lower where the line would leave |x|,|y| ≤ 1400 mm. Not used for any dataset; it exists to measure what the source plane removes.

`gaisser_plane` is the only cosmic generator in the fast engine.

Livetime bookkeeping (changed 2026-12-15): run metadata records `n_primaries`, `flux_window_per_cm2_min`, `thrown_per_day`, `site_normalisation` and `equivalent_livetime_days = n_primaries / thrown_per_day`. `flux_window_per_cm2_min` is the integral of the generated spectrum over the generated window through a horizontal surface, ∫dΩ cosθ ∫Φ dE = **0.7683 muon·cm⁻²·min⁻¹** for E ∈ [0.2, 500] GeV, θ ≤ 70° (`physics/flux.py`, twin in `MuonSampler::windowFluxPerCm2Min`), so the 2.4 m × 2.4 m source plane throws **6.37 × 10⁷ primaries per day**. Sidecars written before this date used the round number 1 muon·cm⁻²·min⁻¹ (8.29 × 10⁷ per day) and understate livetime by 23 %. `site_normalisation` (default 1.0) is the ratio of the true flux at a site to this parameterisation: a systematic, fixed by a baseline rate measurement, never folded into the generator.

## 6. Hits file (engine output → features input)

`hits_{scene_id}_w{window:03d}.csv.gz`, one row per (track, plane) crossing, planes 0–5 only:

```
event_id,plane_id,track_id,parent_id,pdg,is_primary,x_mm,y_mm,z_mm,px_MeV,py_MeV,pz_MeV,ekin_MeV,edep_MeV,t_ns
```

- `is_primary`=1 iff the primary muon (Geant4 track_id 1; fastsim: one primary per event, synthetic secondaries track_id > 1).
- Fastsim secondaries carry `pdg` ∈ {11, −11, 22} with approximate kinematics; identical column shape.
- The file is **truth, not detector response**: every particle that reaches a plane is written with `pdg` and `ekin_MeV`, including photons, neutrons and (Geant4) neutrinos from muon decay. Neither engine applies a detection threshold or kills a track; what counts as detected is the §8 detector response rule.
- Sidecar schema 0.2.0 (targeted generators) adds meaning, not columns: `n_primaries` is the number of primaries **tracked** (candidates kept), `n_candidates` the number drawn, `generation_area_cm2` the area the candidates' flux is booked against, and `equivalent_livetime_days = n_candidates / thrown_per_day`. Untargeted Geant4 sidecars written from 2026-12-18 carry `n_candidates = n_primaries` and `generation_area_cm2 = 57600` and stay at 0.1.0. Anything that needs exposure must read `equivalent_livetime_days` (h5: `window/livetime_days`), never `n_primaries / thrown_per_day`. The hits file itself is unchanged; `event_id` numbers the tracked primaries.
- Sidecar `hits_{scene_id}_w{window:03d}.meta.json`: `{"n_primaries": int, "seed": int, "engine": "geant4|fastsim", "generator": str, "equivalent_livetime_days": float, "flux_window_per_cm2_min": float, "thrown_per_day": float, "site_normalisation": float, "schema_version": "0.1.0"}`.

## 7. Degradation kinetics (defaults in `configs/degradation.yaml`; cite in docstrings)

- Chloride ingress: C(x,t) = Cs·erfc(x/(2√(D·t))), D_ref = 1×10⁻¹² m²/s (moisture-scaled); initiation when C ≥ 0.4 % wt cement at bar cover depth (Tuutti initiation phase).
- Propagation: radius loss from Faraday's law, 11.6 µm/yr per µA/cm², i_corr ∈ [0.1, 10] µA/cm²; rust volume expansion ratio r_v ∈ [2.0, 4.0] ⇒ `r_rust` from volume balance: π(r_rust²−r_s²) = (r_v−1)·π(r₀²−r_s²) per unit length (r₀ = original radius, r_s = current steel radius).
- Delamination onset: when rust annulus thickness exceeds a threshold (hoop-stress proxy), spawn a thin box defect at cover depth; lateral logistic growth.
- Honeycomb (`honeycomb_static`): casting defect present from t=0, **strictly static** — every state of the trajectory has identical geometry and all change labels are zero; it is the stable control with a large defect (no secondary moisture since 2026-12-15). Crack: linear→logistic half-length growth. Moisture: erfc front from an exposed face.
- Trajectory sampler: T steps (default 12) over `t_span_days` (default 3650); per-trajectory kinetics sampled deterministically from `seed`.

## 8. Feature tensors (`vega4d.features`) — paper-1 compatible

Per (scene, window): least-squares incoming line from planes 0–2 primary hits, outgoing from planes 3–5. Compute PoCA; drop events with PoCA outside the block or with missing planes (count in QC dict).

- **Stream 1 — scattering, float32 [9,20,20,20]**, accumulated at the PoCA voxel (mean over events unless noted): 0 θx, 1 θy, 2 θtotal, 3 Δx, 4 Δy (lateral displacement at z=0 between the two extrapolated lines), 5 ΔE (ekin in − out, 0 if unavailable), 6 track_length_ratio (path/chord proxy), 7 primary edep summed over planes, 8 event count (raw count).
- **Stream 2 — shower, float32 [40,20,20,20]**, per-event 40-vector mean-accumulated at the same PoCA voxel: for each plane p ∈ 0..5: [e⁻ count, γ count, e⁺ count, Σedep of secondaries, σxy of secondary hits, σt] (36); 37 shower asymmetry (upper−lower)/(upper+lower) secondary counts; 38 secondary/primary edep ratio; 39 total secondary count.
- Normalization stats from train split only; stored `norm_stats.json`.

**Detector response rule (set 2026-12-15; implemented in the featurizer, never in the engines).** The hits file is truth: both engines write every particle that reaches a plane, with `pdg` and `ekin_MeV`, and apply no detection threshold (§6). What a tracking plane *detects* is decided here:

- A **secondary track** is a non-primary particle that is **charged** (e±, μ±, π±, K±, p, ions) and whose kinetic energy at the plane is at least `secondary_ekin_min_mev`. The threshold is a config value (`features.secondary_ekin_min_mev`; default 1.0 MeV until the detector technology fixes it) and is recorded in the dataset attrs.
- **Neutrinos never count**, in any channel.
- **Photons do not count** by default (`photon_conversion_prob = 0`): the γ-count channels of Stream 2 stay in the layout and are written as zero, and photons are excluded from Σedep, σxy, σt, the asymmetry, the edep ratio and the total secondary count.
- Neutral hadrons (n, K⁰, …) do not count.
- The same rule applies to both engines' files, so Geant4 and fast-engine tensors are comparable channel by channel.

Implemented in `vega4d.features.voxelize.detected_secondaries` (2026-12-15). Config: `features.secondary_ekin_min_mev` (default 1.0; 0.5 and 2.0 are the systematics scan) and `features.photon_conversion_prob` (default 0; when > 0 a photon above the threshold counts with that probability, drawn from a hash of event, track and plane so the choice is reproducible). Both are CLI options of `vega4d-featurize` and are written to the dataset attrs; the QC dict of each window records how many rows were dropped as neutrino, photon, neutral or below threshold.

## 9. Dataset (HDF5, one file per trajectory)

`traj_{id}.h5`, **layout 2** (2026-12-15; attr `h5_layout_version = 2`; layout 1 files have no such attr and none of the metadata below). T = states of the trajectory that have hits, in time order; a file may hold a subset of the 12 states (`state/step_index` says which). W = windows per state.

Tensors and labels:
- `features_s1 [T,W,9,20,20,20]`, `features_s2 [T,W,40,20,20,20]` (float32, gzip).
- `labels [T,20,20,20]`, `change [T,20,20,20]` (= `change_from_prev` of §4, relative to the previous state of the full trajectory), `frac [T,20,20,20]`.
- Extended ground truth of §4a, each `[T,20,20,20]`, present when attr `has_gtx` is true: `change_since_t0`, `change_geometric`, `change_chemical`, `rust_frac`, `steel_loss_frac`, `dvol_frac`, `scat_density_per_cm`, `d_scat_density_per_cm`, `zeff`, `d_zeff`. "t0" is always state 0 of the trajectory, whether or not state 0 is in the file.

Per window, group `window/`, each `[T,W]`:
- `n_primaries` (thrown), `n_six_plane` (events with a primary hit on all six planes), `n_accepted` (of those, PoCA inside the block; equals the sum of Stream 1 channel 8), `n_secondary_detected` (rows passing the §8 rule), `n_absorbed` (primaries stopped, −1 if the engine did not report it), `seed` (as the sidecar gives it: the fast engine writes the campaign seed and seeds each window's stream from (seed, crc32(scene_id), window); the Geant4 runner writes the per-window seed itself), `livetime_days` (the sidecar's `equivalent_livetime_days`), `wall_seconds` (NaN if not reported), `nuisance_json` (JSON object of the nuisance parameters applied to the window; `{}` = none).

Per state, group `state/`, each `[T]`: `t_days`, `step_index`, `scene_id`, `livetime_days` (sum over the state's windows).

Per trajectory, attrs:
- identity: `schema_version`, `h5_layout_version`, `trajectory_id`, `degradation_kind`, `trajectory_seed`, `scene_ids` (JSON), `exposure_class` (when the manifest has it);
- kinetics: `kinetics` (JSON: `icorr_uA_cm2`, `L_max_mm`, `D_m2_s`, `t_init_days`, …, kind-dependent), `world_material`, `onset_days` (JSON), `onset_steps` (JSON), `t_onset_days` (NaN = none), `onset_step` (−1 = none) as in §4a;
- run: `engine`, `generator`, `flux_window_per_cm2_min`, `thrown_per_day`, `site_normalisation`, and for Geant4 `geant4_version`, `physics_list`, `em_constructor`, `physics_constructors`, `production_cut_mm`, `threads`. Every window of a file must agree on these; a mix is refused;
- detector response: `secondary_ekin_min_mev`, `photon_conversion_prob` (§8);
- time grid (§9a): `frame_interval_days`, `burn_in_step` (0), `has_burn_in`;
- bookkeeping: `seeds` (JSON), `qc` (JSON, per window), `config` (JSON snapshot of the campaign config).

`vega4d.features.dataset.read_trajectory_h5(path)` returns all of the metadata as plain Python.

### 9a. Time grid, burn-in and detection delay (decision of 2026-12-15; `vega4d.timegrid`)

- The grid stays at **12 states over 3,650 days, one every 331.8 days** (`frame_interval_days`). No finer cadence is generated now.
- **Burn-in = all windows of state 0.** It is the per-structure calibration set: the only data of a structure known to predate any change. A detector or guarantee layer calibrates a structure on these windows (and on other, stable structures), never on a later state. `timegrid.burn_in_windows(features, step_index)` returns them; a file without state 0 (`has_burn_in` false) cannot be calibrated on its own.
- **Detection delay** is reported in days of structure time from the kinetics onset `t_onset_days` (§4a) to the time of the first alarming state, and it is **quantised to one frame (331.8 days)**: an alarm can only be raised at a state, so the delay is never shorter than the gap from the onset to the next state (the "grid floor", between 0 and 331.8 days) and detectors differ by whole frames. Wherever a delay is printed this is said: `timegrid.format_delay` is the only formatter. An alarm before the onset, or on a structure with no onset, is a false alarm, not a negative delay.
- Days of structure time (`state/t_days`) are not days of muon exposure (`window/livetime_days`); the exposure per state is `state/livetime_days`.

## 10. CLIs (entry points in pyproject)

- `vega4d-genscenes --config configs/campaign_demo.yaml --out data/scenes/`
- `vega4d-simulate --engine fastsim --scenes data/scenes --out data/hits [--windows K --muons N]`
- `vega4d-featurize --scenes data/scenes --hits data/hits --out data/datasets [--labels DIR] [--secondary-ekin-min-mev 1.0] [--photon-conversion-prob 0]`
- Geant4 binary: `vega4d_sim --scene scene.json --out hits.csv.gz --nmuons N --seed S [--generator gaisser_plane]`

## 10a. Campaign runner (`vega4d.campaign`, entered through `vega4d-simulate`)
`vega4d-simulate --engine geant4|fastsim --campaign YAML --jobs N --features-only --keep-hits F --resume`
(or `--scenes DIR [--manifest M] --out ROOT --windows W --muons N` for a single block). `--dry-run`
prints the plan and the disk estimate; `--probe [S]` runs the first N windows for S seconds (default
600), prints muons/s and the ETA per block and saves nothing; `--assemble-only` rebuilds the h5 files.
- **Campaign YAML**: `campaign.seed`, `engine`, `geant4 {binary, physics, cut_mm, em_option}`,
  `features {secondary_ekin_min_mev, photon_conversion_prob}`, `output {root, keep_hits}`,
  `paths {scenes, labels}`, `blocks:` in priority order. A block has `name`, `windows`,
  `muons_per_window`, and either `scenes: [ids]` (+ `scenes_dir`) or `trajectories: [ids]` with
  `states: all | [ints | onset]` or `states_from: <block>`; optional `order: state_major`
  (default; state by state across the trajectories) with `last: [ids]`, `keep_hits`, `geant4`
  overrides, `relative_speed` (ETA only).
- **Window identity** = (physics tag, scene_id, window); tag = `g4_cut{c}_em{o}` or `fastsim`. Blocks
  that ask for the same window share one simulation.
- **Targeted generator** (2026-12-18): `generator.type: gaisser_targeted` (or a block's
  `geant4: {generator: ...}`) passes `--generator` to the Geant4 binary; `muons_per_window` then
  counts candidates drawn, the tag gets the suffix `_tgt` (`_tgtopen`), and the h5 carries
  `window/n_candidates` beside `window/n_primaries` (tracked) and the attr `generation_area_cm2`.
  The fast engine refuses a targeted generator.
- **Seeds**: Geant4 window seed = `SeedSequence([campaign_seed, crc32(scene_id), window])`, first
  word, 31 bits. The scene id carries trajectory and state. The fast engine keeps its own stream
  `default_rng([campaign_seed, crc32(scene_id), window])` (windows over 250,000 primaries: one
  stream per 250,000-primary batch, `[..., window, batch]`).
- **Outputs** under `output.root`: `features/{tag}/feat_{scene}_w{k:03d}.npz` (`s1 [9,20,20,20]`,
  `s2 [40,20,20,20]`, `record` = sidecar + QC as JSON) and `.done` marker (written last; holds
  n_primaries, seed, sha256 of the feature file); `hits_qc/{tag}/hits_{scene}_w{k}.csv.gz` + sidecar
  with `qc_fraction` (all rows of a hash-selected fraction of events; `keep_hits: 1.0` keeps the
  engine's file byte for byte); `logs/{tag}/`; `progress.jsonl`; `plan.json`;
  `datasets/{block}/traj_*.h5` (layout 2, §9), written when a block completes.
- **Labels are never in a feature file.** They are read from `*_gt.npz` / `*_gtx.npz` at assembly.
- **Identity guarantee**: the tensors equal `vega4d-featurize` on the same hits bit for bit
  (tested on the fast engine and on the Geant4 binary).
- **Stop/resume**: SIGINT/SIGTERM ends running windows, removes their temporary files, exit 130;
  `--resume` skips windows whose marker matches (n_primaries, seed). A failed window stops the
  run (exit 1). The run is refused (exit 3) if free disk < 2 x the estimate.
- **h5 additions (layout 2)**: `agg/features_s1 [T,L,9,...]`, `agg/features_s2 [T,L,40,...]`,
  `agg/n_windows [L]` = 1, 2, 4, ..., W, `agg/livetime_days [T,L]`: the first k windows of a state
  pooled (count-weighted means, summed counts), for W up to 64.

## 10b. Guarantee layer and baselines (`vega4d.guarantee`)
- **Film**: one structure, `x[T, W, voxels]` (per-voxel feature mean per window) and `n[T, W, voxels]`
  (event counts, Stream 1 channel 8); `film_from_h5(path, channel)`.
- **Burn-in** = all windows of state 0 (§9a): per-voxel baseline and noise scale. State 0 is never
  scored and no detector can alarm there. `burn_in_z(film, sign)` gives `z[T-1, voxels]`, frame
  (windows pooled) minus burn-in in standard errors; `sign` +1 / −1 / 0 (two-sided |z|).
- **Structure statistic**: `structure_path(score)` = max over voxels of the running maximum of the
  score. Calibration set = structures that never change, scored the same way.
- **`ConformalHorizon(alpha, delta=None)`**: threshold = the ⌈(n+1)(1−α)⌉-th smallest calibration
  horizon maximum (∞ if n < 1/α − 1). P(any alarm over the horizon | stable) ≤ α, distribution-free,
  marginal over the calibration draw; `delta` gives the training-conditional rank. A film longer than
  the calibration horizon is refused.
- **`ConformalEProcess(alpha, g, weights)`**: conformal e-value per state on the per-state maximum,
  accumulated with weights summing to ≤ 1 (`open`: 6/π²t²; `horizon`: 1/H); alarm when the process
  reaches 1/α; P(ever a false alarm) ≤ α under any dependence between states. `e_map` = per-voxel
  accumulated e-values, each ≤ the structure process.
- **Baselines**: `frame_pair_ztest` (Bonferroni over voxels × frames, `theory.bound.z_alpha`);
  `cusum_test` / `glr_test` (per voxel, Bonferroni over voxels, union bound over segments with the
  shared-burn-in correlation ρ = N_t/(N_t+N_0)); `scan_score` (cubes of 1–3 voxels) calibrated by
  `ConformalHorizon`, i.e. exactly like the guarantee layer's own score.
- One α convention everywhere: horizon-wise, per structure, default 0.05.

## 10c. Nuisance data (`vega4d.nuisance`, `scripts/fetch_gmdn.py`, `scripts/paddle_*.py`)
- **GMDN** (`scripts/fetch_gmdn.py --station Nagoya --years ... --block configs/nuisance_gmdn.yaml
  [--into campaign.yaml]`): downloads the uncorrected hourly files listed on the Shinshu archive
  page into `data_ext/gmdn/` (kept as served, header included), fits
  `ln R = a_file + β(P−P0) + annual + diurnal + semidiurnal + residual` and writes the campaign
  YAML block `nuisance: {source, citation, model, barometric_coeff_pct_per_hpa (+ se),
  pressure {p0_hpa, sd_hpa, annual/diurnal/semidiurnal_amp_hpa}, rate {seasonal/diurnal/
  semidiurnal_amp_pct, residual_sd_pct_hourly, poisson_sd_pct_hourly, residual_sd_pct_daily,
  residual_ar1_daily}, forbush {drop_pct, per_year}}`. Inside a campaign YAML the block sits
  between marker comments and is replaced in place. Citation: GMDN collaboration,
  http://hdl.handle.net/10091/0002001448.
  Added 2026-12-15: `seasonal {period_days, amp_pct, max_day_of_year}`; `drift` = AR(1) on the
  daily mean of the residual `{phi_daily, stationary_sd_pct, stationary_var_pct2,
  innovation_sd_pct, correlation_time_days, acf_daily, split {defined, phi_daily, drift_sd_pct,
  white_sd_pct_daily}}`; `barometric_coeff_se_robust_pct_per_hpa` (sandwich error, hours
  clustered in 30-day blocks; the plain error assumes independent hours and is too small).
- **Temperature term** (`scripts/fetch_ncep_temperature.py`, `vega4d.nuisance.temperature`):
  NCEP-NCAR Reanalysis 1 profiles (17 levels, 6-hourly, the 2 x 2 grid cell around the station,
  OPeNDAP ASCII from NOAA PSL, kept as served in `data_ext/ncep/`) -> mass-weighted mean
  temperature `T_eff` -> `data_ext/ncep/teff_<station>.csv`. `fetch_gmdn.py --temperature <csv>
  [--no-annual]` adds `α (T_eff − T0)` to the fit and a `temperature {quantity, source,
  coeff_pct_per_k, coeff_se_pct_per_k, coeff_se_robust_pct_per_k, t0_k, sd_k,
  corr_with_barometric_coeff}` section to the block (`configs/nuisance_gmdn_temperature.yaml`).
- **`exposure_class`** per trajectory (campaign manifest, labels manifest, h5 attr): EN 206 label
  from the surface chloride content the trajectory was generated with, `vega4d.scenes.degradation.
  exposure_class`: Cs < 1.0 % → XD1, < 1.5 % → XD2, else XD3 (XS family for `source="marine"`);
  `no_chloride` when the trajectory has no chloride load. **The boundaries are placeholders** until
  the civil co-author sets them.
- **Paddle counter log** (`scripts/paddle_logger.py`): CSV, one row per interval,
  `t_start_utc,t_end_utc,live_s,n_a,n_b,n_coinc,pressure_hpa,temperature_c,humidity_pct,note`;
  input lines `C n_a n_b n_coinc` (cumulative) and `S pressure_hPa temp_C [rh]`.
  `scripts/paddle_analyze.py`: Poisson fit of the burn-in rate on pressure and temperature, then
  a sequential test for the pre-registered fractional drop (mixture likelihood-ratio process,
  alarm at 1/α).

## 11. Quality bar

No stubs, no TODO-as-implementation. Docstrings with physics citations where applicable. Python ≥ 3.10; deps: numpy, scipy, h5py, pyyaml, pandas (+pytest). C++17; Geant4 11.x API confined to `sim/`; scene parsing must live in a Geant4-free translation unit testable with plain g++. Determinism: same seed ⇒ same outputs (within float tolerance).
