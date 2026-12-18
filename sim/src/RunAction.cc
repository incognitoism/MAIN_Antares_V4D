// RunAction.cc — see RunAction.hh.

#include "RunAction.hh"

#include <cmath>
#include <cstdio>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <utility>

#include "G4Run.hh"
#include "G4Track.hh"
#include "G4SystemOfUnits.hh"
#include "G4Version.hh"
#include "globals.hh"

#include "MuonSampler.hh"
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
                     std::string generatorName, RunSettings settings)
    : outPath_(std::move(outPath)),
      metaPath_(metaPathFor(outPath_)),
      generatorName_(std::move(generatorName)),
      seed_(seed),
      settings_(std::move(settings)) {}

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

double RunAction::thrownPerDay() {
  // Contract §5 livetime bookkeeping (changed 2026-12-15; twin of
  // vega4d.physics.flux.thrown_per_day). Every primary starts on the source
  // plane of area A = (2 * 1200 mm)^2 = 57600 cm^2, and the generator draws
  // from the Gaisser-Guan spectrum inside E_total in [0.2, 500] GeV, theta <=
  // 70 deg, whose integral through a horizontal surface is
  // MuonSampler::windowFluxPerCm2Min() = 0.7683 cm^-2 min^-1. Hence
  // 6.37e7 primaries per day. (Before: the PDG round number 1 cm^-2 min^-1,
  // which understated every livetime by 23 %.) The site normalisation — true
  // flux at a site over this parameterisation — is a separate factor, 1.0.
  const double areaCm2 =
      (2.0 * kSourceHalfMm / 10.0) * (2.0 * kSourceHalfMm / 10.0);
  return thrownPerDay(areaCm2);
}

double RunAction::thrownPerDay(double areaCm2) {
  return areaCm2 * MuonSampler::windowFluxPerCm2Min() * kSiteNormalisation * 1440.0;
}

double RunAction::equivalentLivetimeDays(long long nPrimaries) {
  return static_cast<double>(nPrimaries) / thrownPerDay();
}

void RunAction::countTrack(const G4Track* track) {
  const long long steps = track->GetCurrentStepNumber();
  nStepsAll_ += steps;
  if (track->GetParentID() == 0) {
    nStepsPrimary_ += steps;
    const G4ThreeVector p = track->GetPosition();
    const double h = settings_.blockHalfMm * mm;
    if (std::fabs(p.x()) <= h && std::fabs(p.y()) <= h && std::fabs(p.z()) <= h)
      ++nAbsorbed_;  // stopped or decayed inside the block
  } else {
    ++nSecondaries_;
    ++secondariesByPdg_[track->GetParticleDefinition()->GetPDGEncoding()];
  }
}

void RunAction::BeginOfRunAction(const G4Run* /*run*/) {
  nRows_ = 0;
  nStepsPrimary_ = nStepsAll_ = nSecondaries_ = nAbsorbed_ = 0;
  secondariesByPdg_.clear();
  t0_ = std::chrono::steady_clock::now();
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
  // Livetime is booked from the candidates DRAWN over the generation area
  // (contract §5). Untargeted: every primary is a candidate.
  const long long nCandidates =
      settings_.nCandidates >= 0 ? settings_.nCandidates : nPrimaries;
  const double perDay = thrownPerDay(settings_.generationAreaCm2);
  std::ostringstream days;
  days << std::setprecision(12) << static_cast<double>(nCandidates) / perDay;
  std::ostringstream byPdg;
  bool first = true;
  for (const auto& kv : secondariesByPdg_) {
    byPdg << (first ? "" : ", ") << "\"" << kv.first << "\": " << kv.second;
    first = false;
  }
  std::ostringstream fluxStr, thrownStr;
  fluxStr << std::setprecision(12) << MuonSampler::windowFluxPerCm2Min();
  thrownStr << std::setprecision(12) << perDay;
  out << "{\n"
      << "  \"n_primaries\": " << nPrimaries << ",\n"
      << "  \"n_candidates\": " << nCandidates << ",\n"
      << "  \"generation_area_cm2\": " << settings_.generationAreaCm2 << ",\n"
      << "  \"seed\": " << seed_ << ",\n"
      << "  \"engine\": \"geant4\",\n"
      << "  \"generator\": \"" << jsonEscape(generatorName_) << "\",\n"
      << "  \"equivalent_livetime_days\": " << days.str() << ",\n"
      << "  \"flux_window_per_cm2_min\": " << fluxStr.str() << ",\n"
      << "  \"thrown_per_day\": " << thrownStr.str() << ",\n"
      << "  \"site_normalisation\": " << kSiteNormalisation << ",\n"
      << "  \"scene_id\": \"" << jsonEscape(settings_.sceneId) << "\",\n"
      << "  \"wall_seconds\": " << wallSeconds_ << ",\n"
      << "  \"threads\": 1,\n"
      << "  \"geant4_version\": \"" << jsonEscape(G4Version) << "\",\n"
      << "  \"physics_list\": \"" << jsonEscape(settings_.physicsList) << "\",\n"
      << "  \"em_constructor\": \"" << jsonEscape(settings_.emConstructor) << "\",\n"
      << "  \"physics_constructors\": \"" << jsonEscape(settings_.physicsConstructors) << "\",\n"
      << "  \"production_cut_mm\": " << settings_.cutMm << ",\n"
      << "  \"n_absorbed\": " << nAbsorbed_ << ",\n"
      << "  \"n_secondaries\": " << nSecondaries_ << ",\n"
      << "  \"n_steps_primary\": " << nStepsPrimary_ << ",\n"
      << "  \"n_steps_all\": " << nStepsAll_ << ",\n"
      << "  \"secondaries_created_by_pdg\": {" << byPdg.str() << "},\n"
      << "  \"schema_version\": \""
      << (settings_.targeted ? kSchemaVersionTargeted : kSchemaVersion) << "\"\n"
      << "}\n";
}

void RunAction::EndOfRunAction(const G4Run* run) {
  if (gz_ != nullptr) {
    gzclose(gz_);
    gz_ = nullptr;
  }
  const long long nPrimaries = run->GetNumberOfEvent();
  wallSeconds_ = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0_).count();
  writeMeta(nPrimaries);
  G4cout << "vega4d_sim: run finished — " << nPrimaries << " primaries, "
         << nRows_ << " hit rows, equivalent livetime "
         << static_cast<double>(settings_.nCandidates >= 0 ? settings_.nCandidates
                                                             : nPrimaries) /
                thrownPerDay(settings_.generationAreaCm2)
         << " days\n"
         << "vega4d_sim: meta written to " << metaPath_ << G4endl;
}

}  // namespace vega4d
