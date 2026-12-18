// Vega4DGeometry.hh
//
// Canonical geometry constants for the Vega-4D workbench (CONTRACTS.md §1).
// This header mirrors src/vega4d/__init__.py EXACTLY — any change must be made
// in both places and requires a schema_version bump.
//
// Units: mm. Coordinate system: right-handed, z vertical (up), origin at the
// center of the concrete block. This translation unit is Geant4-free.

#ifndef VEGA4D_GEOMETRY_HH
#define VEGA4D_GEOMETRY_HH

namespace vega4d {

inline constexpr const char* kSchemaVersion = "0.1.0";
// Sidecar schema of runs made with a targeted generator (CONTRACTS.md §5/§6:
// n_candidates, generation_area_cm2, livetime booked from candidates drawn).
inline constexpr const char* kSchemaVersionTargeted = "0.2.0";

// --- Concrete block ---------------------------------------------------------
inline constexpr double kBlockHalfMm = 500.0;  // 1 m^3 block, x,y,z in [-500, 500]

// --- Voxel grid for labels/features (20x20x20, 50 mm cubes) -----------------
inline constexpr int    kVoxelN  = 20;
inline constexpr double kVoxelMm = 50.0;

// --- Tracking planes ---------------------------------------------------------
// plane_id 0,1,2 = upper station top->down; 3,4,5 = lower station top->down.
inline constexpr int    kNPlanes            = 6;
inline constexpr double kPlanesZMm[kNPlanes] = {800.0, 700.0, 600.0,
                                                -600.0, -700.0, -800.0};
inline constexpr double kPlaneHalfMm      = 800.0;  // half-extent in x,y
inline constexpr double kPlaneFullThickMm = 0.1;    // thin ideal scorer (0.1 mm air)

// --- Muon source plane --------------------------------------------------------
inline constexpr double kSourceZMm    = 2500.0;
inline constexpr double kSourceHalfMm = 1200.0;

// --- Rebar cage: 7x7 vertical bars (axis || z), full height ------------------
inline constexpr int    kNRebarPerAxis = 7;
inline constexpr double kRebarXYMm[kNRebarPerAxis] =
    {-450.0, -300.0, -150.0, 0.0, 150.0, 300.0, 450.0};
inline constexpr double kRebarRMm = 15.0;  // nominal radius

// --- Geant4 world envelope (implementation detail, NOT contractual) ----------
// Must contain the source plane (|x|,|y| <= 1200, z = 2500) and all trackers.
inline constexpr double kWorldHalfXYMm = 1500.0;
inline constexpr double kWorldHalfZMm  = 3000.0;

}  // namespace vega4d

#endif  // VEGA4D_GEOMETRY_HH
