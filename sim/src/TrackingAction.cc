// TrackingAction.cc — see TrackingAction.hh.

#include "TrackingAction.hh"

#include "G4Track.hh"

#include "RunAction.hh"

namespace vega4d {

void TrackingAction::PostUserTrackingAction(const G4Track* track) {
  runAction_->countTrack(track);
}

}  // namespace vega4d
