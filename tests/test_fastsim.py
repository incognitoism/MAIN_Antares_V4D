"""Tests for the fast engine: Highland closure, adapters, determinism, physics sanity.

All geometry here is injected through synthetic material functions — no
dependency on vega4d.scenes (Agent B) — exactly as the transport contract
requires.
"""

import gzip
import json

import numpy as np
import pandas as pd
import pytest

from vega4d import BLOCK_HALF_MM
from vega4d.fastsim import engine, transport
from vega4d.fastsim.cli import main as simulate_main
from vega4d.features import tracks, voxelize
from vega4d.physics import highland, materials

IDS = materials.DEFAULT_MATERIAL_IDS
AIR, CONCRETE, STEEL = IDS["AIR"], IDS["CONCRETE"], IDS["STEEL"]


def concrete_slab_ids(pts: np.ndarray) -> np.ndarray:
    """Vectorised id fn: infinite-lateral pure concrete slab |z| <= 500, else air."""
    ids = np.full(len(pts), AIR, dtype=np.uint8)
    ids[np.abs(pts[:, 2]) <= BLOCK_HALF_MM] = CONCRETE
    return ids


def steel_cube_ids(pts: np.ndarray) -> np.ndarray:
    """Concrete slab with a central 10 cm STEEL cube (|x|,|y|,|z| <= 50 mm)."""
    ids = concrete_slab_ids(pts).copy()
    cube = np.all(np.abs(pts) <= 50.0, axis=1)
    ids[cube] = STEEL
    return ids


def concrete_slab_name(x: float, y: float, z: float) -> str:
    """Scalar-name fn (Scene.material_at style) for the same slab geometry."""
    return "CONCRETE" if abs(z) <= BLOCK_HALF_MM else "AIR"


class MockScene:
    """Tiny Scene-like object exposing only material_at (Agent B API subset)."""

    scene_id = "mock_scene"

    def material_at(self, x: float, y: float, z: float) -> str:
        return concrete_slab_name(x, y, z)


# -----------------------------------------------------------------------------
# Highland closure (the headline physics test)
# -----------------------------------------------------------------------------

class TestHighlandClosure:
    def test_projected_angle_std_matches_analytic(self):
        """20k 4-GeV vertical muons through 1 m of pure concrete: the std of the
        fitted in-vs-out projected angle must match the analytic full-path
        Highland width within 15 %."""
        rng = np.random.default_rng(20260907)
        df, stats = transport.transport_primaries(
            rng,
            20_000,
            concrete_slab_ids,
            generator="mono4gev_vertical",
            source_half_mm=500.0,  # keep every muon inside the plane extent
            with_secondaries=False,
            material_ids=IDS,
        )
        assert stats["n_absorbed"] == 0  # 4 GeV loses only ~0.4 GeV in 1 m concrete
        events, qc = tracks.fit_tracks(df)
        assert qc["n_fitted"] == 20_000  # vertical, well inside all planes

        mat = materials.get("CONCRETE")
        x_over_x0 = 100.0 / mat.X0_cm  # 1 m of concrete
        ekin = 4000.0
        m_mu = transport.MUON_MASS_MEV
        etot = ekin + m_mu
        p = np.sqrt(etot**2 - m_mu**2)
        beta = p / etot
        sigma_ana = highland.sigma_theta(p, beta, x_over_x0)

        for col in ("theta_x", "theta_y"):
            sim = float(events[col].std(ddof=1))
            assert sim == pytest.approx(sigma_ana, rel=0.15), (
                f"{col}: sim {sim:.5f} vs Highland {float(sigma_ana):.5f}"
            )
        # projected angles are centred and uncorrelated in-fit is exactly zero-slope
        assert abs(events["theta_x"].mean()) < 5 * events["theta_x"].std() / np.sqrt(len(events))
        # energy bookkeeping: mean loss ~ dE/dx * 1 m of concrete (within 10 %)
        d_e = events["delta_e"].mean()
        assert d_e == pytest.approx(mat.dedx_MeV_cm * 100.0, rel=0.10)

    def test_theta_total_positive_and_rayleigh_like(self):
        rng = np.random.default_rng(3)
        df, _ = transport.transport_primaries(
            rng, 3000, concrete_slab_ids,
            generator="mono4gev_vertical", source_half_mm=400.0,
            with_secondaries=False, material_ids=IDS,
        )
        events, _ = tracks.fit_tracks(df)
        th = events["theta_total"].to_numpy()
        assert np.all(th >= 0)
        # mean(theta_total) ~ sigma_proj * sqrt(pi/2) for Rayleigh
        ratio = th.mean() / events["theta_x"].std(ddof=1)
        assert 1.0 < ratio < 1.6


# -----------------------------------------------------------------------------
# material_fn adapter
# -----------------------------------------------------------------------------

class TestMaterialAdapter:
    def test_scalar_and_vector_fns_equivalent(self):
        kwargs = dict(
            generator="mono4gev_vertical",
            source_half_mm=300.0,
            with_secondaries=True,
            material_ids=IDS,
        )
        df_vec, _ = transport.transport_primaries(
            np.random.default_rng(11), 60, concrete_slab_ids, **kwargs
        )
        kwargs.pop("material_ids")
        df_scal, _ = transport.transport_primaries(
            np.random.default_rng(11), 60, concrete_slab_name, **kwargs
        )
        pd.testing.assert_frame_equal(df_vec, df_scal)

    def test_id_remap_both_orientations(self):
        # a fictional external id order, both mapping orientations
        ext = {"AIR": 3, "CONCRETE": 0, "STEEL": 1}

        def ext_fn(pts):
            out = np.full(len(pts), 3, dtype=np.uint8)
            out[np.abs(pts[:, 2]) <= BLOCK_HALF_MM] = 0
            return out

        for mapping in (ext, {v: k for k, v in ext.items()}):
            lookup = transport.make_material_lookup(ext_fn, mapping)
            got = lookup(np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 900.0]]))
            np.testing.assert_array_equal(got, [CONCRETE, AIR])

    def test_vectorised_name_fn(self):
        def name_fn(pts):
            return np.where(np.abs(pts[:, 2]) <= BLOCK_HALF_MM, "STEEL", "AIR")

        lookup = transport.make_material_lookup(name_fn)
        got = lookup(np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 900.0]]))
        np.testing.assert_array_equal(got, [STEEL, AIR])

    def test_unknown_name_raises(self):
        lookup = transport.make_material_lookup(lambda x, y, z: "KRYPTONITE")
        with pytest.raises(KeyError):
            lookup(np.zeros((1, 3)))


# -----------------------------------------------------------------------------
# hits schema and physics sanity
# -----------------------------------------------------------------------------

class TestHitsOutput:
    def test_contract_columns_and_planes(self):
        rng = np.random.default_rng(5)
        df, stats = transport.transport_primaries(
            rng, 400, concrete_slab_ids, generator="gaisser_plane",
            material_ids=IDS,
        )
        assert list(df.columns) == transport.HIT_COLUMNS
        assert set(df["plane_id"].unique()) <= {0, 1, 2, 3, 4, 5}
        prim = df[df["is_primary"] == 1]
        assert set(prim["pdg"].unique()) <= {-13, 13}
        assert (prim["track_id"] == 1).all()
        assert (prim["parent_id"] == 0).all()
        assert (prim["edep_MeV"] == transport.PRIMARY_PLANE_EDEP_MEV).all()
        assert (prim["t_ns"] > 0).all()
        assert (prim["pz_MeV"] < 0).all()  # downward
        sec = df[df["is_primary"] == 0]
        if len(sec):
            assert set(sec["pdg"].unique()) <= {11, -11, 22}
            assert (sec["track_id"] >= 2).all()
            assert (sec["parent_id"] == 1).all()
            assert set(sec["plane_id"].unique()) <= {3, 4, 5}  # fastsim: lower only
        assert stats["n_hits_primary"] == len(prim)

    def test_low_energy_muons_absorbed(self):
        # 250 MeV kinetic cannot cross 1 m of concrete (~394 MeV loss): all absorbed
        rng = np.random.default_rng(9)
        df, stats = transport.transport_primaries(
            rng, 200, concrete_slab_ids, generator="gaisser_plane",
            e_range_gev=(0.25, 0.26), zen_max_deg=5.0,
            source_half_mm=300.0, with_secondaries=False, material_ids=IDS,
        )
        assert stats["n_absorbed"] == 200
        assert set(df["plane_id"].unique()) <= {0, 1, 2}  # nothing below the block

    def test_steel_cube_scatters_more_than_concrete(self):
        """Physics sanity: central 10 cm steel cube -> larger mean theta_total in
        central PoCA voxels than in pure-concrete edge voxels."""
        rng = np.random.default_rng(1234)
        df, _ = transport.transport_primaries(
            rng, 6000, steel_cube_ids,
            generator="mono4gev_vertical", source_half_mm=300.0,
            with_secondaries=False, material_ids=IDS,
        )
        s1, _, qc = voxelize.featurize_window(df)
        counts = s1[8]
        theta = s1[2]
        assert qc["n_accepted"] > 1000

        ij = np.arange(20)
        ii, jj = np.meshgrid(ij, ij, indexing="ij")
        central = (ii >= 9) & (ii <= 10) & (jj >= 9) & (jj <= 10)  # |x|,|y| < 50
        outer_band = (
            ((ii <= 6) | (ii >= 13) | (jj <= 6) | (jj >= 13))  # |x| or |y| >= 150
            & (ii >= 4) & (ii <= 15) & (jj >= 4) & (jj <= 15)  # inside footprint
        )

        def weighted_mean(mask2d):
            m = np.broadcast_to(mask2d[:, :, None], counts.shape)
            w = counts[m]
            v = theta[m]
            assert w.sum() > 50
            return float((v * w).sum() / w.sum())

        mean_central = weighted_mean(central)
        mean_edge = weighted_mean(outer_band)
        assert mean_central > 1.1 * mean_edge, (mean_central, mean_edge)


# -----------------------------------------------------------------------------
# engine: naming, meta, determinism
# -----------------------------------------------------------------------------

class TestEngine:
    def _run(self, tmp_path, sub):
        out = tmp_path / sub
        files = engine.simulate_scene(
            MockScene(),
            out,
            n_muons=300,
            n_windows=2,
            seed=777,
            generator="gaisser_plane",
            material_fn=concrete_slab_ids,
            material_ids=IDS,
        )
        return out, files

    def test_naming_meta_and_determinism(self, tmp_path):
        out_a, files_a = self._run(tmp_path, "a")
        out_b, files_b = self._run(tmp_path, "b")

        names = sorted(p.name for p in files_a)
        assert names == [
            "hits_mock_scene_w000.csv.gz",
            "hits_mock_scene_w000.meta.json",
            "hits_mock_scene_w001.csv.gz",
            "hits_mock_scene_w001.meta.json",
        ]
        for w in (0, 1):
            csv_a = out_a / f"hits_mock_scene_w{w:03d}.csv.gz"
            csv_b = out_b / f"hits_mock_scene_w{w:03d}.csv.gz"
            # decompressed CSV bytes must be identical (gzip mtime is pinned to
            # 0 as well, but the contract only guarantees the payload)
            with gzip.open(csv_a, "rb") as fa, gzip.open(csv_b, "rb") as fb:
                assert fa.read() == fb.read()
            meta_a = json.loads((out_a / f"hits_mock_scene_w{w:03d}.meta.json").read_text())
            meta_b = json.loads((out_b / f"hits_mock_scene_w{w:03d}.meta.json").read_text())
            assert meta_a == meta_b
            for key in ("n_primaries", "seed", "engine", "generator",
                        "equivalent_livetime_days", "schema_version"):
                assert key in meta_a
            assert meta_a["engine"] == "fastsim"
            assert meta_a["schema_version"] == "0.1.0"
            assert meta_a["n_primaries"] == 300
            # booked against the generated spectrum's own window integral
            from vega4d.physics import flux as _flux
            assert meta_a["flux_window_per_cm2_min"] == pytest.approx(_flux.flux_window_per_cm2_min())
            assert meta_a["thrown_per_day"] == pytest.approx(240.0 * 240.0 * 0.7682575599 * 1440)
            assert meta_a["site_normalisation"] == 1.0
            assert meta_a["equivalent_livetime_days"] == pytest.approx(
                300 / meta_a["thrown_per_day"]
            )

    def test_windows_differ(self, tmp_path):
        out, _ = self._run(tmp_path, "w")
        with gzip.open(out / "hits_mock_scene_w000.csv.gz", "rb") as f0, gzip.open(
            out / "hits_mock_scene_w001.csv.gz", "rb"
        ) as f1:
            assert f0.read() != f1.read()

    def test_csv_roundtrip_schema(self, tmp_path):
        out, _ = self._run(tmp_path, "r")
        df = pd.read_csv(out / "hits_mock_scene_w000.csv.gz")
        assert list(df.columns) == transport.HIT_COLUMNS


class TestSimulateCli:
    def test_geant4_engine_enters_campaign_mode(self, capsys, tmp_path):
        # --engine geant4 is served by the campaign runner (vega4d.campaign) since
        # 2026-12-15; a dry run over an empty directory plans nothing and runs nothing
        rc = simulate_main(["--engine", "geant4", "--scenes", str(tmp_path),
                            "--out", str(tmp_path / "run"), "--dry-run"])
        assert rc == 0
        assert "total: 0 windows" in capsys.readouterr().out

    def test_scenes_and_out_still_required(self):
        with pytest.raises(SystemExit):
            simulate_main(["--muons", "10"])

    def test_empty_scene_dir_errors(self, tmp_path):
        (tmp_path / "campaign_manifest.json").write_text('{"trajectories": []}')
        rc = simulate_main(
            ["--scenes", str(tmp_path), "--out", str(tmp_path / "hits")]
        )
        assert rc == 1
