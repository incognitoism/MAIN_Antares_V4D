# Antares — architecture conformance audit

Read-only audit, 2026-12-15. All paths are relative to `vega4d/`. Nothing was edited; the only new paths are `audit_probes/` and this file. Nothing under `data_full/` was read, no AWS or Docker command was run, and no simulation ran longer than a few seconds.

## 0. Orientation and headline

| Check | Result |
|---|---|
| HEAD / branch | `0e2331b` on `master`; one commit in history; 18 modified and 18 untracked paths in the working tree |
| September / October patches | **Absent.** `scripts/slice_manifest.py`, `scripts/make_calibration_scenes.py`, `scripts/validate_scenes.sh`, `docs/ANTARES_EXECUTION_PLAN.md` and `AWS_LAUNCH_RUNBOOK.md` do not exist |
| `pytest -q` | **111 passed** (the brief expected about 122) |
| Paper source | Not in the tree (no `main.tex`, no `docs/paper/`) |
| Execution plan | Not in the tree; the only plan is `docs/RESEARCH_PLAN.md`, so WP2.4, WP2.5, WP3 and WP4 could not be read |
| Pilot / bulk / gold configs | Absent; `configs/` holds only `campaign_demo.yaml`, `campaign_full.yaml`, `degradation.yaml` |
| PyTorch | Not installed in `.venv`; no file in the tree imports it |

**The architecture the brief asks about does not exist in this tree.** There is no dataset loader, no Antares-Net, no temporal module, no change head, no guarantee layer, no baseline, no evaluation or figure harness, no split code, no `norm_stats.json` writer and no nuisance model. What exists is the Vega-4D data generator (scenes, fast engine, Geant4 app, featurizer) and the two-epoch part of the theory. So 24 of the 37 invariants are NOT IMPLEMENTED, and the S1 leakage, causality, monotonicity and guarantee classes have nothing to probe.

The audit depth therefore went into what the missing layers will be built on. That is where the findings are: the stored labels, the stable-structure set, the exposure metadata and the bound each do something the paper does not say.

Where the brief and the repository disagree on repository facts, the repository is reported:

| Brief says | Repository has | Evidence |
|---|---|---|
| Features are `[K, 49, 20, 20, 20]` per scene | Two datasets per trajectory: `features_s1 [T, W, 9, 20,20,20]` and `features_s2 [T, W, 40, 20,20,20]`; no 49-channel tensor is ever formed | `src/vega4d/features/dataset.py:255-256`, `:282-289` |
| Labels include a current-state mask and change labels | `labels` (8-class map), `change` (= `change_from_prev`), `frac` | `src/vega4d/features/dataset.py:214-216`, `:290-292` |
| `campaign_full.yaml` (20,000 per window) is superseded | It is the only full-campaign config in the tree and still says 20,000 | `configs/campaign_full.yaml:15-16` |
| Nuisances are applied at hit level in the featurizer | The featurizer applies none | `src/vega4d/features/voxelize.py:143-228` |
| Exposure bookkeeping survives into the h5 | It does not | `src/vega4d/features/dataset.py:271-273`, `:293-299` |

## A. Component map

| Component | File(s) | Status | What it actually does |
|---|---|---|---|
| Kinetics | `src/vega4d/scenes/degradation.py` | implemented | Scalar chloride, Faraday, rust-volume, logistic and moisture-front laws |
| Trajectory sampler | `src/vega4d/scenes/trajectories.py` | implemented | One RNG per trajectory; six kind builders; 12 states on a uniform grid over `t_span_days` |
| Voxel ground truth | `src/vega4d/scenes/geometry.py:240-292` | implemented | 4³ sub-points per voxel, presence threshold 0.05, priority-ordered class label, `frac_degraded` |
| Change label | `src/vega4d/scenes/trajectories.py:449-460` | implemented | `labels != previous step's labels`; zeros at step 0; no cumulative label |
| Scene CLI / manifest | `src/vega4d/scenes/cli.py`, `scripts/genscenes_chunked.py` | implemented | Kinds assigned by cycling the list; nested manifest with config snapshot |
| Fast engine | `src/vega4d/fastsim/{engine,transport,cli}.py` | implemented | Gaisser–Guan sampling, Highland stepping, per-window hits and sidecar |
| Fast-engine secondaries | `src/vega4d/fastsim/secondaries.py` | placeholder by its own docstring | Parameterised yield; reaches lower planes only |
| Geant4 app | `sim/` | implemented, never built | Not audited beyond the sidecar fields (`sim/src/RunAction.cc:126-130`) |
| Flux / livetime | `src/vega4d/physics/flux.py:174-186` | implemented | `n_primaries / (area × 1 cm⁻² min⁻¹)`; no acceptance factor |
| Featurizer | `src/vega4d/features/{tracks,poca,voxelize}.py` | implemented | Six-plane events only; PoCA voxel; per-voxel means; Stream 1 (9) and Stream 2 (40) |
| Dataset assembly | `src/vega4d/features/dataset.py` | implemented | One h5 per trajectory; drops exposure, `t_days` and kind |
| Nuisance model | — | absent | No flux modulation, efficiency, drift or alignment jitter anywhere |
| Splits, OOD, `norm_stats.json` | — | absent | Documented at `CONTRACTS.md:102`, `docs/PIPELINE.md:37`; no code |
| Stream 3 (absorption) | — | absent | Events missing planes are dropped (`src/vega4d/features/tracks.py:83-84`) |
| Loader, augmentation | — | absent | |
| Antares-Net (encoder, temporal module, heads) | — | absent | |
| Guarantee layer | — | absent | |
| Baselines (z-test, CUSUM, GLR, scan, SA-DSVN + subtraction) | — | absent | |
| Theory, two-epoch | `src/vega4d/theory/bound.py` | implemented | CRLB, two-epoch threshold, per-window delay; per-voxel `z_α = 3` |
| Theory, sequential | — | absent | No rate bound, no T-scaling, no efficiency-drift floor |
| Theory closure | `src/vega4d/theory/validate.py` | implemented | Mono 4 GeV column closure against the fast engine |
| Evaluation, figures, harness, datasheet | — | absent | |
| GMDN adaptor | — | absent | |
| AWS / Docker | `aws/`, `docker/`, `scripts/aws_*.sh` | implemented | Out of scope; not run |

## B. Invariant table

| # | Invariant | Verdict | Evidence | Note |
|---|---|---|---|---|
| I-1 | Tensor contract | NOT IMPLEMENTED (loader); writer side recorded | `dataset.py:255-259`, `:281-299`; `voxelize.py:49-50`, `:98-100`, `:136-139`, `:209-223` | Writer: `[T,W,9,…]` + `[T,W,40,…]` float32, `labels`/`change` uint8 `[T,…]`, `frac` float32. Steps sorted by `step_index` (`dataset.py:196`), windows by filename index (`dataset.py:188-192`). Voxel order `[i,j,k]=[x,y,z]` agrees between features and labels (probe P3). No 49-channel concatenation exists, so no stream-split slice exists to check |
| I-2 | Pilot-shaped data loads | NOT IMPLEMENTED | — | No loader; no pilot config in `configs/` |
| I-3 | Exposure as physical time | **VIOLATED** | `engine.py:165-178` writes it; `dataset.py:271-273` keeps only `seed` and `engine` | `n_primaries`, `equivalent_livetime_days`, `stats`, `t_days` and `degradation_kind` are all absent from the h5 (probe P3). Six-plane crossings survive only inside the `qc` JSON attribute as `n_fitted` |
| I-4 | Within-step aggregation | NOT IMPLEMENTED | `voxelize.py:70-78`, `:222` | The h5 stores per-voxel means plus the count channel, so count-weighted means are recoverable; second moments are not stored, so variances are not |
| I-5 | Cumulative change targets relative to own t0 | **VIOLATED at the label source**; training side NOT IMPLEMENTED | `trajectories.py:458`; `dataset.py:215`; `CONTRACTS.md:64` | Only per-step `change_from_prev` exists. It differs from the cumulative label in 10,074 (voxel, t) cells over 8 delamination trajectories and 124,000 over 8 moisture trajectories (probe P1). No process is non-monotone at label level: `labels != labels[0]` is monotone in 300/300 checked cases across kinds |
| I-6 | Two heads, two targets | NOT IMPLEMENTED | `docs/RESEARCH_PLAN.md:35` | The plan names two heads; no code |
| I-7 | Stable trajectories present and representative | **VIOLATED** | `trajectories.py:386-405`; `trajectories.py:234-239`; `cli.py:90` | 24 of 50 `honeycomb_static` trajectories change (up to 1,200 voxels) through secondary moisture. All 50 `healthy` trajectories are the identical pristine geometry. No cage, misalignment or nuisance variation exists for any kind. Per-split counts: no splits |
| I-8 | Splits by trajectory; OOD as exclusion | NOT IMPLEMENTED | `trajectories.py:260`, `:297`, `:337`; `model.py:108` | No split code. The OOD keys are not machine-readable: `icorr` lives only in the free-text `notes`; delamination `L_max` is not recorded at all; no trajectory ever has `world.material = CONCRETE_WET` |
| I-9 | Train-only, causal normalisation | NOT IMPLEMENTED | `CONTRACTS.md:102`; `docs/PIPELINE.md:37`, `:53`; `scripts/run_demo.sh:61` | Documented in three places, produced nowhere; the demo script skips it silently |
| I-10 | Augmentation | NOT IMPLEMENTED | — | No augmentation code, so no ablation switch |
| I-11 | No shortcut inputs | NOT IMPLEMENTED (model); data side flagged | `voxelize.py:222` | Stream 1 channel 8 is the raw event count per voxel, so absolute flux level is readable from the inputs as written |
| I-12 | SA-DSVN encoder shared across time | NOT IMPLEMENTED | — | Not imported, not re-implemented |
| I-13 | Causal temporal module | NOT IMPLEMENTED | — | |
| I-14 | Monotone change score | NOT IMPLEMENTED | — | |
| I-15 | Baseline mechanism | NOT IMPLEMENTED | — | |
| I-16 | Loss matches deliverable | NOT IMPLEMENTED | — | |
| I-17 | Nothing undocumented at inference | NOT IMPLEMENTED | — | |
| I-18 | Two calibration sources; burn-in from `t_days` | NOT IMPLEMENTED; data constraint flagged | `trajectories.py:153-158` | States are 331.8 days apart, so a 183-day burn-in contains state 0 only. `t_days` is not in the h5 |
| I-19 | Calibration disjoint from training | NOT IMPLEMENTED | — | |
| I-20 | Burn-in never alarms | NOT IMPLEMENTED | — | |
| I-21 | Horizon-wise, family-wise guarantee | NOT IMPLEMENTED | `docs/RESEARCH_PLAN.md:39` | The plan describes conformal control of "false-flag rates" on voxel sets, which is not the horizon-wise FWER statement |
| I-22 | One α convention | **VIOLATED in what exists** | `bound.py:58`; `docs/RESEARCH_PLAN.md:35`, `:39`; `docs/THEORY.md:37` | Three conventions are present: per-voxel-pair `z_α = 3` (code), "1 false alarm per structure-year" (plan), "false-flag rates" (plan). None is the 5% horizon-wise FWER |
| I-23 | Alarm, delay, power, FAR defined once | NOT IMPLEMENTED | — | Onset as "first non-empty change mask" is undefined for 50/50 corrosion and 8/50 crack trajectories (probes P1, P2) |
| I-24 | Frame-pair z-test | NOT IMPLEMENTED | `voxelize.py:209-220` | Stream 1 has no θ² channel and no second moment; the mean of signed θx is zero by symmetry. Only mean `theta_total` carries the scattering width |
| I-25 | CUSUM / GLR, Bonferroni and BH | NOT IMPLEMENTED | — | |
| I-26 | Spatial scan | NOT IMPLEMENTED | — | |
| I-27 | SA-DSVN + subtraction | NOT IMPLEMENTED | — | |
| I-28 | Fisher information per crossing | HOLDS for the stated model; κ absent | `bound.py:80-90`; `validate.py:102` | Monte Carlo ratio σ_MC / CRLB = 1.005 (probe P4). No κ parameter; the closure runs mono 4 GeV only |
| I-29 | Two-epoch bound in crossings, same α and multiplicity | **VIOLATED** | `bound.py:93-106`, `:122-135`, `:58` | N comes from `flux × voxel area × 0.09` = 3,240 per column per day, 6.28× below the measured-acceptance figure. `z_α = 3` per voxel pair, no multiplicity term |
| I-30 | Cancellation of a static variance term | **VIOLATED as a sensitivity statement** | `bound.py:32-36`; `docs/THEORY.md:19-23` | No static term appears in any evaluated expression. Monte Carlo: the mean difference is unbiased, but with s = k²Λ the noise doubles and the false-alarm rate at the code's threshold rises from 0.0015 to 0.063 (probe P4) |
| I-31 | Sequential extension | NOT IMPLEMENTED | `bound.py:188-212` | No rate bound, no T³ term, no σ_eff. `detection_delay_days` is a two-epoch comparison, so its threshold falls as window^(−1/2) only. `tests/test_theory.py` exists and asserts none of the T-scaling |
| I-32 | Units and constants | **VIOLATED** (duplicates disagree with measurement) | see finding S2-3 | Days are consistent with `flux.py`; the acceptance constant and the full-campaign window size are not |
| I-33 | Thresholds from the guarantee layer | NOT IMPLEMENTED | — | |
| I-34 | Nuisance tests | NOT IMPLEMENTED | — | No nuisance exists to test |
| I-35 | GMDN real-null | NOT IMPLEMENTED | — | No adaptor, no data reference |
| I-36 | Showers-vs-scattering gated | HOLDS by absence; data side flagged | `secondaries.py:3-9`, `:28-30`; `dataset.py:295` | No code computes an onset. But `features_s2` is written from the placeholder with no runtime warning; the only marker is `attrs["engine"]`. Upper-plane channels 0–17 are identically zero (probe P3) |
| I-37 | Harness | NOT IMPLEMENTED | — | |

## C. Findings by severity

Every S1 item below is latent: nothing consumes these yet. Each would invalidate a headline claim the moment the missing layers are built on the generator as it stands.

### S1 — would invalidate a headline claim or figure

**S1-1. The only stored change label is per-step, not cumulative.**
- Paper / plan: the change score is evidence of change since the structure's own baseline and never decreases.
- Code: `change = (labels != prev_labels)` at `src/vega4d/scenes/trajectories.py:458`, stored as h5 `change` at `src/vega4d/features/dataset.py:215`, `:291`. No cumulative label is written anywhere.
- Affects: the change head's target, and through it power, delay and the money figure. A monotone score trained on this label is asked to rise and then fall back to zero at every voxel that changed once.
- Evidence: probe P1 — 10,074 disagreeing cells over 8 delamination trajectories.
- Fix: F1.

**S1-2. `honeycomb_static` is not a stable structure in about half of the cases.**
- Paper: stable structures for the null are `healthy` and `honeycomb_static`.
- Code: `secondary_moisture_prob: 0.5` adds an advancing wet front to the static honeycomb (`src/vega4d/scenes/trajectories.py:386-405`; `configs/degradation.yaml:74`).
- Affects: calibration of the guarantee layer and every FAR number. Half of the intended null set contains real change of up to 1,200 voxels, starting at state 1.
- Evidence: probe P1 — 24/50 with a non-empty change mask.
- Fix: F2.

**S1-3. Corrosion trajectories carry no voxel-level truth at all.**
- Paper: the showers-versus-scattering onset question is asked on corrosion trajectories; onset is the first state whose change mask is non-empty.
- Code: bars sit on voxel corners, so each voxel holds a quarter of a bar. At the worst case the generator can produce (10 µA/cm², 10 years, r_v = 4) the rust annulus is 3.2% of a voxel, below the 5% presence threshold (`src/vega4d/scenes/geometry.py:237`). At the default 4³ lattice the annulus contains no sub-point at all (`geometry.py:216-229`), so `frac_degraded` is also exactly zero.
- Affects: the corrosion onset result, power on corrosion in the money figure, and FAR. Corrosion trajectories are indistinguishable from `healthy` in `labels`, `change` and `frac`; a scorer keyed on change masks would count them as stable and count any true detection on them as a false alarm.
- Evidence: probes P1 and P2 — 0/50 corrosion trajectories ever labelled; zero changed voxels with all 49 bars corroded.
- The same mechanism leaves 8/50 crack trajectories with no label.
- Fix: F3.

**S1-4. The bound's false-alarm level is per voxel pair, not family-wise.**
- Paper: 5% family-wise over 8,000 voxels × frames; the bound is the line in the money figure.
- Code: `Z_ALPHA_DEFAULT = 3.0` (`src/vega4d/theory/bound.py:58`), used unchanged in `min_detectable_dlambda` and `detection_delay_days`; `detection_delay_days` tests `abs()` against a one-sided threshold (`bound.py:209`).
- Affects: the bound line and every headline number in `docs/THEORY.md:37-46`. At z = 3 a stable structure expects about 119 false alarms over 8,000 voxels × 11 frames. The 5% family-wise level needs z ≈ 4.87, which raises the threshold by a factor of 1.44.
- Evidence: probe P4.
- Fix: F4.

**S1-5. The cancellation statement holds for the mean, not for the sensitivity.**
- Paper: everything static cancels exactly; a formal cancellation statement.
- Code: the argument exists only in a docstring (`bound.py:32-36`). No evaluated expression contains a static term, and the default overburden is a pure-concrete column (`bound.py:102-103`), with no rebar.
- Affects: the cancellation claim and the bound line. A static variance s leaves the between-epoch mean difference unbiased but adds to the noise: the threshold scales with Λ + s/k². That term also depends on momentum, so momentum independence is lost when s ≠ 0.
- Evidence: probe P4 — with s = k²Λ, σ of the difference is 1.98× the code's value and power at the code's threshold falls from 0.89 to 0.74.
- Fix: F5.

### S2 — changes numbers materially

**S2-1. Exposure metadata is dropped between the sidecar and the h5.** `engine.py:165-178` writes `n_primaries`, `equivalent_livetime_days` and `stats`; `dataset.py:271-273` reads only `seed` and `engine`. `t_days` and `degradation_kind` are not written either (`dataset.py:293-299`). Every exposure axis, the burn-in rule and every kind-conditional metric would need to go back to the scene directory. Fix: F6.

**S2-2. The time grid does not support the monitoring claims as worded.** States are 331.8 days apart (`trajectories.py:153-158`, `configs/campaign_full.yaml:11-12`). A six-month burn-in is state 0 only; delay is quantised to about 11 months; there is no state at 12 months for Figure 1 (nearest is 331.8 days). Each window is minutes to hours of exposure, not continuous monitoring, so total exposure does not grow with calendar time the way the T³ argument assumes. Fix: F7 and question G6.

**S2-3. The crossing count behind the theory is 6.28× below the measured one, and three different acceptances are in play.**

| Quantity | Value | Source |
|---|---|---|
| Thrown per day through the source plane | 8.29 × 10⁷ | `flux.py:174-186` (probe P4) |
| Six-plane fraction of thrown, measured | 0.096–0.098 | probe P3 (`qc.n_fitted`) |
| PoCA-inside-block fraction of thrown, measured | about 0.059 | probe P3 (`qc.n_accepted`) |
| Acceptance constant in the bound | 0.09, applied to flux × voxel area | `bound.py:126`, `:192` |
| Per-column count per day, bound | 3,240 | `bound.py:122-135` |
| Per-column count per day, measured six-plane | about 20,300 | 8.3 × 10⁷ × 0.098 / 400 |

The features count PoCA-located events, so the count channel sums to the 0.059 figure, not the six-plane one. Fix: F8.

**S2-4. Stream 1 cannot support the frame-pair z-test as specified.** There is no θ² channel and no second moment (`voxelize.py:209-220`). Voxels with no events hold 0 rather than a missing value (`voxelize.py:76-77`), so a zero mean and an empty voxel are indistinguishable without reading channel 8. Fix: F9.

**S2-5. The null has no diversity.** Every `healthy` trajectory is the same pristine block at every state (`trajectories.py:234-239`); the cage is fixed for all kinds (`model.py:342-356`); there is no misalignment, efficiency or flux nuisance. The 50 healthy trajectories are 50 × 12 repeats of one geometry under different muon seeds. Fix: F10.

**S2-6. The 21-second window is still the full campaign.** `configs/campaign_full.yaml:15-16` (20,000 primaries = 20.8 s, probe P4); defaults repeated at `aws/submit_campaign.py:84` and `scripts/estimate_campaign.py:33-36`. `docs/PIPELINE.md:82` says "O(10 s)". Fix: F11.

### S3 — will bite later

| # | Finding | Evidence |
|---|---|---|
| S3-1 | A missing ground-truth file becomes all-zero labels, which reads as a healthy structure | `dataset.py:206-211` |
| S3-2 | A missing or corrupt sidecar becomes `{}`; engine becomes `"unknown"` or the last window's value | `dataset.py:220-230`, `:273` |
| S3-3 | Manifest, scene-JSON and filename fallbacks are tried in turn with no warning about which one was used | `dataset.py:162-173` |
| S3-4 | Campaign keys default silently: `n_trajectories` 1, kinds `["corrosion"]`, muons 2000, windows 1 | `scenes/cli.py:68-73`; `fastsim/cli.py:88-91` |
| S3-5 | `resolve_material_fn` swallows every exception from the fast path | `engine.py:64-74` |
| S3-6 | h5 `seeds` records the campaign seed for every window (all equal), not the actual `[seed, crc32(scene_id), window]` key | `engine.py:141`, `:167`; probe P3 |
| S3-7 | Stream 2 channel 36 is an invented filler; the contract lists 39 channels for a 40-tensor | `voxelize.py:16-19`, `:136`; `CONTRACTS.md:101` |
| S3-8 | Fast-engine secondaries never reach the upper planes, so 18 of 40 Stream 2 channels are identically zero and asymmetry is −1 whenever defined | `secondaries.py:28-30`, `:79-80`; probe P3 |
| S3-9 | A z-flip is not a symmetry of this data: muons travel down, in/out are distinct, and Stream 2 is plane-ordered. Any future flip must swap plane p ↔ 5−p and negate channel 37 | `voxelize.py:98-100`, `:137` |
| S3-10 | `detection_delay_days` passes `ell_mm` as the voxel width to `muons_per_voxel_column` | `bound.py:204` |
| S3-11 | The fast engine treats the Gaisser energy as kinetic; the Geant4 side treats it as total (recorded in an earlier audit) | `transport.py:221` |
| S3-12 | `stats.n_absorbed` is `n − n_exited` over the whole slab plane, not block absorption; it is not a Stream 3 numerator | `transport.py:556` |
| S3-13 | `docs/PIPELINE.md` puts an acceptance factor `f_acc` in the livetime formula; `flux.py` has none | `docs/PIPELINE.md:69-70`; `flux.py:185` |

### S4 — hygiene

- `jsonschema` is not installed, so scene validation is the hand-rolled structural check only (`scenes/io.py:244-247`).
- One commit; most of the audited state is uncommitted or untracked, including `docs/THEORY.md`, `src/vega4d/theory/` and `tests/test_theory.py`.
- `sim/build-tests/test_scene_and_sampler` is a built binary in the tree.
- A module-level counter in `secondaries.py:82` persists across calls in one process; track ids are re-ranked per event (`transport.py:529-538`), so outputs stay deterministic.

## D. Undocumented behaviour

1. `honeycomb_static` gets a moving moisture front with probability 0.5. The contract says "present from t=0 (casting defect), static" (`CONTRACTS.md:93`); only the code docstring mentions the option (`trajectories.py:21-22`).
2. Chloride kinetics are resampled up to 20 times until initiation falls early enough (`trajectories.py:215-228`), so the `icorr` and diffusivity distributions actually sampled are not the configured ranges.
3. The delamination kind also corrodes all seven outer bars over their full height (`trajectories.py:295-303`), with `rv` drawn from a hard-coded `[2.0, 4.0]` rather than the config (`trajectories.py:280`).
4. Kinds are assigned by position (`kinds[i % len(kinds)]`, `scenes/cli.py:90`), so kind is a deterministic function of trajectory id.
5. Events are located at a single PoCA voxel and those with a PoCA outside the block are dropped: about 39% of six-plane events (probe P3; `voxelize.py:180-186`).
6. Duplicate primary crossings keep the earliest row (`tracks.py:71-72`).
7. The livetime normalisation deliberately ignores the generator's energy and zenith cuts (`flux.py:24-28`).

## E. Missing pieces beyond section 7 of the brief

- A cumulative change label and a defined onset time per trajectory.
- Any voxel-level or parametric truth for corrosion that a scorer can use; the rust radii exist only inside each scene JSON.
- Machine-readable kinetics parameters per trajectory (`icorr`, `L_max`, onset, face), needed for the degradation-rate axis of the money figure and for the OOD split.
- A `CONCRETE_WET` world for the OOD split to hold out.
- `t_days`, kind and exposure in the h5.
- Second moments in Stream 1.
- Every model, guarantee, baseline, evaluation, GMDN and benchmark component (section A).
- The family-wise correction, the rate bound, the T-scaling and the efficiency-drift floor in the theory.

## F. Probe log

All probes run from `vega4d/` with `.venv/bin/python`. The six structural model probes (causality, monotonicity, weight sharing, guarantee, baseline null, split disjointness) were **not run: there is no code to run them against**. I did not write stand-in implementations, since passing my own code would say nothing about the repository.

**P1 — `audit_probes/probe_labels_static.py`** (I-5, I-7, I-23). Regenerates trajectories in memory with the full-campaign seed derivation; reads nothing from `data_full/`.

```
$ .venv/bin/python audit_probes/probe_labels_static.py 48
t_days grid: [0.0, 331.8, 663.6, 995.5, 1327.3, 1659.1, 1990.9, 2322.7, 2654.5, 2986.4, 3318.2, 3650.0]
== corrosion: 8      with ANY nonzero change_from_prev : 0/8
== delamination: 8   with ANY nonzero change_from_prev : 8/8   changed voxels by t11 (min/med/max): 110/206/268
                     (voxel,t) cells where change_from_prev != cumulative label: 10074   onset step: [2, 4, 3, 2, 2, 2, 3, 2]
== crack: 8          with ANY nonzero change_from_prev : 7/8   changed voxels: 0/9/62
== moisture: 8       with ANY nonzero change_from_prev : 8/8   changed voxels: 1200/2000/3200   disagree cells: 124000
== honeycomb_static: 8  with ANY nonzero change_from_prev : 3/8  defect voxels already at t0 (med): 130
    traj_0023 shape=ellipsoid secondary_moisture=True   any_change=True changed_vox=800
    traj_0029 shape=box secondary_moisture=True         any_change=True changed_vox=1200
    traj_0041 shape=box secondary_moisture=True         any_change=True changed_vox=800
== healthy: 8        with ANY nonzero change_from_prev : 0/8
cumulative (labels!=labels[0]) monotone in t: 8/8 for every kind; reverted voxels: 0 for every kind

$ .venv/bin/python audit_probes/probe_labels_static.py 300 corrosion          -> 0/50 with any change
$ .venv/bin/python audit_probes/probe_labels_static.py 300 honeycomb_static   -> 24/50 with any change, max 1200 voxels
$ .venv/bin/python audit_probes/probe_labels_static.py 300 crack              -> 42/50 with any change
```
Verdict: I-5 VIOLATED at source; I-7 VIOLATED; static honeycomb voxels themselves are correctly zero in the change label.

**P2 — `audit_probes/probe_corrosion_lattice.py`** (I-5, onset).

```
sub-point radii from a bar axis (mm): [8.84, 19.76, 26.52, 31.87]
ALL 49 bars corroded full height, icorr=10 uA/cm2, 10 yr, rv=4.0: r_steel=13.84 r_rust=17.09 mm -> voxels whose label differs from pristine: 0, max frac_degraded: 0.000
ALL 49 bars corroded full height, icorr=10 uA/cm2, 10 yr, rv=2.0: ... 0, 0.000
ALL 49 bars corroded full height, icorr=1 uA/cm2, 10 yr, rv=3.0:  ... 0, 0.000
  same worst case at --subsample 4:  label-changed voxels = 0, max frac_degraded = 0.000
  same worst case at --subsample 8:  label-changed voxels = 0, max frac_degraded = 0.031
  same worst case at --subsample 16: label-changed voxels = 0, max frac_degraded = 0.027
```
Verdict: corrosion is unlabelable under the generator's parameter ranges at any sub-sampling.

**P3 — `audit_probes/probe_loader_roundtrip.py <dir outside repo>`** (I-1, I-3, I-36). Real CLIs on 3 trajectories × 3 states × 2 windows × 4,000 primaries.

```
--- one .meta.json: {"engine": "fastsim", "equivalent_livetime_days": 4.82e-05, "generator": "gaisser_plane", "n_primaries": 4000,
     "stats": {"n_absorbed": 26, "n_exited_block_bottom": 3974, "n_hits_primary": 4108, "n_hits_secondary": 23, "n_secondaries": 8}, ...}
--- traj_0001.h5
  dataset change       uint8 (3, 20, 20, 20)
  dataset features_s1  float32 (3, 2, 9, 20, 20, 20)
  dataset features_s2  float32 (3, 2, 40, 20, 20, 20)
  dataset frac         float32 (3, 20, 20, 20)
  dataset labels       uint8 (3, 20, 20, 20)
  attrs: config, engine, qc, scene_ids, schema_version, seeds ({"traj_0001_t00_w000": 7, "traj_0001_t00_w001": 7, ...}), trajectory_id
  exposure keys present in h5 (n_primaries / equivalent_livetime_days / t_days / degradation_kind / stats): NONE
  six-plane crossings per window (qc n_fitted): [392, 381, 392, 380, 375, 417]  of 4000 thrown -> acceptance 0.097
  PoCA-inside-block events (qc n_accepted)     : [242, 221, 232, 243, 238, 264]
  windows of step 0 identical? False
  Stream-2 upper-plane channels 0..17 max|x| = 0; lower-plane 18..35 max = 112
--- traj_0002.h5 (honeycomb_static): labels classes per step [[0,1,5],[0,1,5,6],[0,1,5,6]]; change sum per step [0, 800, 400]
--- voxel-axis agreement: s1 count channel nonzero at (i,j,k) = [(0, 10, 19)]  (expected (0,10,19))
--- files in datasets/: ['traj_0001.h5', 'traj_0002.h5', 'traj_0003.h5']     (no norm_stats.json)
```
Verdict: I-3 VIOLATED; window independence HOLDS; voxel order HOLDS; six-plane acceptance agrees with the brief's 9.8%.

**P4 — `audit_probes/probe_bound_mc.py`** (I-28 to I-32).

```
flux.equivalent_livetime_days(20000, 57600 cm2) = 20.8 s
  1e+06 primaries = 0.29 h   5e+06 = 1.45 h   2e+07 = 5.79 h   8e+07 = 23.15 h
bound.muons_per_voxel_column(1 d) = 3240;  measured-acceptance figure 20335 per column per day -> ratio 6.28x
sigma_MC = 1.2299e-03   CRLB = 1.2242e-03   ratio 1.005
one-sided FA rate MC = 0.0005 (nominal 0.0013); two-sided |d|>thr = 0.0015
power at delta_lambda_min = 0.904 (nominal 0.90)
  8000 voxels x 1 pair:    expected false alarms/structure at z=3 = 10.8;  Bonferroni z for 5% FWER = 4.37 -> threshold x1.32
  8000 voxels x 11 frames: expected false alarms/structure at z=3 = 118.8; Bonferroni z for 5% FWER = 4.87 -> threshold x1.44
  s = 0 x k^2 Lambda: mean diff/dmin = 0.998  sigma_diff/code_sigma = 0.99  power = 0.894  FA = 0.0015
  s = 1 x k^2 Lambda: mean diff/dmin = 0.991  sigma_diff/code_sigma = 1.98  power = 0.735  FA = 0.0633
  s = 3 x k^2 Lambda: mean diff/dmin = 0.987  sigma_diff/code_sigma = 3.92  power = 0.630  FA = 0.2157
any rate/trend/T-scaling/sigma_eff function: NONE
  window 30 d: 3.362e-03   60 d: 2.378e-03   120 d: 1.681e-03   240 d: 1.189e-03     (slope -1/2; no -3/2 law exists)
```
Verdict: I-28 HOLDS; I-29, I-30 VIOLATED; I-31 NOT IMPLEMENTED. The one-sided false-alarm estimate (0.0005 on 4,000 replicas, standard error about 0.0006) is consistent with the nominal 0.0013.

## G. Questions for the author

1. One head or two in the paper text? The plan has two (`docs/RESEARCH_PLAN.md:35`); the paper mentions only the change score.
2. Is the guarantee 5% over the horizon, "1 false alarm per structure-year", or a false-flag rate on voxel sets? All three are written down (`docs/RESEARCH_PLAN.md:35`, `:39`).
3. Frozen or fine-tuned encoder?
4. ConvGRU or temporal transformer?
5. Should the stored label become cumulative `change` since t0, with `change_from_prev` kept alongside?
6. Is a structure observed continuously, or sampled for a short window at 12 states 332 days apart? The T³ theorem and the six-month burn-in assume the first; the generator does the second.
7. Is `honeycomb_static` with secondary moisture meant to be a stable structure? If yes, moisture is not "change"; if no, the null set halves.
8. What is corrosion onset when no voxel label ever changes: initiation time `t_init`, a steel-loss threshold, or "never at this resolution"?
9. Which count does the theory's N mean: six-plane crossings (9.7% of thrown) or PoCA-located events inside the block (5.9%)?
10. Is the count channel (Stream 1 channel 8) an allowed input, given that it carries the absolute flux level?
11. Should the null include cage and alignment variation, or is one fixed block the intended scope?

## H. Existing test coverage

| Area | Protected by | Not protected |
|---|---|---|
| Voxel mapping and PoCA | `tests/test_features.py:57`, `:22-43` | — |
| Stream 1 / Stream 2 values and channel positions | `tests/test_features.py:131`, `:150` | Channel 36 against the contract |
| h5 shapes, discovery fallbacks, window-count mismatch | `tests/test_features.py:242-311` | Exposure, `t_days`, kind in the h5; missing-GT fallback |
| Scene determinism, per-step change label | `tests/test_scenes_trajectories_cli.py:95`, `:119` | Cumulative label; any corrosion label; onset |
| Honeycomb voxels static | `tests/test_scenes_trajectories_cli.py:74` | That the trajectory as a whole is stable |
| Window independence, sidecar fields, determinism | `tests/test_fastsim.py:253`, `:285` | — |
| Flux, Highland, materials | `tests/test_physics.py` (23 tests) | Agreement of 0.09 with measured acceptance |
| CRLB algebra, mono-energy closure | `tests/test_theory.py:24-113` | Family-wise α, T-scaling, cadence invariance, σ_eff, static-term noise |
| I-6, I-8 to I-27, I-33 to I-37 | nothing | everything |

## Proposed fixes (not applied)

- **F1.** Write `change_since_t0 = (labels != labels[0])` next to `change_from_prev` in the ground truth and the h5; bump the schema version; state in `CONTRACTS.md` which one the monotone head trains on.
- **F2.** Split the kind: `honeycomb_static` with no secondary moisture, and a separate degrading kind for honeycomb with ingress. Add a test that a stable kind has an all-zero change mask at every state.
- **F3.** Give corrosion a usable truth: write per-voxel steel-loss or rust-volume fractions computed analytically from the radii, plus `t_init` and an onset definition in the manifest. Decide onset for sub-resolution cracks the same way.
- **F4.** Make the bound take α and the family size (voxels × frames) as arguments and compute z from them; make `detection_delay_days` one-sided or halve α; regenerate the `docs/THEORY.md` table.
- **F5.** Put the static term into the bound explicitly (threshold ∝ Λ_path + s/k²), use the rebar-inclusive Λ per column, and restate cancellation as "no bias, at a stated noise cost".
- **F6.** Carry `n_primaries`, `equivalent_livetime_days`, `n_fitted`, `n_accepted` per window, and `t_days`, `degradation_kind` and kinetics parameters per trajectory, into the h5 as datasets.
- **F7.** Decide the observation model (question G6), then either add states inside the first six months or define burn-in in states.
- **F8.** Replace the 0.09 constant with a measured value read from one place; state which acceptance the theory uses; recompute the headline counts.
- **F9.** Add Σθ² (or mean θ² and its variance) per voxel to Stream 1, and a validity mask or NaN for empty voxels.
- **F10.** Add cage tolerance, alignment and efficiency variation to every kind, healthy included.
- **F11.** Retire or relabel `configs/campaign_full.yaml`; remove the 20,000 defaults from `aws/submit_campaign.py` and `scripts/estimate_campaign.py`; add the pilot, bulk and gold configs.
- **F12.** Turn the silent fallbacks S3-1 to S3-5 into errors or logged warnings; record the real per-window seed key.
- **F13.** Add a runtime warning and an h5 attribute when Stream 2 comes from the fast engine.
- **F14.** Commit the working tree, and add the execution plan and the paper source so the next audit can read the specification.

---

**Worst thing found:** the ground truth cannot score the paper's central questions — corrosion never produces a single changed voxel (0/50), half of the "stable" honeycomb set changes (24/50), and the only stored change label is per-step, so a monotone change score has nothing correct to train or be evaluated against.

**Could the money figure be trusted if produced from the code as it stands today?** No. It cannot be produced at all (no detector, guarantee layer or baseline exists), and the one ingredient that does exist, the bound line, is drawn at a per-voxel z = 3 with a crossing count 6.28× off and no rate law.

**First check with another hour:** read the absent execution plan and paper source against this report, then regenerate the remaining 250 trajectories' labels in memory to put exact per-kind counts on onset, stability and label emptiness for all 300.
