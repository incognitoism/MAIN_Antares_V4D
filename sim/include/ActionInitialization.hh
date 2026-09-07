// ActionInitialization.hh
//
// Wires up PrimaryGeneratorAction, RunAction and EventAction. The application
// is strictly SERIAL (G4RunManagerType::SerialOnly in main.cc) so that the
// hits stream is written in deterministic event order; BuildForMaster is
// therefore intentionally a no-op.

#ifndef VEGA4D_ACTION_INITIALIZATION_HH
#define VEGA4D_ACTION_INITIALIZATION_HH

#include <cstdint>
#include <string>

#include "G4VUserActionInitialization.hh"

#include "MuonSampler.hh"

namespace vega4d {

class ActionInitialization : public G4VUserActionInitialization {
 public:
  ActionInitialization(GeneratorMode mode, std::uint64_t seed,
                       std::string outPath, std::string generatorName);

  void Build() const override;
  void BuildForMaster() const override;

 private:
  GeneratorMode mode_;
  std::uint64_t seed_;
  std::string outPath_;
  std::string generatorName_;
};

}  // namespace vega4d

#endif  // VEGA4D_ACTION_INITIALIZATION_HH
