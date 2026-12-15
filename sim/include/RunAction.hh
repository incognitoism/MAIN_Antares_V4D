// RunAction.hh
//
// Owns the run outputs (CONTRACTS.md §6):
//   * the gzip CSV hits file (zlib gzopen/gzprintf), header written at
//     BeginOfRunAction, rows streamed in as events finish (no O(run) memory);
//   * the sidecar meta JSON `{stem}.meta.json` with n_primaries, seed, engine,
//     generator, equivalent_livetime_days, schema_version.

#ifndef VEGA4D_RUN_ACTION_HH
#define VEGA4D_RUN_ACTION_HH

#include <cstdint>
#include <string>
#include <vector>

#include <zlib.h>

#include "G4UserRunAction.hh"

#include "HitRow.hh"

class G4Run;

namespace vega4d {

class RunAction : public G4UserRunAction {
 public:
  RunAction(std::string outPath, std::uint64_t seed, std::string generatorName);
  ~RunAction() override;

  void BeginOfRunAction(const G4Run* run) override;
  void EndOfRunAction(const G4Run* run) override;

  // Append rows for one finished event (called by EventAction).
  void writeRows(const std::vector<HitRow>& rows);

  // Livetime represented by nPrimaries generated muons, in days (exposed for
  // reuse/testing). See the implementation comment for the approximation.
  static double equivalentLivetimeDays(long long nPrimaries);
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
};

}  // namespace vega4d

#endif  // VEGA4D_RUN_ACTION_HH
