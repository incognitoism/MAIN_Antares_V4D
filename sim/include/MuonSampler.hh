// MuonSampler.hh
//
// Cosmic-ray muon primary sampler for the Vega-4D workbench (CONTRACTS.md §5).
// Geant4-free translation unit; must compile with plain g++ -std=c++17.
//
// Physics:
//   * Energy/zenith joint distribution from the Gaisser (1990) sea-level
//     parameterization [T.K. Gaisser, "Cosmic Rays and Particle Physics",
//     Cambridge University Press, 1990, eq. 6.72 (muon flux at production
//     angle)] with the low-energy and curved-Earth ("cos theta*")
//     modifications of Guan et al. 2015 [M. Guan, M.-C. Chu, J. Cao,
//     K.-B. Luk, C. Yang, "A parametrization of the cosmic-ray muon flux at
//     sea-level", arXiv:1509.06176, eqs. (3)-(5); cos theta* parameters from
//     D. Chirkin, hep-ph/0407078]:
//
//       dN/(dE dOmega) = 0.14 [ E (1 + 3.64 GeV / (E (cos th*)^1.29)) ]^-2.7
//                        * [ 1/(1 + 1.1 E cos th* / 115 GeV)
//                          + 0.054/(1 + 1.1 E cos th* / 850 GeV) ]
//                                             [cm^-2 s^-1 sr^-1 GeV^-1]
//
//     where E is the muon TOTAL energy in GeV.
//   * Sampling window per contract: E in [0.2, 500] GeV, zenith theta in
//     [0, 70 deg]. Sampling density is FLUX THROUGH THE HORIZONTAL SOURCE
//     PLANE, i.e. proportional to Phi(E, cos th) * cos th per unit d(cos th),
//     realized with rejection sampling under a precomputed envelope.
//   * Azimuth uniform in [0, 2 pi); charge ratio N(mu+)/N(mu-) = 1.27
//     (contract §5); start position uniform on the source plane z = +2500 mm,
//     |x|,|y| <= 1200 mm; directions strictly downward (uz < 0).
//   * There is no EcoMug or CRY back end.
//   * gaisser_targeted (CONTRACTS.md §5, schema 0.2.0, WP1.2): the same
//     spectrum, zenith law, azimuth and charge ratio, but CANDIDATES are drawn
//     with their crossing point uniform on the top tracking plane's footprint
//     enlarged by kTargetMarginMm per side (z = +800 mm, |x|,|y| <= 950 mm).
//     A candidate is KEPT (tracked) only if its straight line
//       (a) crosses the lower station's footprint enlarged by the same margin
//           (|x|,|y| <= 950 mm at z = -800 mm, hence at every plane), and
//       (b) comes through the source plane (|x|,|y| <= 1200 mm at
//           z = +2500 mm), the window gaisser_plane throws from.
//     A kept primary starts at its source-plane point, so it is exactly a
//     gaisser_plane primary conditioned on (a) and on crossing the enlarged top
//     footprint. Livetime is booked from the number of candidates DRAWN over
//     the enlarged area, never from the number kept: no acceptance factor is
//     estimated anywhere.
//   * gaisser_targeted_open: as gaisser_targeted without condition (b) — the
//     open sky above the top plane, which the 2.4 m source plane truncates. A
//     kept primary starts on its line at z = +2500 mm, or lower where the line
//     would leave |x|,|y| <= kOpenStartHalfMm. Not used for any dataset until
//     decided; it exists to measure what (b) removes.
//   * mono4gev_vertical: paper-1 compatibility — kinetic energy fixed at
//     4 GeV, direction (0,0,-1), position uniform on the source plane, same
//     charge ratio.
//
// Determinism: all randomness comes from one std::mt19937_64 seeded in the
// constructor; uniform doubles are derived from raw 64-bit draws (not
// std::uniform_real_distribution) so the stream is identical across standard
// library implementations. Same (mode, seed) => bit-identical sample sequence.

#ifndef VEGA4D_MUON_SAMPLER_HH
#define VEGA4D_MUON_SAMPLER_HH

#include <cstdint>
#include <random>
#include <string>

namespace vega4d {

enum class GeneratorMode {
  kGaisserPlane,       // "gaisser_plane" (default)
  kMono4GeVVertical,   // "mono4gev_vertical"
  kGaisserTargeted,    // "gaisser_targeted" (schema 0.2.0)
  kGaisserTargetedOpen,  // "gaisser_targeted_open" (schema 0.2.0)
};

// True for the two targeted modes (candidates drawn != primaries tracked).
bool isTargeted(GeneratorMode mode);

// Throws std::runtime_error for unknown names.
GeneratorMode generatorModeFromString(const std::string& name);
std::string generatorModeName(GeneratorMode mode);

// One primary muon. Units: mm, MeV, radians. pdg: 13 = mu-, -13 = mu+.
struct MuonState {
  double x_mm = 0.0, y_mm = 0.0, z_mm = 0.0;  // start position
  double ux = 0.0, uy = 0.0, uz = -1.0;       // unit direction, uz < 0
  double e_gev = 0.0;      // TOTAL energy (the Gaisser spectrum variable), GeV
  double ekin_mev = 0.0;   // kinetic energy for the particle gun, MeV
  int pdg = 13;            // 13 mu-, -13 mu+
  double theta_rad = 0.0;  // zenith angle (0 = straight down)
  double phi_rad = 0.0;    // azimuth
};

class MuonSampler {
 public:
  MuonSampler(GeneratorMode mode, std::uint64_t seed);

  // Draw the next primary to track. Deterministic given (mode, seed). In the
  // targeted modes this draws candidates until one is kept.
  MuonState sample();

  // Draw ONE candidate into `s`; returns true if it is kept (always true in
  // the untargeted modes). Every call counts as one candidate drawn.
  bool nextCandidate(MuonState& s);

  // Candidates drawn / kept so far by this sampler.
  std::uint64_t candidatesDrawn() const { return nDrawn_; }
  std::uint64_t candidatesKept() const { return nKept_; }

  // Number kept among the first nCandidates of the (mode, seed) stream: what a
  // run of nCandidates will track. Same stream as sample().
  static std::uint64_t countKept(GeneratorMode mode, std::uint64_t seed,
                                 std::uint64_t nCandidates);

  // Horizontal area the candidates' flux is booked against, cm^2: the source
  // plane (57600) or the enlarged top-plane footprint (36100).
  static double generationAreaCm2(GeneratorMode mode);
  // Pure geometry of the targeted selection for a crossing point (x, y) on
  // the top plane and a downward unit direction (exposed for tests).
  static bool crossesLowerStation(double xTop, double yTop, double ux, double uy,
                                  double uz);
  static bool comesThroughSourcePlane(double xTop, double yTop, double ux,
                                      double uy, double uz);

  GeneratorMode mode() const { return mode_; }
  // Rejection envelope bound on w(E,c) = Phi(E,c) * c * E (exposed for tests).
  double envelopeBound() const { return envMax_; }

  // --- physics functions (pure; unit-tested) ---------------------------------
  // Curved-Earth effective cosine (Guan et al. 2015 eq. 4 / Chirkin).
  static double cosThetaStar(double cosTheta);
  // Differential flux dN/(dE dOmega) in cm^-2 s^-1 sr^-1 GeV^-1; eGeV is the
  // muon total energy, cosTheta the zenith cosine at the surface.
  static double dPhiDEdOmega(double eGeV, double cosTheta);
  // Muons per cm^2 of horizontal area per minute inside the generator window:
  // Int dOmega cos(theta) Int dPhiDEdOmega dE over E in [kEminGeV, kEmaxGeV],
  // theta <= kThetaMaxDeg (composite Simpson, same grid as
  // vega4d.physics.flux.flux_window_per_cm2_min). 0.7683 for the contract
  // window. Livetime is booked against THIS, not against 1 cm^-2 min^-1.
  static double windowFluxPerCm2Min();

  // --- contract constants (§5, §1) -------------------------------------------
  static constexpr double kEminGeV = 0.2;
  static constexpr double kEmaxGeV = 500.0;
  static constexpr double kThetaMaxDeg = 70.0;
  static constexpr double kChargeRatio = 1.27;      // N(mu+)/N(mu-)
  static constexpr double kMonoEkinGeV = 4.0;       // mono4gev_vertical
  static constexpr double kMuonMassGeV = 0.1056583755;  // PDG 2024
  static constexpr double kTargetMarginMm = 150.0;      // per side, both footprints
  static constexpr double kOpenStartHalfMm = 1400.0;    // lateral start limit, open mode

 private:
  double u01();  // uniform in [0, 1), 53-bit, stdlib-independent
  void drawKinematics(MuonState& s);  // E, zenith, azimuth, direction, charge

  std::uint64_t nDrawn_ = 0;
  std::uint64_t nKept_ = 0;

  GeneratorMode mode_;
  std::mt19937_64 rng_;
  double cosMin_ = 0.0;  // cos(70 deg)
  double envMax_ = 0.0;  // rejection envelope (with safety margin)
};

}  // namespace vega4d

#endif  // VEGA4D_MUON_SAMPLER_HH
