# Antares Execution Plan — Vega-4D → the paper

*Status 2026-09-21, decisions locked 2026-09-22, AWS addendum 2026-10-20. Written
after a full read of the repo (tests green) plus timing/acceptance measurements of
the fast engine in a clean container.*

Working title (unchanged): **From Snapshots to Films: Sequential Change Detection with
Coverage Guarantees for Continuous Muon Tomographic Monitoring of Reinforced Concrete.**

---

## 0. Read this first — three findings, one fix

**Finding 1 — the configured campaign cannot test the paper's claim.**
`flux.py` books exposure as `n_primaries / (57,600 cm² × 1 muon cm⁻² min⁻¹)`, i.e.
8.3 × 10⁷ thrown primaries per day of detector time. `campaign_full.yaml` threw 20,000
primaries per window: **21 seconds of exposure per frame**, 3.5 days for the whole
288 M-muon campaign. Measured on `traj_0001_t00`, only **9.8 %** of thrown primaries
cross all six planes (~5 per voxel column per window). `docs/THEORY.md` prices the
detection of an 18 mm delamination at ~10⁵ six-plane muons per voxel column (30-day
window). The two were never reconciled. A benchmark built from 21-second frames would
be dismissed by the first reviewer who divides two numbers. §2 fixes the design.

**Finding 2 — Stream 2 in the fast engine is a placeholder, by its own docstring.**
`fastsim/secondaries.py` yields 27 secondaries per 20,000 primaries in the cage scene
(167 in a pure-steel block). Nothing about the "showers see chemistry" hypothesis — the
paper's most quotable claim and the only plausible near-term corrosion signal
(`THEORY.md`: ~18 years for scattering alone) — can be learned from fast-engine Stream 2.
Geant4 must measure the per-material yields and the fast engine must be **calibrated**
to them (WP1.4). The gold tier exists for exactly this.

**Finding 3 — the Batch submitter could not read the manifest `vega4d-genscenes` writes**
(nested `trajectories → scenes → scene_file`; the submitter expected a flat `scenes`
list). Fixed (`aws/submit_campaign.py`), together with a manifest slicer, a
manifest-aware and parallel fast-engine CLI, uniform calibration blocks, and an
estimator that prints what a campaign buys in exposure. The October audit found four
more deployment blockers; §9 lists them and their fixes.

Also checked: the C++ app has never been compiled against a real Geant4 install —
the image build is the gate (`docs/AWS_LAUNCH_RUNBOOK.md` step 5); `CONTRACTS.md §5`
advertises an optional EcoMug generator that `MuonSampler.hh` does not implement —
keep Gaisser–Guan (both engines, deterministic, already validated) and delete the
EcoMug line from the contract rather than promise it.

---

## 1. Positioning (reconciled with what is built)

Vega-4D is scattering-mode (two stations, six planes) with paper-1-compatible features.
That is the right primary modality *for this group*: Stream 2 is the moat, and 3-D voxel
change maps are what an engineer wants. Two additions make the paper broader at almost
no cost:

1. **Absorption channel as a by-product (WP2.3).** `CONTRACTS.md §8` drops events with
   missing lower-station planes — that is the transmission signal being thrown away. Binning
   upper-station-only primaries by direction gives a stopped-muon map per window: a
   single-sided-deployment story and a bridge to the entire time-lapse-muography literature
   (volcanoes, tides, dams), from the same hits. Fast-engine absorbed fraction is 0.5 % of
   thrown primaries (2 % of block crossings); the gold tier must verify this against Geant4
   before the channel is trusted.
2. **Exposure as the x-axis of every result.** Detectors are evaluated on single windows and
   on within-step aggregates; the theory bound extrapolates beyond the simulated exposure.
   This turns Finding 1 from a flaw into the paper's organising principle.

What makes it stand out at an international venue:

| # | Element | Where it lives |
|---|---|---|
| 1 | Figure 1: static map (cage dominates) vs 12-month difference map (only the change survives) | WP2 pilot tier |
| 2 | Theorem: minimum detectable *rate* falls as T^(−3/2) (trend Fisher information ∝ T³); optimal frame length rule | WP3 |
| 3 | Guarantee: P(any alarm on a stable structure over the monitoring horizon) ≤ 0.05, family-wise over voxels × time, calibrated on each structure's own burn-in | WP4 |
| 4 | Real-data validation of the null on GMDN hourly directional muon counts (Nagoya rates are a DOI'd dataset) — the FAR half of the claim tested on real flux without owning a detector | WP5 |
| 5 | Exposure-saving headline: learned detector reaches bound-limited power at a fraction of per-voxel CUSUM's exposure | WP4 |
| 6 | What differential muography cannot see, stated as a result: rebar metal loss via scattering (~18 yr); corrosion only through cracking/delamination or the shower channel; moisture larger than most defects | WP3/WP4 |

**Venue.** The Pasadena target is **IEEE NSS/MIC 2027 (Oct 30–Nov 6, 2027; abstract
~May 2027)**. Late December 2026 is therefore the *arXiv preprint* target, not a
submission deadline. Ladder: arXiv (priority) → NeurIPS 2027 Datasets & Benchmarks (the
theorem + guarantee + benchmark combination is what that track rewards; ~May 2027) or
ML4PS workshop as the safer slot → NSS/MIC Pasadena → IEEE TNS / NIM A for the
instrumentation version.

---

## 2. Exposure arithmetic and the tiered campaign

> **Correction, 2026-12-15.** The generated spectrum integrates to 0.7683 muon·cm⁻²·min⁻¹
> inside the generator window, not 1. The source plane therefore throws **6.37 × 10⁷**
> primaries per day, not 8.29 × 10⁷, and every exposure in this section is 30 % longer
> than printed (crossings per voxel column per day: about 15,600 at 9.77 %, not 20,300).
> `scripts/estimate_campaign.py` and the sidecars use the corrected number; the figures
> below are kept as written on 2026-10-20.

Constants (all from the repo): source plane 2.4 m × 2.4 m ⇒ 8.29 × 10⁷ thrown primaries
per day; six-plane acceptance 0.098 (measured, fast engine; Geant4 will be slightly lower);
400 voxel columns; fast engine **8,700 μ/s/core** (measured, pure Python); Geant4
**25 μ/s/core** (paper-1 anchor — *unmeasured for this app*, runbook step 6).

`python3 scripts/estimate_campaign.py --engine {fastsim|geant4} ...` reproduces every line.

| Tier | Config | Engine | Design | Exposure | Cost |
|---|---|---|---|---|---|
| **A gold** | `campaign_gold_geant4.yaml` | Geant4 (Batch) | 6 traj (1/kind) × 12 steps × 10 × 5 × 10⁵ + 6 calibration blocks × 40 × 5 × 10⁵ | 1.4 h/scene (~1,200 six-plane μ per column) | ~4,000 + 1,300 core-h → **$60–180** at 25 μ/s |
| **B bulk** | `campaign_bulk_fastsim.yaml` | fast engine | 300 × 12 × 8 × 10⁷ (same 3,600 scenes) | 2.9 h/window, **23 h per structure state** (~2,450 μ/column/window); ×10 once targeted | ~9,100 core-h → **$140–280** Spot, ~6 days on one 64-vCPU Graviton |
| **C pilot** | `campaign_pilot_fastsim.yaml` | fast engine | 12 traj × 12 × 4 × 10⁶ | 17 min/window, 1.2 h/step | ~18 core-h → overnight on a laptop |
| ~~full_v1~~ | `campaign_full.yaml` | Geant4 | 300 × 12 × 4 × 2 × 10⁴ | **21 s/window** | superseded |

Why this is enough for the science: per `THEORY.md`, an 18 mm delamination gives z ≈ 1.9
per voxel per 7 days; pooling over its 8 × 8-voxel footprint multiplies by 8, so a *single
day* of exposure (tier B, one step) puts it at z ≈ 5–6. Macro-defect monitoring is
demonstrable at tier-B statistics; the bound carries the extrapolation to months.

Two multipliers still on the table, both cheap:

- **Targeted generation (WP1.2), ×10.** Throw only primaries whose straight line hits the
  lower station through the block footprint. Same muon count → ~10 days of exposure per
  tier-B step. Livetime bookkeeping becomes `N_useful / (Φ · A_plane · f_acc)` with `f_acc`
  measured once per geometry and recorded in the sidecar. Touches `MuonSampler`,
  `fastsim/transport`, `flux.py`, `CONTRACTS.md §5` (schema bump 0.2.0).
- **Streaming featurisation (WP2.2), storage ×400.** Tier B would write ~17 TB of hits
  CSV. Feature tensors per window are 1.6 MB → 45 GB for the whole tier. The fast-engine
  path must go simulate → PoCA → voxel accumulation → per-window tensors without persisting
  hits (keep hits only for the gold tier and for a 1 % QC sample).

**Discrepancy to resolve in WP3:** `THEORY.md` counts 97,200 six-plane muons per voxel
column per 30 days (Φ × 25 cm² × 0.09). The direct count from the engine is
1,954 crossings / 400 columns / 21 s ≈ **20,000 per column per day ≈ 6 × 10⁵ per 30 days**.
The factor ~6 is whether the 0.09 acceptance multiplies the footprint flux or the
source-plane flux; the simulation's own count is the arbiter and it says the headline
table is conservative by ~2.5 in z. Recompute the table from hits, not from Φ × A × f.

---

## 3. Work packages (definition of done in bold)

Owners are roles, not names: **P** physics/simulation, **T** theory, **M** ML/statistics.

### WP1 — Engines you can trust (P)
- **1.1 Geant4 build gate.** Build the image, smoke-test, record μ/s, rerun the estimator
  (`docs/AWS_LAUNCH_RUNBOOK.md` steps 5–6). **Done: `vega4d_sim` produces a contract §6
  hits file for `traj_0001_t00` and runs `traj_0261_t10` (a clipped crack); μ/s recorded in
  `aws/aws_config.yaml`.**
- **1.2 Targeted generator.** New `generator.type: gaisser_targeted` in both engines: sample
  position on the block footprint at z = +800 mm, direction from the flux-weighted zenith
  law, reject unless the line crosses planes 3–5 inside their half-extent; record `f_acc`
  in the sidecar; `equivalent_livetime_days` = `n_primaries / (Φ_h · A_plane · f_acc)`. Bump
  `schema_version` → 0.2.0; closure test: targeted and untargeted runs agree on per-column
  six-plane counts per unit livetime within Poisson. **Done: test green in both engines;
  estimator shows ×10.**
- **1.3 Fast engine at scale.** Run tier B on a 64-vCPU Graviton Spot instance with
  `vega4d-simulate --manifest … --jobs 64` (Batch is not needed for the fast engine).
  **Done: tier C runs end-to-end from a manifest (verified); parallel == serial byte-for-byte
  (verified).**
- **1.4 Shower calibration.** Run the six calibration blocks in Geant4 (runbook step 10).
  Measure per material: secondaries per unit path per unit `ds/X₀`, species mix, energy
  spectrum at the lower planes, attenuation vs remaining grammage, and the Z-scaling exponent.
  Fit `secondaries.DEFAULTS` to those measurements; add a regression test pinning the fitted
  yields; **update the module docstring from "placeholder" to "calibrated to Geant4 11.3.2
  on YYYY-MM-DD, residuals X %". Done: Stream-2 channel means for the healthy cage agree
  between engines within the gold-tier statistical error.**
- **1.5 Absorption closure.** Compare stopped fraction per block between engines; if the
  fast engine's 0.5 % is off, fix the dE/dx tables or the cutoff in `fastsim/transport.py`.
  **Done: agreement within 10 % relative for all six blocks.**

### WP2 — Frames, features, Figure 1 (P + M)
- **2.1 Run tier C** (runbook step 3); featurise; produce **Figure 1** (static vs
  difference, one delamination trajectory, one healthy control).
- **2.2 Streaming featurisation** for the fast engine. Add `--features-only` to
  `vega4d-simulate` writing per-window tensors + QC dict; keep a 1 % hits sample.
  **Done: tier-B storage estimate < 100 GB; output identical to the hits-based path on tier C.**
- **2.3 Absorption channel (Stream 3).** Stop dropping upper-only primaries; bin them by
  (θx, θy) at the block top into a stopped/transmitted count pair per window; contract §8
  amendment (rides on the 0.2.0 bump). **Done: channel present in `traj_*.h5`; a
  400 × 400 × 18 mm delamination is visible in the differenced Stream 3 of one tier-B step.**
- **2.4 Nuisance model.** Per-window multiplicative flux modulation (barometric ±2–3 %,
  seasonal ±1–2 %, occasional Forbush drops), per-plane efficiency 0.90–0.98 with slow
  per-strip drift, alignment jitter — applied at hit level in the featurizer so no engine is
  rerun. Parameters fitted from GMDN in WP5. **Done: nuisance block in the campaign YAML; a
  healthy trajectory processed with vs without nuisances differs only by the designed amount.**
- **2.5 Run tier B** (after 1.2), featurise, write `norm_stats.json`, build splits:
  train/val/test by trajectory, plus an OOD split holding out one `icorr` decade, one
  `L_max` range, and the `CONCRETE_WET` world. **Done: `Antares-Bench v0` directory with a
  datasheet stub.**

### WP3 — Theory (T)
- **3.1** Recompute `THEORY.md` headline numbers from measured six-plane counts (§2
  discrepancy). **3.2** Spectrum-mode closure: κ for `gaisser_plane` (expect > 1); quantify
  the unknown-momentum penalty. **3.3** Extend `bound.py` from two-epoch to sequential:
  Fisher information of a linear degradation rate over frames at t₁…tₙ is
  `μ Σ (tᵢ − t̄)² ∝ Φ T³ / 12` ⇒ `rate_min ∝ T^(−3/2)`; the accumulated-change bound stays
  `∝ T^(−1/2)`; write the optimal frame-length rule (delay vs power). **3.4** Family-wise
  cost: Bonferroni/Šidák over 8,000 voxels × n frames, and the exact per-voxel `z_α` that
  gives 5 % per structure-year. **3.5** Systematic floor: residual per-strip efficiency
  drift σ_eff enters as an additive variance floor; state when the Poisson term stops
  shrinking. **Done: `tests/test_theory.py` covers 3.3–3.5; numbers validated on tier-B
  healthy trajectories (empirical FAR at the nominal z_α within binomial error).**

### WP4 — Detectors and guarantees (M)
- **4.1 Baselines:** frame-pair z-test on Stream-1 θ² means; per-voxel Poisson/Gaussian
  CUSUM and GLR with Bonferroni and BH; Kulldorff-style spatial scan on the difference map;
  per-window SA-DSVN + subtraction.
- **4.2 Antares-Net:** the paper-1 dual-stream encoder per window (frozen or fine-tuned) →
  temporal module (ConvGRU or small temporal transformer over window embeddings) → two heads:
  current-state segmentation and per-voxel change score with a monotone (cumulative-max)
  constraint. Train on tier B with the paper-1 augmentation regime; an ablation without
  augmentation is expected to collapse OOD again — report it.
- **4.3 Guarantee layer:** conformal risk control / e-detector on the change score,
  calibrated on healthy trajectories *and* on each test structure's own first 6 months;
  report empirical FAR vs nominal under nuisance shift.
- **4.4 Metrics and the money figure:** power and detection delay vs degradation rate at 5 %
  FWER; bound as a line, CUSUM as points, Antares-Net as points; exposure-saving factor;
  localisation IoU on `change`; shower-vs-scattering onset-time ablation on the corrosion
  trajectories (only meaningful after WP1.4). **Done: every figure regenerates from
  `traj_*.h5` + one script.**

### WP5 — Real-null validation on GMDN (P + M)
Download Nagoya hourly pressure-corrected directional counts (NICT ISDS DOI) and, if
accessible, the other three GMDN stations. Fit the nuisance model of WP2.4. Run the WP4
pipeline's calibrated detector on the directional-channel time series as a "structure that
never changes". **Done: measured FAR ≤ nominal on years of real data, or an honest failure
analysis and a tightened nuisance model.** This is the differentiator; protect it.

### WP6 — Release and paper (all)
Zenodo DOI for `Antares-Bench v0` (features, labels, splits, calibration blocks, GMDN
nuisance fit), CC-BY 4.0; code MIT; datasheet; leaderboard script; arXiv preprint.
**Done: a stranger reproduces Figure 1 and the money figure from the DOI in one command.**

---

## 4. Schedule

Active work resumed late October 2026; December target = **arXiv preprint v1**.

| Weeks (from 21 Oct) | WPs | Gate |
|---|---|---|
| 1 | AWS runbook steps 0–9, 2.1 (tier C overnight) | Geant4 builds; rehearsal green; Figure 1 exists |
| 1–2 | 1.2, 1.4 (calibration blocks, step 10), 1.5 | shower yields measured; targeted generator merged |
| 2–3 | 2.2, 2.4, 3.1–3.3, gold tier (step 11) | streaming features; theorem written; gold data in hand |
| 3–5 | 2.5 (tier B, ~6 days wall on one box — start early), 4.1, 3.4–3.5 | benchmark v0 |
| 5–6 | 4.2, 4.3 | money figure |
| 6 | 5 | real-null FAR |
| 7 | 6 | preprint v1 |

If tier B is late, the preprint ships with tier C + gold and the bulk lands in v2 /
the NeurIPS/NSS version (decision 3). If WP1.4 shows the fast engine cannot reproduce
Geant4 shower yields even after fitting, Stream 2 in the benchmark is labelled
"calibrated approximation" and the chemistry ablation runs on the gold tier only — a
smaller claim, still a first.

---

## 5. Paper skeleton and figures

1. Introduction — Fig. 1 (static vs difference).
2. Related work — time-lapse muography (Tanaka 2009/2014, Jourde 2016, Oláh 2021, Nomura
   2020 CNN), static bounds (Lesparre 2010, Yokota 2022), concrete muography (Niederleithinger
   2021, Glasgow/Lynkeos 2025 — likely reviewers), static reconstruction frontier (MINT,
   NAMT). Claim only: first differential muography for concrete degradation, first rate
   bound in this regime, first FAR-guaranteed learned detector, first public 4-D benchmark.
3. Vega-4D — degradation kinetics (Table), two engines and the calibration (Fig. 2:
   Geant4 vs fast engine per material), exposure bookkeeping (Fig. 3: what a day buys).
4. Detectability theory — two-epoch bound, T^(−3/2) rate theorem, FWER, systematic floor;
   Fig. 4: bound vs empirical FAR/power on healthy and delamination trajectories.
5. Antares-Net and the guarantee layer — Fig. 5 architecture; Table: baselines.
6. Experiments — Fig. 6 (money figure: power/delay vs rate at 5 % FWER, exposure axis);
   Fig. 7 (FAR under nuisance shift + GMDN real-null); Fig. 8 (showers vs scattering onset
   on corrosion); Fig. 9 (no-augmentation collapse); localisation table.
7. Antares-Bench — contents, splits, datasheet, leaderboard.
8. Limitations — simulation-only for the change signal (null validated on real data);
   50 mm voxels; single block geometry; corrosion via scattering essentially invisible.

The LaTeX skeleton (IEEEtran) with the abstract, theorem statement and bibliography
exists in the paper repository / Overleaf project *From Snapshots to Films*.

---

## 6. Reviewer attack surface

| Attack | Answer built into the plan |
|---|---|
| "Time-lapse muography exists (Tanaka)." | Cited as foundation; four precise firsts, none of them "first time-series". |
| "21-second frames." | Gone: exposure is the x-axis; tier B = 1 day/state (10 with targeting); bound extrapolates. |
| "Fast-engine showers are made up." | Calibrated to Geant4 blocks with pinned residuals; chemistry claim restricted to what the gold tier supports. |
| "Simulation only." | FAR half validated on GMDN real data; every competing defect paper is simulation-only; benchmark turns it into an agenda. |
| "Your guarantee assumes your null." | Per-structure burn-in calibration; FAR reported under nuisance shift; real-null test. |
| "Why two-sided access?" | Scattering is the moat; Stream 3 shows the single-sided story from the same hits. |
| "Cherry-picked rates." | Full power-vs-rate curve including the undetectable regime; kinetics cited (Tuutti, Andrade & Alonso, Liu & Weyers). |

---

## 7. Decisions — locked 2026-09-22 (criterion: whatever makes the paper stronger)

| # | Decision | Locked choice | Consequence |
|---|---|---|---|
| 1 | When to run tier B | **After the targeted generator (WP1.2) lands.** Tier C runs meanwhile. | Same ~$140–280 buys ~10 days of exposure per structure state instead of ~1 day; the benchmark is built once, not as v0/v1. `campaign_bulk_fastsim.yaml` switches to `generator.type: gaisser_targeted` when 1.2 merges (schema 0.2.0). |
| 2 | Stream 3 (absorption channel) in v0 | **Yes, gated on the Geant4 absorption closure (WP1.5).** | Featurizer stops discarding upper-station-only primaries; contract §8 amendment rides on the same 0.2.0 bump as 1.2. If the closure fails (fast-engine stopped fraction off by > 10 %), v0 ships without Stream 3 and the limitation is stated. |
| 3 | Preprint scope if tier B slips | **Ship the arXiv preprint in December regardless** — v1 with tier C + gold + theory + detector at pilot statistics + the benchmark protocol; v2 replaces it when tier B lands. | Priority timestamp against the named fast followers (Glasgow/Lynkeos, DLR). The empirical claim in v1 is scoped to what tier C + gold support. |
| 4 | Co-authors | **Both, invited now.** A sequential-analysis / conformal statistician (owns WP3.3–3.5 and WP4.3) and a civil engineer (signs off the kinetics parameters). | Invitations go out before results exist so they shape the work. Author-order conversation happens at invitation, not at submission. |

Also locked: drop the EcoMug line from `CONTRACTS.md §5`; recompute the `THEORY.md`
headline table from measured six-plane counts (§2 discrepancy) rather than from Φ × A × f.

---

## 8. What changed on 2026-09-21/22 (September patch)

| File | Change |
|---|---|
| `aws/submit_campaign.py` | Reads the nested `trajectories` manifest written by `vega4d-genscenes`. |
| `src/vega4d/fastsim/cli.py` | `--manifest` and `--jobs N` (process pool; outputs byte-identical to serial). |
| `scripts/slice_manifest.py` | Carve gold/pilot/OOD slices out of a manifest, preserving order and provenance. |
| `scripts/make_calibration_scenes.py` | Six contract-valid uniform-material blocks + healthy cage, with manifest. |
| `scripts/estimate_campaign.py` | Engine-aware throughput defaults; exposure per window/step/campaign. |
| `configs/campaign_{gold_geant4,bulk_fastsim,pilot_fastsim}.yaml` | Tiered campaigns (same `campaign:` block as full_v1 so the 3,600 scenes are reused). |
| `configs/campaign_full.yaml` | Header marks it superseded (values untouched). |
| `aws/aws_config.yaml` | Batch defaults → gold tier. |

---

## 9. What changed on 2026-10-20 (AWS launch patch) — the audit's blockers

| Audit finding | Fix | Verified by |
|---|---|---|
| **B1** submitter rejects the real manifest | nested-manifest flattening (as in §8) | `tests/test_aws_tools.py` on the 3,600-scene manifest; dry runs |
| **B2** IAM template not attachable (`_comment`, `YOUR_*` in ARNs, wrong token in the script) | template reduced to `Version`/`Statement` with `BUCKET_NAME`/`REGION_NAME`/`ACCOUNT_ID`; `aws/render_iam_policy.py` renders per principal; setup script uses it; `iam:PassRole` on the job role and `batch:TagResource` added (RegisterJobDefinition needs both) | tests render all three principals |
| **B3** entrypoint captures engine stdout as the hits path | `run_window` sends the engine's stdout to stderr, prints only the path, and refuses incomplete windows (gzip integrity, mandatory sidecar, `n_primaries`/`seed` match) | `tests/test_entrypoint_run_window.py` (fails on the pristine file, passes now) |
| **B4** 64 crack/delamination scenes rejected by the C++ validator | validator requires the defect *centre* inside the block; `DetectorConstruction` intersects a protruding solid with the block (`G4IntersectionSolid`, same transform idiom as the existing carving) — mirrors the Python ground truth, which is clipped at the block face | `scripts/validate_scenes.sh data_full/scenes`: 3600 ok, 0 rejected; C++ unit test; **Geant4 compile check happens at runbook step 5** |
| **B5** pilot snippet crashes | `scripts/slice_manifest.py --copy` is the pilot gate; old snippet replaced | pilot chain run end to end (slice → simulate → featurize) |
| region split-brain | `aws_config.yaml` is the single source; both scripts and the submitter refuse a disagreeing region or an out-of-region image | script logic + submitter guard |
| placeholders only warned | real submissions and the setup script refuse `123456789012` / `YOUR_` | guard |
| root user + long-lived keys | setup script and submitter refuse to run as `:root`; runbook step 1 is account hygiene | guard |
| image architecture never pinned | `batch.image_arch`; bootstrap builds `--platform`, verifies `docker image inspect`; submitter checks the queue's instance families before submitting | `test_architecture_preflight` |
| retries re-run deterministic failures | `evaluateOnExit`: retry Spot/host/pull failures only, `EXIT` otherwise | payload test |
| engine crash after output opened exits 0 | `run_window` validates the window and dies on any inconsistency | entrypoint tests |
| no completeness check | `fetch_results.py` compares the submitted task set (run record or `--tasks`) with valid files; exit 3 and `_missing_tasks.json`; `submit_campaign.py --resubmit-tasks` repairs with identical seeds | completeness test |
| zero tests over AWS/Docker | `tests/test_aws_tools.py` (16) + `tests/test_entrypoint_run_window.py` (6) | 122 passed |
| no timeout / Geant4 threads | per-attempt `timeout_hours`; `G4FORCENUMBEROFTHREADS` = vCPUs; submitter refuses windows longer than 80 % of the timeout | payload test |
| three contradicting cost models | submitter prints both the throughput model and the paper-1 billed anchor; runbook step 9 measures the real bill | — |
| Spot quota 32 | runbook step 2 (request L-34B43A08 → 256); gold tier still completes at 32 in ~8 days | — |
| Geant4 image never built | runbook step 5 (Graviton builder with 120 GB disk, or pruned Mac) | — |

Not changed: `src/vega4d/{physics,scenes,features,theory}`, `schemas/`, `CONTRACTS.md`,
`schema_version` 0.1.0. The only Geant4-dependent code touched is the clipping block in
`sim/src/DetectorConstruction.cc` (compile-checked at step 5, not here).

---

## 10. Time grid — decided 2026-12-15 (prompt A step 6)

The scene campaign keeps its 12 states over 3,650 days, 331.8 days apart; nothing is
regenerated for a finer cadence now.

- **Burn-in** is all windows of state 0 of a structure, and that is its per-structure
  calibration set (CONTRACTS §9a, `vega4d.timegrid.burn_in_windows`). The "six-month
  burn-in" of §3 WP4 is therefore state 0 only.
- **Detection delay** is reported in days from the kinetics onset `t_onset_days` and is
  quantised to one frame (331.8 days); every table and figure that prints a delay says
  so (`vega4d.timegrid.format_delay`). Delays shorter than a frame cannot be claimed
  from this grid.
- **Future work, after the v1 preprint:** a monthly-cadence subset — the pilot
  trajectories (two per kind) regenerated with about 120 states 30 days apart over the
  same 3,650 days, same seeds and kinetics, so that delay is resolved to a month and a
  six-month burn-in becomes six frames. It needs `steps_per_trajectory` and the window
  budget per state rescaled (the exposure per state falls by the same factor), and it
  is a new scene directory, not a rewrite of `data_full/scenes`.

