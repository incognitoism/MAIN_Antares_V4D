"""Probe: I-28..I-32 (bound.py vs Monte Carlo; alpha/multiplicity; static term; constants)
after prompt A step 4. Pure numpy Gaussian scattering angles for ONE voxel column; no simulator.
Exits 1 if a check fails."""
import math, inspect, sys
import numpy as np
from scipy.stats import norm
from vega4d.theory import bound as B
from vega4d.physics import flux
rng = np.random.default_rng(0)
Lam = B.lambda_concrete_column(); ell = 50.0; N = 20000; R = 4000
fails = []
def check(ok, msg):
    if not ok: fails.append(msg)
print("--- constants (one source: physics.flux x acceptance)")
thrown = flux.thrown_per_day(B.SOURCE_AREA_CM2)
print(f"flux window integral = {flux.flux_window_per_cm2_min():.6f} /cm2/min; thrown/day through the {B.SOURCE_AREA_CM2:.0f} cm2 source plane = {thrown:.4e}")
for acc, name in ((B.ACCEPTANCE_GEANT4, "Geant4"), (B.ACCEPTANCE_FASTSIM, "fast engine")):
    c = B.crossings_per_column_per_day(acc)
    print(f"  crossings per column per day at acceptance {acc} ({name}) = {c:.0f}   [= thrown x acceptance / 400: {thrown*acc/400:.0f}]")
    check(abs(c - thrown*acc/400) < 1e-6, "crossings constant is not flux x acceptance / 400")
check(abs(B.crossings_per_column_per_day()/14800 - 1) < 0.01, "crossings/column/day not ~14,800")
check(abs(B.muons_per_voxel_column(1.0) - B.crossings_per_column_per_day()) < 1e-9, "muons_per_voxel_column(1 d)")
print("--- CRLB vs MC (known k, two projections, N muons)")
k2 = 1.0
def lam_hat(Lam_true, s=0.0, n=N, reps=R):
    var = k2*Lam_true + s
    th = rng.normal(0, math.sqrt(var), size=(reps, n, 2))
    return ((th**2).sum(-1).mean(-1)/2.0 - s)/k2/ell
h0 = lam_hat(Lam)
ratio = h0.std()/B.crlb_sigma_lambda(N, ell, Lam)
print(f"sigma_MC = {h0.std():.4e}   CRLB Lambda/(ell sqrt N) = {B.crlb_sigma_lambda(N, ell, Lam):.4e}   ratio {ratio:.3f}")
check(abs(ratio - 1) < 0.05, "MC sigma does not match the CRLB")
print("--- multiplicity")
z1, z2 = B.z_alpha(), B.z_alpha(sided="two")
print(f"z_alpha(0.05, {B.N_TESTS_DEFAULT}) one-sided = {z1:.3f} (default), two-sided = {z2:.3f}, Sidak = {B.z_alpha(method='sidak'):.3f}; Z_ALPHA_DEFAULT = {B.Z_ALPHA_DEFAULT:.3f}")
print(f"expected false alarms per stable structure over {B.N_TESTS_DEFAULT} tests: at z=3: {B.N_TESTS_DEFAULT*norm.sf(3):.0f}; at the default: {B.N_TESTS_DEFAULT*norm.sf(z1):.3f}")
check(abs(z1 - 4.87) < 0.005 and B.Z_ALPHA_DEFAULT == z1, "default z_alpha is not the FWER value 4.87")
print("--- two-epoch test at a per-test level MC can resolve (z=3), null and power; one-sided")
thr = 3.0*B.sigma_delta_lambda(N, ell, Lam)
d = lam_hat(Lam) - lam_hat(Lam)
fa = (d > thr).mean()
print(f"one-sided FA rate MC = {fa:.4f} (nominal {norm.sf(3):.4f}); two-sided |d|>thr = {(abs(d)>thr).mean():.4f}")
for sign in (-1, +1):
    dmin = B.min_detectable_dlambda(N, ell, Lam, z_alpha=3.0, sign=sign)
    d1 = lam_hat(Lam + sign*ell*dmin) - lam_hat(Lam)
    pw = ((sign*d1) > thr).mean()
    print(f"power at the self-consistent delta_lambda_min, sign {sign:+d}: {pw:.3f} (nominal 0.90)")
    check(abs(pw - 0.90) < 0.015, f"power at delta_lambda_min (sign {sign}) off nominal")
print("--- static terms: cancel in the mean, stay in the variance (I-30)")
dmin = B.min_detectable_dlambda(N, ell, Lam, z_alpha=3.0)
for s_rel in (0.0, 1.0, 3.0):
    s = s_rel*k2*Lam
    a, b = lam_hat(Lam, s), lam_hat(Lam + ell*dmin, s)
    dd = b - a; nn = lam_hat(Lam, s) - lam_hat(Lam, s)
    pred = B.sigma_delta_lambda(N, ell, Lam + s/k2)       # static term enters as extra path density
    thr_s = 3.0*pred
    print(f"  s = {s_rel:.0f} x k^2 Lambda: mean diff/dmin = {dd.mean()/dmin:.3f}; sigma_diff MC / bound with Lambda_static+s/k^2 = {nn.std()/pred:.3f}; "
          f"FA at that threshold = {(nn>thr_s).mean():.4f}; bound's dmin grows x{B.min_detectable_dlambda(N, ell, Lam + s/k2, z_alpha=3.0)/dmin:.2f}")
    check(abs(dd.mean()/dmin - 1) < 0.1, "static term does not cancel in the mean")
    check(abs(nn.std()/pred - 1) < 0.05, "variance with a static term does not match the bound")
print("--- sequential laws (I-31)")
r1, r2 = B.min_detectable_rate(365.0), B.min_detectable_rate(730.0)
s1, s2 = B.min_detectable_step(365.0), B.min_detectable_step(730.0)
print(f"min detectable rate: T=1 yr {r1*365:.3e} /mm/yr, T=2 yr {r2*365:.3e} -> log2 slope {math.log2(r2/r1):.3f} (-1.5)")
print(f"min detectable step: T=1 yr {s1:.3e} /mm, T=2 yr {s2:.3e} -> log2 slope {math.log2(s2/s1):.3f} (-0.5)")
check(abs(math.log2(r2/r1) + 1.5) < 1e-9 and abs(math.log2(s2/s1) + 0.5) < 1e-9, "T-scaling slopes")
# slope law against a simulated regression: per-crossing estimates with sd sigma1 at uniform times
sig1, rate, T = Lam/ell, 1000.0, 5.0
t = rng.uniform(0, T, size=(2000, int(rate*T))); y = rng.normal(0, sig1, size=t.shape)
tc = t - t.mean(1, keepdims=True); slope = (tc*y).sum(1)/(tc**2).sum(1)
print(f"regression slope sd MC / sigma1*sqrt(12/(r T^3)) = {slope.std()/(sig1*math.sqrt(12/(rate*T**3))):.3f}")
check(abs(slope.std()/(sig1*math.sqrt(12/(rate*T**3))) - 1) < 0.05, "slope variance law")
print("detection_delay_days signature:", inspect.signature(B.detection_delay_days))
for w in (7, 30, 90):
    print(f"  window {w:3d} d of exposure: N = {B.muons_per_voxel_column(w):,.0f}, delta_lambda_min = {B.min_detectable_dlambda(B.muons_per_voxel_column(w)):.3e} /mm")
print("\nFAILED:" if fails else "\nall bound checks pass")
for f in fails: print("  " + f)
sys.exit(1 if fails else 0)
