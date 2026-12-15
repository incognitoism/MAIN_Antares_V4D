# Detectability Theory (contribution C2)

`vega4d.theory` — Fisher-information bounds for muographic **change detection**,
validated against the fast engine. Full derivation in `bound.py` docstrings.

## Result in one line

For projected scattering angles θ ~ N(0, k(p)²Λ) with Λ = ∫λ ds, λ = 1/X₀,
the Fisher information of a voxel value λ_v (path length ℓ in the voxel) is
**momentum-independent**:

    I_muon(λ_v) = ℓ²/Λ²  (two projections)   ⇒   σ(λ̂_v) ≥ Λ/(ℓ√N)

Between two epochs of N muons each, the minimum detectable change at
false-alarm z_α and power z_β is

    Δλ_min = (z_α+z_β)·√2·Λ/(ℓ√N)

with Λ the **static** path-integrated density (`Lambda_path`, an explicit
input; `lambda_column` builds it from a voxel column of the ground truth).
When the change itself is not small against Λ the later epoch's variance
uses Λ + ℓ·Δλ (`min_detectable_dlambda(..., sign=±1)`, a 1–2 % effect here).

**Cancellation, stated precisely.** Write the observed variance as
σ²_obs = k²(Λ_static + ℓ·Δλ_v) + s, where Λ_static is everything on the path
that does not change (concrete, the rebar cage, a static honeycomb) and s is
any static additive term (detector resolution, misalignment, spectrum bias).

- **In the mean the static terms cancel exactly:** the between-epoch
  difference E[θ²]₁ − E[θ²]₀ = k²ℓ·Δλ_v contains neither Λ_static nor s.
- **In the variance they do not cancel:** each epoch's estimate has standard
  deviation Λ_total/(ℓ√N) with Λ_total = Λ_static + s/k² (+ the change), so
  the noise of the difference is set by the total density on the path. A
  column through a bar (Λ = 12.06 against 8.66 for plain concrete) needs
  1.94× the exposure for the same change although the bar never changes; a
  static resolution term equal to k²Λ doubles the threshold
  (`audit_probes/probe_bound_mc.py`).

This is the formal reason monitoring is easier than imaging — the cage, the
detector and the spectrum bias no longer appear as signal — and also its
limit: they still set the noise.

**Multiplicity.** z_α is family-wise: z_α = Φ⁻¹(1 − α/m), Bonferroni over
m = n_voxels × n_frames. Default α = 0.05, m = 8,000 × 11 = 88,000:
**z_α = 4.87** (Šidák 4.86). The test is one-sided: the direction of the
change is fixed by the degradation kind (air and rust lower the scattering
density, moisture raises it) and the detectors alarm in that direction; a
detector that alarms on either sign needs the two-sided value, 5.00
(`z_alpha(sided="two")`). At the old z = 3 a stable structure would have
raised about 119 false alarms over the 88,000 tests.

**Exposure.** Crossings per voxel column per day = thrown-per-day ×
six-plane acceptance / 400 columns, with thrown-per-day = 6.372×10⁷ imported
from `vega4d.physics.flux` (the integral of the generated spectrum over the
generated window, 0.7683 cm⁻² min⁻¹, × the 57,600 cm² source plane) and the
acceptance an explicit parameter: **14,815 per column per day at the Geant4
acceptance 0.093** (the default), 15,564 at the fast engine's 0.0977. It is
the mean over the 400 columns.

**Two sequential laws** (continuous exposure at a constant rate r per column
per day, σ₁ = Λ/ℓ the per-crossing standard deviation):

    step law:  Δλ_min(T) = (z_α+z_β)·2σ₁/√(rT)          ∝ T^(−1/2)
    rate law:  (dλ/dt)_min(T) = (z_α+z_β)·σ₁·√(12/(rT³))  ∝ T^(−3/2)

(`min_detectable_step`, `min_detectable_rate`; the rate law is the variance
of a least-squares slope.) In plain concrete: a rate of 1.6×10⁻³ /mm/yr is
resolvable after one year of exposure, 5.6×10⁻⁴ after two, 1.4×10⁻⁴ after
five.

## Monte-Carlo closure (fast engine, mono 4 GeV, 24k primaries × 3 runs)

| quantity | value | meaning |
|---|---|---|
| κ = σ_emp/σ_CRLB | **0.94** | moment estimator saturates the bound |
| bias | −6.3 % | stepping + bracket approximation, documented |
| z_null | −0.58 | null well calibrated |
| z_emp vs z_pred | −3.0 vs 3.8 | injected 100 mm honeycomb slab detected; calibration within the stated factor-2 band |

Reproduce: `PYTHONPATH=src python3 -m vega4d.theory.validate`, tests in
`tests/test_theory.py`.

### Closure findings against Geant4 (2026-12-15, `calib_CAGE`, 200,000 primaries per engine)

Geant4 11.3.2, `FTFP_BERT`, 0.1 mm cut, against the fast engine on the same
block. From this date the fast engine produces no paper number: it is the
development engine and the Highland reference for the closure figure only.
These are findings, not yet fixed in the fast engine.

1. **Scattering agrees from 1 to 10 GeV/c and not below 1 GeV/c.** Median θ²
   between plane 2 and plane 3 (mrad², Geant4 / fast engine):

   | Binned on momentum at | below 1 GeV/c | 1–3 GeV/c | 3–10 GeV/c | above 10 GeV/c |
   |---|---|---|---|---|
   | plane 2 (entry) | 452 / 1,616 | 316 / 324 | 35.0 / 33.0 | 2.0 / 2.6 |
   | plane 3 (exit) | 1,405 / 2,131 | 166 / 174 | 24.9 / 25.3 | 1.7 / 2.3 |

   The sub-GeV excess is a factor 3.6 on entry momentum and 1.5 on exit
   momentum. **It is not survivorship:** the same number of sub-GeV muons
   reaches plane 3 in both engines (4,412 and 4,508 on entry momentum, 5,829
   and 5,987 on exit momentum). Part of the gap is how momentum maps between
   the planes (energy loss); a factor 1.5 remains at fixed exit momentum. The
   fast engine also scatters 30 % more above 10 GeV/c (2.0 against 2.6 mrad²).
2. **Absorbed fraction:** 1.00 % of thrown primaries end inside the block in
   Geant4 (stopped or decayed), 0.59 % in the fast engine.
3. **Six-plane fraction:** 9.30 % in Geant4, 9.72 % in the fast engine.
4. **Charged secondaries on the lower station:** 199.8 per 10⁴ primaries in
   Geant4, 4.8 in the fast engine (a factor 40). The fast engine's secondary
   model stays a placeholder; fitting it (WP1.4) is off the critical path.

## Headline numbers (voxel level)

Recomputed 2026-12-15 (prompt A step 4): 14,815 crossings per column per day
(thrown 6.372×10⁷/day × Geant4 acceptance 0.093 / 400), z_α = 4.87
(5 % family-wise over 88,000 tests, one-sided), z_β = 1.28, plain concrete
column Λ = 8.66. "Window" is days of exposure per epoch.

| window | N per voxel column | min Δλ [1/mm] | z of 18 mm delamination |
|---|---|---|---|
| 7 d | 103,708 | 4.67×10⁻³ | 4.1 |
| 30 d | 444,463 | 2.26×10⁻³ | **8.5** |
| 90 d | 1,333,390 | 1.30×10⁻³ | **14.7** |

An 18 mm air layer (Δλ = −3.12×10⁻³ /mm) reaches z_α + z_β = 6.15 with
233,500 crossings per epoch: **15.8 days of exposure per epoch** in plain
concrete, 30.6 days in a column through a bar.

Rust (Faraday kinetics, single voxel, scattering channel only, rv = 3,
i_corr = 10 µA/cm²): detection delay **12.1 years** with 90-day windows and
6.0 years with 365-day windows for a bar centred in a voxel column. In the
Vega-4D geometry every bar axis lies on a voxel corner, so each column holds
a quarter of the bar (`bar_share = 0.25`): **59 years** and 25 years.

~~Superseded, kept for the record (as computed before 2026-12-15 with
Φ = 1 μ/cm²/min × 25 cm² × acceptance 0.09 = 3,240 per column per day and a
per-voxel z_α = 3):~~

| window | ~~N per voxel column~~ | ~~min Δλ [1/mm]~~ | ~~z of 18 mm delamination~~ |
|---|---|---|---|
| 7 d | ~~22,680~~ | ~~7.0×10⁻³~~ | ~~1.9~~ |
| 30 d | ~~97,200~~ | ~~3.4×10⁻³~~ | ~~4.0~~ |
| 90 d | ~~291,600~~ | ~~1.9×10⁻³~~ | ~~6.9~~ |

~~Rust: detection delay ≈18 years even at i_corr = 10 µA/cm² with 90-day
windows.~~

What moved: the count per column per day is 4.57× the old figure (the old
one multiplied a flux through one 25 cm² column by an acceptance defined for
the 57,600 cm² source plane), which lowers every threshold by 2.14×; the
family-wise z raises it by 6.15/4.28 = 1.44×. Net: thresholds are 0.67× the
old ones at the same window. Against the interim figure of 20,300 crossings
(1 μ/cm²/min livetime, fast-engine acceptance) they are 1.17× higher.

## The physics argument this hands the paper

1. **Macro-defects are monitorable on operational timescales** — an 18 mm
   delamination reaches 90 % power at a 5 % family-wise false-alarm level
   with about 16 days of exposure per epoch (31 under a bar).
2. **Scattering is nearly blind to early corrosion**: rust replacing steel is
   an almost scattering-neutral swap. After 10 yr at 10 µA/cm² the per-voxel
   Δλ is −1.1×10⁻³ /mm for a bar centred in a column and −2.8×10⁻⁴ /mm for
   the corner-sited bars of Vega-4D, against a 90-day threshold of
   1.3×10⁻³ /mm: at or below threshold after a decade of the fastest
   corrosion in the model. Spatial aggregation over the corroding band
   (~11 voxels × 4 bars in the demo scene) buys ~√44 ≈ 6.6× in threshold
   before its own multiplicity is paid for — still years. **Hence the
   secondary-shower (Z-sensitive) channel is not an optional extra; it is
   the only plausible near-term signal for the most safety-critical
   degradation mode.** This turns iteration 1's empirical "shower stream
   dominates" finding into a first-principles design argument.

## Systematics table

Started 2026-12-15; rows are added as each term is quantified.

| Term | Default | Enters | How it is fixed | Status |
|---|---|---|---|---|
| Site flux normalisation (`site_normalisation`): true muon flux at the site over the Gaisser–Guan parameterisation inside the generator window (0.7683 cm⁻² min⁻¹) | 1.0 | Linearly in the muon count per window, so as 1/√ in every detection threshold and time; cancels in ratios of rates taken at one site | Baseline counting rate of the tabletop paddles (`docs/TABLETOP_PREDICTION.md`); later the detector's own six-plane rate | Not measured; ±10 % assumed |

## Assumptions / limits

Gaussian MCS core (no Molière tail — real tails help large-change detection),
known per-muon momentum in the bound (spectrum-mode information loss is
measurable by running the closure with `generator="gaisser_plane"`; expect
κ>1), straight crossings, mean-field voxel contrast, independent voxels (no
spatial prior — learned models should beat the per-voxel bound by pooling).

References: Highland, NIM 129 (1975); Lynch & Dahl, NIM B58 (1991); Schultz
et al., IEEE TIP 16 (2007); PDG passage-of-particles review; Yokota et al.,
J. Appl. Geophys. (2022) — static anomaly/exposure trade-off this generalizes.
