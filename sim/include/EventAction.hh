// EventAction.hh
//
// At the end of each event, drains the (track, plane) rows buffered by the
// PlaneSD sensitive detector, stamps them with the event id and hands them to
// RunAction for streaming into the gzip CSV.

#ifndef VEGA4D_EVENT_ACTION_HH
#define VEGA4D_EVENT_ACTION_HH

#include "G4UserEventAction.hh"

class G4Event;

namespace vega4d {

class PlaneSD;
class RunAction;

class EventAction : public G4UserEventAction {
 public:
  explicit EventAction(RunAction* runAction);

  void BeginOfEventAction(const G4Event* event) override;
  void EndOfEventAction(const G4Event* event) override;

 private:
  RunAction* runAction_;    // not owned
  PlaneSD* planeSD_ = nullptr;  // cached lookup, not owned
};

}  // namespace vega4d

#endif  // VEGA4D_EVENT_ACTION_HH
