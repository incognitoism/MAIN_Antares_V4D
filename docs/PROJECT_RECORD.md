# Antares — project record (15 Dec 2026)

Record as of 15 Dec 2026, exported from the project record doc; keep in `vega4d/docs/PROJECT_RECORD.md` and re-export when it changes.

## Where things stand (15 Dec 2026)

The data factory exists; the detector on the end of it does not, and the ground truth and theory it feeds are being corrected before anything is built on top.

**Built and on disk:** the Vega-4D scene generator with the degradation kinetics (3,600 scenes, 300 trajectories × 12 states), the fast Highland engine, the featurizer, the theory module (`src/vega4d/theory/bound.py`, `docs/THEORY.md`), the AWS Batch tooling, configs for three campaign tiers, 133 passing tests on \`aws-launch\` after the October merge.

**Designed, not built:** the dataset loader, Antares-Net, the temporal module, the change head, the guarantee layer, the four baselines, the evaluation harness. 22 of the 37 audit invariants came back NOT IMPLEMENTED.

**Tree state, 15 Dec afternoon:** branch `aws-launch` holds the October archive three-way merged over the working tree (`7afcdbe` = the tree as it stood, `2bcaf8f` = the merge); `master` untouched at `0e2331b`; `data_full/` untracked. Gate: 133 tests pass, the three tree-only test files pass, `validate_scenes.sh` reports 3600 ok, `test_cpp.sh` passes. The morning audit ran on `master` with the patches absent and 111 tests. Merge choices to re-check: the tree's defect clip insets face-touching defects (inset value and a Python–C++ geometry closure test requested); `fetch_results.py` carried two missing-task conventions (unification requested); `aws/aws_config.yaml` is back to the bucket placeholder until the IAM setup fills it. Report: `vega4d/docs/ARCHITECTURE_AUDIT.md`; probes: `vega4d/audit_probes/`; diagram page: [generator pipeline](https://claude.ai/artifact/JqCEBbW6iaL1cJY63kJ3Q1).

**15 Dec, late afternoon:** prompt C steps 5, 6 and 8 and the four merge follow-ups are committed on `aws-launch`; 188 tests pass. Geant4 11.3.2 is installed on the laptop and `DetectorConstruction.cc` compiles against it; the main `vega4d_sim` application is not yet built. Geometry closure: on 40 scenes across all six kinds, 0 of 20,480,000 sub-points and 0 of 320,000 voxel labels differ between the C++ clipped solids and the Python ground truth (clip inset `kClipEpsMm` = 0.02 mm). Fast-engine measurement on `traj_0001_t00`: six-plane 9.77%, upper-only 11.18%, absorbed 0.58%, 12.3 secondaries per 10⁴ primaries. Tabletop prediction (`docs/TABLETOP_PREDICTION.md`, model and Geant4 within 0.7%): 5 × 5 cm paddles 110/h, a 2 cm steel plate drops the rate 1.1% (18 days to 50% power, 42 to 80%), 10 cm drops it 5.0% (19 h / 43 h); 20 × 20 cm paddles 9,583/h, 2 cm in 5.4 h / 12.3 h, 10 cm in 14 / 32 min. Found: the generator's spectrum integrates to 0.77 muons/cm²/min inside its window while `flux.py` books livetime at 1/cm²/min, so every "day of exposure" was 1.3 days of sky; fix decided, see Decisions.

**15 Dec, evening:** `vega4d_sim` compiled on the laptop (Apple M4, Geant4 11.3.2) with no errors or warnings; Smokes A–D pass (`traj_0261_t10` clean, determinism byte-identical, 190 tests). Geant4 runs at about 12,600 muons/s per core on the laptop against the 25 the budget assumed, the fast engine at 8,700; six-plane acceptance 9.37 ± 0.07% (fast engine 9.77%); Geant4 puts about 1,200 secondary tracks per 10⁴ primaries on a plane against the fast engine's 12, neutrinos from muon decay included. The speed is accepted only after the physics report and Smoke E (production cuts default, 0.1 mm, 0.05 mm) show converged yields and a θ² closure against Highland. Flux fix in: 0.7683 muons/cm²/min in the window, 6.37 × 10⁷ thrown per day, 15,564 crossings per column per day at 9.77%; sidecars carry `flux_window_per_cm2_min`, `thrown_per_day`, `site_normalisation`; `bound.py` still at 1/cm²/min until prompt A step 4. Docker and CMake pinned to Geant4 11.3.2; the image is not rebuilt. Smoke outputs in `data_full/hits_smoke/`, results in `docs/CAMPAIGN_RUNBOOK.md`.

**15 Dec, night:** the physics report confirms the speed is physics: FTFP\_BERT with G4EmStandard option 0, one world region, no tracking cuts, kills or step limits; 35 steps per primary muon and 117 over all tracks; 47.6 secondaries per primary (97% δ-electrons); three quarters of primaries from the 2.4 m plane cross only air. Smoke E on `calib_CAGE` at 2 × 10⁵: production cuts 0.7 / 0.1 / 0.05 mm give charged secondary tracks on the lower planes of 196 / 200 / 195 per 10⁴ primaries and photons 633 / 601 / 615, converged within 2.4%; 0.1 mm is the default at 11,300 muons/s per core (laptop, single-threaded). Fast engine against Geant4: 4.8 charged secondaries per 10⁴ against 196 (40× low), absorbed 0.58% against 1.00%, median θ² agrees from 1 to 10 GeV/c but is 3.6× higher below 1 GeV/c (survivorship suspected, to be checked). Tier B in Geant4 is about 7,100 core-hours untargeted, about 2,400 with the targeted generator. Detector response rule written into CONTRACTS §6/§8, secondary threshold placeholder 1.0 MeV. All committed on `aws-launch`, 190 tests.

**15 Dec, 18:11:** EM comparison done on `calib_CAGE` at 2 × 10⁵: option 4 costs 4.2× in speed (2,700 against 11,300 muons/s per core at 0.1 mm), gives 3.7% fewer charged secondaries and 0.8% more photons, identical six-plane and absorbed fractions, θ² within about 10% per momentum bin; option 0 stays the default, option 4 is the systematic row, both in `docs/GEANT4_SETTINGS.md`. Defaults set in the code now: `--cut-mm 0.1`, `--em-option 0`. The sub-GeV scattering gap is not survivorship: the same number of sub-GeV muons reaches plane 3 in both engines; the gap is 3.6× binned on entry momentum and 1.5× binned on exit momentum, so part is the energy-loss mapping between planes and a factor 1.5 remains; recorded with the absorbed fractions and the 40× secondary deficit in the closure section of `docs/THEORY.md`. Prompt A cleared to paste.

**Other open state:** the Geant4 C++ in `sim/` has never been compiled against a real Geant4; the AWS account hygiene and IAM setup are not finished; whether the laptop pilot ran is unknown.

| Finding | Why it matters | Fix and where it is queued |
| --- | --- | --- |
| Corrosion never produces a changed voxel (0 of 50 trajectories): rust fills at most 3.2% of a voxel, below the 5% labelling threshold | Onset undefined; corrosion looks identical to healthy in every label; the showers-vs-scattering test has nothing to score | Continuous labels (rust fraction, Δ density, Δ Z) plus kinetics onset times; prompt A step 2 |
| 24 of 50 `honeycomb_static` trajectories have a moving moisture front (up to 1,200 voxels) | Half the stable control set is not stable | Make the kind strictly static, regenerate only those trajectories; prompt A step 5 |
| Only `change_from_prev` is stored | A monotone score needs a cumulative "changed since t0" target | Add `change_since_t0` from the gt arrays; prompt A step 2 |
| `bound.py` uses z = 3 per voxel, no family-wise correction (≈119 expected false alarms per stable structure over 8,000 voxels × 11 frames) | The bound line in the money figure is drawn at the wrong α | z from α and m (z ≈ 4.87 for 5% over 88,000); prompt A step 4 |
| Static terms cancel in the mean but stay in the variance | The cancellation claim must be stated precisely | Reword THEORY.md and the theory section; bound takes static density as input; prompt A step 4 |
| Exposure, `t_days` and kind are dropped before the h5 | Nothing downstream can plot an exposure axis | Carry sidecar and manifest fields into h5 attrs; prompt A step 3 |
| Bound uses 3,240 crossings per column per day; measured six-plane fraction (9.7%) gives ≈ 20,300 | Headline numbers about 1.5× too pessimistic in amplitude once both corrections are in | One imported constant from `flux.py` × measured acceptance; prompt A step 4 |
| States are 331.8 days apart | A six-month burn-in is state 0 only; delay is quantised to one frame | Keep 12 states; burn-in = all windows of state 0; monthly subset later; prompt A step 6 |

## The paper in one page

Working title: *From Snapshots to Films: Sequential Change Detection with Coverage Guarantees for Continuous Muon Tomographic Monitoring of Reinforced Concrete.* Targets: arXiv preprint v1 on 31 Jan 2027, v2 by 15 Mar 2027; NeurIPS 2027 Datasets & Benchmarks and the IEEE NSS/MIC 2027 abstract in May. Paper 1 from the same group is SA-DSVN (arXiv 2604.03741), whose encoder is reused.

**Problem.** Paper 1 showed a network can segment defects in a reinforced-concrete block from one muon exposure, and also showed the ceiling: the rebar cage, detector misalignment and the uncertain cosmic-ray spectrum all look like signal in a single image. The cage is the loudest thing in the picture and it never changes.

**Idea.** Stop taking pictures; take a film. Leave the passive detector under the structure, image it over time, and subtract. Everything static cancels in the mean; what survives is what changed. The slowness of muon flux is irrelevant to an instrument that is there anyway.

**Four contributions.**

1. Vega-4D: the paper-1 block ages along cited civil-engineering kinetics (chloride ingress, corrosion onset, Faraday metal loss, rust expansion, delamination, cracking, moisture fronts), observed by two engines, every result in days of exposure.
2. Detectability theory: closed-form Fisher information per crossing; a two-epoch bound; the cancellation statement (exact in the mean, absent in the variance); the rate law, minimum detectable degradation rate ∝ T^(−3/2) against accumulated change ∝ T^(−1/2); a step-change law for detection delay; family-wise correction over 8,000 voxels × frames; a systematic floor from efficiency drift.
3. Antares-Net and a guarantee layer: paper-1 dual-stream encoder per window, a causal temporal module, a monotone per-voxel change score, and a sequential test with a distribution-free guarantee: at most 5% chance of any false alarm on a stable structure over the monitoring horizon.
4. Antares-Bench: trajectories, feature tensors, change masks, exposure metadata, nuisance series, calibration blocks, splits by trajectory plus an out-of-distribution split, a harness that regenerates every figure.

**Figures that carry it.** Figure 1 from the pilot: the static map where the cage dominates against the 12-month difference map where only the change survives. The money figure: power and detection delay against degradation rate at 5% family-wise error, exposure per window as the axis family, the bound as a line, CUSUM and Antares-Net as points. Then false alarms under nuisance shift, the GMDN real null, showers against scattering on corrosion, the no-augmentation ablation.

**What it does not claim.** Not the first time-lapse muography. The change signal is simulation-only; the null is validated on real data. 50 mm voxels cannot resolve thin layers. Two-sided access. Rebar metal loss is essentially invisible to scattering; whether the shower channel sees it earlier is a question the paper answers either way.

## Current architecture

A five-stage pipeline: scenes, simulate, featurize, Antares-Net, guarantee layer. The first three exist (two with known gaps), the last two are designed only; the theory module and the AWS tooling sit alongside.

*Diagram: A data factory with no detector on the end yet (Antares pipeline, 5 stages + theory and AWS tooling, status marked)*

The three built stages run top to bottom today; the two dashed stages are the detector the paper describes, and the two side boxes feed and support stage 2 and the evaluation.

**Walk-through with one trajectory, `traj_0002` (delamination).**

**Stage 1, scenes (`vega4d-genscenes`, `src/vega4d/scenes`).** The generator samples one set of ageing parameters for the structure (cover depth, chloride load, corrosion rate `icorr`, maximum delamination size `L_max`) and ages the paper-1 block through the kinetics: chloride diffuses in, corrosion starts when it reaches the bar, rust grows by Faraday's law, the rust pushes the cover off, cracks grow, moisture fronts move. It writes 12 snapshots, `traj_0002_t00.json` to `t11`, about 332 days apart, each with the geometry (1 m³ block, 7×7 cage at 150 mm pitch, defects) and a ground-truth `.npz` on the 20×20×20 grid. Six kinds: `corrosion, delamination, crack, moisture, honeycomb_static, healthy`; the manifest is nested `trajectories[] → scenes[]`. All 3,600 scenes exist.

**Stage 2, simulate (`vega4d-simulate`; `src/vega4d/fastsim` or `sim/`).** For each snapshot the simulator throws N muons from a 2.4 m source plane at z = +2500 mm, 2 m above the top of the block (Gaisser–Guan spectrum, 0.2–500 GeV, zenith to 70°) and records where each crosses six detector planes, three above (`plane_id` 0–2) and three below (3–5). K independent exposure windows per snapshot. The fast engine (Python, about 8,700 muons/s/core, Highland scattering, energy loss, a placeholder for secondaries) and Geant4 (C++, full physics, about 25 muons/s/core assumed, Docker on AWS Batch, never compiled) write the same hits file and sidecar. 8.3 × 10⁷ thrown muons = one day under the sky; about 10% cross all six planes (about 20,300 per voxel column per day). Pilot windows of 10⁶ are 17 minutes of exposure; bulk windows of 10⁷ × 8 make about one day per snapshot.

**Stage 3, featurize (`vega4d-featurize`, `src/vega4d/features`).** For each muon with a track above and below, the featurizer finds the point of closest approach of the two tracks and charges that voxel with the scattering angle. Per window: 49 channels over the 8,000 voxels, Stream 1 scattering statistics (mean θ² and related), Stream 2 secondary counts ordered by plane. One `traj_0002.h5` holds 12 snapshots × K windows plus labels, `[K, 49, 20, 20, 20]` per scene. Nuisances (pressure, seasonal, Forbush, efficiency drift, alignment jitter) are meant to be injected here so nothing is re-simulated. Known gaps: exposure metadata dropped, only a per-step change label.

**Stage 4, Antares-Net (designed).** The paper-1 SA-DSVN encoder (dual stream, cross-attention, attention gates) runs on each window with shared weights and gives one embedding per window. A temporal module (ConvGRU, or a transformer that only looks backwards) reads the embeddings in time order. Two heads: a current-state segmentation like paper 1, and the per-voxel change score, forced to never decrease by a running maximum. The same eye describes every frame, a memory watches the film, and the ratchet is what you alarm on.

**Stage 5, guarantee layer and evaluation (designed).** Calibrate on structures that never change plus each structure's own first snapshot; alarm when the maximum over voxels crosses; the guarantee is at most a 5% chance of any false alarm over the whole horizon on a stable structure. Baselines: frame-pair z-test, per-voxel CUSUM and GLR with Bonferroni, a spatial scan statistic, paper-1 segmentation then subtraction. Outputs: the money figure, false alarms under nuisance shift, the GMDN real null.

**Alongside.** The theory module turns the Highland formula into the exposure a given change needs (built; z = 3 and the wrong crossing count are being fixed). The AWS tooling (image, Batch setup, submitter, fetcher, IAM script) exists in the patches and has never touched a real account.

## Decisions

Four decisions were locked in September, three were changed on 15 December, and three author decisions came out of the audit; all are reversible until the pre-registration in week 3.

**Locked in September 2026**

1. Tier B (the benchmark bulk) waits for the targeted generator. Changed on 15 Dec, see below.
2. Stream 3 (absorption) goes into benchmark v0, gated on the Geant4 absorption closure; if the fast engine's stopped fraction is off by more than 10%, v0 ships without it and says so.
3. The arXiv preprint ships regardless of tier B; v2 replaces it when the bulk lands.
4. Both co-authors invited now: a sequential-analysis statistician for the theorem and the guarantee layer, a civil engineer for the kinetics. Neither invitation has gone out yet.
5. Also locked: drop the unimplemented EcoMug line from `CONTRACTS.md` §5; recompute the THEORY.md headline table from measured six-plane counts. Neither is done.

**Changed on 15 December 2026**

1. Tier B runs now, untargeted, on a 64-vCPU Graviton spot box with streaming featurisation (about $200, about 9 days), because the targeted generator still does not exist and a trained detector needs data in January. The targeted rerun becomes benchmark v1.1.
2. The learned detector is a stretch goal for v1 (31 Jan), not a gate. v1 is physics-first: two detectability laws with the Geant4-verified bound, Vega-4D with calibrated engines, the structure-level guarantee layer on classical statistics, the GMDN real null, the benchmark protocol, Figure 1 from the pilot.
3. The AWS budget alarm goes to $500: calibration about $30, tier B about $200, gold about $120, GPU days about $80.

**Author decisions from the audit (defaults taken; say so if you want otherwise)**

1. Corrosion labels: continuous per-voxel quantities (rust fraction, Δ scattering density, Δ effective Z) beside the binary masks; geometric and chemical masks derived at stated thresholds; corrosion onset from the kinetics, not from a voxel threshold. This is a relabel from the scene JSON, not a regeneration, to be confirmed by Claude Code.
2. `honeycomb_static` becomes strictly static: it is the control that demonstrates a large defect that never changes never alarms. Only that kind is regenerated; the other 250 trajectories must prove byte-identical; the two pilot trajectories of that kind are rerun.
3. The time grid stays at 12 states 331.8 days apart. Burn-in is all windows of state 0; detection delay is reported in days but quantised to one frame and the paper says so; a monthly-cadence subset of the pilot trajectories comes after the preprint.

**Design choices settled in the guarantee layer**

- Calibrate at the structure level (maximum over voxels of the monotone score), localise afterwards; the guarantee is on structure-level false alarms, no Bonferroni over 8,000 voxels.
- Offer an anytime-valid e-process variant beside the fixed-horizon conformal one.
- A structure-level scan or GLR baseline is calibrated identically so the exposure-saving factor is not just Bonferroni's penalty; BH results are reported separately and labelled as FDR.
- One α convention across the bound line and every detector point in the money figure (horizon-wise 5%, not per structure-year).

**Decided 15 Dec, late afternoon**

- Livetime is booked against the integral of the generated spectrum over the generated window, not 1/cm²/min; thrown-per-day moves from 8.3 × 10⁷ to about 6.4 × 10⁷ and crossings per column per day from about 20,300 to about 15,600; the bound is 1.14× worse. The absolute site normalisation (Kolkata's geomagnetic cutoff) is a separate factor, default 1.0, measured by the tabletop baseline rate.
- Geant4 pinned to 11.3.2 everywhere; the Docker image moves from 11.2.2 before it is first built.
- Tabletop plates sized to the paddles: the fast plate is 10 cm; the slow plate is the thickness whose fractional change is about the daily barometric swing and whose time to 80% power is one to two weeks (about 3 cm with 5 × 5 cm paddles, about 1 cm with 20 × 20 cm). Borrowed 20 × 20 cm paddles are strongly preferred.
- Prompt C Phase 3 Smokes A–D run on the laptop first; the EC2 build becomes packaging.

**Decided 15 Dec, evening**

- No AWS for the Geant4 tier: calibration blocks (about 20 min on 8 cores) and the gold tier (about 1 h) run on the laptop in week 1, once Smoke E has fixed the production cut.
- Hits files stay truth (every particle reaching a plane, with pdg and kinetic energy); the detector response is a featurizer rule in CONTRACTS §8: charged secondaries above a stated threshold count, neutrinos never, photons not until a conversion model exists.
- Pending Smoke E's speed at the converged cut: tier B in Geant4 on one 64-vCPU spot instance instead of the fast engine, which would remove the Stream 2 calibration from the benchmark; and the pilot rerun in Geant4 for Figure 1.
- IAM Part A (root keys, MFA) still this week; Parts B and C only before tier B; the Batch setup is deferred, possibly for good. AWS total falls to about $300 (tier B, GPU days).

**Decided 15 Dec, night**

- Production cut 0.1 mm; 0.7 and 0.05 mm are the systematics pair. EM constructor: option 0 stays the default (option 4 costs 4.2× in speed for a 3.7% change in charged secondaries and θ² within 10%); option 4 is the systematic row.
- Tier B runs in Geant4. The fast engine produces no paper number: development engine and Highland reference for the closure figure only. WP1.4 leaves the critical path; the sub-GeV scattering gap and the absorbed fractions are recorded as closure findings, not fixed now.
- The targeted generator (WP1.2) comes forward in C++ before tier B: candidates sampled on the top plane's footprint plus 150 mm, kept only if their line crosses the lower station's footprint plus 150 mm, livetime booked from candidates drawn; closure against the untargeted run on per-column counts, θ² by momentum and yields per crossing; schema 0.2.0.
- Phase A replaces the pilot and the old gold tier and runs on the laptop, untargeted, about 26 h: A1 calibration blocks with the cut and EM extras at full statistics; A2 a deep delamination pair at 10 days of exposure per frame (64 windows × 10⁷); A3 the gold slice, six trajectories at tier-B exposure (8 × 10⁷ per state); A4 a deep healthy pair. Preconditions: prompt A steps 2 and 5, the resumable Geant4 runner with featurize-as-you-go and labels attached from gt. The fast engine runs one window per state on the slice for the closure figure.
- Secondary threshold 1.0 MeV as the stated detector-model default with a 0.5 / 2.0 MeV systematics scan; photons get a conversion-probability knob, default 0.
- Tier B venue: targeted Geant4 on one 64-vCPU spot instance (about three days, about $100, SSH and native build, no Batch) unless a 64-core machine is found by 22 Dec.

## The plan: two preprints, one experiment

v1 goes to arXiv on Jan 31, 2027 as the physics-first paper; v2 by Mar 15, 2027 adds Antares-Net trained on tier B, the tabletop detection, Stream 3 and the monthly-cadence subset. Both long jobs (tier B, the tabletop experiment) start now; if they land early they go into v1, and nothing in v1 waits for them.

*Chart: Tier B and the tabletop start now so v1 does not wait on them (Plan timeline, 15 Dec 2026 to 15 Mar 2027, 12 rows)*

The two long bars, tier B and the tabletop counting, start in the first two weeks and overlap everything else; the pre-registration diamond comes before any result is unblinded, and v1 ships on 31 Jan whatever has landed.

**Week 0, 15–21 Dec: unblock.** You: finish IAM Parts A–C, request the Spot quota (256 vCPUs), raise the budget alarm; send the two co-author invitations and one email to Glasgow asking for repeat scans of the 600 kg reference block; decide the tabletop hardware (borrow a two-paddle telescope from a cosmic-ray group in the city, else order two CosmicWatch-class paddles, a BME280 pressure/temperature sensor, and steel plates sized to the paddles per the 15 Dec prediction (10 cm for the fast change; about 3 cm for the slow one with 5 × 5 cm paddles, since 2 cm would take six weeks)). Claude Code: prompt A steps 1–6, then streaming featurisation. Claude: the three emails, the tabletop protocol, the pre-registration text, the theory section skeleton. Gate: 122 or more tests; corrosion has a chemical label; 50 of 50 honeycomb\_static stable; the featurizer carries exposure.

**Week 1, 22–28 Dec: pilot and image.** You: launch the pilot (one evening, overnight), send two h5s; run Phase A on the laptop (calibration with extras, the two deep pairs, the gold slice at tier-B exposure; about 26 h, no AWS; replaces the pilot), μ/s (prompt C phases 2–3). Claude Code: structure-level guarantee layer, baselines, harness, Figure 1 script. Claude: Figure 1, the bound overlay, κ. Gate: calibration blocks and gold tier done; Figure 1 exists; baselines run on the pilot under the guarantee.

**Week 2, 29 Dec–4 Jan: start the long jobs.** AWS: tier B in Geant4 with the targeted generator, on one 64-vCPU spot instance (about three days, about $100) unless a 64-core machine has appeared; no Batch. Phase A is already done on the laptop. Tabletop: build; baseline counting from 1 Jan with pressure and temperature logged every minute. Claude Code: GMDN download and nuisance fit, exposure-class tags. Claude: shower-yield fit and absorption closure from `hits_calib`, systematics table draft. Gate: tier B running, counting running, calibration done.

**Week 3, 5–11 Jan: gold tier and freeze.** Gold-tier featurization and the closure figure; no AWS. Pre-register on OSF before anything is unblinded: detector and baseline definitions, α and the guarantee construction, hashes of the test and OOD trajectory ids, the tabletop protocol with the dates of the staged changes. Claude Code: minimal Antares-Net and a training script for a cloud GPU. Claude: theory and methods sections. Gate: the timestamp exists; tier B lands about 11 Jan.

**Week 4, 12–18 Jan: results.** Train on tier B (2–3 GPU days). Gold tier featurized: fast-vs-Geant4 closure figure and the per-channel visibility horizon per degradation kind. Tabletop: first staged change on Jan 15, 2027 (10 cm plate, roughly a 10% rate drop), then the 2 cm plate (1–2%, weeks, for v2). Gate: money figure with bound and baselines (Antares-Net if trained), GMDN null figure, closure figure.

**Week 5, 19–25 Jan: write.** Full draft, a reviewer-attack pass against the table in the execution plan, co-authors review.

**Week 6, 26–31 Jan: ship v1.** Whatever is not done is cut, not delayed.

**Feb–Mar: v2.** Antares-Net ablations and OOD, the tabletop small-change detection, Stream 3 single-sided bound, monthly-cadence pilot subset, exposure classes in the datasheet, Glasgow data if it comes. NeurIPS D&B and the NSS/MIC abstract follow in May from v2.

**Risks, fallback already decided**

| Risk | Fallback |
| --- | --- |
| Geant4 speed collapses at a converged production cut | the Geant4 tier still fits the laptop at 50× slower; tier B stays on the fast engine with Stream 2 calibrated from the blocks |
| Tabletop hardware not in hand by 26 Dec | v1 carries the pre-registered protocol and the GMDN real null; the detection moves to v2 |
| Tier B late | v1's money figure is bound plus baselines, still a complete figure |
| Holidays slow the co-authors | Nothing on the critical path needs them before week 5 |

**Budget.** AWS about $200 in total (targeted tier B in Geant4 about $100, GPU about $80; Phase A, calibration and the gold slice run on the laptop); tabletop hardware $300–400 if bought, nothing if borrowed.

## Geant4 checklist

Nothing on the Geant4 side has run yet; the order below is the dependency order, and each gate blocks the next. Prompt C carries the same items as instructions for Claude Code.

**Gate 1, the build (never done)**

- [x] Apply the October patch; `bash scripts/validate_scenes.sh data_full/scenes` reports 3600 ok, 0 rejected (merged on `aws-launch`, 15 Dec)
- [ ] Build the arm64 image on the Graviton builder — deferred; needed only if tier B runs Geant4 on EC2, since the laptop runs the Geant4 tier
- [x] Smoke A: `traj_0001_t00`, 20,000 muons, hits file plus sidecar (laptop, 15 Dec)
- [x] Smoke B: `traj_0261_t10` with no overlap or GeomNav warnings (15 Dec)
- [x] Determinism: same scene and seed twice, byte-identical (15 Dec)
- [x] Tests pass locally, 190; `docker run … test -q` only if the image is ever built

**Gate 2, measure before spending**

- [ ] Muons per second per core into `batch.geant4_muons_per_sec`; below 20 means 20 windows of 250,000
- [ ] Six-plane acceptance in Geant4 (fast engine 9.7–9.8%; outside 7–10% is a stop)
- [ ] Partial events (upper station only) kept in the hits file; sidecar carries `n_absorbed`, `n_primaries`, livetime, six-plane crossings
- [ ] Secondary hits carry particle type and kinetic energy, else WP1.4 cannot be fitted
- [ ] Physics list, EM constructor, production cuts and step limiter pinned, recorded in every sidecar and in `docs/GEANT4_SETTINGS.md`; one block at two cuts shows the yields converged; one block at a second EM constructor for the systematics table

**Gate 3, the campaigns**

- [ ] Rehearsal: 6 calibration blocks at 20,000 muons, `campaign complete`, under $1; Cost Explorer next morning divided by 0.12 = real $/million
- [ ] Calibration blocks at 2 × 10⁷ each plus 3 systematics extras (about $30); `hits_calib` zipped with `summary.csv`
- [ ] Gold tier, 72 scenes × 5 × 10⁶ (about $120), sliced only after the honeycomb\_static regeneration and the label fix
- [ ] Featurize the gold tier into 6 `traj_*.h5`; disable the compute environment; no running instances

**Analyses off the Geant4 output (Claude, once the files arrive)**

- [ ] WP1.4 shower calibration: per-material yields, species, spectrum, attenuation, Z-scaling into `secondaries.DEFAULTS`, regression test, docstring dated
- [ ] WP1.5 absorption closure: stopped fraction per block within 10% between engines
- [ ] WP3.2 spectrum-mode κ: Geant4 against the Highland engine and the bound
- [ ] Closure figure (Fig. 2) and the per-channel visibility horizon per degradation kind

**Open, deferrable**

- [ ] Targeted generator in `MuonSampler` and the fast engine (WP1.2, schema 0.2.0), v1.1
- [ ] Delete the EcoMug line from `CONTRACTS.md` §5
- [ ] Tabletop prediction: paddles, pavers, 2 cm and 10 cm plates; expected rate and fractional drop, committed before the first plate goes on
- [ ] Tracking planes' own material: one Highland estimate for the systematics table; simulate only if it exceeds 10% of a concrete voxel's per-crossing scattering angle

## What would make it one of a kind

Papers remembered at the top level share four things: one claim nailed past argument, at least one real measurement, a systematics budget a hostile reader can check, and reproducibility. The seven changes below are ranked by how much each would move a reviewer; most are not more machine learning.

1. **One real measurement, however humble.** Two scintillator paddles in coincidence under a stack of concrete pavers, counting for a month; then a steel plate goes on and the count continues. A real film with a known onset, real temperature and gain drift, and a real detection delay for the sequential test. Transmission mode, not scattering tomography, stated as such. Two public datasets to check first for a real-scattering null: the Bilbao ice-block scattering measurements on Zenodo and a 2025 Mendeley set of per-layer muon positions every 10 seconds.
2. **The physics claim as the headline, two channels.** Scattering scales roughly with ρZ²/A, secondary production with ρZ/A; their ratio is a Z-meter, the dual-energy CT logic applied to concrete. The gold-tier blocks decide whether the second channel has the statistics to matter; either answer is a result, stated as the earliest-visibility horizon per channel per degradation kind. Engineering target: subsurface delamination before spalling. Reconcile the 2022 SVM rust-detection paper (30% rust at 30 days is bulk late-stage rust in a snapshot, not monthly increments).
3. **Two laws in the theory.** The rate law (T^(−3/2), the slope variance of linear regression, presented as a design rule) and a step-change law: minimax detection delay at false-alarm rate α scales like log(1/α) over the information rate, flux × Δ² (Lorden, Lai). Both quoted with the unknown-momentum factor κ; cancellation stated as exact in the mean and absent in the variance.
4. **Structure-level calibration, localise afterwards, anytime-valid.** The owner's false alarm is a false callout. Calibrating the maximum over voxels of the monotone score across stable structures gives the horizon guarantee without an 8,000× Bonferroni tax; a structure-level scan or GLR baseline calibrated identically keeps the comparison honest; an e-process gives P(ever a false alarm) ≤ α with no fixed horizon; e-value maps are the operator-facing output.
5. **Written like an instrument paper.** A systematics budget table (barometric, seasonal, Forbush, solar cycle, efficiency drift, alignment, temperature gain, spectrum uncertainty, geomagnetic cutoff Kolkata vs Nagoya) with size, model, control, residual; a figure showing where the guarantee breaks as each nuisance grows; pre-registration on OSF before the test set or any real data is touched; a kinetics closure of simulated time-to-cracking against published field data (Liu & Weyers, Vu & Stewart), signed by the civil co-author.
6. **Speak to the people who would deploy it.** Exposure classes (EN 206 XD/XS) and cover depths on the 300 trajectories; deployment geometry as a variable (two-sided lab, single-sided under a deck via Stream 3) with the bound for each; one number nobody has published: detector area × months per monitored square metre for an 18 mm delamination at 5% false callout and 90% power; monthly cadence in the final version.
7. **Position against the companies, not with them.** GScan showed deployment-ready detectors and a production fleet at Muographers 2026; Glasgow and Lynkeos run field trials on Transport Scotland's bridges. Compete on the open, derived, calibrated, real-data-validated foundation they will not publish; ask Glasgow for repeat scans of the 600 kg reference block; position Antares-Bench against the one public scattering dataset (μ-Net's, static and simulated).

The test of done: a reader can say in one sentence, "Here is the exposure budget for monitoring concrete with cosmic rays, derived, Geant4-verified, shown to hold on real cosmic-ray data, with a false-alarm rate you can sign." Everything that does not serve that sentence belongs in v2.

## Claude Code prompt A: follow-up to the architecture audit

Paste as one message after the audit report exists. It answers the report's questions for the author and sets the order of work; Claude Code reports back after step 1 and after step 4.

```markdown
# Antares — follow-up to the architecture audit

Read docs/ARCHITECTURE_AUDIT.md (your own report) first. This message answers its questions for the author and sets the order of work. Work on a branch. Commit after every numbered step with a message naming the step. Do not touch data_full/scenes until step 5 says so, and never run anything that touches AWS.

## 1. Repo state, before any code change
- `git add -A && git commit -m "WIP: state before audit follow-up"` so nothing uncommitted is lost.
- Find the September/October deliverables anywhere under ~/project_antares and ~/Downloads: `antares_2026-10-20.patch` and `project_antares_vega4d_2026-10-20.zip` (these contain the September changes), plus `antares_2026-09-21.patch`, `antares_2026-09-22.patch`, `scripts/aws_iam_setup.sh`, `docs/ANTARES_EXECUTION_PLAN.md`, `AWS_LAUNCH_RUNBOOK.md`. If found: `git checkout -b aws-launch`, `git apply --check -p1 ../antares_2026-10-20.patch`; on conflicts use `git apply --3way` and merge by hand, keeping both your earlier fixes and the patch; use the zip to compare files, never to overwrite the tree. If none are on disk, stop and tell me — I will re-download them.
- Also list data_full/hits_pilot and data_full/datasets_pilot (names and counts only) so I know whether the pilot ran.
- Done when: `pytest -q` ≥ 122 passed, `bash scripts/validate_scenes.sh data_full/scenes` → 3600 ok, `docs/ANTARES_EXECUTION_PLAN.md` present, committed. Report back here before continuing.

## 2. Labels
- Add `change_since_t0` = gt(t) ≠ gt(t0) per voxel, computed from the gt arrays (not by OR-ing `change_from_prev`), stored beside `change_from_prev`.
- Add per-trajectory onset times from the kinetics (`t_onset_days` for corrosion initiation, delamination, cracking, moisture, as applicable) to the manifest and the h5 attrs.
- Corrosion (decision: continuous labels). Store continuous per-voxel quantities in the gt: rust volume fraction (or steel mass-loss fraction), Δ scattering density vs t0, Δ effective Z vs t0. Derive two binary masks with thresholds stated in config: geometric change and chemical change. Keep the existing 5% geometric mask unchanged for continuity. First confirm the gt is rasterised from the scene JSON so this is a relabel; if it would change any scene JSON, stop and tell me.
- Done when: the audit_probes/ scripts are updated and pass; a corrosion trajectory has a non-empty chemical mask whose onset equals its kinetics onset; healthy has all-zero labels of every type.

## 3. Exposure and metadata into the h5
- Per window: n_primaries, six-plane crossings, livetime_days, seed, nuisance parameters applied. Per state: t_days, step_index. Per trajectory: trajectory_id, degradation_kind, kinetics parameters (icorr, L_max, world material), onset times. Document the names in CONTRACTS.md; bump the dataset schema version if the contract versions the h5 layout.
- Re-featurize the pilot if it ran (hits exist, so minutes).
- Done when: the loader round-trip probe prints all of these for a pilot h5.

## 4. Theory
- bound.py: z_α = Φ⁻¹(1 − α/m) (Bonferroni; Šidák acceptable), m = n_voxels × n_frames, default α = 0.05, m = 8,000 × 11; state one- vs two-sided and match it to the detectors' alternative. Crossings per column per day = flux.py × measured six-plane acceptance (0.097–0.098), one imported constant, never retyped. Static scattering density as an explicit input; the variance term uses total (static + dynamic) density.
- tests/test_theory.py pinning: z_α(0.05, 88,000) ≈ 4.87; crossings/column/day within 5% of 20,300; the bound degrades monotonically with static density; the T^(−3/2) and T^(−1/2) slopes where the sequential extension exists.
- Recompute the THEORY.md headline table from these constants, old numbers struck through and dated, and state the cancellation result precisely: static terms cancel exactly in the mean and remain in the variance.
- Done when: tests pass and THEORY.md shows the new numbers. Report back here.

## 5. honeycomb_static (decision: make it static)
- Find why moisture moves in 24/50 honeycomb_static trajectories (degradation.yaml, the trajectory sampler). Disable every time-varying process for that kind. Regenerate only the honeycomb_static trajectories, then prove the other 250 trajectories' scene and gt files are byte-identical (checksums before and after). Update the manifest's config_snapshot and record the regeneration in docs/. If the generator's RNG is shared across trajectories so that others would change, stop and tell me before regenerating.
- Rerun the 2 pilot honeycomb_static trajectories through the fast engine and re-featurize.
- Done when: all 50 honeycomb_static trajectories have all-zero change_since_t0 across all states; validate_scenes.sh still reports 3600 ok.

## 6. Time grid (decision: keep 12 states)
- Burn-in = all windows of state 0, documented as the per-structure calibration set. Detection delay reported in days from t_onset_days and quantised to one frame (331.8 days) — say so wherever it is printed. No regeneration for finer cadence now; note the monthly-cadence pilot subset as future work in the execution plan.

## 7. Only after 1–6 are committed: build WP4
Build the loader, Antares-Net, the guarantee layer, the four baselines and the evaluation exactly against the invariants I-1 … I-37 of the audit brief, one unit test per invariant in tests/, with the audit_probes/ scripts promoted to tests. Do not start before steps 1–6 are committed. When it is built, I will give you the audit brief again to run against it.
```

**Amendments of 15 Dec evening, apply when running prompt A:** step 1 is done by the merge (stay on `aws-launch`; the pilot is retired, so skip the re-featurize line in step 3 and run the loader round-trip on a Smoke A window from `data_full/hits_smoke`). Step 3 also carries the new sidecar fields (`flux_window_per_cm2_min`, `thrown_per_day`, `site_normalisation`, `wall_seconds`, the Geant4 physics list, EM option and production cut) into the h5 attrs, and implements the §8 detector-response rule in the featurizer (`features.secondary_ekin_min_mev` default 1.0; neutrinos never; `features.photon_conversion_prob` default 0). Step 4 uses thrown per day 6.37 × 10⁷ from the window integral, with acceptance as an explicit parameter defaulting to the Geant4 value 0.093, so the test pins crossings per column per day at about 14,800 (15,560 at 0.0977), not 20,300; z_α(0.05, 88,000) ≈ 4.87 stands. Step 5 also requires the geometry closure test to pass on the regenerated scenes. Step 7 waits until after prompt B, the Phase A runner and the targeted generator; WP4 is built against Phase A's Geant4 h5s.

## Claude Code prompt B: queue additions after steps 1–6

Add to Claude Code's queue once prompt A has reported back on step 1; it runs after steps 1–6 and before step 7.

```markdown
After steps 1–6: (a) streaming featurisation — `vega4d-simulate --features-only` writing [K, 49, 20, 20, 20] per scene plus exposure attrs, byte-identical to the hits path on the pilot slice, with a 1% hits QC sample; (b) a guarantee layer calibrated on the structure-level statistic (max over voxels of a monotone score), conformal with the finite-sample quantile, plus an e-process variant, both with state-0 burn-in; (c) baselines: frame-pair z-test, per-voxel CUSUM/GLR with Bonferroni, and a structure-level scan calibrated exactly like (b); (d) `scripts/fetch_gmdn.py` + nuisance fit writing the nuisance block for the campaign YAML; (e) `exposure_class` per trajectory in the manifest from its chloride parameters; (f) a logger and analysis script for a two-paddle coincidence counter with pressure/temperature columns. Tests for each; report after (a) and after (c).
```

The original audit brief (I-1 to I-37, the probes, the report format) is in the chat of 15 Dec and is the specification Claude Code builds WP4 against in step 7; it will be re-run as an audit once WP4 exists.

## Claude Code prompt C: Geant4 tier

Paste after Claude Code has reported back on prompt A step 1. Phase 1 can run in parallel with prompt A steps 2–6; Phases 2–5 wait for a yes at each gate.

```markdown
# Antares — Geant4 tier: build gate, measurements, calibration campaigns

## 0. What this is for, and the rules

The Geant4 tier buys physics, not statistics. It exists to (1) measure per-material secondary-shower yields so the fast engine's Stream 2 can be calibrated (WP1.4 — today `src/vega4d/fastsim/secondaries.py` is a placeholder by its own docstring); (2) close the scattering model against the Highland engine and the theory bound in spectrum mode (κ, WP3.2); (3) verify the absorbed/stopped fraction the fast engine reports (0.5% of thrown primaries, WP1.5); (4) produce the 72-scene gold tier (`configs/campaign_gold_geant4.yaml`, 6 trajectories × 12 states × 5 × 10⁶ primaries) for the fast-vs-Geant4 closure figure and the per-channel visibility horizon; and (5) predict the tabletop experiment before it is measured. The C++ app in `sim/` has never been compiled against a real Geant4 install. Everything below is in dependency order; do not skip a gate.

Rules:
- Phase 1 is local and offline. Phases 2–5 touch EC2, ECR and Batch: before any command that creates a cloud resource or costs money, print what it will do, the task count and the estimated cost, and wait for my explicit "yes" in this chat. `--dry-run` first, always, in the same session.
- Profiles: `vega4d-admin` only for `scripts/aws_batch_setup.sh` and the operator policy; `vega4d-operator` for everything else. Never print, log or commit a credential; never read `~/.aws/credentials`.
- Builder commands run over SSH only if I have given you `BUILDER=ubuntu@<ip>` and said yes; otherwise print them for me to run and wait for the output.
- Nothing under `data_full/` is deleted or rewritten except the new directories named below. No `git push`.
- Commit after every numbered step. Report at the end of each phase in three lines: what changed, the numbers measured, anything you decided yourself. Stop and ask at every item marked STOP.

Read before changing anything: `CONTRACTS.md` (§1 geometry, §5 generator, §6 hits, §8 featurizer drop rule), `schemas/`, `sim/main.cc`, `sim/include/*.hh`, `sim/src/*.cc`, `docker/Dockerfile`, `docker/entrypoint.sh`, `scripts/aws_bootstrap.sh`, `scripts/aws_batch_setup.sh`, `aws/submit_campaign.py`, `aws/fetch_results.py`, `aws/aws_config.yaml`, `scripts/estimate_campaign.py`, `scripts/make_calibration_scenes.py`, `scripts/slice_manifest.py`, `scripts/validate_scenes.sh`, `scripts/test_cpp.sh`, `docs/CAMPAIGN_RUNBOOK.md`, `AWS_LAUNCH_RUNBOOK.md`, `src/vega4d/physics/flux.py`.

Exposure constants you will need: source plane 2.4 m × 2.4 m at z = +2500 mm (the top tracking plane is at +800 mm) → 8.3 × 10⁷ thrown primaries per day (`flux.py`); fast-engine six-plane acceptance 9.7–9.8% measured; block half-width 500 mm; planes 0–2 upper, 3–5 lower; 400 voxel columns. Geant4 11.2.2, image `vega4d:<sha>` and `:latest`, `linux/arm64` end to end.

## Phase 0 — preconditions (verify, do not redo)
- October patch present: `scripts/validate_scenes.sh`, `scripts/test_cpp.sh` with GCC-13 tolerance, the C++ defect clipping that matches Python's. `bash scripts/validate_scenes.sh data_full/scenes` → `3600 ok, 0 rejected`. If the validator rejects anything, STOP: the clipping is the fix, never the generator, because the ground truth was rasterised from the Python geometry.
- `pytest -q` ≥ 122 passed.
- Record whether the label fix and the honeycomb_static regeneration from the earlier follow-up are committed; the gold manifest in step 13 must be sliced after both.

## Phase 1 — code that must land before any Geant4 run (local)

1. **Hits contract.** Check what `sim/` writes per hit against `CONTRACTS.md` §6. Required for the analyses: `event_id`, `plane_id`, `is_primary`, position, direction, and for every hit `pdg` and `ekin_mev` (energy deposit too if the planes record it). Events that reach only the upper station must be written, not dropped: §8's drop happens in the featurizer, never in the simulator. If columns are missing, add them in C++ and in the fast engine so both engines write the same file; update §6 and the schema; version the change (a minor bump; the 0.2.0 bump stays reserved for the targeted generator). Done when a unit test reads a hits file from each engine and asserts the same columns and that partial events are present.

2. **Sidecar.** Both engines write the same `.meta.json` with at least: `scene_id`, `engine`, `seed`, `n_primaries`, `n_six_plane`, `n_upper_only`, `n_absorbed`, `n_secondaries`, `n_hits_primary`, `equivalent_livetime_days` (from `flux.py`), `six_plane_acceptance`, wall seconds, git sha, and for Geant4 the version, physics list, EM constructor, production cuts per region, step limit if any, generator type and spectrum bounds. The featurizer already carries sidecar fields into the h5; make sure these names are the ones it reads. Done when a test checks every key on a fast-engine run and a schema check exists for the Geant4 one.

3. **Physics settings, pinned and overridable.** Find the physics list constructor, the EM constructor and every `SetCuts`/`SetProductionCut` in `sim/`. Expose them as command-line flags with recorded defaults (`--physics-list`, `--em-option`, `--cut-mm`, optional per-region cut for the block), write every value into the sidecar, and document the defaults and the reasons in a new `docs/GEANT4_SETTINGS.md`. The production cut controls the secondary yields WP1.4 fits, so it is chosen by convergence (step 12 runs two cuts), not by habit. Done when the smoke sidecar shows the values and `docs/GEANT4_SETTINGS.md` exists.

4. **Determinism.** The task seed must seed both the muon generator and the Geant4 random engine. If the app is multi-threaded, make the output order deterministic (sort by `event_id`, `plane_id`, hit index before writing). Add a test to `scripts/test_cpp.sh` that runs the same scene and seed twice and diffs the gzipped CSV after sorting → identical. Done when the test exists; it runs for real in step 9.

5. **Contract §5.** Delete the unimplemented EcoMug line (locked in September, never done) and note in `sim/include/MuonSampler.hh` that `gaisser_plane` is the only generator; `gaisser_targeted` is WP1.2, not started.

6. **Measurement script.** `scripts/measure_run.py <hits.csv.gz> <meta.json>` prints: muons/s per core, six-plane fraction, upper-only fraction, absorbed fraction, secondaries per 10⁴ primaries by species, mean primary hits per plane, and the equivalent livetime. Make `scripts/estimate_campaign.py` accept `--acceptance` so the gold-tier budget can use the Geant4 number instead of the fast engine's. Done when it runs on an existing fast-engine hits file.

7. **Campaign extras.** In the calibration manifest add three cheap extra tasks for systematics: `calib_CAGE` at a second production cut, `calib_CAGE` at a second EM constructor, `calib_CONCRETE` at the second cut, 2 × 10⁶ primaries each, with the overrides carried through `aws/submit_campaign.py` and `docker/entrypoint.sh` as per-task arguments. Done when the dry run shows 9 tasks and the overrides appear in each task's command.

8. **Tabletop prediction.** Build `scripts/tabletop_predict.py`: two scintillator paddles (default 5 × 5 cm, alternative 20 × 20 cm), vertical separation (default 12 cm), a concrete slab above (default 25 cm), a steel plate above that (0, 2, 10 cm). Compute the coincidence rate per hour and the fractional rate change per plate from the Gaisser–Guan spectrum over the paddle acceptance with the minimum energy to traverse the overburden (CSDA ranges for concrete and steel); propagate a ±10% spectrum normalisation and the range-table uncertainty into the fractional change (normalisation cancels in the ratio, say so). Then add a `tabletop` mode to the Geant4 app or a small standalone Geant4 program under `sim/tabletop/` with the same geometry to check the Python numbers at 10⁶ primaries. Write both results, dated, into `docs/TABLETOP_PREDICTION.md` with the expected detection time at α = 0.05 for each plate given the predicted rate. This is pre-registered: it must be committed before the first plate goes on.

9. **Gold-manifest guard.** `scripts/slice_manifest.py` warns and refuses to write a gold manifest if `data_full/scenes/campaign_manifest.json`'s `config_snapshot` predates the honeycomb_static regeneration record in `docs/`, unless `--force`. Done when the guard is tested.

End of Phase 1: report, then wait.

## Phase 2 — builder and image (first contact between the C++ and Geant4)

10. USER: create `vega4d-builder` in us-east-1 — Ubuntu 22.04 arm64, `c7g.4xlarge`, 120 GiB gp3, instance profile with `AmazonEC2ContainerRegistryPowerUser`, On-Demand. Give me `BUILDER=ubuntu@<ip>` or run the commands I print.
11. On the builder: install docker, git, unzip, python3-yaml, the arm64 AWS CLI; `aws sts get-caller-identity` works from the instance profile; clone the committed branch; `bash scripts/aws_bootstrap.sh us-east-1`. It must build `linux/arm64`, verify the architecture, push `:latest` and `:<sha>`. If `sim/` fails to compile, STOP: copy the first error verbatim into the report and do not attempt a fix that changes physics, geometry or output format without asking; fixes to includes, CMake, deprecated API names and warnings-as-errors are yours to make, each in its own commit. Done when both URIs print; write the sha-tagged URI into `aws/aws_config.yaml → ecr_image` on the laptop and commit.

## Phase 3 — smoke runs and measurements (on the builder, under $1)

12. Smoke A: `traj_0001_t00`, 20,000 primaries, seed 1 → hits + sidecar; run `scripts/measure_run.py` on it. Smoke B: `traj_0261_t10` (one of the 64 formerly rejected cracks), 2,000 primaries → exit 0, no `overlap` or `GeomNav` warnings anywhere in the log — the only proof the clipping code runs. Smoke C: the determinism test from step 4, for real. Smoke D: `docker run --rm vega4d:latest test -q` → all passed. Smoke E: `calib_CAGE` at 2 × 10⁵ primaries at the default cut and at the second cut; report secondaries per 10⁴ primaries by species for both — if they differ by more than 10%, the default cut is not converged: STOP and tell me.
13. Numbers that leave this phase: muons/s per core → `aws/aws_config.yaml → batch.geant4_muons_per_sec` (below 20 → `campaign.windows: 20`, `campaign.muons_per_window: 250000`); Geant4 six-plane acceptance (expect a little under the fast engine's 9.8%; outside 7–10% is a STOP) → the gold-tier comments and `estimate_campaign.py --acceptance`; upper-only and absorbed fractions; confirmation that partial events and `pdg`/`ekin_mev` are in the file; the sidecar complete. Record all of it in `docs/CAMPAIGN_RUNBOOK.md` and `docs/GEANT4_SETTINGS.md`. Rerun `estimate_campaign.py --engine geant4 --mups <measured> --acceptance <measured>` for the calibration blocks and the gold tier and put the two budget lines in the report.
14. USER: terminate the builder after the report. The image lives in ECR; nothing else is needed from the instance.

## Phase 4 — Batch (laptop, operator profile)

15. `AWS_PROFILE=vega4d-admin bash scripts/aws_batch_setup.sh --dry-run`, then for real after my yes; job-role ARN → config; render and attach the operator policy; `export AWS_PROFILE=vega4d-operator` and never use admin again in this session. `aws batch describe-job-queues --job-queues vega4d-queue` → ENABLED, VALID.
16. Dry runs for the rehearsal, the calibration campaign (6 blocks + 3 extras) and the gold tier; paste the three budget lines in the report and wait.
17. Rehearsal: 6 calibration blocks × 1 × 20,000 → `fetch_results.py` says `campaign complete`, `no integrity problems found`. USER: next morning read Cost Explorer for yesterday's EC2 Spot and divide by 0.12 — that is the real $/million primaries. STOP if it is more than 3× the throughput model's line: the window sizing changes before anything larger runs.
18. Calibration campaign: 6 blocks at 2 × 10⁷ plus the 3 extras → fetch to `data_full/hits_calib`; run `measure_run.py` on every window and write `data_full/hits_calib/summary.csv` (per block and per override: species yields, absorbed fraction, six-plane fraction, mean θ² at the lower planes). Zip `hits_calib` for me.
19. Gold tier, only after step 17's number checked out and Phase 0 confirmed the regeneration and label fix are in: re-slice `gold_manifest.json` (`--per-kind 1`, guard from step 9), dry run, then submit after my yes. Fetch to `data_full/hits_gold`; on exit 3, `--resubmit-tasks data_full/hits_gold/_missing_tasks.json` with identical seeds and fetch again. Featurize with `configs/campaign_gold_geant4.yaml` → 6 `traj_*.h5` in `data_full/datasets_gold` carrying the sidecar fields.
20. Park: `aws batch update-compute-environment --compute-environment vega4d-spot-ce --state DISABLED`; `describe-instances` running → `[]`; USER deletes the admin access key.

## Phase 5 — hand-offs and what stays open

21. Deliver to me: the Smoke A sidecar, `docs/GEANT4_SETTINGS.md`, `docs/TABLETOP_PREDICTION.md`, `hits_calib.zip` with `summary.csv`, the six gold `traj_*.h5`, and the Phase 3 measurement table. The shower-yield fit into `secondaries.DEFAULTS` (WP1.4), the absorption closure (WP1.5) and the spectrum-mode κ (WP3.2) are done on my side from those files; do not start them.
22. Leave open and listed in `docs/ANTARES_EXECUTION_PLAN.md`: the targeted generator in `MuonSampler` and the fast engine (WP1.2, schema 0.2.0, with the closure test on per-column six-plane counts per unit livetime); the tracking planes' own material (give one Highland estimate of the extra scattering for a stated plane thickness and material in `docs/GEANT4_SETTINGS.md`; simulate it only if that estimate exceeds 10% of a concrete voxel's per-crossing scattering angle).

STOP conditions, collected: validator rejects a scene; compile error; overlap or GeomNav warning; determinism diff; cut convergence worse than 10%; muons/s below 5; acceptance outside 7–10%; any rehearsal child FAILED (`describe-jobs` output into the report); rehearsal cost more than 3× the model; `fetch_results.py` integrity problems after one repair pass.
```

## This week, and what goes to whom

Six actions this week, about three hours of your time in total; everything else runs through Claude Code and Claude.

- [ ] IAM Parts A–C from the earlier message, then `aws sts get-caller-identity --profile vega4d-operator`
- [ ] Service Quotas: Spot vCPUs to 256; Budgets: alarm to $500
- [ ] Reply "go" in the chat for the three drafted emails (statistician, civil engineer, Glasgow)
- [ ] Ask one cosmic-ray group in the city for a telescope loan; order the paddles and the BME280 sensor if there is no yes by Friday Dec 19, 2026
- [ ] Paste prompt A into Claude Code; when it reports back on step 1, add prompt B to its queue and paste prompt C
- [ ] Open the audit's diagram page and tell Claude Code to fix anything wrong in it

**Hand-offs to Claude, in order**

| When | What | Used for |
| --- | --- | --- |
| Week 1 | Two pilot h5s (`traj_0002.h5`, `traj_0006.h5`) and the measured μ/s and six-plane acceptance | Figure 1, the bound overlay, window sizing |
| Week 1 | Smoke A sidecar | Check against the budget lines before calibration runs |
| Week 2 | `hits_calib.zip` with `summary.csv` | Shower-yield fit, absorption closure, κ |
| Week 2–3 | GMDN fit output; first week of tabletop counts | Systematics table; nuisance model check |
| Week 3–4 | Six gold `traj_*.h5` | Closure figure, per-channel visibility horizon |
| Week 4 | Trained-model outputs on the test split, if tier B landed | Money figure |

**What Claude writes for you:** the three emails, the tabletop protocol, the pre-registration text, the theory and methods sections, the systematics table, the shower-yield fit and closures from the Geant4 files, Figure 1 and the money figure.

**Key file locations:** repo `~/project_antares/vega4d`; audit `docs/ARCHITECTURE_AUDIT.md`; plan `docs/ANTARES_EXECUTION_PLAN.md` (once the October patch is in); runbooks `docs/CAMPAIGN_RUNBOOK.md`, `AWS_LAUNCH_RUNBOOK.md`; tier configs `configs/campaign_{pilot_fastsim,bulk_fastsim,gold_geant4}.yaml`; theory `src/vega4d/theory/bound.py`, `docs/THEORY.md`; paper source in the Overleaf zip (add it to the repo under `paper/`).

## Addendum, 15 Dec 2026 (late): Phase A as it will be launched

**Throughput on the laptop (M4, 4 performance + 6 efficiency cores), Geant4, cut 0.1 mm, EM option 0.**

| Jobs | Total muons/s | Per job | Whole plan (818 windows, 8.18e9 primaries) |
| --- | --- | --- | --- |
| 1 | 11,441 | 11,441 | — |
| 4 | 29,696 | 7,424 | 77.1 h |
| 6 | 33,030 | 5,505 | 69.3 h |
| 8 (10-minute probe) | 41,994 | 5,249 | 54.5 h |
| 10 | 45,184 | 4,518 | 50.7 h |

The 8-job row is the 10-minute probe; the others are 75-second runs. One job alone reaches the planning figure, but it does not multiply by eight on this machine, so **Phase A is 54.5 h at 8 jobs, not 26 h.**

**Order: A1, A2, A4, A3** (was A1, A2, A3, A4). At 8 jobs: A1 with the cut and EM extras done after about 1.6 h, A2 after about 10 h, A4 after about 18.5 h, A3 after 54.5 h. A3 still reuses windows 0–7 of the A2 and A4 scenes, so the plan stays at 818 windows (8.18e9 primaries; disk about 15.5 GB). The run is resumable and stops cleanly on Ctrl-C.

**A2 pair.** Scan of `change_from_prev` in the gt arrays of all 50 delamination trajectories, largest consecutive pair per trajectory: traj_0002 has its largest step at states (3, 4) with 123 changed voxels; the overall best is traj_0062 (3, 4) with 174. That is within a factor 2 (ratio 1.41), so A2 stays on traj_0002 and uses **states 3 and 4, 123 changed voxels**; no seventh trajectory in A3. A4 (traj_0006, healthy) takes the same two states. The earlier choice (states 0 and 2, the onset step) had one changed voxel.

**GMDN nuisance fit** (Nagoya, vertical channel, uncorrected, 2023–2025, 24,648 valid hours; `configs/nuisance_gmdn.yaml`):

- barometric coefficient −0.1327 ± 0.0011 %/hPa; pressure sd 6.4 hPa, annual amplitude 5.1 hPa, semidiurnal 0.72 hPa
- rate: seasonal amplitude 1.93 %, diurnal 0.20 %
- residual after the fit: 0.897 % hourly against 0.059 % Poisson; 0.852 % daily with lag-one autocorrelation 0.869
- Forbush-like drops above 2 %: 2.67 per year
- the residual is dominated by slow drifts, not counting noise; the atmospheric-temperature correction is the next fit

**Exposure class.** Each trajectory carries `exposure_class` from its surface chloride: below 1.0 % → XD1, below 1.5 % → XD2, otherwise XD3; `no_chloride` for the four kinds without a chloride parameter. These boundaries are placeholders: EN 206 defines the XD classes by environment, not by a chloride number, and the civil co-author sets the mapping. Current counts: corrosion 24 XD2 / 26 XD3, delamination 27 XD2 / 23 XD3, the other 200 `no_chloride`.

**While Phase A runs:** single-process work only, no C++ builds, no full test suites. The fast-engine closure run (`configs/campaign_gold_fastsim_closure.yaml`) waits until Phase A is finished and runs at 1e6 per window with one job.

**Nuisance model, extended the same night** (`configs/nuisance_gmdn.yaml`, `configs/nuisance_gmdn_temperature.yaml`):

| Fit (Nagoya V, 2023–2025) | Barometric, %/hPa | Temperature, %/K | Seasonal amp. | Daily residual | Drift φ per day |
| --- | --- | --- | --- | --- | --- |
| pressure + annual | −0.133 ± 0.007 | — | 1.93 % | 0.852 % | 0.868 |
| pressure + T_eff + annual | −0.156 ± 0.008 | −0.278 ± 0.033 | 0.25 % | 0.733 % | 0.899 |
| pressure + T_eff, no annual | −0.165 ± 0.010 | −0.273 ± 0.014 | — | 0.749 % | 0.902 |

- Errors are the drift-robust ones (30-day clusters); the plain least-squares errors (±0.001 %/hPa, ±0.003 %/K) assume independent hours and are too small by a factor 6–10.
- T_eff is the mass-weighted mean temperature from NCEP-NCAR Reanalysis 1 above Nagoya (sd 5.7 K).
- The temperature term explains the season (annual amplitude 1.93 % → 0.25 %) and removes part of the fast residual (faster than 7 days: 0.38 % → 0.27 %), but the slow part stays: 0.73 % daily, correlation time about 9 days, hourly residual 0.78 % against 0.06 % Poisson.
- The drift block is AR(1) on the daily residual: φ 0.868, stationary sd 0.852 % (variance 0.725 %²), innovation sd 0.423 % without temperature; φ 0.899, sd 0.732 %, innovation 0.321 % with it. AR(1) is an approximation: the measured autocorrelation falls faster than φ^k out to 10 days (0.22 against 0.34) and then sits near 0.25 at 20–27 days.

## Addendum, 18 Dec 2026: Phase A complete, targeted generator closed

**Phase A** finished: 818 of 818 windows, 57.3 h, 8.18e9 primaries, no failed window and no geometry warning.

- Verified: 6 gold files [12, 8, 49, 20, 20, 20] and the two deep pairs [2, 64, 49, 20, 20, 20] (states 3 and 4 of traj_0002 and traj_0006); labels, S × K exposure rows and attributes complete; windows 0–7 of the deep pairs bit-identical to the gold files. Six-plane fraction 0.0937–0.0939 on every trajectory.
- Backup: `data_full/backups/phaseA_2026-12-18.tar.zst`, 13.63 GB, with SHA256SUMS.
- Tests after the run: pytest 317 passed, C++ all passed.
- A1 summary: `data_full/phaseA/summary/summary.csv` (and `.md`). Charged secondary tracks on the lower planes per 1e4 thrown: cage 197.9 (cut 0.7 mm: 195.1, cut 0.05 mm: 198.0, EM option 4: 192.7), concrete 200.1, wet 199.6, honeycomb 201.1, rust 181.1, steel 153.3. Absorbed fraction 0.92 % concrete, 0.99 % cage, 1.34 % rust, 2.58 % steel.
- Reviewer pack: `data_full/reviewer_pack/phaseA_reviewer_pack.zip`, 11.7 MB.
- Two gaps found while packing: the feature tensors hold the mean scattering angle per voxel, not mean θ² (the pack adds θ² for the deep pairs from the 1 % kept hits); and the corrosion and crack trajectories of the gold slice (traj_0001, traj_0003) have zero voxels in `change` and `change_since_t0` in all 12 states.

**Targeted generator (WP1.2, sidecar schema 0.2.0)**, `gaisser_targeted`, Geant4 only: candidates on the top plane's footprint + 150 mm, kept if the line crosses the lower station's footprint + 150 mm and comes through the source plane; `--nmuons` counts candidates; livetime booked from candidates over 36,100 cm². 23.9 % of candidates are tracked.

Closure on traj_0001_t00: targeted 4.192e7 candidates (10,011,812 tracked, 1.050 days) against a fresh untargeted run of 2e7 (0.314 days) and Phase A's 8e7 (1.255 days).

| Check | Result |
| --- | --- |
| Six-plane per day | targeted 5,978,733 ± 2,387; untargeted 5,985,272 ± 4,367 |
| Per-column counts per unit livetime, against Phase A | χ² 374.0 / 399 (p = 0.81); rate ratio 0.9999 ± 0.0007 |
| The same against the fresh untargeted run | χ² 386.1 / 399 (p = 0.67); rate ratio 0.9991 ± 0.0011 |
| Per-voxel counts against Phase A | χ² 8169.6 / 7999 (p = 0.09) |
| θ² by momentum, 7 bins from 0.2 to 500 GeV/c | median and mean pulls all within ±1.5 |
| Secondary tracks per six-plane crossing, lower planes | charged ratio 1.0011 ± 0.0020; photons 1.0012 ± 0.0011 |
| The same, upper planes | charged 0.9999 ± 0.0031; photons 1.0099 ± 0.0031 |
| Livetime per core-second, 8 jobs | 2.20× the untargeted generator |

- Two small differences: the share of six-plane muons below 0.5 GeV/c at plane 2 is 1.3 % lower in the targeted run (3.3 σ; 0.06 % of all six-plane muons), which is what the 150 mm margin is expected to lose; upper-plane photons are 1 % higher (3 σ on a Poisson error that is a lower bound).
- The speed-up is 2.2×, not the 3× assumed on 15 Dec: tier B in Geant4 is about 3,200 core-hours targeted against 7,100 untargeted.
- **Finding:** the 2.4 m source plane at z = +2500 mm cuts off 32 % of the straight lines that cross all six planes (steep tracks whose origin lies outside the plane). Phase A and the targeted generator both carry this cut, so their six-plane rate per day is about 0.68 of what an open sky gives. `gaisser_targeted_open` drops the cut; it is built and unit-tested but used for nothing. Decision open: whether tier B uses it.
- The fast-engine closure run (`campaign_gold_fastsim_closure.yaml`, 1e6 per window, one job) was started on 18 Dec and writes to `data_full/gold_fastsim_closure`.
- Not done: the Antares-Bench first slice (`docs/ANTARES_BENCH_DESIGN.md` is not in the repo) and the push (the repo has no remote).
