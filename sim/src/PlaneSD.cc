// PlaneSD.cc — see PlaneSD.hh.

#include "PlaneSD.hh"

#include "G4Step.hh"
#include "G4StepPoint.hh"
#include "G4SystemOfUnits.hh"
#include "G4ThreeVector.hh"
#include "G4Track.hh"
#include "G4VTouchable.hh"

namespace vega4d {

PlaneSD::PlaneSD(const G4String& name) : G4VSensitiveDetector(name) {}

void PlaneSD::Initialize(G4HCofThisEvent* /*hce*/) {
  // Defensive: EventAction::EndOfEventAction drains after every event, but a
  // fresh event must never inherit stale rows (e.g. after an aborted event).
  rows_.clear();
  index_.clear();
}

G4bool PlaneSD::ProcessHits(G4Step* step, G4TouchableHistory* /*history*/) {
  const G4Track* track = step->GetTrack();
  const G4StepPoint* pre = step->GetPreStepPoint();
  // The plane placements carry copy numbers == plane_id (0..5); depth 0 is
  // the plane volume itself (a direct daughter of the world).
  const int planeId = pre->GetTouchable()->GetCopyNumber(0);
  const double edep = step->GetTotalEnergyDeposit() / MeV;

  const auto key = std::make_pair(track->GetTrackID(), planeId);
  const auto it = index_.find(key);
  if (it != index_.end()) {
    // Same track, same plane: only accumulate the energy deposit.
    rows_[it->second].edep_mev += edep;
    return true;
  }

  HitRow row;
  row.event_id = -1;  // stamped by EventAction
  row.plane_id = planeId;
  row.track_id = track->GetTrackID();
  row.parent_id = track->GetParentID();
  row.pdg = track->GetParticleDefinition()->GetPDGEncoding();
  // Contract §6: is_primary = 1 iff the primary muon (Geant4 track_id 1).
  row.is_primary = (track->GetTrackID() == 1) ? 1 : 0;

  const G4ThreeVector pos = pre->GetPosition();
  row.x_mm = pos.x() / mm;
  row.y_mm = pos.y() / mm;
  row.z_mm = pos.z() / mm;
  const G4ThreeVector mom = pre->GetMomentum();
  row.px_mev = mom.x() / MeV;
  row.py_mev = mom.y() / MeV;
  row.pz_mev = mom.z() / MeV;
  row.ekin_mev = pre->GetKineticEnergy() / MeV;
  row.edep_mev = edep;
  row.t_ns = pre->GetGlobalTime() / ns;

  index_[key] = rows_.size();
  rows_.push_back(row);
  return true;
}

std::vector<HitRow> PlaneSD::drainRows() {
  std::vector<HitRow> out;
  out.swap(rows_);
  index_.clear();
  return out;
}

}  // namespace vega4d
