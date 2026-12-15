// TrackingAction.hh
//
// Bookkeeping only: at the end of every track, hands the track to RunAction,
// which counts steps, created secondaries (by PDG code) and primaries that
// stop inside the block. It never changes a track's status: nothing is killed
// here or anywhere else in the application.

#ifndef VEGA4D_TRACKING_ACTION_HH
#define VEGA4D_TRACKING_ACTION_HH

#include "G4UserTrackingAction.hh"

namespace vega4d {

class RunAction;

class TrackingAction : public G4UserTrackingAction {
 public:
  explicit TrackingAction(RunAction* runAction) : runAction_(runAction) {}
  void PostUserTrackingAction(const G4Track* track) override;

 private:
  RunAction* runAction_;
};

}  // namespace vega4d

#endif  // VEGA4D_TRACKING_ACTION_HH
