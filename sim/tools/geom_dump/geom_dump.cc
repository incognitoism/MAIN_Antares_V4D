// geom_dump — what does the Geant4 geometry contain at each ground-truth point?
//
//   vega4d_geom_dump <scene.json> <out.i16> [subsample=4]
//
// Builds the detector with the application's own DetectorConstruction (rebar,
// carved and clipped defect solids, exactly as vega4d_sim does), then asks the
// Geant4 navigator which volume owns every voxel sub-sample point, in the
// order of vega4d.scenes.geometry.subsample_points (x slowest, z fastest;
// coordinate = -500 + (n + 0.5) * 50 / subsample). Output: little-endian
// int16 per point:
//     >= 0  defect_id of the defect volume that owns the point
//     -1    block material (no daughter)
//     -2    rebar steel core
//     -3    rebar rust annulus
//     -4    anything else (outside the block; never expected)
// tests/test_geometry_closure.py turns these into labels with the Python
// presence rule and compares them with the stored ground truth.
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

#include "G4GeometryManager.hh"
#include "G4LogicalVolume.hh"
#include "G4Navigator.hh"
#include "G4SystemOfUnits.hh"
#include "G4ThreeVector.hh"
#include "G4VPhysicalVolume.hh"

#include "DetectorConstruction.hh"
#include "SceneModel.hh"

static bool endsWith(const std::string& s, const std::string& suffix) {
  return s.size() >= suffix.size() && s.compare(s.size() - suffix.size(), suffix.size(), suffix) == 0;
}

int main(int argc, char** argv) {
  if (argc < 3) {
    std::cerr << "usage: vega4d_geom_dump <scene.json> <out.i16> [subsample=4]\n";
    return 2;
  }
  const int sub = argc > 3 ? std::atoi(argv[3]) : 4;
  if (sub < 1 || sub > 16) {
    std::cerr << "error: subsample must be in [1, 16]\n";
    return 2;
  }
  try {
    const vega4d::Scene scene = vega4d::loadScene(argv[1]);
    const double half = scene.world.block_half_mm;
    const int nVox = 20;
    const double pitch = 2.0 * half / nVox / sub;
    const int n = nVox * sub;

    vega4d::DetectorConstruction det(scene, /*checkOverlaps=*/false);
    G4VPhysicalVolume* world = det.Construct();
    G4GeometryManager::GetInstance()->CloseGeometry(true, false);
    G4Navigator nav;
    nav.SetWorldVolume(world);

    std::vector<std::int16_t> out;
    out.reserve(static_cast<std::size_t>(n) * n * n);
    for (int ix = 0; ix < n; ++ix) {
      const double x = -half + (ix + 0.5) * pitch;
      for (int iy = 0; iy < n; ++iy) {
        const double y = -half + (iy + 0.5) * pitch;
        for (int iz = 0; iz < n; ++iz) {
          const double z = -half + (iz + 0.5) * pitch;
          const G4VPhysicalVolume* pv =
              nav.LocateGlobalPointAndSetup(G4ThreeVector(x * mm, y * mm, z * mm), nullptr, false);
          std::int16_t code = -4;
          if (pv != nullptr) {
            const std::string lv = pv->GetLogicalVolume()->GetName();
            if (lv == "BlockLV") code = -1;
            else if (endsWith(lv, "_SteelLV")) code = -2;
            else if (endsWith(lv, "_RustLV")) code = -3;
            else if (lv.rfind("Defect", 0) == 0) code = static_cast<std::int16_t>(pv->GetCopyNo());
          }
          out.push_back(code);
        }
      }
    }
    std::ofstream os(argv[2], std::ios::binary);
    os.write(reinterpret_cast<const char*>(out.data()),
             static_cast<std::streamsize>(out.size() * sizeof(std::int16_t)));
    if (!os) {
      std::cerr << "error: cannot write " << argv[2] << "\n";
      return 1;
    }
    G4GeometryManager::GetInstance()->OpenGeometry();
  } catch (const std::exception& ex) {
    std::cerr << "error: " << ex.what() << "\n";
    return 1;
  }
  return 0;
}
