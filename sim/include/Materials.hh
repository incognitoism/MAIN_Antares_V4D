// Materials.hh
//
// Materials table for the Vega-4D Geant4 application (CONTRACTS.md §2).
// NIST materials for AIR/CONCRETE/STEEL/WATER plus explicitly constructed
// RUST, CONCRETE_HONEY and CONCRETE_WET mixtures with the contract numbers.
// The Python side (physics/materials.py) exposes the same recipes.

#ifndef VEGA4D_MATERIALS_HH
#define VEGA4D_MATERIALS_HH

#include <string>

class G4Material;

namespace vega4d {

class Materials {
 public:
  // Return the G4Material for a contract §2 name:
  //   AIR, CONCRETE, CONCRETE_WET, STEEL, RUST, WATER, CONCRETE_HONEY.
  // Materials are created once (lazily) and cached. Throws std::runtime_error
  // for unknown names. Not thread-aware: the application is strictly serial.
  static G4Material* get(const std::string& name);

  // Bulk material of the concrete block: `worldMaterial` from the scene JSON,
  // upgraded to CONCRETE_WET when moisture_saturation >= kWetThreshold and the
  // named material is CONCRETE (moisture ingress, contract §2/§3).
  static G4Material* blockMaterial(const std::string& worldMaterial,
                                   double moistureSaturation);

  // moisture_saturation at or above this value switches CONCRETE ->
  // CONCRETE_WET (the scene generator emits saturation in [0, 1]).
  static constexpr double kWetThreshold = 0.5;
};

}  // namespace vega4d

#endif  // VEGA4D_MATERIALS_HH
