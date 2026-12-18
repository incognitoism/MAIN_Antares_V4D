<!-- README.md — public repository: antares-muography/antares -->
<!-- Items marked TBD are filled at release time by bench/package.py or by hand. -->

<p align="center">
  <img src="docs/assets/antares-banner.svg" alt="Antares — from snapshots to films" width="720"><!-- TBD: banner -->
</p>

<h1 align="center">Antares</h1>

<p align="center">
  <b>From snapshots to films:</b> sequential change detection with coverage guarantees<br>
  for continuous muon tomographic monitoring of reinforced concrete.
</p>

<p align="center">
  <a href="https://arxiv.org/abs/TBD"><img alt="arXiv: Antares" src="https://img.shields.io/badge/arXiv-Antares%20(2027)-b31b1b?logo=arxiv"></a>
  <a href="https://arxiv.org/abs/2604.03741"><img alt="arXiv: SA-DSVN" src="https://img.shields.io/badge/arXiv-2604.03741%20(paper%201)-b31b1b?logo=arxiv"></a>
  <a href="https://doi.org/10.5281/zenodo.TBD"><img alt="Zenodo DOI" src="https://img.shields.io/badge/Antares--Bench-DOI%20TBD-1682D4?logo=zenodo"></a>
  <a href="https://huggingface.co/datasets/antares-muography/antares-bench"><img alt="Hugging Face" src="https://img.shields.io/badge/%F0%9F%A4%97%20Hub-antares--bench-ffcc4d"></a>
</p>
<p align="center">
  <a href="LICENSE"><img alt="Code: Apache-2.0" src="https://img.shields.io/badge/code-Apache--2.0-blue"></a>
  <a href="DATASHEET.md"><img alt="Data: CC BY 4.0" src="https://img.shields.io/badge/data-CC%20BY%204.0-lightgrey"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="Geant4 11.3.2" src="https://img.shields.io/badge/Geant4-11.3.2-4b8bbe">
  <a href="https://github.com/antares-muography/antares/actions"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/antares-muography/antares/ci.yml?label=CI"></a>
  <img alt="Tests" src="https://img.shields.io/badge/tests-314%20passing-brightgreen">
</p>

---

> **The idea in one breath.** Imaging a reinforced-concrete structure with cosmic-ray muons is hard because the rebar cage is the loudest thing in the picture — and it never changes. So stop taking pictures and take a film: leave the passive detector in place, image month after month, and subtract. Everything static cancels in the mean; what survives is what changed. Antares is the exposure budget for that instrument, derived and Geant4-verified; a detector with a false-alarm rate you can sign; and the public benchmark to test both.

> ⚠️ **What this repository does not claim.** The change signal is simulation-only. The real-data components are the GMDN cosmic-ray null series and (from v1.1) a tabletop paddle experiment. 50 mm voxels, two-sided detector access. Nothing here is evidence about a real structure.

## 📌 At a glance

| Component | What it is | Status |
|---|---|---|
| **Vega-4D** | Simulator in which the paper-1 block *ages* along cited civil-engineering kinetics (chloride ingress → corrosion → rust expansion → delamination → cracking → moisture). Two engines with one output format (`CONTRACTS.md`): **Geant4** (`sim/`, production, 11.3.2) and the **fast Highland engine** (`src/vega4d/fastsim`, pure Python, for development, closure tests and theory validation — never a paper number) | ✅ Phase A complete, 8.2 × 10⁹ primaries |
| **Detectability theory** | Closed-form exposure budget: two-epoch bound, rate law ∝ T^(−3/2), step-change delay law, family-wise correction, systematic floor | 🛠 constants corrected Dec 2026 |
| **Antares-Net** | Paper-1 dual-stream encoder per window → causal temporal module → monotone per-voxel change score | 🚧 WP4 |
| **Guarantee layer** | Structure-level conformal / e-process test: P(any false alarm over the horizon \| stable structure) ≤ 5 % | 🚧 WP4 |
| **Antares-Bench** | Trajectories, measurement-channel features, change labels, exposure metadata, nuisance series, calibration blocks, baselines | 📦 v0.1 preview with arXiv v1 |

## 🛰️ Pipeline

```mermaid
flowchart LR
  A["🧱 Scenes<br/><code>vega4d-genscenes</code><br/>300 trajectories × 12 states"] --> B["☄️ Simulate<br/>Geant4 11.3.2<br/>FTFP_BERT · EM opt 0 · 0.1 mm"]
  B --> C["🧮 Featurize<br/>measurement channels only<br/>[K, C, 20, 20, 20]"]
  C --> D["🧠 Antares-Net<br/>causal temporal · monotone score"]
  D --> E["🛡️ Guarantee layer<br/>5 % horizon-wise FWER"]
  C --> F["📦 Antares-Bench<br/>release + harness"]
  T["📐 Theory<br/><code>bound.py</code>"] -.-> E
  N["🌦️ Nuisance model<br/>GMDN · NCEP"] -.-> C
```

## 🚀 Quick start

**Today** (development tree, branch `aws-launch`):

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q                                   # 317 tests

# end-to-end demo with the fast Highland engine (seconds; development only)
vega4d-genscenes --config configs/campaign_demo.yaml --out data/scenes
vega4d-simulate --engine fastsim --scenes data/scenes --out data/hits
vega4d-featurize --scenes data/scenes --hits data/hits --out data/datasets

# Geant4 engine, native build (Geant4 11.3.2 installed; see docs/BUILD.md)
source /usr/local/bin/geant4.sh
cmake -S sim -B sim/build && cmake --build sim/build
bash scripts/test_cpp.sh

# a production campaign, resumable, featurize-as-you-go
python -m vega4d.fastsim.cli --engine geant4 --campaign configs/campaign_phaseA.yaml \
  --jobs 8 --features-only --keep-hits 0.01 --resume
```

**At v0.1** (with the Antares-Bench preview): `uv sync` for one locked environment, then `make data VERSION=v0.1`, `make verify`, `make figures`. Every figure in the paper will be produced by `make figures` and nothing else, with hashes in `figures/figure_hashes.json`; CI will run it on `tests/minidata/` (two trajectories, under 50 MB) on every push.

<details>
<summary>Re-simulate a scene with the pinned Geant4 image</summary>

```bash
docker build -t antares-geant4 .                      # Geant4 11.3.2, datasets checksummed
docker run --rm -v "$PWD/data:/work/data" antares-geant4 \
  sim --scene data/scenes/traj_0002_t03.json --nmuons 10000000 --seed 1 \
      --out data/hits/traj_0002_t03_w000.csv.gz
```

Same scene + same seed = byte-identical hits (tested). Docker and AWS Batch are the packaging path; the Geant4 tier itself ran natively on a laptop.
</details>

## 📚 Documents

Read `CONTRACTS.md` before changing anything: it fixes the geometry (§1), the generator (§5), the hits file (§6) and the featurizer rules (§8) that both engines must honour.

| Document | What it is |
|---|---|
| `docs/ANTARES_EXECUTION_PLAN.md` | Campaign plan, exposure arithmetic, work packages, decisions (Sept 2026, with dated corrections) |
| `docs/ARCHITECTURE_AUDIT.md` | The 15 Dec 2026 audit against invariants I-1…I-37 |
| `docs/PROJECT_RECORD.md` | Running record: state, decisions, numbers, dated addenda |
| `docs/ANTARES_BENCH_DESIGN.md` | Public dataset and repository design |
| `docs/GEANT4_SETTINGS.md` | Physics list, EM constructor, production-cut convergence, speed |
| `docs/THEORY.md` | Bound, constants, cancellation statement, systematics table, closure findings |
| `docs/TABLETOP_PREDICTION.md` | Pre-registered prediction for the paddle experiment |
| `docs/CAMPAIGN_RUNBOOK.md` | Smoke tests, measurements, Phase A results |
| `docs/BUILD.md` | Building the Geant4 application (native and Docker) |
| `docs/AWS.md`, `docs/AWS_LAUNCH_RUNBOOK.md` | Batch campaigns — parked; kept for a possible tier B on EC2 |

## 📦 Antares-Bench

### Releases

| Version | Ships with | Contents | Size |
|---|---|---|---|
| **v0.1** preview | arXiv v1 | 6 trajectories (one per kind) at 1.26 days/state · two deep frame pairs at 10 days/frame · 6 calibration blocks + 3 systematics runs (full hits) · GMDN + NCEP nuisance series · baselines | ~1.3 GB features, ~12 GB calibration hits |
| **v1.0** benchmark | arXiv v2 | 270 trajectories (30 sealed) · targeted generator · Hugging Face mirror | ~45 GB float32 |
| **v1.1** real data | conference versions | tabletop paddle logs with monitor pair · pre-registration DOI · leaderboard | + < 1 GB |

### What a trajectory file holds

```text
traj_0002.h5
├── /features                 [S, K, C, 20, 20, 20]  float32   S states · K windows · C measurement channels
├── /channels                 name · stream · unit · measurable · normalisation
├── /labels/current_state     [S, 20, 20, 20]  uint8           paper-1 six-class mask
├── /labels/change_from_prev  [S, 20, 20, 20]  bool
├── /labels/change_since_t0   [S, 20, 20, 20]  bool            the monotone target
├── /labels/geometric, /chemical, /continuous/{rust_fraction, delta_density, delta_Z}
├── /exposure                 per window: primaries · six-plane crossings · livetime_days · seed · thrown_per_day
├── /nuisance                 per window: flux modulation · plane efficiencies · alignment jitter actually applied
└── attrs                     kind · exposure_class · t_days · onset times · kinetics · Geant4 settings · code SHA
```

**Measurement, not truth.** Benchmark inputs are quantities six tracking planes can record. Per-muon energy loss, true energy deposits and particle identities — which paper 1 used — live in a separate `oracle/` tree that the loader refuses to feed to a model. `schema/channels_paper1.json` marks each of the 49 original channels *measurement* or *truth*, with the reason.

**Labels are attached, never baked.** Relabelling is a new labels file, not a re-simulation.

### Tasks

| | Task | Metric | Guarantee |
|---|---|---|---|
| **T1** | Sequential change detection (structure-level alarm) | FAR over the horizon on the stable set · power and delay vs degradation rate · empirical FAR ≤ nominal | ✅ 5 % horizon-wise |
| **T2** | Localisation at alarm | IoU against `change_since_t0` · centroid error | — |
| **T3** | Current-state segmentation (paper-1 compatible) | Dice / IoU per class | — |
| **T4** | Nuisance robustness | FAR under each injected nuisance block; exposure at which the guarantee breaks | — |
| **T5** | Real null (v1.1) | FAR on GMDN-derived and tabletop series | — |

Every number is quoted **at a stated exposure** (1, 2, 4, 8 windows per state, or the 10-day deep frames). Thresholds may be calibrated only on stable trajectories from the train split plus each structure's own burn-in state.

### Loader

```python
from antares.data import Bench

bench = Bench("data/antares-bench-v0.1")
train = bench.split("train")                       # by trajectory; OOD and sealed are exclusions
x, meta = bench.windows("traj_0002", state=3, k=8)  # one aggregation rule for k windows
stable = bench.stable_set()                        # defined by labels, not by kind name
bench.load("traj_0002", channels=["dE"])           # raises: 'dE' is a truth channel
```

## 🔬 Physics settings

| Setting | Value | Where it is argued |
|---|---|---|
| Geant4 | 11.3.2, FTFP_BERT, `G4EmStandardPhysics` (option 0); option 4 as the systematic row | `docs/GEANT4_SETTINGS.md` |
| Production cut | 0.1 mm (converged: 0.7 / 0.1 / 0.05 mm agree within 2.4 %) | `docs/GEANT4_SETTINGS.md` |
| Generator | Gaisser–Guan, 0.2–500 GeV, zenith ≤ 70°, 2.4 m plane at z = +2500 mm | `CONTRACTS.md §5` |
| Flux bookkeeping | livetime from the generated window's own integral, 0.768 µ/cm²/min → 6.37 × 10⁷ thrown per day; site normalisation as an explicit factor | `src/vega4d/physics/flux.py` |
| Geometry closure | C++ clipped solids vs Python labels: 0 of 20 480 000 sub-points differ on 40 scenes | `tests/test_geometry_closure.py` |
| Detector response | charged secondaries ≥ 1.0 MeV; neutrinos never; photons via a conversion-probability knob (default 0) | `CONTRACTS.md §8` |
| Nuisance model | GMDN Nagoya 2023–2025: barometric −0.156 %/hPa, temperature −0.278 %/K (NCEP effective temperature), residual drift 0.73 %/day, autocorrelation 0.90 | `configs/nuisance_gmdn_temperature.yaml` |

> Flux-normalisation drift cancels to first order in the **scattering** channel (mean θ² per crossing does not depend on how many muons arrive); it hits **count** channels in full. The systematics table in `docs/THEORY.md` has one column for each.

## 🧪 Reproducibility, enforced

- **Determinism**: same scene and seed → byte-identical hits (CI).
- **Provenance**: every release file carries code SHA, Geant4 version, physics list, EM option, cut, generator, flux normalisation, seed; `bench/verify.py` checks every SHA-256 before `make figures` runs.
- **Audit invariants I-1…I-37** (causality of the temporal module, monotonicity by construction, weight sharing, split disjointness, measurability guard, train-only normalisation) each have a test.
- **Documents of record** ship with the code: `docs/ARCHITECTURE_AUDIT.md`, `docs/PROJECT_RECORD.md`, `docs/PREREGISTRATION.md` (OSF DOI TBD), `KNOWN_ISSUES.md`.

## 🗺️ Repository map

```text
antares/
├── src/vega4d/        physics · scenes · fastsim · features · theory · campaign      simulator, featurizer, theory, runner
├── sim/               Geant4 C++ application · sim/tabletop/ · sim/tools/validate_scenes
├── src/antares/       data (public loader) · models · guarantee · baselines · eval
├── bench/             download.py · verify.py · package.py · make_splits.py · leaderboard/
├── configs/           campaign_*.yaml · nuisance_*.yaml · model_*.yaml · detector_*.yaml
├── scripts/           measure_run.py · tabletop_predict.py · fetch_gmdn.py · fetch_ncep_temperature.py · paddle_*.py
├── tests/             unit · invariants · closures · tests/minidata/
├── docs/              THEORY.md · GEANT4_SETTINGS.md · TABLETOP_PREDICTION.md · DATASHEET.md · PREREGISTRATION.md · …
├── paper/             main.tex · references.bib · figures/ · make_figures.py
└── .github/workflows/ ci.yml · image.yml · release.yml
```

## 🧭 Roadmap

- [x] Vega-4D generator, kinetics, 3 600 scenes
- [x] Geant4 build, smoke tests, cut convergence, EM systematic
- [x] Geometry closure (labels = simulated solids)
- [x] Flux bookkeeping corrected; nuisance model fitted to GMDN + NCEP
- [ ] Phase A: calibration blocks, deep frame pairs, gold slice *(running)*
- [ ] WP4: loader, Antares-Net, guarantee layer, baselines, evaluation
- [ ] Targeted generator → tier B (300 trajectories)
- [ ] Tabletop experiment: pre-registered prediction → measurement
- [ ] v0.1 preview → v1.0 benchmark → v1.1 real data

## 🧾 Citation

```bibtex
@article{dasgupta2027antares,
  title   = {From Snapshots to Films: Sequential Change Detection with Coverage Guarantees
             for Continuous Muon Tomographic Monitoring of Reinforced Concrete},
  author  = {Dasgupta, Parthiv and Agarwal, Sambhav and TBD},
  journal = {arXiv preprint arXiv:TBD},
  year    = {2027}
}

@article{dasgupta2026sadsvn,
  title   = {Shower-Aware Dual-Stream Voxel Networks for Structural Defect Detection
             in Cosmic-Ray Muon Tomography},
  author  = {Dasgupta, Parthiv and Agarwal, Sambhav and Dutta, Palash and Karmakar, Raja and Goswami, Sudeshna},
  journal = {arXiv preprint arXiv:2604.03741},
  year    = {2026}
}
```

Please cite the **data version** you used (`Antares-Bench v0.1`, DOI TBD); results on different versions are not comparable. `CITATION.cff` carries both references.

## 🙏 Acknowledgements

The Geant4 Collaboration, for the toolkit this instrument is built on. The Global Muon Detector Network, for the Nagoya hourly data behind the real-data null. NOAA PSL for the NCEP–NCAR Reanalysis 1 profiles used for the atmospheric-temperature correction. Compute: one laptop and about $200 of cloud.

## 📬 Contact & contributing

Issues and pull requests are welcome; see `CONTRIBUTING.md`. For the sealed-set evaluation or dataset questions: `dasguptaparthiv@gmail.com` <!-- TBD: org address -->.
Heritage Institute of Technology, Kolkata.

<p align="center"><sub>Code Apache-2.0 · Data CC BY 4.0 · Built to be checked, not believed.</sub></p>