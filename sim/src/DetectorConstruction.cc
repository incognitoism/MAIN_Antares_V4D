// DetectorConstruction.cc — see DetectorConstruction.hh.

#include "DetectorConstruction.hh"

#include <cmath>
#include <string>
#include <utility>

#include "G4Box.hh"
#include "G4Ellipsoid.hh"
#include "G4IntersectionSolid.hh"
#include "G4LogicalVolume.hh"
#include "G4PVPlacement.hh"
#include "G4PhysicalConstants.hh"
#include "G4RotationMatrix.hh"
#include "G4SDManager.hh"
#include "G4SubtractionSolid.hh"
#include "G4SystemOfUnits.hh"
#include "G4ThreeVector.hh"
#include "G4Transform3D.hh"
#include "G4Tubs.hh"

#include "Materials.hh"
#include "PlaneSD.hh"
#include "Vega4DGeometry.hh"

namespace vega4d {

namespace {

// Active rotation of a defect in the block frame: R = Rz(rz)*Ry(ry)*Rx(rx).
// CLHEP's rotateX/Y/Z left-multiply (m -> R_axis * m), so the call sequence
// below reproduces exactly vega4d::rotationMatrixZYX (unit-tested in the
// Geant4-free test suite).
G4RotationMatrix defectRotation(const Defect& d) {
  G4RotationMatrix m;  // identity
  m.rotateX(d.rot_deg[0] * deg);
  m.rotateY(d.rot_deg[1] * deg);
  m.rotateZ(d.rot_deg[2] * deg);
  return m;
}

bool aabbsOverlapXYZ(const Defect& a, const Defect& b, double marginMm) {
  const auto ha = a.aabbHalfMm();
  const auto hb = b.aabbHalfMm();
  for (int i = 0; i < 3; ++i) {
    if (std::fabs(a.center_mm[i] - b.center_mm[i]) >
        ha[i] + hb[i] + marginMm)
      return false;
  }
  return true;
}

}  // namespace

DetectorConstruction::DetectorConstruction(Scene scene, bool checkOverlaps)
    : scene_(std::move(scene)), checkOverlaps_(checkOverlaps) {}

G4VPhysicalVolume* DetectorConstruction::Construct() {
  // --- world: air box containing source plane, trackers and block -----------
  auto* worldSolid = new G4Box("World", kWorldHalfXYMm * mm, kWorldHalfXYMm * mm,
                               kWorldHalfZMm * mm);
  auto* worldLV = new G4LogicalVolume(worldSolid, Materials::get("AIR"), "WorldLV");
  auto* worldPV = new G4PVPlacement(nullptr, G4ThreeVector(), worldLV, "World",
                                    nullptr, false, 0, false);

  // --- concrete block --------------------------------------------------------
  const double h = scene_.world.block_half_mm;
  auto* blockSolid = new G4Box("Block", h * mm, h * mm, h * mm);
  auto* blockLV = new G4LogicalVolume(
      blockSolid,
      Materials::blockMaterial(scene_.world.material,
                               scene_.world.moisture_saturation),
      "BlockLV");
  new G4PVPlacement(nullptr, G4ThreeVector(), blockLV, "Block", worldLV, false,
                    0, checkOverlaps_);

  buildRebar(blockLV);    // placed FIRST (overlap strategy, header comment)
  buildDefects(blockLV);  // carved around the bars and around later defects
  buildPlanes(worldLV);

  return worldPV;
}

void DetectorConstruction::buildRebar(G4LogicalVolume* blockLV) {
  G4Material* steel = Materials::get("STEEL");
  G4Material* rust = Materials::get("RUST");

  for (const Bar& bar : scene_.rebar) {
    const std::string barName = "Bar" + std::to_string(bar.bar_id);
    for (std::size_t si = 0; si < bar.segments.size(); ++si) {
      const Segment& seg = bar.segments[si];
      const double halfZ = 0.5 * (seg.z1_mm - seg.z0_mm);
      const double zc = 0.5 * (seg.z0_mm + seg.z1_mm);
      const G4ThreeVector pos(bar.x_mm * mm, bar.y_mm * mm, zc * mm);
      const std::string segName = barName + "_Seg" + std::to_string(si);

      // STEEL core: 0 < r <= r_steel.
      if (seg.r_steel_mm > kSceneTolMm) {
        auto* core = new G4Tubs(segName + "_Steel", 0.0, seg.r_steel_mm * mm,
                                halfZ * mm, 0.0, twopi);
        auto* coreLV = new G4LogicalVolume(core, steel, segName + "_SteelLV");
        new G4PVPlacement(nullptr, pos, coreLV, segName + "_Steel", blockLV,
                          false, 0, checkOverlaps_);
      }
      // RUST annulus: r_steel < r <= r_rust (contract §3 "innermost wins").
      if (seg.r_rust_mm > seg.r_steel_mm + kSceneTolMm) {
        auto* annulus =
            new G4Tubs(segName + "_Rust", seg.r_steel_mm * mm,
                       seg.r_rust_mm * mm, halfZ * mm, 0.0, twopi);
        auto* annulusLV =
            new G4LogicalVolume(annulus, rust, segName + "_RustLV");
        new G4PVPlacement(nullptr, pos, annulusLV, segName + "_Rust", blockLV,
                          false, 0, checkOverlaps_);
      }
    }
  }
}

G4LogicalVolume* DetectorConstruction::buildDefectLV(const Defect& d,
                                                     std::size_t index) {
  const std::string base = "Defect" + std::to_string(d.defect_id);

  G4VSolid* solid = nullptr;
  if (d.shape == "box") {
    solid = new G4Box(base + "_prim", d.half_mm[0] * mm, d.half_mm[1] * mm,
                      d.half_mm[2] * mm);
  } else {  // "ellipsoid" (validated upstream)
    solid = new G4Ellipsoid(base + "_prim", d.half_mm[0] * mm,
                            d.half_mm[1] * mm, d.half_mm[2] * mm);
  }

  const G4RotationMatrix rot = defectRotation(d);
  const G4RotationMatrix rotInv = rot.inverse();
  const G4ThreeVector center(d.center_mm[0] * mm, d.center_mm[1] * mm,
                             d.center_mm[2] * mm);
  const auto aabb = d.aabbHalfMm();
  int nSub = 0;

  // --- carve out every bar whose footprint meets this defect's AABB ----------
  for (const Bar& bar : scene_.rebar) {
    const double rBar = bar.maxRustRadiusMm();
    if (rBar <= 0.0) continue;
    if (!circleIntersectsRectXY(bar.x_mm, bar.y_mm, rBar + kCarveDecisionMm,
                                d.center_mm[0], d.center_mm[1], aabb[0],
                                aabb[1]))
      continue;

    auto* cyl = new G4Tubs(base + "_carveBar" + std::to_string(nSub), 0.0,
                           (rBar + kCarveEpsMm) * mm, kCarveHalfLenMm * mm,
                           0.0, twopi);
    // Bar axis expressed in the defect's local frame: the block-frame line
    // {(xb, yb, t)} maps to point p0 + s * axisDir with
    //   p0      = R^-1 * ((xb, yb, cz) - center)   (block point at z = cz)
    //   axisDir = R^-1 * z_hat.
    // Anchor the (very long) cylinder at the axis point closest to the local
    // origin so its half-length always covers the whole primitive.
    const G4ThreeVector axisDir = rotInv * G4ThreeVector(0.0, 0.0, 1.0);
    const G4ThreeVector p0 =
        rotInv * G4ThreeVector((bar.x_mm - d.center_mm[0]) * mm,
                               (bar.y_mm - d.center_mm[1]) * mm, 0.0);
    const G4ThreeVector anchor = p0 - p0.dot(axisDir) * axisDir;
    // G4Transform3D(rotInv, anchor): ACTIVE transform of the cylinder in the
    // defect frame; rotInv maps the cylinder's z axis onto axisDir.
    solid = new G4SubtractionSolid(base + "_s" + std::to_string(nSub), solid,
                                   cyl, G4Transform3D(rotInv, anchor));
    ++nSub;
  }

  // --- later defects override earlier ones (contract §3 priority) ------------
  const G4Transform3D toBlock(rot, center);
  for (std::size_t j = index + 1; j < scene_.defects.size(); ++j) {
    const Defect& o = scene_.defects[j];
    if (!aabbsOverlapXYZ(d, o, kCarveDecisionMm)) continue;

    const std::string subName =
        base + "_carveDef" + std::to_string(o.defect_id);
    G4VSolid* sub = nullptr;
    if (o.shape == "box") {
      sub = new G4Box(subName, (o.half_mm[0] + kCarveEpsMm) * mm,
                      (o.half_mm[1] + kCarveEpsMm) * mm,
                      (o.half_mm[2] + kCarveEpsMm) * mm);
    } else {
      sub = new G4Ellipsoid(subName, (o.half_mm[0] + kCarveEpsMm) * mm,
                            (o.half_mm[1] + kCarveEpsMm) * mm,
                            (o.half_mm[2] + kCarveEpsMm) * mm);
    }
    const G4Transform3D otherToBlock(
        defectRotation(o), G4ThreeVector(o.center_mm[0] * mm,
                                         o.center_mm[1] * mm,
                                         o.center_mm[2] * mm));
    // Transform of the later defect in THIS defect's local frame.
    solid = new G4SubtractionSolid(base + "_s" + std::to_string(nSub), solid,
                                   sub, toBlock.inverse() * otherToBlock);
    ++nSub;
  }

  // --- clip to the block (contract §3: the block face bounds every prim) ------
  // The scene generator lets growing cracks/delaminations run past a face; the
  // Python engines see nothing outside the block, so mirror that here instead
  // of placing a daughter that protrudes from its mother. The clip box is the
  // block inset by kClipEpsMm = 0.02 mm on every face, and it is applied to
  // every defect whose bounding box comes within that distance of a face —
  // so a defect that merely TOUCHES a face (every moisture box) is also
  // pulled 0.02 mm inside, never left coincident with the mother's surface.
  // The ground-truth sub-points nearest a face are 6.25 mm inside it, so the
  // inset cannot change a label (tests/test_geometry_closure.py).
  {
    const double H = scene_.world.block_half_mm;
    bool protrudes = false;
    for (int i = 0; i < 3; ++i)
      if (std::fabs(d.center_mm[i]) + aabb[i] > H - kClipEpsMm) protrudes = true;
    if (protrudes) {
      const double hc = (H - kClipEpsMm) * mm;
      auto* clipBox = new G4Box(base + "_clipBox", hc, hc, hc);
      // Block frame -> defect local frame: p_local = R^-1 (p_block - center).
      solid = new G4IntersectionSolid(base + "_clip", solid, clipBox,
                                      G4Transform3D(rotInv, rotInv * (-center)));
    }
  }

  return new G4LogicalVolume(solid, Materials::get(d.material), base + "_LV");
}

void DetectorConstruction::buildDefects(G4LogicalVolume* blockLV) {
  for (std::size_t i = 0; i < scene_.defects.size(); ++i) {
    const Defect& d = scene_.defects[i];
    G4LogicalVolume* lv = buildDefectLV(d, i);
    const G4Transform3D toBlock(
        defectRotation(d), G4ThreeVector(d.center_mm[0] * mm,
                                         d.center_mm[1] * mm,
                                         d.center_mm[2] * mm));
    new G4PVPlacement(toBlock, lv, "Defect" + std::to_string(d.defect_id),
                      blockLV, false, d.defect_id, checkOverlaps_);
  }
}

void DetectorConstruction::buildPlanes(G4LogicalVolume* worldLV) {
  auto* planeSolid =
      new G4Box("Plane", kPlaneHalfMm * mm, kPlaneHalfMm * mm,
                0.5 * kPlaneFullThickMm * mm);
  planeLV_ = new G4LogicalVolume(planeSolid, Materials::get("AIR"), "PlaneLV");
  for (int p = 0; p < kNPlanes; ++p) {
    // copy number == plane_id (0,1,2 upper top->down; 3,4,5 lower top->down).
    new G4PVPlacement(nullptr, G4ThreeVector(0.0, 0.0, kPlanesZMm[p] * mm),
                      planeLV_, "Plane" + std::to_string(p), worldLV, false, p,
                      checkOverlaps_);
  }
}

void DetectorConstruction::ConstructSDandField() {
  auto* sd = new PlaneSD(PlaneSD::kName);
  G4SDManager::GetSDMpointer()->AddNewDetector(sd);
  SetSensitiveDetector(planeLV_, sd);
}

}  // namespace vega4d
