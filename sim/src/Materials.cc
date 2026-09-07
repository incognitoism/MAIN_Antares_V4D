// Materials.cc — see Materials.hh. Contract §2 recipes.

#include "Materials.hh"

#include <map>
#include <stdexcept>

#include "G4Element.hh"
#include "G4Material.hh"
#include "G4NistManager.hh"
#include "G4SystemOfUnits.hh"

namespace vega4d {

namespace {

// Build one of the three non-NIST mixtures. Densities and fractions are the
// normative contract §2 numbers.
G4Material* buildCustom(const std::string& name) {
  auto* nist = G4NistManager::Instance();

  if (name == "RUST") {
    // Hydrated ferric oxide Fe2O3*H2O ("porous corrosion product").
    // Mass fractions per contract: Fe 0.6285, O 0.3602, H 0.0113; rho = 3.50.
    G4Element* fe = nist->FindOrBuildElement("Fe");
    G4Element* o = nist->FindOrBuildElement("O");
    G4Element* h = nist->FindOrBuildElement("H");
    auto* rust = new G4Material("RUST", 3.50 * g / cm3, 3);
    rust->AddElement(fe, 0.6285);
    rust->AddElement(o, 0.3602);
    rust->AddElement(h, 0.0113);
    return rust;
  }

  if (name == "CONCRETE_WET") {
    // 95.8% G4_CONCRETE + 4.2% G4_WATER by MASS, rho = 2.40 (moisture ingress).
    G4Material* concrete = nist->FindOrBuildMaterial("G4_CONCRETE");
    G4Material* water = nist->FindOrBuildMaterial("G4_WATER");
    auto* wet = new G4Material("CONCRETE_WET", 2.40 * g / cm3, 2);
    wet->AddMaterial(concrete, 0.958);
    wet->AddMaterial(water, 0.042);
    return wet;
  }

  if (name == "CONCRETE_HONEY") {
    // Effective medium for honeycombing: 60% CONCRETE + 40% AIR by VOLUME,
    // rho = 1.38 (contract rounds 0.6*2.30 + 0.4*0.001205 = 1.3805 to 1.38).
    // Convert the volume mix to the mass fractions G4Material expects.
    G4Material* concrete = nist->FindOrBuildMaterial("G4_CONCRETE");
    G4Material* air = nist->FindOrBuildMaterial("G4_AIR");
    const double mConc = 0.60 * concrete->GetDensity();
    const double mAir = 0.40 * air->GetDensity();
    const double wConc = mConc / (mConc + mAir);  // ~0.99965
    auto* honey = new G4Material("CONCRETE_HONEY", 1.38 * g / cm3, 2);
    honey->AddMaterial(concrete, wConc);
    honey->AddMaterial(air, 1.0 - wConc);
    return honey;
  }

  throw std::runtime_error("Materials: unknown material '" + name + "'");
}

}  // namespace

G4Material* Materials::get(const std::string& name) {
  static std::map<std::string, G4Material*> cache;
  auto it = cache.find(name);
  if (it != cache.end()) return it->second;

  auto* nist = G4NistManager::Instance();
  G4Material* mat = nullptr;
  if (name == "AIR") {
    mat = nist->FindOrBuildMaterial("G4_AIR");  // rho = 1.205e-3 g/cm3
  } else if (name == "CONCRETE") {
    mat = nist->FindOrBuildMaterial("G4_CONCRETE");  // rho = 2.30 g/cm3
  } else if (name == "STEEL") {
    mat = nist->FindOrBuildMaterial("G4_Fe");  // rebar core, rho = 7.874 g/cm3
  } else if (name == "WATER") {
    mat = nist->FindOrBuildMaterial("G4_WATER");  // rho = 1.00 g/cm3
  } else {
    mat = buildCustom(name);  // RUST / CONCRETE_WET / CONCRETE_HONEY (throws
                              // for anything else)
  }
  if (mat == nullptr)
    throw std::runtime_error("Materials: NIST lookup failed for '" + name + "'");
  cache[name] = mat;
  return mat;
}

G4Material* Materials::blockMaterial(const std::string& worldMaterial,
                                     double moistureSaturation) {
  if (worldMaterial == "CONCRETE" && moistureSaturation >= kWetThreshold)
    return get("CONCRETE_WET");
  return get(worldMaterial);
}

}  // namespace vega4d
