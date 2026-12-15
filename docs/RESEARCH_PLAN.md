# Iteration 2 Research Plan
## "Muon Cinematography": Watching Concrete Decay in Real Time, with Statistical Guarantees

**Working title:** *From Snapshots to Films: Sequential Change Detection with Coverage Guarantees for Continuous Muon Tomographic Monitoring of Reinforced Concrete*

**Builds on:** Shower-Aware Dual-Stream Voxel Networks (SA-DSVN), your iteration-1 paper.

---

## 1. The idea, in plain words

Every muon tomography paper in the world — including yours — asks the same question: *"What is inside this object right now?"* They take one picture.

Iteration 2 asks a different question: ***"What is changing inside this object?"*** It turns muography from a camera into a film.

Here is why that is a new way of seeing, not just a gimmick:

**The physics insight.** In iteration 1, the dense 7×7 rebar cage was your enemy — it buries defect signals under steel scattering. But the rebar cage does not move. If you leave a detector under a bridge for a year and compare month 1 to month 12, everything static cancels out: the rebar, the detector misalignment, the uncertainty in the cosmic-ray spectrum, the concrete itself. The only thing left in the difference is what *changed* — a corrosion patch growing, a crack propagating, water creeping in. The biggest nuisance in the field (unknown per-muon momentum, flagged by every recent paper) largely cancels too, because it biases both epochs the same way. Astronomers use exactly this trick ("difference imaging") to find supernovae in crowded star fields; the oil industry uses it ("4D seismic") to watch reservoirs drain. Nobody has built it for muons.

**Why muons are the perfect sensor for this.** Muon detectors are passive, need no radiation source, and can safely sit under a bridge for years. That is useless for quick snapshots (muon flux is slow) but *ideal* for monitoring, because degradation is even slower — corrosion takes months to years. The physics limitation of iteration 1 (long exposure times) becomes the core strength of iteration 2. That inversion is the story reviewers remember.

**The deliverable a bridge engineer actually wants.** Not "here is a picture," but: *"the system flags growing damage within N days of exposure, and when it flags, the false-alarm rate is provably below 5%."* Detection delay + statistical guarantee. No muography paper has ever offered either.

---

## 2. The four contributions (each stands alone — no leaning on "future work")

**C1 — Physics: Vega-4D, the first degradation-resolved muon simulation.**
Extend your Vega/Geant4 pipeline so volumes evolve over structure-time using real civil-engineering degradation models: rebar corrosion via Faraday's law and the Tuutti model (steel ρ≈7.87 → rust ρ≈3–4 g/cm³ with 2–6× volume expansion, and a *chemical* change Fe → iron oxides), chloride ingress via Fick diffusion, crack/honeycomb growth, moisture ingress. Also fix iteration 1's two admitted weaknesses in the same stroke: replace the mono-energetic 4 GeV beam with a realistic cosmic spectrum + angular distribution (CRY or EcoMug), and randomize detector nuisances. Output: a few hundred *degradation trajectories* — sequences of volumes, each observed through realistic Poisson-limited muon batches (e.g., 7-day windows).

**C2 — Theory: the first detectability bound for muographic change detection.**
Using the Fisher information of the Highland/Lynch–Dahl scattering likelihood, derive the minimum detectable degradation rate as a function of muon flux, observation window, defect depth, and voxel size — and show analytically that differential imaging cancels static systematics. A short, honest theory section (2–3 pages of appendix math) that elevates the paper from engineering to science. The closest existing work (Yokota et al., a static anomaly-size/exposure trade-off study for *transmission* muography, J. Applied Geophysics 2022) has no change-over-time dimension and no scattering mode.

**C3 — Method: spatiotemporal network + sequential testing.**
Reuse your dual-stream encoder per time window (your moat — nobody else has the shower stream), add a temporal module (ConvGRU or a small temporal transformer over window embeddings) with two heads: current-state segmentation and a per-voxel *change* map. Wrap the change score in sequential change detection (CUSUM/GLR-style statistics, learned) and report the metric muography has never seen: **average detection delay vs. false-alarm rate** — "corrosion onset detected after 23 days of exposure at 1 false alarm per structure-year." Baselines: per-window SA-DSVN + subtraction, PoCA differencing, per-voxel CUSUM on raw scattering statistics.
Bonus physics hypothesis to test (quotable if true): early corrosion changes *chemistry* (Z) more than density, so your shower channel — which scales with Z — should see corrosion onset before the scattering channel does. *"Scattering sees geometry; showers see chemistry."*

**C4 — Guarantees: first uncertainty quantification of any kind in muography ML.**
Apply conformal risk control (RCPS / Learn-then-Test) to the flagged-change voxel sets: finite-sample, distribution-free guarantees on false-flag rates, calibrated on held-out trajectories. My searches found zero conformal/Bayesian-DL/coverage work anywhere in muography — this alone is a first-in-domain contribution, and it is nearly free to add on top of C3.

**Plus: the benchmark.** Release Vega-4D trajectories + code publicly (Zenodo). There is *no public muography benchmark for civil infrastructure at all* (the only public muon-ML dataset, from μ-Net 2023, is generic voxel reconstruction). A public 4D benchmark makes you the reference point others must cite, and is a direct fit for the NeurIPS ML4PS "Datasets & Benchmarks" track.

---

## 3. Novelty: what I searched and what I found

Four parallel literature sweeps plus my own adversarial spot-checks — roughly 60 distinct search queries across arXiv, JINST, NIM-A, IEEE, MDPI, AIP, Springer, Nature — mapping ~45 relevant papers (2020–2026).

**The idea I killed first (this is why you insist on checking).** My initially strongest candidate was "NeRF-style continuous neural-field reconstruction for muon tomography." It was published ~one month ago: **MINT**, D. Pagano, [NIM-A 2026](https://www.sciencedirect.com/science/article/pii/S0168900226006492) — a coordinate network with hash encoding fitted through a differentiable multiple-Coulomb-scattering likelihood, validated on Geant4 *and real data*. Had we written that paper, it would have been dead on arrival. It appeared with no arXiv preprint, which is a warning about how fast this field is moving.

**The chosen direction survived every check.** Closest prior art, and why none of it is this paper:

| Closest existing work | What it is | Why it isn't this paper |
|---|---|---|
| [Nomura et al. 2020](https://www.nature.com/articles/s41598-020-62342-y) (Sci. Rep.) | CNN on 7-day muographic image sequences forecasts volcano eruptions | Transmission (absorption) muography, 2D projections, binary forecast label. No scattering, no tomographic change maps, no guarantees. The *only* ML-on-muon-time-series paper in existence. |
| Classical time-lapse muography ([water towers](https://www.nature.com/articles/srep23054), tides, blast furnaces, [CO₂ storage 2026](https://www.sciencedirect.com/science/article/abs/pii/S1750583626001155)) | Opacity trends over time | Transmission mode, hand-made trend analysis, no ML, no 3D, no rebar-shadowed concrete. |
| [SINP Kolkata 2022](https://www.mdpi.com/2410-390X/6/4/77) (Instruments) | t-test comparing with-defect vs without-defect simulated images | Static two-sample test between two hypothetical states — not sequential monitoring of an evolving structure. |
| [Yokota et al. 2022](https://sciencedirect.com/science/article/pii/S0926985122003913) (J. Appl. Geophys.) | Anomaly size / contrast / exposure-time trade-off | Static detectability, transmission mode, no change dimension, no ML. This is the paper C2's bound generalizes. |
| [MINT 2026](https://www.sciencedirect.com/science/article/pii/S0168900226006492), [NAMT 2026](https://arxiv.org/abs/2606.20180), [DLR autodiff 2025](https://arxiv.org/abs/2511.05226) | The differentiable/statistical reconstruction frontier | All static single-snapshot reconstruction. NAMT even benchmarks voids in concrete — cite it as the static state of the art you go beyond. |
| [4D-CBCT ConvLSTM](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11330803/) (medical) | Spatiotemporal deep learning in X-ray CT | Active controlled source, dense projections, minutes-scale dynamics. Cite as technique inspiration; the passive Poisson-starved muon regime is a different problem. |
| [Conformal imaging UQ](https://arxiv.org/pdf/2504.07696) (general) | Coverage guarantees for imaging inverse problems | MRI/CT literature. **Zero hits for any UQ in muography** across dedicated searches. |
| [Dorigo/Vischia et al. 2026](https://arxiv.org/abs/2603.26613) (codesign review) | Mentions Bayesian *scan design* for reinforced concrete | Experiment design (where to put detectors), not monitoring or change detection. Cite and differentiate. |

**Also confirmed still true:** nobody else has used secondary-shower features as a learned input (the DLR group uses secondaries with hand-built statistics, [JAP 2025](https://arxiv.org/abs/2508.06128) — they are the fast-follower risk to watch). Your iteration-1 claim holds, and iteration 2 deepens that moat.

**Honest limits of the novelty claim.** I searched a large part of the indexed internet; I cannot see unpublished manuscripts, non-indexed conference proceedings, or work in review (MINT itself surfaced with zero preprint warning). "Confirmed novel" here means: *no prior art found after ~60 adversarial queries across every major index, including searches specifically designed to kill the idea.* That is as strong as a novelty check gets before writing. Two protections: (1) put the preprint on arXiv the moment results are solid — priority is timestamped; (2) one of you should pull the MINT full PDF through institutional access to confirm it contains nothing temporal (its abstract and all secondary sources indicate purely static reconstruction).

---

## 4. Why this fits you specifically

It reuses everything you built (Vega, the dual-stream architecture, the AWS batch pipeline) and everything you learned (augmentation criticality, shower-stream dominance). It converts both stated weaknesses of iteration 1 — mono-energetic beam, long exposure times — into the new paper's upgrades and core premise. It deepens your niche (concrete + shower features) instead of scattering your identity. And it is a story a room full of physicists *and* a room full of ML researchers will both find fresh: one gets differential imaging and a detectability bound; the other gets sequential decision-making under Poisson-starved data with conformal guarantees, on a benchmark nobody else has.

---

## 5. Execution plan (≈9–12 months)

| Phase | Months | Work | AWS cost (rough) |
|---|---|---|---|
| 1. Vega-4D | 1–3 | Cosmic spectrum (CRY/EcoMug) + angular distribution; degradation models (corrosion, chloride, moisture, crack growth); detector nuisance randomization; generate ~300 trajectories × 12–20 time steps | $200–600 (Geant4 on Batch, scales from your $30/900-volume baseline) |
| 2. Theory | 3–4 | Fisher-information change-detectability bound; systematics-cancellation argument; validate bound against simulation | — |
| 3. Models | 4–7 | Temporal module on dual-stream encoder; sequential test statistics; all baselines; detection-delay/false-alarm curves; shower-vs-scattering chemistry ablation | $500–2,000 (A10G/A100 spot) |
| 4. Guarantees | 7–8 | Conformal risk control layer, calibration study | minimal |
| 5. Package | 8–9 | Zenodo benchmark + code release; paper writing; **arXiv preprint immediately** | — |
| 6. Submit | 9–12 | Venues below | — |

**Venue ladder (all verified current):**
1. **arXiv preprint first** — your priority timestamp against fast followers.
2. **NeurIPS ML4PS workshop 2027** (4-page, double-blind, deadline ~late Aug 2027; non-archival so it doesn't burn the journal version) — the method + benchmark slice. The [Datasets & Benchmarks track](https://ml4physicalsciences.github.io/2025/guidelines.html) is tailor-made for the Vega-4D release.
3. **IEEE NSS/MIC 2027, Pasadena, Oct 30–Nov 6 2027** (abstract ~May 2027, 2-page summary) — the instrumentation-community version; your international stage. Full paper then to **IEEE TNS** or **NIM-A**.
4. Community visibility: **Muographers workshop / JAIS** (the muography community's own venue, fast and free).

---

## 6. Risks, stated plainly

*Simulation-only* remains the standing critique of the field — mitigated by the realistic spectrum, randomized nuisances, and the fact that literally every competing ML-defect paper is also simulation-only; the public benchmark turns the weakness into an agenda-setting move. *Degradation-model realism* — ground everything in cited civil-engineering models and mark parameters clearly; the interdisciplinarity is a feature at review time. *Fast followers* — the Glasgow/Lynkeos and DLR groups are closest; the arXiv-early rule is your defense. *Parallel unpublished work* — irreducible; see the honest-limits paragraph above.

---

## 7. One-sentence pitch (for abstracts and for shining at the conference)

*"Every muon tomography system ever built takes photographs; we built the first one that watches — a passive cosmic-ray monitor that detects growing damage inside reinforced concrete within a provable number of days and a provable false-alarm rate, by imaging the time-derivative of a structure instead of the structure itself."*
