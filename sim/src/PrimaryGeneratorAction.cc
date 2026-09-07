// PrimaryGeneratorAction.cc — see PrimaryGeneratorAction.hh.

#include "PrimaryGeneratorAction.hh"

#include "G4Event.hh"
#include "G4MuonMinus.hh"
#include "G4MuonPlus.hh"
#include "G4ParticleDefinition.hh"
#include "G4ParticleGun.hh"
#include "G4SystemOfUnits.hh"
#include "G4ThreeVector.hh"

namespace vega4d {

PrimaryGeneratorAction::PrimaryGeneratorAction(GeneratorMode mode,
                                               std::uint64_t seed)
    : sampler_(mode, seed), gun_(std::make_unique<G4ParticleGun>(1)) {}

PrimaryGeneratorAction::~PrimaryGeneratorAction() = default;

void PrimaryGeneratorAction::GeneratePrimaries(G4Event* event) {
  const MuonState s = sampler_.sample();

  G4ParticleDefinition* def = nullptr;
  if (s.pdg == 13) {
    def = G4MuonMinus::Definition();
  } else {
    def = G4MuonPlus::Definition();  // pdg == -13
  }
  gun_->SetParticleDefinition(def);
  gun_->SetParticlePosition(
      G4ThreeVector(s.x_mm * mm, s.y_mm * mm, s.z_mm * mm));
  gun_->SetParticleMomentumDirection(G4ThreeVector(s.ux, s.uy, s.uz));
  gun_->SetParticleEnergy(s.ekin_mev * MeV);  // G4ParticleGun takes KINETIC energy
  gun_->SetParticleTime(0.0);
  gun_->GeneratePrimaryVertex(event);
}

}  // namespace vega4d
