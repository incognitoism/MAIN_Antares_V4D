// RunAction.hh
//
// Owns the run outputs (CONTRACTS.md §6):
//   * the gzip CSV hits file (zlib gzopen/gzprintf), header written at
//     BeginOfRunAction, rows streamed in as events finish (no O(run) memory);
//   * the sidecar meta JSON `{stem}.meta.json` with n_primaries, seed, engine,
//     generator, equivalent_livetime_days, schema_version.

#ifndef VEGA4D_RUN_ACTION_HH
#define VEGA4D_RUN_ACTION_HH

#include <chrono>
#include <cstdint>
#include <map>
#include <string>
#include <vector>

#include <zlib.h>

#include "G4UserRunAction.hh"

#include "HitRow.hh"

class G4Run;
class G4Track;

namespace vega4d {

// What the run was configured with; written verbatim into the sidecar.
struct RunSettings {
  std::string sceneId;
  std::string physicsList;        // reference physics list name
  std::string emConstructor;      // EM constructor actually registered in it
  std::string physicsConstructors;  // every registered constructor, comma separated
  double cutMm = 0.7;             // production cut (range), all particles, whole world
  double blockHalfMm = 500.0;
  // Targeted generators: candidates drawn (what livetime is booked from) and
  // the area their flux is booked against. nCandidates < 0: untargeted run,
  // every primary is a candidate.
  long long nCandidates = -1;
  double generationAreaCm2 = 57600.0;
  bool targeted = false;
};

class RunAction : public G4UserRunAction {
 public:
  RunAction(std::string outPath, std::uint64_t seed, std::string generatorName,
            RunSettings settings = RunSettings());
  ~RunAction() override;

  void BeginOfRunAction(const G4Run* run) override;
  void EndOfRunAction(const G4Run* run) override;

  // Append rows for one finished event (called by EventAction).
  void writeRows(const std::vector<HitRow>& rows);

  // Called by TrackingAction at the end of every track (counters only).
  void countTrack(const G4Track* track);

  // Livetime represented by nPrimaries generated muons, in days (exposed for
  // reuse/testing). See the implementation comment for the approximation.
  static double equivalentLivetimeDays(long long nPrimaries);
  // The same for candidates drawn over a generation area (targeted modes).
  static double thrownPerDay(double areaCm2);
  // Primaries per day through the source plane: area x
  // MuonSampler::windowFluxPerCm2Min() x kSiteNormalisation x 1440.
  static double thrownPerDay();
  // True site flux over the parameterisation; a systematic, not a generator
  // property. Written to the sidecar so analyses can rescale.
  static constexpr double kSiteNormalisation = 1.0;

  // Path of the sidecar meta file for a given hits path: replaces a trailing
  // ".csv.gz" with ".meta.json" (contract §6 naming), else appends it.
  static std::string metaPathFor(const std::string& outPath);

 private:
  void writeMeta(long long nPrimaries) const;

  std::string outPath_;
  std::string metaPath_;
  std::string generatorName_;
  std::uint64_t seed_;
  gzFile gz_ = nullptr;
  long long nRows_ = 0;
  RunSettings settings_;
  std::chrono::steady_clock::time_point t0_;
  double wallSeconds_ = 0.0;
  long long nStepsPrimary_ = 0;   // steps taken by primary muons (track 1)
  long long nStepsAll_ = 0;       // steps taken by every track
  long long nSecondaries_ = 0;    // tracks created (parent != 0)
  long long nAbsorbed_ = 0;       // primaries whose track ended inside the block
  std::map<int, long long> secondariesByPdg_;
};

}  // namespace vega4d

#endif  // VEGA4D_RUN_ACTION_HH
