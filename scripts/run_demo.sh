#!/usr/bin/env bash
# =============================================================================
# Vega-4D end-to-end demo on the fast engine (no Geant4, no Docker, no AWS).
#
#   scripts/run_demo.sh
#
# genscenes -> simulate (fastsim) -> featurize -> pytest, on
# configs/campaign_demo.yaml (2 trajectories x 4 steps x 2 windows x 2000
# muons). Minutes on a laptop. Artifacts land under data/.
# =============================================================================
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-python3}"

step() { printf '\n=== %s ===\n' "$*"; }

step "1/5 install: pip install -e \".[dev]\""
if "$PY" -m pip install -e ".[dev]"; then
    :
else
    echo "WARNING: pip install failed — falling back to PYTHONPATH=src." >&2
    echo "         (Fallback assumes numpy/scipy/h5py/pyyaml/pandas + pytest are already installed.)" >&2
    export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
fi

# Invoke the console entry points through the interpreter so the demo also
# works when pip's script directory (e.g. ~/.local/bin) is not on PATH, or in
# the PYTHONPATH fallback. These are the same mains as the vega4d-* CLIs
# (pyproject [project.scripts]).
genscenes() { "$PY" -c 'from vega4d.scenes.cli import main; raise SystemExit(main())' "$@"; }
simulate()  { "$PY" -c 'from vega4d.fastsim.cli import main; raise SystemExit(main())' "$@"; }
featurize() { "$PY" -c 'from vega4d.features.cli import main; raise SystemExit(main())' "$@"; }

CONFIG=configs/campaign_demo.yaml
SCENES=data/scenes
HITS=data/hits
DATASETS=data/datasets

step "2/5 vega4d-genscenes --config $CONFIG --out $SCENES"
genscenes --config "$CONFIG" --out "$SCENES"

step "3/5 vega4d-simulate --engine fastsim --scenes $SCENES --out $HITS"
simulate --engine fastsim --scenes "$SCENES" --out "$HITS"

step "4/5 vega4d-featurize --scenes $SCENES --hits $HITS --out $DATASETS"
featurize --scenes "$SCENES" --hits "$HITS" --out "$DATASETS"

step "5/5 pytest -q"
"$PY" -m pytest -q

step "demo artifacts"
n_scenes=$(find "$SCENES" -name '*.json' ! -name 'campaign_manifest.json' 2>/dev/null | wc -l | tr -d ' ')
n_gt=$(find "$SCENES" -name '*_gt.npz' 2>/dev/null | wc -l | tr -d ' ')
n_hits=$(find "$HITS" -name 'hits_*.csv.gz' 2>/dev/null | wc -l | tr -d ' ')
echo "scenes:   $SCENES ($n_scenes scene json, $n_gt ground-truth npz, + campaign_manifest.json)"
echo "hits:     $HITS ($n_hits window files + .meta.json sidecars)"
echo "datasets: $DATASETS"
find "$DATASETS" -name 'traj_*.h5' -print 2>/dev/null || true
[ -f "$DATASETS/norm_stats.json" ] && echo "$DATASETS/norm_stats.json"
echo
echo "Done. Data flow: docs/PIPELINE.md — formats: CONTRACTS.md — Geant4/AWS: docs/BUILD.md, docs/AWS.md"
