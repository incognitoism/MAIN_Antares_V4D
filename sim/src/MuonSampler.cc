// MuonSampler.cc — see MuonSampler.hh. Geant4-free.

#include "MuonSampler.hh"

#include <algorithm>
#include <cmath>
#include <stdexcept>

#include "Vega4DGeometry.hh"

namespace vega4d {

namespace {

constexpr double kPi = 3.14159265358979323846;

// cos(theta*) parameters (Chirkin hep-ph/0407078, as used by Guan et al. 2015).
constexpr double kP1 = 0.102573;
constexpr double kP2 = -0.068287;
constexpr double kP3 = 0.958633;
constexpr double kP4 = 0.0407253;
constexpr double kP5 = 0.817285;

// Rejection envelope safety margin over the scanned grid maximum. w(E, c) is
// smooth and unimodal-ish in log E, so a 256x128 scan plus 35% headroom is a
// safe upper bound (verified against a finer scan in the unit tests).
constexpr double kEnvelopeMargin = 1.35;
constexpr int kEnvScanNE = 256;
constexpr int kEnvScanNC = 128;

}  // namespace

GeneratorMode generatorModeFromString(const std::string& name) {
  if (name == "gaisser_plane") return GeneratorMode::kGaisserPlane;
  if (name == "mono4gev_vertical") return GeneratorMode::kMono4GeVVertical;
  throw std::runtime_error(
      "unknown generator '" + name +
      "' (expected 'gaisser_plane' or 'mono4gev_vertical')");
}

std::string generatorModeName(GeneratorMode mode) {
  switch (mode) {
    case GeneratorMode::kGaisserPlane:
      return "gaisser_plane";
    case GeneratorMode::kMono4GeVVertical:
      return "mono4gev_vertical";
  }
  return "unknown";  // unreachable
}

double MuonSampler::cosThetaStar(double cosTheta) {
  const double c = std::clamp(cosTheta, 0.0, 1.0);
  const double num =
      c * c + kP1 * kP1 + kP2 * std::pow(c, kP3) + kP4 * std::pow(c, kP5);
  const double den = 1.0 + kP1 * kP1 + kP2 + kP4;
  return std::sqrt(std::max(0.0, num / den));
}

double MuonSampler::dPhiDEdOmega(double eGeV, double cosTheta) {
  if (eGeV <= 0.0) return 0.0;
  const double cs = cosThetaStar(cosTheta);
  // Guan et al. 2015 eq. (5): low-energy-corrected Gaisser 1990 spectrum.
  const double eEff = eGeV * (1.0 + 3.64 / (eGeV * std::pow(cs, 1.29)));
  const double pion = 1.0 / (1.0 + 1.1 * eGeV * cs / 115.0);
  const double kaon = 0.054 / (1.0 + 1.1 * eGeV * cs / 850.0);
  return 0.14 * std::pow(eEff, -2.7) * (pion + kaon);
}

double MuonSampler::windowFluxPerCm2Min() {
  static const double value = [] {
    const int nTheta = 400, nLogE = 4000;  // intervals (even): composite Simpson
    const double pi = 3.14159265358979323846;
    const double thMax = kThetaMaxDeg * pi / 180.0;
    const double uLo = std::log(kEminGeV), uHi = std::log(kEmaxGeV);
    const double dTh = thMax / nTheta, dU = (uHi - uLo) / nLogE;
    auto weight = [](int i, int n) { return (i == 0 || i == n) ? 1.0 : (i % 2 ? 4.0 : 2.0); };
    double outer = 0.0;
    for (int it = 0; it <= nTheta; ++it) {
      const double th = it * dTh, c = std::cos(th);
      double inner = 0.0;
      for (int ie = 0; ie <= nLogE; ++ie) {
        const double e = std::exp(uLo + ie * dU);
        inner += weight(ie, nLogE) * dPhiDEdOmega(e, c) * e;  // dE = E du
      }
      inner *= dU / 3.0;
      outer += weight(it, nTheta) * 2.0 * pi * std::sin(th) * c * inner;
    }
    return outer * dTh / 3.0 * 60.0;
  }();
  return value;
}

MuonSampler::MuonSampler(GeneratorMode mode, std::uint64_t seed)
    : mode_(mode), rng_(seed) {
  cosMin_ = std::cos(kThetaMaxDeg * kPi / 180.0);
  // Envelope for w(E, c) = Phi(E, c) * c * E. The trailing factor E is the
  // Jacobian of the log-uniform energy proposal (q(E) dE = const * dlnE).
  const double lnRatio = std::log(kEmaxGeV / kEminGeV);
  double m = 0.0;
  for (int i = 0; i <= kEnvScanNE; ++i) {
    const double e = kEminGeV * std::exp(lnRatio * i / kEnvScanNE);
    for (int j = 0; j <= kEnvScanNC; ++j) {
      const double c = cosMin_ + (1.0 - cosMin_) * j / kEnvScanNC;
      m = std::max(m, dPhiDEdOmega(e, c) * c * e);
    }
  }
  envMax_ = kEnvelopeMargin * m;
}

double MuonSampler::u01() {
  // 53-bit mantissa uniform in [0, 1); independent of stdlib distributions.
  return static_cast<double>(rng_() >> 11) * 0x1.0p-53;
}

MuonState MuonSampler::sample() {
  MuonState s;
  s.z_mm = kSourceZMm;

  double cosTheta = 1.0;
  if (mode_ == GeneratorMode::kMono4GeVVertical) {
    s.e_gev = kMonoEkinGeV + kMuonMassGeV;  // total = kinetic + mass
    s.ekin_mev = kMonoEkinGeV * 1000.0;
    s.theta_rad = 0.0;
    s.phi_rad = 0.0;
    s.ux = 0.0;
    s.uy = 0.0;
    s.uz = -1.0;
  } else {
    // Rejection sampling of (E, cos theta) under the envelope.
    const double lnRatio = std::log(kEmaxGeV / kEminGeV);
    double e = 0.0, c = 1.0;
    bool accepted = false;
    for (long attempt = 0; attempt < 100000000L; ++attempt) {
      e = kEminGeV * std::exp(lnRatio * u01());   // log-uniform proposal
      c = cosMin_ + (1.0 - cosMin_) * u01();      // uniform in cos theta
      const double w = dPhiDEdOmega(e, c) * c * e;
      if (u01() * envMax_ <= w) {
        accepted = true;
        break;
      }
    }
    if (!accepted)
      throw std::logic_error("MuonSampler: rejection sampling did not converge");
    cosTheta = c;
    s.e_gev = e;
    s.ekin_mev = (e - kMuonMassGeV) * 1000.0;
    s.theta_rad = std::acos(std::clamp(cosTheta, -1.0, 1.0));
    s.phi_rad = 2.0 * kPi * u01();
    const double sinTheta = std::sqrt(std::max(0.0, 1.0 - cosTheta * cosTheta));
    s.ux = sinTheta * std::cos(s.phi_rad);
    s.uy = sinTheta * std::sin(s.phi_rad);
    s.uz = -cosTheta;  // downward
  }

  // Charge: N(mu+)/N(mu-) = 1.27  =>  P(mu+) = 1.27/2.27. PDG codes: mu- = 13,
  // mu+ = -13.
  s.pdg = (u01() < kChargeRatio / (1.0 + kChargeRatio)) ? -13 : 13;

  // Start position uniform on the source plane.
  s.x_mm = (2.0 * u01() - 1.0) * kSourceHalfMm;
  s.y_mm = (2.0 * u01() - 1.0) * kSourceHalfMm;
  return s;
}

}  // namespace vega4d
