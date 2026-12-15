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
    p.add_argument("--config", default=None,
                   help="campaign YAML to snapshot into attrs; its features: block sets "
                        "the detector response")
    p.add_argument("--labels", default=None,
                   help="directory with *_gtx.npz and labels_manifest.json (default: the "
                        "scenes directory, else its sibling labels_ext)")
    p.add_argument("--secondary-ekin-min-mev", type=float, default=None,
                   help="detector response: minimum kinetic energy of a counted charged "
                        "secondary (default features.secondary_ekin_min_mev, else 1.0)")
    p.add_argument("--photon-conversion-prob", type=float, default=None,
                   help="detector response: probability that a photon counts "
                        "(default features.photon_conversion_prob, else 0)")
    return p


def response_from_config(cfg: dict | None) -> dict:
    """Detector response from a campaign config's ``features:`` block."""
    from .voxelize import DEFAULT_RESPONSE

    out = dict(DEFAULT_RESPONSE)
    feats = (cfg or {}).get("features", {}) or {}
    for k in out:
        if k in feats:
            out[k] = float(feats[k])
    return out


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    snapshot = None
    if args.config:
        import yaml

        with open(args.config) as fh:
            snapshot = yaml.safe_load(fh) or {}
    response = response_from_config(snapshot)
    if args.secondary_ekin_min_mev is not None:
        response["secondary_ekin_min_mev"] = args.secondary_ekin_min_mev
    if args.photon_conversion_prob is not None:
        response["photon_conversion_prob"] = args.photon_conversion_prob
    try:
        paths = build_all(args.scenes, args.hits, args.out, snapshot, args.labels, response)
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for p in paths:
        print(f"[vega4d-featurize] wrote {Path(p)}")
    print(f"[vega4d-featurize] done: {len(paths)} trajectory dataset(s) -> {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
