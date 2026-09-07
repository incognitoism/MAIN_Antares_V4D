// HitRow.hh
//
// One output row of the hits file (CONTRACTS.md §6): a (track, plane)
// crossing of one of the six tracking planes. Plain struct, Geant4-free, so
// it can be shared between the sensitive detector, event and run actions.
//
// Units: mm, MeV, ns (Geant4 internal units divided out explicitly at fill
// time).

#ifndef VEGA4D_HIT_ROW_HH
#define VEGA4D_HIT_ROW_HH

namespace vega4d {

// Exact contract §6 CSV header (column order is normative).
inline constexpr const char* kHitsCsvHeader =
    "event_id,plane_id,track_id,parent_id,pdg,is_primary,"
    "x_mm,y_mm,z_mm,px_MeV,py_MeV,pz_MeV,ekin_MeV,edep_MeV,t_ns";

struct HitRow {
  long long event_id = -1;  // stamped by EventAction at end of event
  int plane_id = -1;        // 0..5 (0,1,2 upper top->down; 3,4,5 lower top->down)
  int track_id = -1;
  int parent_id = -1;
  int pdg = 0;
  int is_primary = 0;       // 1 iff the primary muon (Geant4 track_id == 1)
  double x_mm = 0.0, y_mm = 0.0, z_mm = 0.0;          // entry position
  double px_mev = 0.0, py_mev = 0.0, pz_mev = 0.0;    // entry momentum
  double ekin_mev = 0.0;                              // entry kinetic energy
  double edep_mev = 0.0;  // total deposit by this track in this plane
  double t_ns = 0.0;      // entry global time
};

}  // namespace vega4d

#endif  // VEGA4D_HIT_ROW_HH
