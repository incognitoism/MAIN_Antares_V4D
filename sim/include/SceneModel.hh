// SceneModel.hh
//
// Geant4-free in-memory model of a Vega-4D scene JSON (CONTRACTS.md §3) plus
// loading and validation. This translation unit must compile with plain
// g++ -std=c++17 (no Geant4 headers) so it can be unit-tested anywhere; see
// scripts/test_cpp.sh.
//
// Units: mm, days; densities g/cm^3. Coordinates: z up, origin at block center.

#ifndef VEGA4D_SCENE_MODEL_HH
#define VEGA4D_SCENE_MODEL_HH

#include <array>
#include <cstdint>
#include <string>
#include <vector>

namespace vega4d {

// Tolerance (mm) used by the validator for partition/contiguity checks.
inline constexpr double kSceneTolMm = 1.0e-6;

// --- Contract §3 mirror structs ----------------------------------------------

// One axial segment of a rebar: STEEL core r <= r_steel_mm, RUST annulus
// r_steel_mm < r <= r_rust_mm. Segments of a bar partition [-H, +H] in z.
struct Segment {
  double z0_mm = 0.0;
  double z1_mm = 0.0;
  double r_steel_mm = 0.0;
  double r_rust_mm = 0.0;
};

// A vertical rebar (axis parallel to z) at (x_mm, y_mm), full block height.
struct Bar {
  int bar_id = -1;
  double x_mm = 0.0;
  double y_mm = 0.0;
  std::vector<Segment> segments;

  // Largest rust (outer) radius over all segments; the bar's full (x,y)
  // footprint is a disc of this radius.
  double maxRustRadiusMm() const;
};

// A defect primitive. shape in {box, ellipsoid}; half_mm are box half-extents
// or ellipsoid semi-axes; rot_deg = [rx, ry, rz] applied as the ACTIVE
// extrinsic rotation R = Rz(rz) * Ry(ry) * Rx(rx) about the block axes.
struct Defect {
  int defect_id = -1;
  std::string type;      // honeycomb|shear|corrosion_void|delamination|crack|moisture
  std::string shape;     // box|ellipsoid
  std::string material;  // a name from CONTRACTS.md §2
  std::array<double, 3> center_mm{{0.0, 0.0, 0.0}};
  std::array<double, 3> half_mm{{0.0, 0.0, 0.0}};
  std::array<double, 3> rot_deg{{0.0, 0.0, 0.0}};

  bool hasRotation() const;
  // Half-extents of the block-frame axis-aligned bounding box. Exact for a
  // rotated box; a (tight enclosing-box) bound for an ellipsoid.
  std::array<double, 3> aabbHalfMm() const;
};

struct SceneMeta {
  std::string trajectory_id;
  std::string scene_id;
  double t_days = 0.0;
  int step_index = 0;
  long long seed = 0;
  std::string degradation_kind;
  std::string notes;
};

struct SceneWorld {
  double block_half_mm = 500.0;
  std::string material = "CONCRETE";
  double moisture_saturation = 0.0;  // in [0, 1]
  double chloride_front_mm = 0.0;
};

struct Scene {
  std::string schema_version;
  SceneMeta meta;
  SceneWorld world;
  std::vector<Bar> rebar;
  std::vector<Defect> defects;
};

// --- Loading / validation -----------------------------------------------------

// Parse a scene from a JSON string. `sourceName` is used in error messages.
// Segments are sorted by z0 and the scene is validated (throws
// std::runtime_error with a descriptive message on any violation).
Scene parseScene(const std::string& jsonText,
                 const std::string& sourceName = "<string>");

// Read the file at `path` and parseScene() it.
Scene loadScene(const std::string& path);

// Validate an already-built Scene. Checks (throws std::runtime_error):
//  - schema_version is 0.1.x;
//  - world material known, block_half_mm > 0, moisture_saturation in [0,1];
//  - per bar: segments exactly partition [-H, +H] (no gaps/overlaps, tol
//    kSceneTolMm), 0 <= r_steel_mm <= r_rust_mm, bar footprint inside block;
//  - bar ids unique; no two bar footprints overlap;
//  - per defect: shape/type/material from the contract enums, half_mm > 0,
//    block-frame AABB intersects the block interior (protrusion beyond a face
//    is clipped by the detector construction); defect ids unique.
void validateScene(const Scene& scene);

// True when the defect's block-frame bounding box runs past the block face.
// Such defects are valid as long as part of the bounding box lies inside the
// block (validateScene rejects only a defect entirely outside it); they are
// clipped to the block when the Geant4 solid is built, mirroring the Python
// ground truth (tests/test_geometry_closure.py).
bool defectProtrudesBlock(const Defect& d, double blockHalfMm);

// Contract §2 material names.
bool isKnownMaterial(const std::string& name);
// Contract §3 defect enums.
bool isKnownDefectType(const std::string& type);
bool isKnownDefectShape(const std::string& shape);

// --- Small geometry helpers (shared by the detector and the tests) -----------

using Mat3 = std::array<std::array<double, 3>, 3>;

// Active rotation matrix R = Rz(rz) * Ry(ry) * Rx(rx), angles in degrees
// (extrinsic X -> Y -> Z about the fixed block axes). Matches the CLHEP
// composition m.rotateX(rx); m.rotateY(ry); m.rotateZ(rz) used in sim/.
Mat3 rotationMatrixZYX(const std::array<double, 3>& rot_deg);

// True if the disc (center (cx,cy), radius r) intersects the axis-aligned
// rectangle (center (rx,ry), half-extents (hx,hy)) in the xy plane.
bool circleIntersectsRectXY(double cx, double cy, double r,
                            double rx, double ry, double hx, double hy);

}  // namespace vega4d

#endif  // VEGA4D_SCENE_MODEL_HH
