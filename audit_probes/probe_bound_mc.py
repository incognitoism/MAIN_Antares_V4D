"""Probe: I-28..I-32 (bound.py vs Monte Carlo; alpha/multiplicity; static term; constants).
Pure numpy Gaussian scattering angles for ONE voxel column; no simulator."""
import math, inspect
import numpy as np
from scipy.stats import norm
from vega4d.theory import bound as B
from vega4d.physics import flux
rng = np.random.default_rng(0)
Lam = B.lambda_concrete_column(); ell = 50.0; N = 20000; R = 4000
print("--- constants")
print(f"flux.equivalent_livetime_days(20000, 57600 cm2) = {flux.equivalent_livetime_days(20000, 57600)*86400:.1f} s")
for n in (1e6, 5e6, 2e7, 8e7): print(f"  {n:.0e} primaries = {flux.equivalent_livetime_days(n,57600)*24:.2f} h")
thrown_day = 57600*1440
print(f"thrown/day through source plane = {thrown_day:.3e}")
print(f"bound.muons_per_voxel_column(1 d) = {B.muons_per_voxel_column(1.0):.0f}  (flux*25cm2*1440*0.09)")
print(f"measured-acceptance figure: 8.3e7*0.098/400 columns = {8.3e7*0.098/400:.0f} per column per day -> ratio {8.3e7*0.098/400/B.muons_per_voxel_column(1.0):.2f}x")
print("--- CRLB vs MC (known k, two projections, N muons)")
k2 = 1.0
def lam_hat(Lam_true, s=0.0, n=N, reps=R):
    var = k2*Lam_true + s
    th = rng.normal(0, math.sqrt(var), size=(reps, n, 2))
    # column-average estimator of Lambda, mapped to the voxel value (dLambda = ell * dlambda_v)
    return ((th**2).sum(-1).mean(-1)/2.0 - s)/k2/ell
h0 = lam_hat(Lam)
print(f"sigma_MC = {h0.std():.4e}   CRLB Lambda/(ell sqrt N) = {B.crlb_sigma_lambda(N, ell, Lam):.4e}   ratio {h0.std()/B.crlb_sigma_lambda(N, ell, Lam):.3f}")
print("--- two-epoch test at z_alpha=3 (code default), null")
thr = 3.0*math.sqrt(2)*B.crlb_sigma_lambda(N, ell, Lam)
d = lam_hat(Lam) - lam_hat(Lam)
print(f"one-sided FA rate MC = {(d>thr).mean():.4f} (nominal {norm.sf(3):.4f}); two-sided |d|>thr = {(abs(d)>thr).mean():.4f} (detection_delay_days uses abs(), bound.py:209)")
dmin = B.min_detectable_dlambda(N, ell, Lam)
d1 = lam_hat(Lam + ell*dmin) - lam_hat(Lam)
print(f"power at delta_lambda_min = {(d1>thr).mean():.3f} (nominal 0.90)")
print("--- multiplicity: what z_alpha=3 means family-wise")
for m, name in ((8000, "8000 voxels x 1 pair"), (8000*11, "8000 voxels x 11 frames")):
    print(f"  {name}: expected false alarms/structure at z=3 = {m*norm.sf(3):.1f}; P(any) ~ {1-(1-norm.sf(3))**m:.3f}; Bonferroni z for 5% FWER = {norm.isf(0.05/m):.2f} -> threshold x{(norm.isf(0.05/m)+B.Z_BETA_DEFAULT)/(3+B.Z_BETA_DEFAULT):.2f}")
print("--- static additive variance s (I-30): bias cancels, NOISE does not")
for s_rel in (0.0, 1.0, 3.0):
    s = s_rel*k2*Lam
    a, b = lam_hat(Lam, s), lam_hat(Lam + ell*dmin, s)
    dd = b - a; nn = lam_hat(Lam, s) - lam_hat(Lam, s)
    print(f"  s = {s_rel:.0f} x k^2 Lambda: mean diff/dmin = {dd.mean()/dmin:.3f}  sigma_diff/code_sigma = {nn.std()/(math.sqrt(2)*B.crlb_sigma_lambda(N,ell,Lam)):.2f}  power at code's threshold = {(dd>thr).mean():.3f}  FA at code's threshold = {(nn>thr).mean():.4f}")
print("--- sequential extension (I-31)")
names = [n for n,_ in inspect.getmembers(B, inspect.isfunction)]
print("functions in bound.py:", names)
print("any rate/trend/T-scaling/sigma_eff function:", [n for n in names if any(t in n for t in ("rate","trend","seq","eff","drift"))] or "NONE")
print("detection_delay_days signature:", inspect.signature(B.detection_delay_days))
for w in (30, 60, 120, 240):
    print(f"  window {w:3d} d: delta_lambda_min = {B.min_detectable_dlambda(B.muons_per_voxel_column(w)):.3e}")
