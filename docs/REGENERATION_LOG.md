# Scene regeneration log

Every rewrite of files under `data_full/scenes` after the campaign was first
generated (2026-09-07) is recorded here and in the `regenerations` list of
`data_full/scenes/campaign_manifest.json`.

## 2026-12-15 — `honeycomb_static` made strictly static (prompt A step 5)

**Why.** The audit found a moving moisture front in 24 of the 50
`honeycomb_static` trajectories (up to 1,200 changed voxels). The cause was
`honeycomb.secondary_moisture_prob: 0.5` in `configs/degradation.yaml`: the
builder `_gen_honeycomb_static` in `src/vega4d/scenes/trajectories.py` drew a
"secondary moisture ingress" for half the trajectories and added a wet box
that grew with the erfc front. Half the stable control set was not stable.

**What changed in the generator.** The kind has no time-varying process: one
honeycomb defect, identical at every state. `secondary_moisture_prob` and
`secondary_D_range_m2_s` are gone from the defaults and the YAML; a config
that sets `secondary_moisture_prob` above 0 is refused. The honeycomb itself
is drawn exactly as before (shape, centre, half-extents are the first seven
draws of the trajectory's own rng), so each control keeps its defect.

**Why only this kind moves.** Each trajectory has its own generator,
`numpy.random.default_rng(seed)`, with the seed read from the manifest
(`SeedSequence(42600907).spawn(300)`); no rng is shared across trajectories.

**What was run.**

```
python scripts/regenerate_kind.py --scenes data_full/scenes --kind honeycomb_static \
    --labels data_full/labels_ext --backup data_full/scenes_honeycomb_before_2026-12-15 \
    --date 2026-12-15 --reason "..."
```

at generator commit `4a902bb` on `aws-launch`.

**Proof that nothing else moved.** sha256 of all 7,200 scene JSON and gt npz
files before and after (`checksums_before.txt`, `checksums_after.txt` in the
backup directory):

| | files | changed |
|---|---|---|
| `honeycomb_static` (50 trajectories × 12 states × 2 files) | 1,200 | 1,200 |
| the other 250 trajectories | 6,000 | **0** |

sha256 of the checksum lists: before
`06f06f3b10d5ce5829e968e90899b67adfc166e3bc5478254c88c142046e6537`, after
`92c411511fcab1196396f1abbb0697c6497766b0d1f843288647a46a6f94a76f`.
All 1,200 files of the kind changed because the `notes` field of every scene
changed and the npz files were rewritten; the ground-truth arrays are
identical to the old ones in 336 of the 600 states (the 26 trajectories that
never had moisture, plus the dry early states of the others).

**Checks after.**

- All 50 trajectories × 12 states: `change_from_prev`, `change_since_t0`,
  `change_geometric`, `change_chemical` and `dvol_frac` are all zero; one
  defect per scene. Before: 24 trajectories had a nonzero `change_from_prev`.
- `bash scripts/validate_scenes.sh data_full/scenes`: 3600 ok, 0 rejected.
- `tests/test_geometry_closure.py`, extended to one state of every one of the
  50 regenerated trajectories (88 scenes in all): 0 sub-points and 0 voxel
  labels differ between the Geant4 solids and the Python ground truth.
- Geant4, `traj_0023_t11` (formerly two defects), 2,000 muons: exit 0, no
  overlap or navigation warnings (`data_full/hits_smoke_honeycomb/`).
- `vega4d-relabel` reproduces all 300 trajectories within 1e-9; the extended
  ground truth in `data_full/labels_ext` was rewritten for the 50.

**Manifest.** `config_snapshot.degradation.honeycomb` now holds the parameters
used; `regenerations[0]` records the date, the 50 trajectory ids, the reason,
the generator commit and the checksum digest; the 50 trajectory entries and
their `_manifest_parts` files carry `kinetics` and (empty) onsets.

**Old files.** The 1,200 replaced files, the old manifest and the old manifest
parts are in `data_full/scenes_honeycomb_before_2026-12-15/`.

**Not done.** The prompt's "rerun the 2 pilot honeycomb_static trajectories
through the fast engine and re-featurize" does not apply: the pilot is
retired and never ran (`data_full/hits_pilot` does not exist). No hits on
disk were simulated from a honeycomb scene that changed, except the Smoke-era
closure runs, which are geometry checks only.

**A note on byte reproducibility.** Today's generator on this machine
reproduces 2,638 of the 3,600 scene files byte for byte (the 600 regenerated
ones included); the remaining 962, all written in September, differ in the
last digit of a few floating-point values (about 1e-15 mm; exp/log/erfcinv
differ in the last bit between maths libraries). They agree within 1e-9 and
were not rewritten.
