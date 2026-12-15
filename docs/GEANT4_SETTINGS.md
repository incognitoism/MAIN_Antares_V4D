# Geant4 settings

Pinned values, why they were chosen, and the numbers behind the choice. Every
value below is a command-line flag of `vega4d_sim` and is written into each
sidecar (`physics_list`, `em_constructor`, `physics_constructors`,
`production_cut_mm`, `geant4_version`).

| Setting | Flag | Default | Systematic |
|---|---|---|---|
| Geant4 release | n/a | 11.3.2 | n/a |
| Physics list | `--physics` | `FTFP_BERT` | `QGSP_BERT` |
| EM constructor | `--em-option` | 0 = `G4EmStandardPhysics` | 4 = `G4EmStandardPhysics_option4` |
| Production cut (range; γ, e⁻, e⁺, p; whole world, one region) | `--cut-mm` | 0.1 mm | 0.7 mm and 0.05 mm |
| Run manager | n/a | serial, one thread | n/a |
| Tracking cuts, user limits, step limiter, kills | n/a | none | n/a |

No stacking or stepping action exists. The tracking action only counts. The
only cut on tracks is the reference list's own `neutronTrackingCut`. Tracks
are followed until they leave the world.

## How the cut and the EM constructor were chosen (2026-12-15)

`calib_CAGE` (concrete block with the 7 × 7 rebar cage), 200,000 primaries,
seed 5, one run after another on an idle Apple M4 core. **Laptop numbers, not
Graviton.** Yields are distinct secondary tracks reaching the lower station
(planes 3–5) per 10⁴ thrown primaries, neutrinos excluded; each charged total
rests on about 3,900 tracks (±1.6 %).

| EM | Cut | e⁻ threshold in concrete | Muons/s per core | Steps per primary (all tracks) | Charged (e⁻ / e⁺) | Photons | Six-plane | Absorbed |
|---|---|---|---|---|---|---|---|---|
| option 0 | 0.7 mm | 433 keV | 13,600 | 118 | 195.8 (187.5 / 8.2) | 633 | 9.32 % | 1.00 % |
| option 0 | **0.1 mm** | 125 keV | **11,300** | 138 | 199.8 (192.3 / 7.5) | 601 | 9.29 % | 1.01 % |
| option 0 | 0.05 mm | 83 keV | 10,300 | 151 | 195.1 (187.7 / 7.4) | 615 | 9.30 % | 1.00 % |
| option 4 | 0.7 mm | | 3,200 | 450 | 188.7 (180.2 / 8.3) | 589 | 9.32 % | 1.00 % |
| option 4 | 0.1 mm | | 2,700 | 536 | 192.4 (184.6 / 7.6) | 606 | 9.30 % | 1.00 % |
| option 4 | 0.05 mm | | 2,500 | 578 | 191.8 (184.2 / 7.5) | 609 | 9.30 % | 1.01 % |

- **Cut.** The two lower cuts agree within 2.4 % (charged) and 2.3 %
  (photons), inside the 10 % criterion: converged, and 0.1 mm is the default.
  0.7 mm agrees with both within 2.5 % and 5 %.
- **EM constructor.** Option 4 is 4.2 times slower at 0.1 mm (more than the
  2× allowed), gives 3.7 % fewer charged secondaries and 0.8 % more photons
  (statistical error on each difference about 2.3 % and 1.3 %), and the same
  six-plane and absorbed fractions. Option 0 stays the default; option 4 is
  the systematic row.
- **Planning number: 11,300 muons/s per core** (option 0, 0.1 mm, laptop).

Median θ² of primaries between plane 2 and plane 3 (mrad²), by momentum at
plane 2:

| EM, cut | below 1 GeV/c | 1–3 GeV/c | 3–10 GeV/c | above 10 GeV/c |
|---|---|---|---|---|
| option 0, 0.7 mm | 466 | 340 | 34.5 | 2.4 |
| option 0, 0.1 mm | 452 | 316 | 35.0 | 2.0 |
| option 0, 0.05 mm | 483 | 323 | 36.0 | 2.0 |
| option 4, 0.7 mm | 466 | 328 | 36.4 | 2.1 |
| option 4, 0.1 mm | 493 | 348 | 35.8 | 2.2 |
| option 4, 0.05 mm | 509 | 309 | 37.2 | 2.0 |

Scattering does not depend on the cut or the EM constructor beyond about 10 %
in any bin (each bin holds 2,500–7,600 muons).

## Production cuts as Geant4 prints them

| Cut | Material | γ | e⁻ | e⁺ | proton |
|---|---|---|---|---|---|
| 0.7 mm | air | 990 eV | 990 eV | 990 eV | 70 keV |
| 0.7 mm | concrete | 4.92 keV | 433 keV | 419 keV | 70 keV |
| 0.7 mm | iron | 17.2 keV | 955 keV | 907 keV | 70 keV |
| 0.1 mm | concrete | 2.01 keV | 125 keV | 123 keV | 10 keV |
| 0.05 mm | concrete | 1.46 keV | 82.9 keV | 81.6 keV | 5 keV |

The table is printed at the start of every run.

## Where the time goes

With option 0 at 0.7 mm on `traj_0001_t00`: 35 steps per primary by the muon,
117 by all tracks, 47.6 secondaries created per primary (97 % δ-electrons,
most in air above the 990 eV threshold). Three quarters of the primaries
thrown from the 2.4 m source plane touch no tracking plane.
