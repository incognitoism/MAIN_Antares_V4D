"""``vega4d-featurize`` — hits + scenes -> per-trajectory HDF5 (contract section 10).

    vega4d-featurize --scenes data/scenes --hits data/hits --out data/datasets \
                     [--config configs/campaign_demo.yaml]

Trajectory/step/window layout is taken from ``campaign_manifest.json`` written
by ``vega4d-genscenes``; without it the tool falls back to scanning scene JSON
meta blocks and finally to parsing scene/hit filenames (see features.dataset).
The optional campaign YAML is stored verbatim (as JSON) in each HDF5's
``config`` attribute.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .dataset import build_all

__all__ = ["main", "build_parser"]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="vega4d-featurize",
        description="Vega-4D feature extraction: hits CSVs -> trajectory HDF5 datasets",
    )
    p.add_argument("--scenes", required=True, help="scene directory (JSON + GT npz + manifest)")
    p.add_argument("--hits", required=True, help="hits directory (hits_*.csv.gz)")
    p.add_argument("--out", required=True, help="output directory for traj_*.h5")
    p.add_argument("--config", default=None, help="campaign YAML to snapshot into attrs")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    snapshot = None
    if args.config:
        import yaml

        with open(args.config) as fh:
            snapshot = yaml.safe_load(fh) or {}
    try:
        paths = build_all(args.scenes, args.hits, args.out, snapshot)
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for p in paths:
        print(f"[vega4d-featurize] wrote {Path(p)}")
    print(f"[vega4d-featurize] done: {len(paths)} trajectory dataset(s) -> {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
