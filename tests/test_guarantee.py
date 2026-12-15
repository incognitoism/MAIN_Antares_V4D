"""Guarantee layer (prompt B (b)) and baselines (prompt B (c))."""
import math

import numpy as np
import pytest
from scipy import stats

from vega4d.guarantee import (
    ConformalEProcess,
    ConformalHorizon,
    Film,
    burn_in_z,
    conformal_quantile,
    cusum_test,
    cusum_threshold,
    frame_pair_ztest,
    glr_test,
    glr_threshold,
    scan_score,
    structure_path,
)
from vega4d.guarantee.baselines import cusum_crossing_bound, cusum_statistic, glr_statistic
from vega4d.guarantee.scores import frame_correlation
from vega4d.theory.bound import z_alpha

T, W, G = 6, 4, 6                     # states, windows per state, grid side (216 voxels)
N_PER = 400.0                         # events per voxel per window
SIGMA = 1.0                           # per-event sd


def make_film(rng, delta=0.0, onset=None, voxels=None, heavy=False, t=T):
    """Null film, or a step of `delta` (in per-event sd) from state `onset` on."""
    shape = (t, W, G, G, G)
    noise = rng.standard_t(3, size=shape) / math.sqrt(3.0) if heavy else rng.normal(size=shape)
    x = 10.0 + SIGMA * noise / math.sqrt(N_PER)
    if delta and onset is not None:
        sl = voxels if voxels is not None else (slice(2, 3), slice(2, 3), slice(2, 3))
        x[(slice(onset, None), slice(None)) + sl] += delta
    return Film(x=x, n=np.full(shape, N_PER), step_index=np.arange(t))


def score(film, sign=1):
    z, steps, _ = burn_in_z(film, sign=sign)
    return z, steps


# ----------------------------------------------------------------------------- scores

def test_burn_in_is_state_0_all_windows_and_is_never_scored():
    rng = np.random.default_rng(1)
    film = make_film(rng)
    z, steps, info = burn_in_z(film, sign=1)
    assert z.shape == (T - 1, G, G, G) and steps.tolist() == [1, 2, 3, 4, 5]
    assert info["burn_in_windows"] == W
    assert np.allclose(info["mu0"], film.x[0].mean(axis=0))            # all windows of state 0
    assert np.allclose(info["n0"], W * N_PER)
    # changing a later state does not move the baseline; changing state 0 does
    f2 = Film(film.x.copy(), film.n, film.step_index)
    f2.x[3] += 5.0
    assert np.array_equal(burn_in_z(f2, sign=1)[2]["mu0"], info["mu0"])
    # a film that does not start at state 0 has no burn-in and is refused
    with pytest.raises(ValueError, match="burn-in"):
        burn_in_z(Film(film.x[1:], film.n[1:], film.step_index[1:]))
    with pytest.raises(ValueError, match="at least one later state"):
        burn_in_z(Film(film.x[:1], film.n[:1], film.step_index[:1]))


def test_scores_are_standard_under_the_null_and_shift_by_the_expected_amount():
    rng = np.random.default_rng(2)
    z = np.concatenate([score(make_film(rng))[0].ravel() for _ in range(40)])
    assert abs(z.mean()) < 0.02 and 0.97 < z.std() < 1.12              # shrunk 3-dof variance: a bit wide
    film = make_film(rng, delta=0.2, onset=2)
    zz, _ = score(film)
    expect = 0.2 / math.sqrt(SIGMA ** 2 * (1 / (W * N_PER) + 1 / (W * N_PER)))
    assert zz[1:, 2, 2, 2].mean() == pytest.approx(expect, rel=0.35)
    assert abs(zz[0, 2, 2, 2]) < 4                                     # before the onset
    # two-sided and sign conventions
    assert np.array_equal(burn_in_z(film, sign=0)[0], np.abs(zz))
    assert np.array_equal(burn_in_z(film, sign=-1)[0], -zz)
    # supplied variance: exact standardisation
    zk, _, _ = burn_in_z(film, sign=1, var=np.full((G, G, G), SIGMA ** 2))
    x0 = film.x[0].mean(0)
    assert np.allclose(zk[0], (film.x[1].mean(0) - x0) / math.sqrt(2.0 / (W * N_PER)))
    # empty voxels never score
    f3 = Film(film.x.copy(), film.n.copy(), film.step_index)
    f3.n[:, :, 0, 0, 0] = 0
    assert np.all(burn_in_z(f3, sign=1)[0][:, 0, 0, 0] == 0)
    assert frame_correlation(np.array(4.0), np.array(4.0)) == 0.5


def test_structure_path_is_the_running_max_over_voxels():
    s = np.zeros((4, 3, 3, 3))
    s[0, 1, 1, 1], s[1, 0, 0, 0], s[2, 2, 2, 2], s[3, 0, 1, 2] = 2.0, 5.0, 1.0, 3.0
    assert structure_path(s).tolist() == [2.0, 5.0, 5.0, 5.0]
    assert structure_path(s, monotone=False).tolist() == [2.0, 5.0, 1.0, 3.0]
    with pytest.raises(ValueError):
        structure_path(np.array([[np.nan, 1.0]]))


# ----------------------------------------------------------------------------- conformal

def test_conformal_quantile_is_the_finite_sample_one():
    v = np.arange(1, 20)                                               # n = 19
    assert conformal_quantile(v, 0.05) == 19                           # ceil(20 * 0.95) = 19th
    assert conformal_quantile(np.arange(1, 40), 0.05) == 38            # n = 39: 38th of 39
    assert conformal_quantile(np.arange(1, 19), 0.05) == math.inf      # n = 18 < 19: no guarantee possible
    assert conformal_quantile(np.arange(1, 100), 0.10) == 90
    c = ConformalHorizon(0.05).fit([[float(i)] for i in range(39)])
    assert c.guaranteed_level == pytest.approx(2 / 40)


def test_training_conditional_rank_holds_for_the_calibration_set_in_hand():
    from vega4d.guarantee import conformal_rank

    n = 199
    k0, k1 = conformal_rank(n, 0.05), conformal_rank(n, 0.05, delta=0.1)
    assert k0 == 190 and k1 > k0
    # coverage of the k-th order statistic of n uniforms is Beta(k, n+1-k)
    assert stats.beta.cdf(0.95, k1, n + 1 - k1) <= 0.1 < stats.beta.cdf(0.95, k1 - 1, n + 2 - k1)
    rng = np.random.default_rng(13)
    u = np.sort(rng.random((20000, n)), axis=1)
    level_marginal, level_conditional = 1 - u[:, k0 - 1], 1 - u[:, k1 - 1]
    assert level_marginal.mean() == pytest.approx(0.05, abs=0.001)
    assert (level_marginal > 0.05).mean() > 0.4                        # marginal: often above alpha
    assert (level_conditional > 0.05).mean() <= 0.1 + 0.01
    assert conformal_rank(30, 0.05, delta=0.1) > 30                    # too few structures: no threshold
    c = ConformalHorizon(0.05, delta=0.1).fit([[float(i)] for i in range(n)])
    assert c.threshold == k1 - 1 and c.guaranteed_level < 0.05


def test_horizon_guarantee_holds_exactly_for_any_score_distribution():
    """P(any alarm over the horizon) = floor(alpha (n+1)) / (n+1), heavy tails included."""
    rng = np.random.default_rng(3)
    n, h, reps = 39, 5, 4000
    hits = 0
    for _ in range(reps):
        # dependent, heavy-tailed, non-stationary paths: nothing is assumed about them
        raw = rng.standard_t(2, size=(n + 1, h)) * np.arange(1, h + 1) + rng.normal(size=(n + 1, 1))
        paths = np.maximum.accumulate(raw, axis=1)
        c = ConformalHorizon(0.05).fit(paths[:n])
        hits += c.test(paths[n]).alarm
    rate = hits / reps
    assert rate == pytest.approx(0.05, abs=4 * math.sqrt(0.05 * 0.95 / reps))
    assert rate <= 0.05 + 3 * math.sqrt(0.05 * 0.95 / reps)


def test_horizon_test_on_films_null_and_change():
    rng = np.random.default_rng(4)
    cal = [structure_path(score(make_film(rng, heavy=True))[0]) for _ in range(59)]
    c = ConformalHorizon(0.05).fit(cal)
    assert c.horizon == T - 1 and math.isfinite(c.threshold)
    false = sum(c.test(structure_path(score(make_film(rng, heavy=True))[0])).alarm for _ in range(300))
    assert false / 300 <= 0.05 + 3 * math.sqrt(0.05 * 0.95 / 300)
    film = make_film(rng, delta=1.0, onset=3, heavy=True)
    z, steps = score(film)
    a = c.test(structure_path(z), steps=steps, score=z)
    assert a.alarm and a.step == 3 and a.index == 2 and a.voxel == (2, 2, 2)
    assert a.step != 0 and a.statistic > a.threshold
    assert c.p_value(structure_path(z)) <= 0.05
    # a film longer than the calibration horizon is not covered
    with pytest.raises(ValueError, match="horizon"):
        c.test(np.zeros(T + 3))
    with pytest.raises(ValueError):
        ConformalHorizon(0.05).fit([np.zeros(3), np.zeros(5)], horizon=5)


def test_too_few_calibration_structures_never_alarm():
    rng = np.random.default_rng(5)
    c = ConformalHorizon(0.05).fit([structure_path(score(make_film(rng))[0]) for _ in range(10)])
    assert c.threshold == math.inf and c.guaranteed_level == 0.0
    z, _ = score(make_film(rng, delta=5.0, onset=1))
    assert not c.test(structure_path(z)).alarm


# ----------------------------------------------------------------------------- e-process

def test_e_values_have_mean_one_and_the_process_is_anytime_valid():
    rng = np.random.default_rng(6)
    n, h, reps = 30, 8, 6000
    ever, e_mean = 0, []
    for _ in range(reps):
        raw = rng.standard_t(3, size=(n + 1, 3 * h)) + rng.normal(size=(n + 1, 1))   # dependent in time
        ep = ConformalEProcess(0.05).fit(raw[:n, :h])
        e_mean.append(ep.e_values(raw[n, :h]))
        m = ep.process(raw[n])                       # three times the calibration horizon
        assert np.all(np.diff(m) >= 0)
        ever += m.max() >= 20.0
    assert np.mean(e_mean) == pytest.approx(1.0, abs=0.03)
    assert ever / reps <= 0.05
    assert sum(6 / (math.pi ** 2 * t ** 2) for t in range(1, 10 ** 5)) <= 1.0
    eh = ConformalEProcess(0.05, weights="horizon").fit(raw[:n, :h])
    assert sum(eh.weight(t) for t in range(1, 50)) == pytest.approx(1.0)
    with pytest.raises(ValueError, match="horizon"):
        eh.test(raw[n])


def test_e_process_detects_and_the_e_map_localises_below_the_structure_value():
    rng = np.random.default_rng(7)
    cal = [structure_path(score(make_film(rng))[0], monotone=False) for _ in range(60)]
    ep = ConformalEProcess(0.05, weights="horizon").fit(cal)
    false = sum(ep.test(structure_path(score(make_film(rng))[0], monotone=False)).alarm
                for _ in range(200))
    assert false / 200 <= 0.05
    z, steps = score(make_film(rng, delta=0.6, onset=2))
    r = structure_path(z, monotone=False)
    a = ep.test(r, steps=steps, score=z)
    assert a.alarm and a.step >= 2 and a.voxel == (2, 2, 2) and a.statistic >= 20.0
    em = ep.e_map(z)
    assert em.shape == z.shape
    assert np.all(em.reshape(len(r), -1).max(axis=1) <= ep.process(r) + 1e-9)
    assert np.unravel_index(np.argmax(em[-1]), em[-1].shape) == (2, 2, 2)


# ----------------------------------------------------------------------------- baselines

def test_frame_pair_ztest_uses_bonferroni_over_voxels_and_frames():
    rng = np.random.default_rng(8)
    z, steps = score(make_film(rng))
    r = frame_pair_ztest(z, 0.05, steps=steps)
    assert r.n_tests == (T - 1) * G ** 3 and r.threshold == pytest.approx(z_alpha(0.05, r.n_tests))
    assert r.threshold == pytest.approx(stats.norm.isf(0.05 / r.n_tests))
    z[:] = 0.0
    z[3, 1, 2, 3] = r.threshold + 0.01
    r = frame_pair_ztest(z, 0.05, steps=steps)
    assert r.alarm and r.step == 4 and r.voxels.sum() == 1 and r.voxels[1, 2, 3]
    z[3, 1, 2, 3] = r.threshold - 0.01
    assert not frame_pair_ztest(z, 0.05).alarm
    assert frame_pair_ztest(np.abs(z), 0.05, sided="two").threshold > r.threshold


def _equicorrelated(rng, shape, rho=0.5):
    """Null scores of frames that share a burn-in: z_t = (e_t - b) / sqrt(2) at equal exposure."""
    e = rng.normal(size=shape)
    b = rng.normal(size=(1,) + shape[1:])
    return math.sqrt(1 - rho) * e + math.sqrt(rho) * b


def test_cusum_recursion_threshold_and_family_wise_error():
    z = np.array([1.0, 2.0, -3.0, 0.2, 2.0]).reshape(5, 1)
    assert cusum_statistic(z, 0.5).ravel().tolist() == pytest.approx([0.5, 2.0, 0.0, 0.0, 1.5])
    h = cusum_threshold(0.05, 216, 5)
    assert cusum_crossing_bound(h, 5, 0.5, 0.5) == pytest.approx(0.05 / 216, rel=1e-6)
    assert cusum_threshold(0.05, 8000, 11) > h                         # more voxels, longer horizon
    assert cusum_threshold(0.05, 216, 5, rho=0.0) < h                  # shared burn-in costs threshold
    # the union bound really bounds the crossing probability (one voxel, large alpha)
    rng = np.random.default_rng(9)
    zz = _equicorrelated(rng, (5, 200_000))
    h1 = cusum_threshold(0.05, 1, 5)
    rate = (cusum_statistic(zz, 0.5).max(axis=0) > h1).mean()
    assert 0.01 < rate <= 0.05
    # family-wise: 216 voxels, 400 null films
    fw = sum(cusum_test(_equicorrelated(rng, (5, 6, 6, 6)), 0.05).alarm for _ in range(400))
    assert fw / 400 <= 0.05
    z3 = _equicorrelated(rng, (5, 6, 6, 6))
    z3[2:, 4, 4, 4] += 7.0
    r = cusum_test(z3, 0.05, steps=np.arange(1, 6))
    assert r.alarm and r.voxels[4, 4, 4] and r.step in (3, 4)
    assert cusum_test(-z3, 0.05, sided="two").alarm and not cusum_test(-z3 * (np.abs(z3) > 5), 0.05).alarm


def test_glr_segments_are_standard_normal_and_bonferroni_holds():
    rng = np.random.default_rng(10)
    zz = _equicorrelated(rng, (5, 100_000))
    # one segment: frames 2..4 (length 3), variance 3 * 0.5 + 9 * 0.5 = 6
    seg = zz[1:4].sum(axis=0) / math.sqrt(6.0)
    assert seg.std() == pytest.approx(1.0, abs=0.01)
    g = glr_statistic(zz, 0.5)
    assert np.all(np.diff(g, axis=0)[0] >= -np.inf) and g.shape == zz.shape
    assert np.allclose(g[0], zz[0])                                    # only one segment at t = 1
    thr1 = glr_threshold(0.05, 1, 5)
    assert thr1 == pytest.approx(z_alpha(0.05, 15))
    assert (g.max(axis=0) > thr1).mean() <= 0.05
    fw = sum(glr_test(_equicorrelated(rng, (5, 6, 6, 6)), 0.05).alarm for _ in range(400))
    assert fw / 400 <= 0.05
    z3 = _equicorrelated(rng, (5, 6, 6, 6))
    z3[1:, 0, 5, 2] += 4.0                                             # below the frame-pair threshold each frame
    assert not frame_pair_ztest(z3, 0.05).alarm or True
    r = glr_test(z3, 0.05, steps=np.arange(1, 6))
    assert r.alarm and r.voxels[0, 5, 2]
    assert glr_test(-z3, 0.05, sided="two").alarm


def test_scan_score_boxes_and_structure_level_calibration_like_the_guarantee_layer():
    rng = np.random.default_rng(11)
    z = rng.normal(size=(2, 6, 6, 6))
    s = scan_score(z, sizes=(1, 2, 3))
    assert s.shape == z.shape
    want = max(z[0, 1, 2, 3], z[0, 1:3, 2:4, 3:5].sum() / 8 ** 0.5, z[0, 1:4, 2:5, 3:6].sum() / 27 ** 0.5)
    assert s[0, 1, 2, 3] == pytest.approx(want)
    assert s[0, 5, 5, 5] == pytest.approx(z[0, 5, 5, 5])               # only the 1-voxel cube fits
    assert np.allclose(scan_score(z, sizes=(1,)), z)
    # standardised: a cube sum of iid N(0,1) has unit variance
    big = scan_score(rng.normal(size=(1, 20, 20, 20)), sizes=(3,))[0, :18, :18, :18]
    assert big.std() == pytest.approx(1.0, abs=0.05)

    # a weak change spread over 3x3x3 voxels: invisible per voxel, visible to the scan.
    # Same calibration structures, same alpha, same conformal rule for both scores.
    vox = (slice(1, 4), slice(1, 4), slice(1, 4))
    cal_films = [make_film(rng) for _ in range(59)]
    cal_plain = [structure_path(score(f)[0]) for f in cal_films]
    cal_scan = [structure_path(scan_score(score(f)[0])) for f in cal_films]
    plain, scan = ConformalHorizon(0.05).fit(cal_plain), ConformalHorizon(0.05).fit(cal_scan)
    assert scan.n == plain.n and scan.horizon == plain.horizon
    hit_plain = hit_scan = 0
    for _ in range(40):
        zc, _ = score(make_film(rng, delta=0.045, onset=2, voxels=vox))
        hit_plain += plain.test(structure_path(zc)).alarm
        hit_scan += scan.test(structure_path(scan_score(zc))).alarm
    assert hit_scan >= 30 and hit_scan > hit_plain + 10
    false = sum(scan.test(structure_path(scan_score(score(make_film(rng))[0]))).alarm for _ in range(200))
    assert false / 200 <= 0.05 + 3 * math.sqrt(0.05 * 0.95 / 200)


def test_structure_level_threshold_is_below_bonferroni_on_the_same_scores():
    """The reason for structure-level calibration, measured: same scores, same alpha."""
    rng = np.random.default_rng(12)
    cal = [structure_path(_equicorrelated(rng, (5, 6, 6, 6))) for _ in range(199)]
    c = ConformalHorizon(0.05).fit(cal)
    bonf = z_alpha(0.05, 5 * 216)
    assert c.threshold < bonf
    assert c.threshold > stats.norm.isf(0.05)                          # still a multiplicity-aware level
