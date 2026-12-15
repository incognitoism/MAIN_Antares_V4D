// ActionInitialization.cc — see ActionInitialization.hh.

#include "ActionInitialization.hh"

#include <utility>

#include "EventAction.hh"
#include "PrimaryGeneratorAction.hh"
#include "RunAction.hh"
#include "TrackingAction.hh"

namespace vega4d {

ActionInitialization::ActionInitialization(GeneratorMode mode,
                                           std::uint64_t seed,
                                           std::string outPath,
                                           std::string generatorName,
                                           RunSettings settings)
    : mode_(mode),
      seed_(seed),
      outPath_(std::move(outPath)),
      generatorName_(std::move(generatorName)),
      settings_(std::move(settings)) {}

void ActionInitialization::Build() const {
  SetUserAction(new PrimaryGeneratorAction(mode_, seed_));
  auto* runAction = new RunAction(outPath_, seed_, generatorName_, settings_);
  SetUserAction(runAction);
  SetUserAction(new EventAction(runAction));
  SetUserAction(new TrackingAction(runAction));  // counters only, kills nothing
}

void ActionInitialization::BuildForMaster() const {
  // Serial-only application (see header). No master-thread run action: the
  // worker RunAction owns all output.
}

}  // namespace vega4d
