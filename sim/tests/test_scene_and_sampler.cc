// test_scene_and_sampler.cc
//
// Geant4-free unit tests for the scene loader (SceneModel) and the cosmic
// muon sampler (MuonSampler). Built and run by scripts/test_cpp.sh with plain
// g++ -std=c++17; also available through the CMake option VEGA4D_BUILD_TESTS.

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

#include "MuonSampler.hh"
#include "SceneModel.hh"
#include "Vega4DGeometry.hh"

namespace {

int g_checks = 0;

#define CHECK(cond)                                                        \
  do {                                                                     \
    ++g_checks;                                                            \
    if (!(cond)) {                                                         \
      std::cerr << "FAILED: " << #cond << "\n  at " << __FILE__ << ":"     \
                << __LINE__ << "\n";                                       \
      std::exit(1);                                                        \
    }                                                                      \
  } while (0)

#define CHECK_NEAR(a, b, tol)                                              \
  do {                                                                     \
    ++g_checks;                                                            \
    const double va = (a), vb = (b);                                       \
    if (!(std::fabs(va - vb) <= (tol))) {                                  \
      std::cerr << "FAILED: |" << #a << " - " << #b << "| <= " << (tol)    \
                << "  (" << va << " vs " << vb << ")\n  at " << __FILE__   \
                << ":" << __LINE__ << "\n";                                \
      std::exit(1);                                                        \
    }                                                                      \
  } while (0)

#define CHECK_THROWS(expr)                                                 \
  do {                                                                     \
    ++g_checks;                                                            \
    bool threw = false;                                                    \
    try {                                                                  \
      (void)(expr);                                                        \
    } catch (const std::runtime_error&) {                                  \
      threw = true;                                                        \
    }                                                                      \
    if (!threw) {                                                          \
      std::cerr << "FAILED: expected std::runtime_error from " << #expr    \
                << "\n  at " << __FILE__ << ":" << __LINE__ << "\n";       \
      std::exit(1);                                                        \
    }                                                                      \
  } while (0)

const char* kGoodScene = R"JSON({
  "schema_version": "0.1.0",
  "meta": {"trajectory_id": "traj_test", "scene_id": "traj_test_t00",
           "t_days": 0.0, "step_index": 0, "seed": 42,
           "degradation_kind": "corrosion", "notes": ""},
  "world": {"block_half_mm": 500.0, "material": "CONCRETE",
            "moisture_saturation": 0.0, "chloride_front_mm": 12.5},
  "rebar": [
    {"bar_id": 0, "x_mm": -450.0, "y_mm": -450.0,
     "segments": [{"z0_mm": -500.0, "z1_mm": 500.0,
                   "r_steel_mm": 15.0, "r_rust_mm": 15.0}]},
    {"bar_id": 1, "x_mm": 0.0, "y_mm": 0.0,
     "segments": [
       {"z0_mm": -100.0, "z1_mm": 200.0, "r_steel_mm": 13.2, "r_rust_mm": 18.4},
       {"z0_mm": -500.0, "z1_mm": -100.0, "r_steel_mm": 15.0, "r_rust_mm": 15.0},
       {"z0_mm": 200.0, "z1_mm": 500.0, "r_steel_mm": 15.0, "r_rust_mm": 15.0}]}
  ],
  "defects": [
    {"defect_id": 0, "type": "delamination", "shape": "box", "material": "AIR",
     "center_mm": [0.0, 0.0, 120.0], "half_mm": [400.0, 400.0, 9.0],
     "rot_deg": [0, 0, 0]},
    {"defect_id": 1, "type": "honeycomb", "shape": "ellipsoid",
     "material": "CONCRETE_HONEY", "center_mm": [-200.0, 150.0, -300.0],
     "half_mm": [120.0, 90.0, 60.0], "rot_deg": [0.0, 0.0, 30.0]}
  ]
})JSON";

// Return a copy of the good scene with `from` replaced by `to` (first match).
std::string mutate(const std::string& from, const std::string& to) {
  std::string s = kGoodScene;
  const auto pos = s.find(from);
  if (pos == std::string::npos) {
    std::cerr << "test bug: pattern not found: " << from << "\n";
    std::exit(1);
  }
  return s.replace(pos, from.size(), to);
}

void testSceneParsingAndValidation() {
  namespace fs = std::filesystem;

  // Round-trip through a real file to exercise loadScene().
  const fs::path p = fs::temp_directory_path() / "vega4d_test_scene.json";
  {
    std::ofstream out(p);
    out << kGoodScene;
  }
  const vega4d::Scene s = vega4d::loadScene(p.string());
  fs::remove(p);

  CHECK(s.schema_version == "0.1.0");
  CHECK(s.meta.scene_id == "traj_test_t00");
  CHECK(s.meta.trajectory_id == "traj_test");
  CHECK(s.meta.seed == 42);
  CHECK(s.meta.degradation_kind == "corrosion");
  CHECK_NEAR(s.world.block_half_mm, 500.0, 1e-12);
  CHECK(s.world.material == "CONCRETE");
  CHECK_NEAR(s.world.chloride_front_mm, 12.5, 1e-12);
  CHECK(s.rebar.size() == 2);
  CHECK(s.defects.size() == 2);

  // Segments must come back sorted by z0 (input for bar 1 was shuffled).
  const vega4d::Bar& b1 = s.rebar[1];
  CHECK(b1.segments.size() == 3);
  CHECK_NEAR(b1.segments[0].z0_mm, -500.0, 1e-12);
  CHECK_NEAR(b1.segments[1].z0_mm, -100.0, 1e-12);
  CHECK_NEAR(b1.segments[1].r_steel_mm, 13.2, 1e-12);
  CHECK_NEAR(b1.segments[1].r_rust_mm, 18.4, 1e-12);
  CHECK_NEAR(b1.maxRustRadiusMm(), 18.4, 1e-12);

  const vega4d::Defect& d1 = s.defects[1];
  CHECK(d1.shape == "ellipsoid");
  CHECK(d1.material == "CONCRETE_HONEY");
  CHECK(d1.hasRotation());
  // AABB of the 30-deg-rotated ellipsoid: bounded by the rotated box.
  const auto a = d1.aabbHalfMm();
  const double c30 = std::cos(30.0 * 3.14159265358979323846 / 180.0);
  const double s30 = 0.5;
  CHECK_NEAR(a[0], c30 * 120.0 + s30 * 90.0, 1e-9);
  CHECK_NEAR(a[1], s30 * 120.0 + c30 * 90.0, 1e-9);
  CHECK_NEAR(a[2], 60.0, 1e-9);

  // --- negative cases ---------------------------------------------------------
  // (a) gap in the segment partition
  CHECK_THROWS(vega4d::parseScene(
      mutate("\"z0_mm\": -100.0, \"z1_mm\": 200.0",
             "\"z0_mm\": -50.0, \"z1_mm\": 200.0"),
      "gap"));
  // (b) r_rust < r_steel
  CHECK_THROWS(vega4d::parseScene(
      mutate("\"r_steel_mm\": 13.2, \"r_rust_mm\": 18.4",
             "\"r_steel_mm\": 13.2, \"r_rust_mm\": 10.0"),
      "rust<steel"));
  // (c) segments not reaching the block top
  CHECK_THROWS(vega4d::parseScene(
      mutate("{\"z0_mm\": 200.0, \"z1_mm\": 500.0, \"r_steel_mm\": 15.0, "
             "\"r_rust_mm\": 15.0}]}",
             "{\"z0_mm\": 200.0, \"z1_mm\": 400.0, \"r_steel_mm\": 15.0, "
             "\"r_rust_mm\": 15.0}]}"),
      "short"));
  // (d) unknown defect material
  CHECK_THROWS(
      vega4d::parseScene(mutate("\"material\": \"AIR\"", "\"material\": \"GOLD\""),
                         "material"));
  // (e) unknown shape
  CHECK_THROWS(vega4d::parseScene(
      mutate("\"shape\": \"box\"", "\"shape\": \"sphere\""), "shape"));
  // (f) unsupported schema version
  CHECK_THROWS(vega4d::parseScene(
      mutate("\"schema_version\": \"0.1.0\"", "\"schema_version\": \"9.9.0\""),
      "schema"));
  // (g) a defect MAY protrude from a block face (the detector clips it; the
  //     Python engines see nothing outside the block anyway) ...
  CHECK(!vega4d::parseScene(
             mutate("\"center_mm\": [0.0, 0.0, 120.0]", "\"center_mm\": [0.0, 0.0, 495.0]"),
             "protrude")
             .defects.empty());
  //     ... but it must reach the block interior.
  CHECK_THROWS(vega4d::parseScene(
      mutate("\"center_mm\": [0.0, 0.0, 120.0]", "\"center_mm\": [0.0, 0.0, 2000.0]"),
      "outside"));
  //     A protruding defect is flagged as such (this is the shape of the 64
  //     crack/delamination scenes of full_v1 that the pre-2026-10-20 validator
  //     rejected); defects well inside the block are not.
  {
    const vega4d::Scene sp = vega4d::parseScene(
        mutate("\"center_mm\": [0.0, 0.0, 120.0]", "\"center_mm\": [0.0, 0.0, 495.0]"),
        "protrude");
    CHECK(vega4d::defectProtrudesBlock(sp.defects[0], sp.world.block_half_mm));
    CHECK(!vega4d::defectProtrudesBlock(sp.defects[1], sp.world.block_half_mm));
    CHECK(!vega4d::defectProtrudesBlock(s.defects[0], s.world.block_half_mm));
  }
  // (h) malformed JSON
  CHECK_THROWS(vega4d::parseScene("{\"schema_version\": ", "truncated"));
  // (i) missing file
  CHECK_THROWS(vega4d::loadScene("/nonexistent/vega4d/scene.json"));

  std::cout << "[scene] parsing + validation OK\n";
}

void testGeometryHelpers() {
  // Rz(90 deg): x-axis -> y-axis.
  const vega4d::Mat3 r = vega4d::rotationMatrixZYX({{0.0, 0.0, 90.0}});
  CHECK_NEAR(r[0][0], 0.0, 1e-12);
  CHECK_NEAR(r[1][0], 1.0, 1e-12);
  CHECK_NEAR(r[2][2], 1.0, 1e-12);
  // Orthonormality of a generic rotation: R R^T = I.
  const vega4d::Mat3 g = vega4d::rotationMatrixZYX({{31.0, -47.0, 112.0}});
  for (int i = 0; i < 3; ++i)
    for (int j = 0; j < 3; ++j) {
      double dot = 0.0;
      for (int k = 0; k < 3; ++k) dot += g[i][k] * g[j][k];
      CHECK_NEAR(dot, i == j ? 1.0 : 0.0, 1e-12);
    }

  // Circle-rectangle intersection in xy.
  CHECK(vega4d::circleIntersectsRectXY(0, 0, 10, 0, 0, 5, 5));      // overlap
  CHECK(vega4d::circleIntersectsRectXY(20, 0, 10, 0, 0, 10, 5));    // edge touch
  CHECK(!vega4d::circleIntersectsRectXY(20, 20, 5, 0, 0, 10, 10));  // corner miss
  CHECK(vega4d::circleIntersectsRectXY(17, 17, 10, 0, 0, 10, 10));  // corner hit
  std::cout << "[geom] rotation + intersection helpers OK\n";
}

void testFluxFunction() {
  using MS = vega4d::MuonSampler;
  // cos(theta*) limits: exactly 1 at vertical, ~0.104 at horizontal (Chirkin).
  CHECK_NEAR(MS::cosThetaStar(1.0), 1.0, 1e-12);
  CHECK(MS::cosThetaStar(0.0) > 0.08 && MS::cosThetaStar(0.0) < 0.13);
  // Vertical flux at 100 GeV: Guan-modified Gaisser gives ~2.8e-7
  // /cm^2/s/sr/GeV (standard Gaisser: ~3.1e-7).
  const double f100 = MS::dPhiDEdOmega(100.0, 1.0);
  CHECK(f100 > 2.0e-7 && f100 < 4.0e-7);
  // Monotone decrease with energy at fixed angle (well above the low-E turnon).
  CHECK(MS::dPhiDEdOmega(5.0, 1.0) > MS::dPhiDEdOmega(10.0, 1.0));
  CHECK(MS::dPhiDEdOmega(10.0, 1.0) > MS::dPhiDEdOmega(100.0, 1.0));
  CHECK(MS::dPhiDEdOmega(100.0, 1.0) > MS::dPhiDEdOmega(500.0, 1.0));
  // At high energy, slant fluxes exceed vertical (sec-theta enhancement).
  CHECK(MS::dPhiDEdOmega(100.0, 0.5) > MS::dPhiDEdOmega(100.0, 1.0));
  std::cout << "[flux] Guan/Gaisser parameterization OK (Phi(100 GeV, 0 deg) = "
            << f100 << " /cm^2/s/sr/GeV)\n";
}

void testSamplerStatistics() {
  using MS = vega4d::MuonSampler;
  const int n = 20000;
  MS sampler(vega4d::GeneratorMode::kGaisserPlane, 20260907ULL);

  // Envelope safety: a finer scan than the constructor's must stay below it.
  {
    double m = 0.0;
    const double lnRatio = std::log(MS::kEmaxGeV / MS::kEminGeV);
    const double cmin = std::cos(MS::kThetaMaxDeg * 3.14159265358979323846 / 180.0);
    for (int i = 0; i <= 1024; ++i) {
      const double e = MS::kEminGeV * std::exp(lnRatio * i / 1024.0);
      for (int j = 0; j <= 512; ++j) {
        const double c = cmin + (1.0 - cmin) * j / 512.0;
        m = std::max(m, MS::dPhiDEdOmega(e, c) * c * e);
      }
    }
    CHECK(m <= sampler.envelopeBound());
  }

  double sumTheta = 0.0, sumE = 0.0;
  int nPlus = 0, nMinus = 0;
  int nAbove10 = 0;
  // Geometric energy bins above 10 GeV: [10,20), [20,40), [40,80), [80,160).
  int bins[4] = {0, 0, 0, 0};
  double maxE = 0.0, minE = 1e30;

  for (int i = 0; i < n; ++i) {
    const vega4d::MuonState s = sampler.sample();
    // Hard contract bounds.
    CHECK(s.e_gev >= MS::kEminGeV && s.e_gev <= MS::kEmaxGeV);
    CHECK(s.ekin_mev > 0.0);
    CHECK(s.theta_rad >= 0.0 &&
          s.theta_rad <= MS::kThetaMaxDeg * 3.14159265358979323846 / 180.0 + 1e-9);
    CHECK(s.uz < 0.0);
    CHECK_NEAR(s.ux * s.ux + s.uy * s.uy + s.uz * s.uz, 1.0, 1e-9);
    CHECK(std::fabs(s.x_mm) <= vega4d::kSourceHalfMm);
    CHECK(std::fabs(s.y_mm) <= vega4d::kSourceHalfMm);
    CHECK_NEAR(s.z_mm, vega4d::kSourceZMm, 1e-12);
    CHECK(s.pdg == 13 || s.pdg == -13);

    sumTheta += s.theta_rad;
    sumE += s.e_gev;
    (s.pdg == -13 ? nPlus : nMinus)++;
    if (s.e_gev >= 10.0) ++nAbove10;
    if (s.e_gev >= 10.0 && s.e_gev < 20.0) ++bins[0];
    if (s.e_gev >= 20.0 && s.e_gev < 40.0) ++bins[1];
    if (s.e_gev >= 40.0 && s.e_gev < 80.0) ++bins[2];
    if (s.e_gev >= 80.0 && s.e_gev < 160.0) ++bins[3];
    maxE = std::max(maxE, s.e_gev);
    minE = std::min(minE, s.e_gev);
  }

  const double meanThetaDeg = (sumTheta / n) * 180.0 / 3.14159265358979323846;
  const double meanE = sumE / n;
  const double chargeRatio = double(nPlus) / double(std::max(1, nMinus));
  std::cout << "[sampler] n=" << n << "  mean(theta)=" << meanThetaDeg
            << " deg  mean(E)=" << meanE << " GeV  E range=[" << minE << ", "
            << maxE << "]  mu+/mu-=" << chargeRatio << "  N(E>10GeV)="
            << nAbove10 << "  decades " << bins[0] << "/" << bins[1] << "/"
            << bins[2] << "/" << bins[3] << "\n";

  // Flux-weighted zenith for a ~cos^2 intensity, theta <= 70 deg: mean around
  // 28-35 deg. Generous physical window:
  CHECK(meanThetaDeg > 22.0 && meanThetaDeg < 40.0);
  // Mean total energy of the sea-level spectrum in [0.2, 500] GeV: a few GeV.
  CHECK(meanE > 3.0 && meanE < 12.0);
  // Spectrum roughly decreasing above 10 GeV (successive octaves must drop).
  CHECK(bins[0] > 100);  // enough statistics for the shape test to mean something
  CHECK(bins[0] > bins[1]);
  CHECK(bins[1] > bins[2]);
  CHECK(bins[2] > bins[3]);
  // Charge ratio 1.27 within ~7 sigma statistical window.
  CHECK(chargeRatio > 1.15 && chargeRatio < 1.40);
}

void testDeterminism() {
  using vega4d::GeneratorMode;
  vega4d::MuonSampler a(GeneratorMode::kGaisserPlane, 777ULL);
  vega4d::MuonSampler b(GeneratorMode::kGaisserPlane, 777ULL);
  vega4d::MuonSampler c(GeneratorMode::kGaisserPlane, 778ULL);
  bool anyDiffSeedDiff = false;
  for (int i = 0; i < 200; ++i) {
    const auto sa = a.sample();
    const auto sb = b.sample();
    const auto sc = c.sample();
    CHECK(sa.x_mm == sb.x_mm && sa.y_mm == sb.y_mm);
    CHECK(sa.ux == sb.ux && sa.uy == sb.uy && sa.uz == sb.uz);
    CHECK(sa.e_gev == sb.e_gev && sa.ekin_mev == sb.ekin_mev);
    CHECK(sa.pdg == sb.pdg);
    anyDiffSeedDiff = anyDiffSeedDiff || (sa.e_gev != sc.e_gev) ||
                      (sa.x_mm != sc.x_mm) || (sa.pdg != sc.pdg);
  }
  CHECK(anyDiffSeedDiff);
  std::cout << "[sampler] determinism OK (same seed bit-identical, "
               "different seed differs)\n";
}

void testMonoMode() {
  vega4d::MuonSampler m(vega4d::GeneratorMode::kMono4GeVVertical, 5ULL);
  int nPlus = 0;
  for (int i = 0; i < 500; ++i) {
    const auto s = m.sample();
    CHECK_NEAR(s.ekin_mev, 4000.0, 1e-9);
    CHECK_NEAR(s.ux, 0.0, 1e-12);
    CHECK_NEAR(s.uy, 0.0, 1e-12);
    CHECK_NEAR(s.uz, -1.0, 1e-12);
    CHECK_NEAR(s.z_mm, vega4d::kSourceZMm, 1e-12);
    CHECK(std::fabs(s.x_mm) <= vega4d::kSourceHalfMm);
    CHECK(std::fabs(s.y_mm) <= vega4d::kSourceHalfMm);
    if (s.pdg == -13) ++nPlus;
  }
  CHECK(nPlus > 200 && nPlus < 360);  // P(mu+) = 0.5595, n = 500
  // Mode-name round trip.
  CHECK(vega4d::generatorModeFromString("gaisser_plane") ==
        vega4d::GeneratorMode::kGaisserPlane);
  CHECK(vega4d::generatorModeFromString("mono4gev_vertical") ==
        vega4d::GeneratorMode::kMono4GeVVertical);
  CHECK_THROWS(vega4d::generatorModeFromString("isotropic"));
  std::cout << "[sampler] mono4gev_vertical mode OK\n";
}

}  // namespace

// Livetime bookkeeping: the window integral of the generator's own spectrum.
static void testWindowFlux() {
  using vega4d::MuonSampler;
  const double v = MuonSampler::windowFluxPerCm2Min();
  // value of vega4d.physics.flux.flux_window_per_cm2_min() (same Simpson grid)
  CHECK_NEAR(v, 0.7682575599055578, 1e-9);
  // independent midpoint rule on a different grid: 0.1 %
  const double pi = 3.14159265358979323846;
  const int nT = 700, nE = 3000;
  const double thMax = MuonSampler::kThetaMaxDeg * pi / 180.0;
  const double uLo = std::log(MuonSampler::kEminGeV), uHi = std::log(MuonSampler::kEmaxGeV);
  double sum = 0.0;
  for (int i = 0; i < nT; ++i) {
    const double th = (i + 0.5) * thMax / nT;
    double inner = 0.0;
    for (int j = 0; j < nE; ++j) {
      const double e = std::exp(uLo + (j + 0.5) * (uHi - uLo) / nE);
      inner += MuonSampler::dPhiDEdOmega(e, std::cos(th)) * e;
    }
    sum += 2.0 * pi * std::sin(th) * std::cos(th) * inner * (uHi - uLo) / nE;
  }
  CHECK_NEAR(sum * thMax / nT * 60.0, v, 1e-3 * v);
  std::cout << "[flux] window integral " << v << " /cm^2/min OK\n";
}

int main() {
  testWindowFlux();
  testSceneParsingAndValidation();
  testGeometryHelpers();
  testFluxFunction();
  testSamplerStatistics();
  testDeterminism();
  testMonoMode();
  std::cout << "ALL TESTS PASSED (" << g_checks << " checks)\n";
  return 0;
}
