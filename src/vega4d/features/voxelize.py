"""Voxelised feature tensors (contract section 8) from one hits file.

Stream 1 — scattering, float32 [9, 20, 20, 20], accumulated at the PoCA voxel
(mean over the voxel's accepted events, except channel 8):

    0 theta_x   1 theta_y   2 theta_total   3 dx   4 dy
    5 delta_e   6 track_length_ratio (path/chord proxy)
    7 primary edep summed over planes   8 raw event count

Stream 2 — shower, float32 [40, 20, 20, 20]: per accepted event a 40-vector,
mean-accumulated at the same PoCA voxel. Channel layout (0-based):

    0..35   6 planes x [e- count, gamma count, e+ count,
                        sum edep of secondaries, sigma_xy, sigma_t]
            (plane p occupies channels 6p .. 6p+5)
    36      total secondary edep over all planes (documented filler — the
            contract enumerates only 39 channels for a 40-tensor; its literal
            channel numbers "37 asymmetry, 38 edep ratio, 39 total count" are
            honoured as 0-based indices below, leaving index 36 free)
    37      shower asymmetry (upper - lower)/(upper + lower) secondary counts
    38      secondary/primary edep ratio
    39      total secondary count

Conventions: sigma_xy = sqrt(var(x) + var(y)) and sigma_t = std(t), population
(ddof=0) statistics over that event/plane's secondary hits, 0 when fewer than
2 hits. Ratios with zero denominators are 0.

Detector response (contract section 8): the hits file is truth; what a plane
detects is decided here by :func:`detected_secondaries`. A secondary counts
when it is charged and has ``ekin_MeV >= secondary_ekin_min_mev`` (default
1.0). Neutrinos and neutral hadrons never count. A photon counts with
probability ``photon_conversion_prob`` (default 0: the gamma channels stay
zero); the draw is a hash of (event, track, plane), so it is reproducible and
independent of row order.

Voxel mapping (contract section 1): i = floor((x + 500)/50), valid 0..19;
x = -500 -> 0, x = +499.9 -> 19, x = +500 is OUTSIDE (right-open intervals).
Flat index = i*400 + j*20 + k. Events whose PoCA falls outside the block are
dropped and QC-counted.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .. import BLOCK_HALF_MM, VOXEL_MM, VOXEL_N, UPPER_PLANE_IDS
from . import poca, tracks

__all__ = [
    "DEFAULT_RESPONSE",
    "detected_secondaries",
    "WindowAccumulator",
    "S1_CHANNELS",
    "S2_CHANNELS",
    "voxel_indices",
    "featurize_window",
]

S1_CHANNELS = 9
S2_CHANNELS = 40
_N3 = VOXEL_N**3
_SEC_PDGS = (11, 22, -11)  # per-plane count channel order: e-, gamma, e+


#: Detector-model defaults (configs: ``features:`` block; CONTRACTS section 8).
DEFAULT_RESPONSE = {"secondary_ekin_min_mev": 1.0, "photon_conversion_prob": 0.0}

_NEUTRINOS = (12, 14, 16)
_CHARGED = (11, 13, 15, 211, 321, 2212, 3112, 3222, 3312, 3334)
_ION_MIN = 1_000_000_000  # nuclear codes 100ZZZAAAI


def _hash_uniform(event_id, track_id, plane_id) -> np.ndarray:
    """Deterministic uniform [0,1) per (event, track, plane): splitmix64."""
    x = (np.asarray(event_id, dtype=np.uint64) * np.uint64(0x9E3779B97F4A7C15)
         + np.asarray(track_id, dtype=np.uint64) * np.uint64(0xBF58476D1CE4E5B9)
         + np.asarray(plane_id, dtype=np.uint64) * np.uint64(0x94D049BB133111EB))
    x ^= x >> np.uint64(30)
    x *= np.uint64(0xBF58476D1CE4E5B9)
    x ^= x >> np.uint64(27)
    x *= np.uint64(0x94D049BB133111EB)
    x ^= x >> np.uint64(31)
    return (x >> np.uint64(11)).astype(np.float64) / float(1 << 53)


def detected_secondaries(
    hits: pd.DataFrame,
    secondary_ekin_min_mev: float = DEFAULT_RESPONSE["secondary_ekin_min_mev"],
    photon_conversion_prob: float = DEFAULT_RESPONSE["photon_conversion_prob"],
) -> tuple[pd.DataFrame, dict]:
    """Apply the section 8 detector response rule to the non-primary rows.

    Returns the detected secondary rows and a count of what was dropped."""
    sec = hits[hits["is_primary"] == 0]
    apdg = sec["pdg"].abs().to_numpy()
    ekin = sec["ekin_MeV"].to_numpy(dtype=float)
    neutrino = np.isin(apdg, _NEUTRINOS)
    photon = apdg == 22
    charged = np.isin(apdg, _CHARGED) | (apdg >= _ION_MIN)
    above = ekin >= float(secondary_ekin_min_mev)
    keep = charged & above
    if photon_conversion_prob > 0.0 and photon.any():
        u = _hash_uniform(sec["event_id"].to_numpy(), sec["track_id"].to_numpy(),
                          sec["plane_id"].to_numpy())
        keep |= photon & above & (u < float(photon_conversion_prob))
    counts = {
        "n_secondary_rows": int(len(sec)),
        "n_secondary_detected": int(keep.sum()),
        "n_sec_neutrino": int(neutrino.sum()),
        "n_sec_photon": int(photon.sum()),
        "n_sec_photon_detected": int((keep & photon).sum()),
        "n_sec_neutral_other": int((~charged & ~photon & ~neutrino).sum()),
        "n_sec_charged_below_threshold": int((charged & ~above).sum()),
    }
    return sec[keep], counts


def voxel_indices(pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Map points [n, 3] mm to flat voxel indices; returns (flat_idx, inside).

    Voxel (i, j, k) covers the right-open cube [-500+50i, -450+50i) mm etc.
    (contract section 1); ``flat = i*400 + j*20 + k``. ``inside`` is False for
    any coordinate outside [-500, +500) — such events must be dropped.
    """
    pts = np.atleast_2d(np.asarray(pts, dtype=float))
    ijk = np.floor((pts + BLOCK_HALF_MM) / VOXEL_MM).astype(np.int64)
    inside = np.all((ijk >= 0) & (ijk < VOXEL_N), axis=1)
    ijk_c = np.clip(ijk, 0, VOXEL_N - 1)
    flat = ijk_c[:, 0] * VOXEL_N * VOXEL_N + ijk_c[:, 1] * VOXEL_N + ijk_c[:, 2]
    return flat, inside


def _mean_scatter(values: np.ndarray, flat: np.ndarray, counts: np.ndarray) -> np.ndarray:
    """Mean-accumulate per-event channel values [n_ch, n_ev] onto voxels."""
    n_ch = values.shape[0]
    acc = np.zeros((n_ch, _N3))
    for c in range(n_ch):
        np.add.at(acc[c], flat, values[c])
    with np.errstate(divide="ignore", invalid="ignore"):
        acc = np.where(counts > 0, acc / counts, 0.0)
    return acc


def _line_point(a_x, a_y, b_x, b_y, z):
    return np.stack([a_x + b_x * z, a_y + b_y * z, np.full_like(a_x, z)], axis=1)


def _stream2_vectors(sec_all: pd.DataFrame, events: pd.DataFrame) -> np.ndarray:
    """Per-event Stream 2 raw 40-vectors [40, n_ev] for the given fitted events.

    ``sec_all`` holds the DETECTED secondary rows (see detected_secondaries)."""
    n_ev = len(events)
    vec = np.zeros((S2_CHANNELS, n_ev))
    ev_index = pd.Index(events["event_id"].to_numpy())

    sec = sec_all[sec_all["event_id"].isin(ev_index)]
    upper_counts = np.zeros(n_ev)
    lower_counts = np.zeros(n_ev)
    sec_edep_total = np.zeros(n_ev)
    sec_count_total = np.zeros(n_ev)

    if not sec.empty:
        for p in range(6):
            sp = sec[sec["plane_id"] == p]
            base = 6 * p
            if sp.empty:
                continue
            g = sp.groupby("event_id")
            # counts by species
            for off, pdg_code in enumerate(_SEC_PDGS):
                cnt = sp[sp["pdg"] == pdg_code].groupby("event_id").size()
                cnt = cnt.reindex(ev_index, fill_value=0).to_numpy(dtype=float)
                vec[base + off] = cnt
            edep = g["edep_MeV"].sum().reindex(ev_index, fill_value=0.0).to_numpy()
            vec[base + 3] = edep
            # population spreads; 0 for < 2 hits
            var_x = g["x_mm"].var(ddof=0).reindex(ev_index).to_numpy()
            var_y = g["y_mm"].var(ddof=0).reindex(ev_index).to_numpy()
            std_t = g["t_ns"].std(ddof=0).reindex(ev_index).to_numpy()
            nhits = g.size().reindex(ev_index, fill_value=0).to_numpy()
            sigma_xy = np.sqrt(np.nan_to_num(var_x) + np.nan_to_num(var_y))
            sigma_t = np.nan_to_num(std_t)
            vec[base + 4] = np.where(nhits >= 2, sigma_xy, 0.0)
            vec[base + 5] = np.where(nhits >= 2, sigma_t, 0.0)

            plane_counts = nhits.astype(float)
            if p in UPPER_PLANE_IDS:
                upper_counts += plane_counts
            else:
                lower_counts += plane_counts
            sec_edep_total += edep
            sec_count_total += plane_counts

    tot = upper_counts + lower_counts
    with np.errstate(divide="ignore", invalid="ignore"):
        asym = np.where(tot > 0, (upper_counts - lower_counts) / tot, 0.0)
    prim_edep = events["edep_primary_sum"].to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(prim_edep > 0, sec_edep_total / prim_edep, 0.0)

    vec[36] = sec_edep_total  # documented extra (see module docstring)
    vec[37] = asym            # contract "37 shower asymmetry"
    vec[38] = ratio           # contract "38 secondary/primary edep ratio"
    vec[39] = sec_count_total # contract "39 total secondary count"
    return vec


_QC_KEYS = ("n_events_seen", "n_dropped_missing_planes", "n_fitted", "n_poca_outside",
            "n_parallel", "n_accepted", "n_secondary_rows", "n_secondary_detected",
            "n_sec_neutrino", "n_sec_photon", "n_sec_photon_detected",
            "n_sec_neutral_other", "n_sec_charged_below_threshold")


class WindowAccumulator:
    """Feature sums of one window, fed with hits in pieces.

    ``add(df)`` takes a DataFrame of hits holding COMPLETE events (every row of
    an event in the same piece) and events in ascending ``event_id`` order
    across pieces; ``finalize()`` returns ``(s1, s2, qc)``.

    Feeding a window in one piece or in many gives bit-identical tensors: the
    per-voxel sums are accumulated event by event in ``event_id`` order in
    float64 either way, and divided by the counts once at the end. This is
    what lets the simulation runner featurize a 10^7-muon window as the engine
    produces it, without the hits ever being held in memory or on disk.
    """

    def __init__(
        self,
        secondary_ekin_min_mev: float = DEFAULT_RESPONSE["secondary_ekin_min_mev"],
        photon_conversion_prob: float = DEFAULT_RESPONSE["photon_conversion_prob"],
    ) -> None:
        self.response = {"secondary_ekin_min_mev": float(secondary_ekin_min_mev),
                         "photon_conversion_prob": float(photon_conversion_prob)}
        self.counts = np.zeros(_N3)
        self.s1_sum = np.zeros((S1_CHANNELS - 1, _N3))
        self.s2_sum = np.zeros((S2_CHANNELS, _N3))
        self.qc = {k: 0 for k in _QC_KEYS}
        self._last_event = None

    def add(self, df: pd.DataFrame) -> None:
        if df.empty:
            return
        first = int(df["event_id"].min())
        if self._last_event is not None and first <= self._last_event:
            raise ValueError(
                f"pieces must hold complete events in ascending event_id order "
                f"(got event {first} after {self._last_event})")
        self._last_event = int(df["event_id"].max())

        events, qc = tracks.fit_tracks(df)
        for k, v in qc.items():
            self.qc[k] += int(v)
        sec, sec_counts = detected_secondaries(df, **self.response)
        for k, v in sec_counts.items():
            self.qc[k] += int(v)
        if events.empty:
            return

        p_in = _line_point(
            events["ax_in"].to_numpy(), events["ay_in"].to_numpy(),
            events["bx_in"].to_numpy(), events["by_in"].to_numpy(), 0.0,
        )
        p_out = _line_point(
            events["ax_out"].to_numpy(), events["ay_out"].to_numpy(),
            events["bx_out"].to_numpy(), events["by_out"].to_numpy(), 0.0,
        )
        d_in = np.stack(
            [events["bx_in"].to_numpy(), events["by_in"].to_numpy(),
             np.ones(len(events))], axis=1,
        )
        d_out = np.stack(
            [events["bx_out"].to_numpy(), events["by_out"].to_numpy(),
             np.ones(len(events))], axis=1,
        )
        res = poca.poca_lines(p_in, d_in, p_out, d_out)
        self.qc["n_parallel"] += int(res["parallel"].sum())

        flat, inside = voxel_indices(res["poca"])
        self.qc["n_poca_outside"] += int((~inside).sum())
        if not np.any(inside):
            return

        acc_events = events.loc[inside].reset_index(drop=True)
        flat = flat[inside]
        pv = res["poca"][inside]
        self.qc["n_accepted"] += int(len(acc_events))

        # track_length_ratio: (entry->PoCA->exit path) / (entry->exit chord)
        entry = _line_point(
            acc_events["ax_in"].to_numpy(), acc_events["ay_in"].to_numpy(),
            acc_events["bx_in"].to_numpy(), acc_events["by_in"].to_numpy(),
            +BLOCK_HALF_MM,
        )
        exit_ = _line_point(
            acc_events["ax_out"].to_numpy(), acc_events["ay_out"].to_numpy(),
            acc_events["bx_out"].to_numpy(), acc_events["by_out"].to_numpy(),
            -BLOCK_HALF_MM,
        )
        path = np.linalg.norm(pv - entry, axis=1) + np.linalg.norm(exit_ - pv, axis=1)
        chord = np.linalg.norm(exit_ - entry, axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            tlr = np.where(chord > 0, path / chord, 1.0)

        np.add.at(self.counts, flat, 1.0)
        s1_vals = np.stack(
            [
                acc_events["theta_x"].to_numpy(),
                acc_events["theta_y"].to_numpy(),
                acc_events["theta_total"].to_numpy(),
                acc_events["dx"].to_numpy(),
                acc_events["dy"].to_numpy(),
                acc_events["delta_e"].to_numpy(),
                tlr,
                acc_events["edep_primary_sum"].to_numpy(),
            ]
        )
        for c in range(S1_CHANNELS - 1):
            np.add.at(self.s1_sum[c], flat, s1_vals[c])
        s2_vals = _stream2_vectors(sec, acc_events)
        for c in range(S2_CHANNELS):
            np.add.at(self.s2_sum[c], flat, s2_vals[c])

    def finalize(self) -> tuple[np.ndarray, np.ndarray, dict]:
        counts = self.counts
        with np.errstate(divide="ignore", invalid="ignore"):
            s1_mean = np.where(counts > 0, self.s1_sum / counts, 0.0)
            s2_mean = np.where(counts > 0, self.s2_sum / counts, 0.0)
        s1_full = np.concatenate([s1_mean, counts[None, :]], axis=0)
        s1 = s1_full.reshape(S1_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N).astype(np.float32)
        s2 = s2_mean.reshape(S2_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N).astype(np.float32)
        return s1, s2, dict(self.qc)


def featurize_window(
    hits,
    secondary_ekin_min_mev: float = DEFAULT_RESPONSE["secondary_ekin_min_mev"],
    photon_conversion_prob: float = DEFAULT_RESPONSE["photon_conversion_prob"],
) -> tuple[np.ndarray, np.ndarray, dict]:
    """Full window pipeline: hits (path or DataFrame) -> (s1, s2, qc).

    Returns Stream 1 float32 [9,20,20,20], Stream 2 float32 [40,20,20,20] and
    the QC dict (event bookkeeping per contract section 8, including what the
    detector response rule kept and dropped).
    """
    df = tracks.load_hits(hits) if not isinstance(hits, pd.DataFrame) else hits
    acc = WindowAccumulator(secondary_ekin_min_mev, photon_conversion_prob)
    acc.add(df)
    return acc.finalize()
