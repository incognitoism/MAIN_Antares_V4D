// PlaneSD.hh
//
// Sensitive detector for the six thin air tracking planes (CONTRACTS.md §6).
//
// Recording rule: ONE row per (track, plane). The row is created on the
// track's FIRST step inside a plane — normally its entry through the plane
// boundary; for the rare secondary born inside the 0.1 mm plane volume, the
// creation point plays the role of the entry. The row carries the pre-step
// (entry) kinematics; edep_MeV then accumulates the track's total energy
// deposit over ALL of its steps in that plane (including re-entries).
// event_id is stamped later by EventAction, which drains the buffer at the
// end of each event; Initialize() also clears it defensively at event start.

#ifndef VEGA4D_PLANE_SD_HH
#define VEGA4D_PLANE_SD_HH

#include <cstddef>
#include <map>
#include <utility>
#include <vector>

#include "G4VSensitiveDetector.hh"

#include "HitRow.hh"

class G4Step;
class G4HCofThisEvent;
class G4TouchableHistory;

namespace vega4d {

class PlaneSD : public G4VSensitiveDetector {
 public:
  // No '/' in the name: G4SDManager treats slashes as SD-tree separators.
  static constexpr const char* kName = "Vega4DPlaneSD";

  explicit PlaneSD(const G4String& name);

  void Initialize(G4HCofThisEvent* hce) override;
  G4bool ProcessHits(G4Step* step, G4TouchableHistory* history) override;

  // Move out the rows collected for the current event and reset the buffer.
  std::vector<HitRow> drainRows();

 private:
  std::vector<HitRow> rows_;
  // (track_id, plane_id) -> index into rows_, for edep accumulation.
  std::map<std::pair<int, int>, std::size_t> index_;
};

}  // namespace vega4d

#endif  // VEGA4D_PLANE_SD_HH
