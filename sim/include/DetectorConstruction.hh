// DetectorConstruction.hh
//
// Geant4 geometry for one Vega-4D scene (CONTRACTS.md §1-§3):
//
//   * world: air box, big enough for the muon source plane (z = +2500 mm) and
//     both tracker stations;
//   * concrete block: 1 m^3 box at the origin, material CONCRETE or
//     CONCRETE_WET depending on world.moisture_saturation;
//   * rebar: per bar and per axial segment, a STEEL core G4Tubs plus a RUST
//     annulus G4Tubs, placed as daughters of the block;
//   * defects: box/ellipsoid daughters of the block. OVERLAP STRATEGY
//     ("innermost wins", contract §3): rebar is placed first, and every defect
//     solid is built as its primitive MINUS full-height cylinders of every bar
//     whose (x, y) footprint intersects the defect's block-frame AABB, so a
//     defect can never overlap a bar. Later defects override earlier ones:
//     defect i additionally subtracts (slightly inflated copies of) every
//     later defect j > i whose AABB intersects its own.
//   * 6 thin (0.1 mm) air tracking planes in the world, one logical volume
//     placed with copy numbers = plane_id 0..5 at z = +800/+700/+600/-600/
//     -700/-800 mm, wired to the PlaneSD sensitive detector.
//
// All placements and boolean solids use G4Transform3D, i.e. ACTIVE
// transformations of the daughter/second solid — this avoids the classic
// passive-rotation pitfall of the (G4RotationMatrix*, G4ThreeVector) API.

#ifndef VEGA4D_DETECTOR_CONSTRUCTION_HH
#define VEGA4D_DETECTOR_CONSTRUCTION_HH

#include <cstddef>

#include "G4VUserDetectorConstruction.hh"

#include "SceneModel.hh"

class G4LogicalVolume;
class G4VPhysicalVolume;

namespace vega4d {

class DetectorConstruction : public G4VUserDetectorConstruction {
 public:
  explicit DetectorConstruction(Scene scene, bool checkOverlaps = true);

  G4VPhysicalVolume* Construct() override;
  void ConstructSDandField() override;

  // Geometry margins (mm). Carved cylinders/solids are inflated by kCarveEpsMm
  // so surfaces never coincide exactly; subtraction is applied whenever shapes
  // come within kCarveDecisionMm of touching (an unnecessary subtraction is
  // geometrically harmless).
  static constexpr double kCarveEpsMm = 0.02;
  static constexpr double kCarveDecisionMm = 1.0;
  static constexpr double kCarveHalfLenMm = 1500.0;  // >> any defect extent
  // Defects whose bounding box reaches within this distance of a block face
  // (protruding OR merely touching) are intersected with a block box inset by
  // the same 0.02 mm, so no daughter face is coincident with the mother's
  // surface. Mirrors the Python ground truth, which is clipped at the block
  // face; closure is tested in tests/test_geometry_closure.py.
  static constexpr double kClipEpsMm = 0.02;

 private:
  void buildRebar(G4LogicalVolume* blockLV);
  void buildDefects(G4LogicalVolume* blockLV);
  void buildPlanes(G4LogicalVolume* worldLV);
  G4LogicalVolume* buildDefectLV(const Defect& defect, std::size_t index);

  Scene scene_;
  bool checkOverlaps_;
  G4LogicalVolume* planeLV_ = nullptr;  // shared by the 6 plane placements
};

}  // namespace vega4d

#endif  // VEGA4D_DETECTOR_CONSTRUCTION_HH
