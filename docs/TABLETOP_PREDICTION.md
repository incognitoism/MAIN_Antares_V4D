# Tabletop prediction (pre-registered)

**Dated 2026-12-15. Committed before any plate is placed.** Numbers come from
`scripts/tabletop_predict.py` (semi-analytic) and `sim/tabletop/` (Geant4
11.3.2, FTFP_BERT, default cuts, 10⁶ primaries per plate, seed 20261215). The
Geant4 result files are in `docs/tabletop_geant4/`. To reproduce:

```bash
python3 scripts/tabletop_predict.py --mc 2000000 --geant4 docs/tabletop_geant4/plate*.json
cmake -S sim/tabletop -B build-tabletop && cmake --build build-tabletop -j
./build-tabletop/vega4d_tabletop --steel-cm 10 --nmuons 1000000 --seed 20261215 --out plate10.json
```

## Setup

Top to bottom: steel plate (0, 2 or 10 cm) | concrete slab, 25 cm | top paddle |
bottom paddle. Paddles are coaxial squares, 1 cm thick, entry faces 12 cm
apart; 5 × 5 cm is the default and 20 × 20 cm the alternative. Slab and plate
must overhang the paddles on every side by at least 22 cm (5 cm paddles) or
87 cm (20 cm paddles), otherwise inclined muons bypass them and the measured
change is smaller than predicted.

Spectrum: Gaisser with the Guan et al. 2015 low-energy modification, the
project's `gaisser_plane` generator, total energy 0.2–500 GeV, zenith ≤ 70°.
Per-paddle efficiency is taken as 1; the rate scales with efficiency squared
and the fractional change does not depend on it.

## Prediction

Rates are coincidences per hour. The fractional change is relative to the same
paddles with no plate. T is the counting time **per configuration** (plate off
and plate on, equal time) for a one-sided test at α = 0.05; total time is 2T.

| Paddles | Steel | Min. kinetic energy (vertical) | Rate /h (model) | Rate /h (Geant4) | Fractional change (model) | Fractional change (Geant4) | T, 50 % power | T, 80 % power |
|---|---|---|---|---|---|---|---|---|
| 5 × 5 cm | 0 cm | 141 MeV | 110.3 ± 11.0 | 110.0 ± 0.2 | | | | |
| 5 × 5 cm | 2 cm | 164 MeV | 109.1 ± 10.9 | 108.8 ± 0.2 | 1.06 ± 0.14 % | 1.11 ± 0.28 % | 18.2 days | 41.6 days |
| 5 × 5 cm | 10 cm | 257 MeV | 104.8 ± 10.5 | 104.1 ± 0.2 | 5.02 ± 0.63 % | 5.37 ± 0.27 % | 19.0 h | 43.3 h |
| 20 × 20 cm | 0 cm | 141 MeV | 9583 ± 958 | 9563 ± 5 | | | | |
| 20 × 20 cm | 2 cm | 164 MeV | 9485 ± 949 | 9458 ± 5 | 1.02 ± 0.14 % | 1.10 ± 0.07 % | 5.4 h | 12.3 h |
| 20 × 20 cm | 10 cm | 257 MeV | 9115 ± 912 | 9072 ± 5 | 4.89 ± 0.61 % | 5.14 ± 0.07 % | 14 min | 32 min |

- The model rate error is the ±10 % spectrum normalisation. **It cancels
  exactly in the fractional change**, which is a ratio of two integrals of the
  same spectrum.
- The model error on the fractional change combines the range tables (±5 % on
  every range: ±0.05 / ±0.22 points for 2 / 10 cm) and the low-energy spectral
  shape (±20 % tilt below 1 GeV: ±0.13 / ±0.59 points). The shape term was not
  in the brief; it is included because it is the largest term that does not
  cancel, and the ±20 % is an assumption, not a measurement.
- The Geant4 errors are Monte-Carlo statistics of independent runs. The three
  runs share a seed, so the true error on the Geant4 fractional change is
  smaller than quoted.
- T uses the model's fractional change and rate. With the Geant4 values T is
  about 10 % shorter.

## What the two calculations share and where they differ

Both use the same spectrum and window. The model uses straight lines and a
sharp range cut-off (CSDA ranges integrated from the Bethe equation with the
density correction; minimum stopping powers 1.450, 1.710 and 1.955 MeV cm²/g
for iron, concrete and polyvinyltoluene, against 1.451, 1.711 and 1.956 in the
PDG tables). Geant4 adds multiple scattering, straggling and decay. The rates
agree within 0.7 %; Geant4 gives a fractional change 0.1–0.3 points larger,
inside the model's error.

An independent Monte-Carlo of the model (2 × 10⁶ samples) reproduces the
quadrature within 0.1 %.

## Known limits of the prediction

1. **Soft component.** Real paddles also count electrons, positrons and
   photons, and neither calculation includes them. The paddles sit under 25 cm
   of concrete (about 2.2 radiation lengths), which has already removed most
   of the soft component before any plate is added, so the expected excess is
   modest. What survives is absorbed by steel, most by the 10 cm plate (5.7
   radiation lengths). The registered direction: the measured fractional
   change is **equal to or somewhat larger than** the table, with the largest
   excess for the 10 cm plate. A measured value below the table would be the
   surprising direction.
2. **Low-energy flux.** The plates only remove muons between 0.25 and 0.36 GeV
   total energy at vertical incidence, where the parameterisation is an
   extrapolation and the true flux depends on altitude, latitude and solar
   activity. The ±20 % tilt below 1 GeV that stands in for this is an
   **assumption**, not a measurement.
3. **Rate normalisation.** The spectrum integrates to 0.7683 muons cm⁻² min⁻¹
   through a horizontal surface inside the generator window; since 2026-12-15
   `physics/flux.py` books livetime from that integral. The true flux at the
   bench is this number times a **site normalisation** (default 1.0, a
   separate factor carried in every sidecar). **The no-plate coincidence rate
   of the paddles measures it:** site normalisation = measured baseline rate /
   (table rate × paddle efficiency²). The fractional changes do not depend on it.
4. Accidental coincidences, dead time and paddle efficiency are not modelled.
   Only the primary muon is scored in Geant4.

## Decision rule

For each plate, count for T hours without it and T hours with it. Detection at
α = 0.05 is (N₀ − N₁)/√(N₀ + N₁) > 1.645. The registered expectation is the
"Fractional change (model)" column with its error; item 1 above is the
registered reason a larger value would not contradict it.
