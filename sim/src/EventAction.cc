// EventAction.cc — see EventAction.hh.

#include "EventAction.hh"

#include <vector>

#include "G4Event.hh"
#include "G4SDManager.hh"
#include "globals.hh"

#include "HitRow.hh"
#include "PlaneSD.hh"
#include "RunAction.hh"

namespace vega4d {

EventAction::EventAction(RunAction* runAction) : runAction_(runAction) {}

void EventAction::BeginOfEventAction(const G4Event* event) {
  const G4int id = event->GetEventID();
  if (id > 0 && id % 100000 == 0)
    G4cout << "vega4d_sim: event " << id << G4endl;
}

void EventAction::EndOfEventAction(const G4Event* event) {
  if (planeSD_ == nullptr) {
    planeSD_ = dynamic_cast<PlaneSD*>(
        G4SDManager::GetSDMpointer()->FindSensitiveDetector(PlaneSD::kName,
                                                            /*warning=*/false));
    if (planeSD_ == nullptr) return;  // no SD (should not happen)
  }
  std::vector<HitRow> rows = planeSD_->drainRows();
  if (rows.empty()) return;
  const long long id = event->GetEventID();
  for (HitRow& r : rows) r.event_id = id;
  runAction_->writeRows(rows);
}

}  // namespace vega4d
