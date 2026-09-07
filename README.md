# Vega-4D

Degradation-resolved cosmic-ray muon tomography simulation workbench: the data engine
for the paper *"From Snapshots to Films: Sequential Change Detection for Continuous
Muon Tomographic Monitoring of Reinforced Concrete."*

Two interchangeable physics engines produce identical output formats (see `CONTRACTS.md`):

1. **`sim/` — Geant4 application** (high fidelity: full multiple Coulomb scattering,
   secondary electromagnetic showers). Built via Docker (`docker/`) locally or on AWS Batch (`aws/`).
2. **`src/vega4d/fastsim` — fast Highland engine** (pure Python: Gaussian MCS transport +
   parameterized secondaries). Runs anywhere in seconds; used for pipeline development,
   closure tests, and the theory-bound validation. *Not* a substitute for Geant4 results
   in the paper.

Pipeline: `vega4d-genscenes` (degradation trajectories → scene JSONs + ground truth)
→ `vega4d-simulate` / `vega4d_sim` (muon transport → hits CSVs)
→ `vega4d-featurize` (PoCA voxelization → 9-ch scattering + 40-ch shower tensors → HDF5).

Quick start (fast engine):

```bash
pip install -e ".[dev]"
vega4d-genscenes --config configs/campaign_demo.yaml --out data/scenes
vega4d-simulate --engine fastsim --scenes data/scenes --out data/hits
vega4d-featurize --scenes data/scenes --hits data/hits --out data/datasets
pytest
```

Geant4 engine: see `docs/BUILD.md` (Docker) and `docs/AWS.md` (Batch campaigns).

Read `CONTRACTS.md` before changing anything.
