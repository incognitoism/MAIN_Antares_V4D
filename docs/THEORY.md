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

**Differential cancellation:** any static contribution s to the observed
variance (misalignment, resolution, spectrum bias: σ²_obs = k²Λ + s) drops
out of the between-epoch difference, since ΔE[θ²] = k²ℓ·Δλ_v is independent
of s. This is the formal reason monitoring is easier than imaging — the rebar
cage, the detector, and the spectrum are all "s".

## Monte-Carlo closure (fast engine, mono 4 GeV, 24k primaries × 3 runs)

| quantity | value | meaning |
|---|---|---|
| κ = σ_emp/σ_CRLB | **0.94** | moment estimator saturates the bound |
| bias | −6.3 % | stepping + bracket approximation, documented |
| z_null | −0.58 | null well calibrated |
| z_emp vs z_pred | −3.0 vs 3.8 | injected 100 mm honeycomb slab detected; calibration within the stated factor-2 band |

Reproduce: `PYTHONPATH=src python3 -m vega4d.theory.validate`, tests in
`tests/test_theory.py`.

## Headline numbers (voxel level, Φ=1 μ/cm²/min, acceptance 0.09, z_α=3, z_β=1.28)

| window | N per voxel column | min Δλ [1/mm] | z of 18 mm delamination |
|---|---|---|---|
| 7 d | 22,680 | 7.0×10⁻³ | 1.9 |
| 30 d | 97,200 | 3.4×10⁻³ | **4.0** |
| 90 d | 291,600 | 1.9×10⁻³ | **6.9** |

Rust (Faraday kinetics, single voxel, scattering channel only): detection
delay **≈18 years** even at i_corr = 10 µA/cm² with 90-day windows.

## The physics argument this hands the paper

1. **Macro-defects are monitorable on operational timescales** — an 18 mm
   delamination clears z=4 within one month of passive exposure.
2. **Scattering is nearly blind to early corrosion**: rust replacing steel is
   an almost scattering-neutral swap (Δλ per corroding voxel ~6.6×10⁻⁴/mm
   after 10 yr at 10 µA/cm² — 3× below the 90-day threshold). Spatial
   aggregation over the corroding band (~11 voxels × 4 bars in the demo
   scene) buys ~√44 ≈ 6.6× in threshold, pulling detection to ~3–5 yr — still
   slow. **Hence the secondary-shower (Z-sensitive) channel is not an
   optional extra; it is the only plausible near-term signal for the most
   safety-critical degradation mode.** This turns iteration 1's empirical
   "shower stream dominates" finding into a first-principles design argument.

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
