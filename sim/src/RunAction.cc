// RunAction.cc — see RunAction.hh.

#include "RunAction.hh"

#include <cmath>
#include <cstdio>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <utility>

#include "G4Run.hh"
#include "globals.hh"

#include "Vega4DGeometry.hh"

namespace vega4d {

namespace {

// Minimal JSON string escaping for the meta sidecar.
std::string jsonEscape(const std::string& s) {
  std::string out;
  out.reserve(s.size() + 8);
  for (const char c : s) {
    switch (c) {
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\n': out += "\\n"; break;
      case '\r': out += "\\r"; break;
      case '\t': out += "\\t"; break;
      default:
        if (static_cast<unsigned char>(c) < 0x20) {
          char buf[8];
          std::snprintf(buf, sizeof(buf), "\\u%04x", c);
          out += buf;
        } else {
          out += c;
        }
    }
  }
  return out;
}

}  // namespace

RunAction::RunAction(std::string outPath, std::uint64_t seed,
                     std::string generatorName)
    : outPath_(std::move(outPath)),
      metaPath_(metaPathFor(outPath_)),
      generatorName_(std::move(generatorName)),
      seed_(seed) {}

RunAction::~RunAction() {
  if (gz_ != nullptr) {  // safety net; normally closed in EndOfRunAction
    gzclose(gz_);
    gz_ = nullptr;
  }
}

std::string RunAction::metaPathFor(const std::string& outPath) {
  const std::string suffix = ".csv.gz";
  if (outPath.size() > suffix.size() &&
      outPath.compare(outPath.size() - suffix.size(), suffix.size(), suffix) ==
          0) {
    return outPath.substr(0, outPath.size() - suffix.size()) + ".meta.json";
  }
  return outPath + ".meta.json";
}

double RunAction::equivalentLivetimeDays(long long nPrimaries) {
  // Contract §5 livetime bookkeeping. Approximation (documented on the Python
  // side in physics/flux.py as well): the rule-of-thumb integral intensity of
  // cosmic muons through a horizontal surface at sea level is
  //   I ~ 1 muon cm^-2 min^-1   (PDG "Cosmic Rays" review).
  // Every generated primary starts on the source plane of area
  //   A = (2 * 1200 mm)^2 = 240 cm * 240 cm = 57600 cm^2,
  // so N primaries represent N / (I * A) minutes of sky. Our generator only
  // covers theta <= 70 deg and E_total in [0.2, 500] GeV, which contains the
  // large majority of the all-angle integral; that residual acceptance
  // difference is deliberately absorbed into the 1 cm^-2 min^-1 constant so
  // both engines and the Python bookkeeping agree by construction.
  const double areaCm2 =
      (2.0 * kSourceHalfMm / 10.0) * (2.0 * kSourceHalfMm / 10.0);
  const double minutes = static_cast<double>(nPrimaries) / areaCm2;
  return minutes / 1440.0;  // minutes per day
}

void RunAction::BeginOfRunAction(const G4Run* /*run*/) {
  nRows_ = 0;
  gz_ = gzopen(outPath_.c_str(), "wb");
  if (gz_ == nullptr) {
    G4Exception("vega4d::RunAction::BeginOfRunAction", "vega4d.io.001",
                FatalException,
                ("cannot open output file '" + outPath_ + "'").c_str());
    return;
  }
  gzprintf(gz_, "%s\n", kHitsCsvHeader);
  G4cout << "vega4d_sim: writing hits to " << outPath_ << G4endl;
}

void RunAction::writeRows(const std::vector<HitRow>& rows) {
  if (gz_ == nullptr) return;
  for (const HitRow& r : rows) {
    // Column order is normative (contract §6). Positions to 0.1 um, momenta /
    // energies with 7 significant digits, time to 1e-4 ns.
    gzprintf(gz_, "%lld,%d,%d,%d,%d,%d,%.4f,%.4f,%.4f,%.7g,%.7g,%.7g,%.7g,%.7g,%.4f\n",
             r.event_id, r.plane_id, r.track_id, r.parent_id, r.pdg,
             r.is_primary, r.x_mm, r.y_mm, r.z_mm, r.px_mev, r.py_mev,
             r.pz_mev, r.ekin_mev, r.edep_mev, r.t_ns);
  }
  nRows_ += static_cast<long long>(rows.size());
}

void RunAction::writeMeta(long long nPrimaries) const {
  std::ofstream out(metaPath_);
  if (!out) {
    G4Exception("vega4d::RunAction::writeMeta", "vega4d.io.002",
                FatalException,
                ("cannot open meta file '" + metaPath_ + "'").c_str());
    return;
  }
  std::ostringstream days;
  days << std::setprecision(12) << equivalentLivetimeDays(nPrimaries);
  out << "{\n"
      << "  \"n_primaries\": " << nPrimaries << ",\n"
      << "  \"seed\": " << seed_ << ",\n"
      << "  \"engine\": \"geant4\",\n"
      << "  \"generator\": \"" << jsonEscape(generatorName_) << "\",\n"
      << "  \"equivalent_livetime_days\": " << days.str() << ",\n"
      << "  \"schema_version\": \"" << kSchemaVersion << "\"\n"
      << "}\n";
}

void RunAction::EndOfRunAction(const G4Run* run) {
  if (gz_ != nullptr) {
    gzclose(gz_);
    gz_ = nullptr;
  }
  const long long nPrimaries = run->GetNumberOfEvent();
  writeMeta(nPrimaries);
  G4cout << "vega4d_sim: run finished — " << nPrimaries << " primaries, "
         << nRows_ << " hit rows, equivalent livetime "
         << equivalentLivetimeDays(nPrimaries) << " days\n"
         << "vega4d_sim: meta written to " << metaPath_ << G4endl;
}

}  // namespace vega4d
