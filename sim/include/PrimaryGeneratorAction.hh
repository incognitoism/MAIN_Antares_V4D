// PrimaryGeneratorAction.hh
//
// Feeds MuonSampler primaries (CONTRACTS.md §5) to a G4ParticleGun, one muon
// per event. All primary randomness lives in the sampler's own mt19937_64
// stream, decoupled from Geant4's CLHEP engine, so the primary sequence for a
// given (generator, seed) is identical no matter what the physics does.

#ifndef VEGA4D_PRIMARY_GENERATOR_ACTION_HH
#define VEGA4D_PRIMARY_GENERATOR_ACTION_HH

#include <cstdint>
#include <memory>

#include "G4VUserPrimaryGeneratorAction.hh"

#include "MuonSampler.hh"

class G4Event;
class G4ParticleGun;

namespace vega4d {

class PrimaryGeneratorAction : public G4VUserPrimaryGeneratorAction {
 public:
  PrimaryGeneratorAction(GeneratorMode mode, std::uint64_t seed);
  ~PrimaryGeneratorAction() override;

  void GeneratePrimaries(G4Event* event) override;

 private:
  MuonSampler sampler_;
  std::unique_ptr<G4ParticleGun> gun_;
};

}  // namespace vega4d

#endif  // VEGA4D_PRIMARY_GENERATOR_ACTION_HH
