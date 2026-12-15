# Vega-4D pipeline: end to end

Authoritative formats live in `CONTRACTS.md` (schema_version 0.1.0); this page
is the operational map. Units mm/MeV/ns/days; z is up; the concrete block is
the 1 m³ cube centered at the origin.

## Flow

```
configs/campaign_demo.yaml
        │
        │  vega4d-genscenes --config … --out data/scenes
        ▼
data/scenes/
  campaign_manifest.json                     (scene_id + scene path per entry)
  {scene_id}.json                            (scene: world, rebar, defects — §3)
  {scene_id}_gt.npz                          (labels/change/frac 20³ — §4)
        │
        │  EITHER  vega4d-simulate --engine fastsim --scenes data/scenes --out data/hits
        │          (pure-Python Highland MCS + parameterized secondaries; seconds)
        │  OR      vega4d_sim --scene S.json --out H.csv.gz --nmuons N --seed S
        │          (Geant4 11.3.2; via docker/entrypoint.sh locally or AWS Batch,
        │           one run per window — docs/AWS.md)
        ▼
data/hits/
  hits_{scene_id}_w{window:03d}.csv.gz       (per-plane crossings — §6)
  hits_{scene_id}_w{window:03d}.meta.json    (n_primaries, seed, engine,
                                              generator, equivalent_livetime_days)
        │
        │  vega4d-featurize --scenes data/scenes --hits data/hits --out data/datasets
        │  (PoCA per event → voxel accumulation → 9-ch scattering + 40-ch shower)
        ▼
data/datasets/
  traj_{id}.h5                               (features_s1 [T,W,9,20,20,20],
                                              features_s2 [T,W,40,20,20,20],
                                              labels/change/frac [T,20,20,20] — §9)
  norm_stats.json                            (train-split normalization — §8)
```

Both engines emit byte-compatible hits files, so the featurizer and everything
downstream is engine-agnostic. Same seed ⇒ same outputs (CONTRACTS.md §11).

## File naming (contract summary)

| artifact | pattern | producer |
|---|---|---|
| scene | `{scene_id}.json`, `scene_id = traj_{NNNN}_t{SS}` | `vega4d.scenes` |
| ground truth | `{scene_id}_gt.npz` | `vega4d.scenes` |
| manifest | `campaign_manifest.json` | `vega4d.scenes` |
| hits | `hits_{scene_id}_w{window:03d}.csv.gz` | either engine |
| hits sidecar | `hits_{scene_id}_w{window:03d}.meta.json` | either engine |
| dataset | `traj_{id}.h5` (one per trajectory) | `vega4d.features` |
| norm stats | `norm_stats.json` | `vega4d.features` |

Indices: a trajectory has `T` time steps (default 12 over 3,650 days, §7);
each step has `K` windows (`windows.per_step`); each window is an independent
engine run of `N` primaries (`windows.muons_per_window`) with seed
`base_seed + window` (or the AWS task seed).

## How windows map to livetime

A **window** is a slice of detector exposure: `N` primary muons thrown from
the 2.4 × 2.4 m source plane at z = +2.5 m. Its equivalent wall-clock exposure
is computed by `src/vega4d/physics/flux.py` (the single authority) and
recorded in each sidecar as `equivalent_livetime_days`, next to the two
numbers it is built from:

```
equivalent_livetime_days = n_primaries / thrown_per_day
thrown_per_day = flux_window_per_cm2_min × A_plane × site_normalisation × 1440
```

- `flux_window_per_cm2_min = 0.7683`: the generated spectrum (Gaisser 1990 with
  the Guan et al. 2015 low-energy modification, CONTRACTS.md §5) integrated
  over the generated window (θ ≤ 70°, E ∈ [0.2, 500] GeV) through a horizontal
  surface. Until 2026-12-15 the round number 1 muon·cm⁻²·min⁻¹ was used
  here, which understated every livetime by 23 %.
- `A_plane = (2 × 1200 mm)² = 5.76 × 10⁴ cm²` ⇒ **6.37 × 10⁷** muons/day
  through the generation plane (was quoted as 8.3 × 10⁷).
- `site_normalisation = 1.0`: true flux at a site over this parameterisation;
  a systematic, measured by a baseline counting rate, kept separate.

So 20,000 primaries correspond to **27 s** of real exposure per window —
demo-scale statistics. Interpretation for change detection ("films"): the `K`
windows of step `t` are `K` consecutive equal exposure slices taken while the
structure is frozen in state `t`; the `[T, W]` axes of `traj_{id}.h5` are the
film. Muon count per window, not livetime, is the knob campaigns set
(`windows.muons_per_window`), and cost scales linearly in it (`docs/AWS.md`).

## Choosing an engine

| | `fastsim` | `geant4` (`vega4d_sim`) |
|---|---|---|
| physics | Highland/Gaussian MCS, parameterized secondaries | full EM + hadronic transport |
| speed | seconds/scene on a laptop | ~min/window/vCPU (muon-count dependent) |
| use for | pipeline dev, closure tests, theory-bound validation | paper results |
| runs | anywhere (`pip install -e .`) | Docker image / AWS Batch |

Quick demo of the whole chain: `scripts/run_demo.sh`.
