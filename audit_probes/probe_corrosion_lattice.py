"""Probe: I-5 / onset definition for corrosion. Why do 0/50 corrosion trajectories ever get a
change label? The 4^3 GT sub-sample lattice (geometry.py:216-229) puts points at 6.25/18.75/31.25/43.75 mm
from each voxel edge; bars sit ON voxel corners (x,y = -450..450 = voxel edges), so the nearest sub-points
are at r = 8.84 mm (steel) and r = 19.76 mm -- the rust annulus (r_steel..r_rust ~ 13.8..17.1 mm at the
worst case of 10 uA/cm2 x 10 yr, rv=4) contains NO sub-point."""
import numpy as np
from vega4d.scenes import degradation as dk, geometry
from vega4d.scenes.model import Scene, SceneMeta, World, Bar, Segment, default_rebar_cage
r = np.hypot(*np.meshgrid([6.25, 18.75, 31.25, 43.75], [6.25, 18.75, 31.25, 43.75]))
print("sub-point radii from a bar axis (mm):", sorted(set(np.round(r.ravel(), 2)))[:4])
def scene(rs, rr):
    cage = tuple(Bar(b.bar_id, b.x_mm, b.y_mm, (Segment(-500.0, 500.0, rs, rr),)) for b in default_rebar_cage())
    return Scene(meta=SceneMeta("t", "t_t00", 0.0, 0, 1, "corrosion", ""), world=World(), rebar=cage)
lab0, fr0 = geometry.voxelize(scene(15.0, 15.0))
for icorr, yrs, rv in ((10, 10, 4.0), (10, 10, 2.0), (1, 10, 3.0)):
    rs = dk.steel_radius_at(yrs * 365.25, 15.0, 0.0, icorr); rr = dk.rust_radius_from_volume_balance(15.0, rs, rv)
    lab, fr = geometry.voxelize(scene(rs, rr))
    print(f"ALL 49 bars corroded full height, icorr={icorr} uA/cm2, {yrs} yr, rv={rv}: r_steel={rs:.2f} r_rust={rr:.2f} mm -> "
          f"voxels whose label differs from pristine: {(lab != lab0).sum()}, max frac_degraded: {fr.max():.3f}")
for sub in (4, 8, 16):
    lab, fr = geometry.voxelize(scene(13.84, 17.08), subsample=sub); l0, _ = geometry.voxelize(scene(15.0, 15.0), subsample=sub)
    print(f"  same worst case at --subsample {sub}: label-changed voxels = {(lab != l0).sum()}, max frac_degraded = {fr.max():.3f}")

# After prompt A step 2: the same worst cases through the exact bar integrals of the extended
# ground truth (vega4d.scenes.labels). The 5 % lattice label still cannot move; the continuous
# rust fraction and the chemical mask do.
from vega4d.scenes.labels import extended_ground_truth
ok = True
for icorr, yrs, rv in ((10, 10, 4.0), (0.1, 1, 2.0)):
    rs = dk.steel_radius_at(yrs * 365.25, 15.0, 0.0, icorr); rr = dk.rust_radius_from_volume_balance(15.0, rs, rv)
    g = extended_ground_truth([scene(15.0, 15.0), scene(rs, rr)], [lab0, geometry.voxelize(scene(rs, rr))[0]])[1]
    exact = 49 * np.pi * (rr**2 - rs**2) * 1000.0 / (8000 * 50.0**3)
    print(f"icorr={icorr} uA/cm2, {yrs} yr, rv={rv}: chemical-mask voxels = {int(g['change_chemical'].sum())} (bar voxels 49*4*20 = 3920), "
          f"max rust_frac = {g['rust_frac'].max():.5f}, mean rust_frac x 8000 voxels vs analytic annulus volume: "
          f"{g['rust_frac'].mean():.3e} vs {exact:.3e}; since_t0 voxels = {int(g['change_since_t0'].sum())}")
    ok &= g['change_chemical'].sum() == 3920 and abs(g['rust_frac'].mean() / exact - 1) < 1e-6
print("corrosion continuous-label checks pass" if ok else "FAILED"); raise SystemExit(0 if ok else 1)
