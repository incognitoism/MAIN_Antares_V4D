// tabletop.cc — Geant4 check of scripts/tabletop_predict.py (pre-registration,
// docs/TABLETOP_PREDICTION.md).
//
// Stack, top to bottom (all sheets 6 m x 6 m, i.e. laterally infinite for this
// purpose): steel plate (G4_Fe) | concrete slab (G4_CONCRETE) | 1 cm air |
// top scintillator sheet | air | bottom scintillator sheet (G4_PLASTIC_SC_VINYLTOLUENE).
// The entry faces of the two scintillator sheets are --sep-cm apart.
//
// Method (translation invariance). The cosmic flux is uniform in position and
// the stack is laterally uniform, so every primary is started at x = y = 0
// just above the stack with direction, energy and charge from the project's
// own generator (MuonSampler, gaisser_plane: Gaisser + Guan, E_total 0.2-500
// GeV, zenith <= 70 deg). For a primary that deposits more than the threshold
// in BOTH sheets, with entry points p_top and p_bot, the area of lateral
// positions at which finite a x a paddles would both have been hit is
//     w_a = (a - |dx|)+ (a - |dy|)+ ,   (dx, dy) = p_bot - p_top .
// The coincidence rate is J * <w_a>, J = muons per cm^2 of horizontal area
// per second inside the generator window (printed by tabletop_predict.py).
// One run therefore serves every paddle size, uses every primary, and
// includes multiple scattering, energy-loss straggling and decay exactly.
// Only the primary muon is scored: coincidences made by secondaries alone
// are not counted (the Python model does not count them either).
//
//   vega4d_tabletop --steel-cm 0|2|10 [--concrete-cm 25] [--sep-cm 12]
//                   [--paddle-thick-cm 1] [--paddles-cm 5,20] [--edep-thr-mev 0.5]
//                   --nmuons N --seed S [--physics FTFP_BERT|QGSP_BERT] --out result.json
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include "FTFP_BERT.hh"
#include "G4Box.hh"
#include "G4Event.hh"
#include "G4LogicalVolume.hh"
#include "G4MuonMinus.hh"
#include "G4MuonPlus.hh"
#include "G4NistManager.hh"
#include "G4PVPlacement.hh"
#include "G4ParticleGun.hh"
#include "G4RunManagerFactory.hh"
#include "G4Step.hh"
#include "G4SystemOfUnits.hh"
#include "G4UImanager.hh"
#include "G4UserEventAction.hh"
#include "G4UserSteppingAction.hh"
#include "G4VUserActionInitialization.hh"
#include "G4VUserDetectorConstruction.hh"
#include "G4VUserPrimaryGeneratorAction.hh"
#include "G4Version.hh"
#include "QGSP_BERT.hh"
#include "Randomize.hh"

#include "MuonSampler.hh"

namespace {

struct Config {
  double steelCm = 0.0, concreteCm = 25.0, sepCm = 12.0, paddleThickCm = 1.0;
  double edepThrMeV = 0.5;
  std::vector<double> paddlesCm{5.0, 20.0};
  long nmuons = 0;
  std::uint64_t seed = 0;
  bool haveSeed = false;
  std::string physics = "FTFP_BERT", out;
};

struct Tally {
  long nPrimaries = 0, nTop = 0, nBottom = 0, nBoth = 0;
  std::vector<double> sumW, sumW2;
};

// Per-event scratch, filled by the stepping action.
struct EventData {
  bool inTop = false, inBot = false;
  double xTop = 0, yTop = 0, xBot = 0, yBot = 0;
  double edepTop = 0, edepBot = 0;
  void reset() { *this = EventData(); }
};

class Detector : public G4VUserDetectorConstruction {
 public:
  explicit Detector(const Config& c) : cfg_(c) {}
  G4LogicalVolume* topLV = nullptr;
  G4LogicalVolume* botLV = nullptr;
  double zStartMm = 0.0;

  G4VPhysicalVolume* Construct() override {
    auto* nist = G4NistManager::Instance();
    auto* air = nist->FindOrBuildMaterial("G4_AIR");
    auto* pvt = nist->FindOrBuildMaterial("G4_PLASTIC_SC_VINYLTOLUENE");
    auto* concrete = nist->FindOrBuildMaterial("G4_CONCRETE");
    auto* iron = nist->FindOrBuildMaterial("G4_Fe");
    const double half = 3.0 * m;
    const double tp = cfg_.paddleThickCm * cm;

    auto* worldS = new G4Box("world", 4.0 * m, 4.0 * m, 2.0 * m);
    auto* worldLV = new G4LogicalVolume(worldS, air, "world");
    auto* worldPV = new G4PVPlacement(nullptr, {}, worldLV, "world", nullptr, false, 0, true);

    // entry (upper) faces: bottom sheet at z = 0, top sheet at z = sep
    auto* sheet = new G4Box("sheet", half, half, 0.5 * tp);
    botLV = new G4LogicalVolume(sheet, pvt, "paddle_bottom");
    topLV = new G4LogicalVolume(sheet, pvt, "paddle_top");
    new G4PVPlacement(nullptr, {0, 0, -0.5 * tp}, botLV, "paddle_bottom", worldLV, false, 0, true);
    const double zTopFace = cfg_.sepCm * cm;
    new G4PVPlacement(nullptr, {0, 0, zTopFace - 0.5 * tp}, topLV, "paddle_top", worldLV, false, 0, true);

    double z = zTopFace + 1.0 * cm;  // underside of the concrete slab
    if (cfg_.concreteCm > 0) {
      const double t = cfg_.concreteCm * cm;
      auto* lv = new G4LogicalVolume(new G4Box("slab", half, half, 0.5 * t), concrete, "slab");
      new G4PVPlacement(nullptr, {0, 0, z + 0.5 * t}, lv, "slab", worldLV, false, 0, true);
      z += t;
    }
    if (cfg_.steelCm > 0) {
      const double t = cfg_.steelCm * cm;
      auto* lv = new G4LogicalVolume(new G4Box("plate", half, half, 0.5 * t), iron, "plate");
      new G4PVPlacement(nullptr, {0, 0, z + 0.5 * t}, lv, "plate", worldLV, false, 0, true);
      z += t;
    }
    zStartMm = (z + 1.0 * mm) / mm;
    return worldPV;
  }

 private:
  Config cfg_;
};

class Primary : public G4VUserPrimaryGeneratorAction {
 public:
  Primary(std::uint64_t seed, const Detector* det)
      : sampler_(vega4d::GeneratorMode::kGaisserPlane, seed), det_(det), gun_(1) {}
  void GeneratePrimaries(G4Event* ev) override {
    const vega4d::MuonState s = sampler_.sample();
    gun_.SetParticleDefinition(s.pdg == 13 ? static_cast<G4ParticleDefinition*>(G4MuonMinus::Definition())
                                           : static_cast<G4ParticleDefinition*>(G4MuonPlus::Definition()));
    gun_.SetParticlePosition({0, 0, det_->zStartMm * mm});
    gun_.SetParticleMomentumDirection({s.ux, s.uy, s.uz});
    gun_.SetParticleEnergy(s.ekin_mev * MeV);
    gun_.GeneratePrimaryVertex(ev);
  }

 private:
  vega4d::MuonSampler sampler_;
  const Detector* det_;
  G4ParticleGun gun_;
};

class Stepping : public G4UserSteppingAction {
 public:
  Stepping(const Detector* det, EventData* ev) : det_(det), ev_(ev) {}
  void UserSteppingAction(const G4Step* step) override {
    if (step->GetTrack()->GetTrackID() != 1) return;  // primary muon only
    const auto* pre = step->GetPreStepPoint();
    const auto* lv = pre->GetTouchableHandle()->GetVolume()->GetLogicalVolume();
    if (lv == det_->topLV) {
      if (!ev_->inTop) {
        ev_->inTop = true;
        ev_->xTop = pre->GetPosition().x() / cm;
        ev_->yTop = pre->GetPosition().y() / cm;
      }
      ev_->edepTop += step->GetTotalEnergyDeposit() / MeV;
    } else if (lv == det_->botLV) {
      if (!ev_->inBot) {
        ev_->inBot = true;
        ev_->xBot = pre->GetPosition().x() / cm;
        ev_->yBot = pre->GetPosition().y() / cm;
      }
      ev_->edepBot += step->GetTotalEnergyDeposit() / MeV;
    }
  }

 private:
  const Detector* det_;
  EventData* ev_;
};

class EventAct : public G4UserEventAction {
 public:
  EventAct(const Config& c, EventData* ev, Tally* t) : cfg_(c), ev_(ev), tally_(t) {}
  void BeginOfEventAction(const G4Event*) override { ev_->reset(); }
  void EndOfEventAction(const G4Event*) override {
    ++tally_->nPrimaries;
    const bool top = ev_->inTop && ev_->edepTop > cfg_.edepThrMeV;
    const bool bot = ev_->inBot && ev_->edepBot > cfg_.edepThrMeV;
    if (top) ++tally_->nTop;
    if (bot) ++tally_->nBottom;
    if (!(top && bot)) return;
    ++tally_->nBoth;
    const double dx = std::fabs(ev_->xBot - ev_->xTop), dy = std::fabs(ev_->yBot - ev_->yTop);
    for (std::size_t i = 0; i < cfg_.paddlesCm.size(); ++i) {
      const double a = cfg_.paddlesCm[i];
      const double w = (dx < a && dy < a) ? (a - dx) * (a - dy) : 0.0;
      tally_->sumW[i] += w;
      tally_->sumW2[i] += w * w;
    }
  }

 private:
  Config cfg_;
  EventData* ev_;
  Tally* tally_;
};

class Actions : public G4VUserActionInitialization {
 public:
  Actions(const Config& c, const Detector* d, EventData* e, Tally* t) : cfg_(c), det_(d), ev_(e), tally_(t) {}
  void Build() const override {
    SetUserAction(new Primary(cfg_.seed, det_));
    SetUserAction(new Stepping(det_, ev_));
    SetUserAction(new EventAct(cfg_, ev_, tally_));
  }

 private:
  Config cfg_;
  const Detector* det_;
  EventData* ev_;
  Tally* tally_;
};

bool parse(int argc, char** argv, Config& c) {
  for (int i = 1; i < argc; ++i) {
    const std::string a = argv[i];
    if (i + 1 >= argc) { std::cerr << "error: " << a << " needs a value\n"; return false; }
    const std::string v = argv[++i];
    if (a == "--steel-cm") c.steelCm = std::stod(v);
    else if (a == "--concrete-cm") c.concreteCm = std::stod(v);
    else if (a == "--sep-cm") c.sepCm = std::stod(v);
    else if (a == "--paddle-thick-cm") c.paddleThickCm = std::stod(v);
    else if (a == "--edep-thr-mev") c.edepThrMeV = std::stod(v);
    else if (a == "--nmuons") c.nmuons = std::stol(v);
    else if (a == "--seed") { c.seed = std::stoull(v); c.haveSeed = true; }
    else if (a == "--physics") c.physics = v;
    else if (a == "--out") c.out = v;
    else if (a == "--paddles-cm") {
      c.paddlesCm.clear();
      std::stringstream ss(v);
      for (std::string tok; std::getline(ss, tok, ',');) c.paddlesCm.push_back(std::stod(tok));
    } else { std::cerr << "error: unknown option " << a << "\n"; return false; }
  }
  if (c.nmuons <= 0 || !c.haveSeed || c.out.empty() || c.paddlesCm.empty() || c.sepCm <= 0 ||
      (c.physics != "FTFP_BERT" && c.physics != "QGSP_BERT")) {
    std::cerr << "usage: vega4d_tabletop --steel-cm X --nmuons N --seed S --out result.json\n"
                 "         [--concrete-cm 25] [--sep-cm 12] [--paddle-thick-cm 1] [--paddles-cm 5,20]\n"
                 "         [--edep-thr-mev 0.5] [--physics FTFP_BERT|QGSP_BERT]\n";
    return false;
  }
  return true;
}

}  // namespace

int main(int argc, char** argv) {
  Config cfg;
  try {
    if (!parse(argc, argv, cfg)) return 2;
  } catch (const std::exception& ex) {
    std::cerr << "error: bad argument (" << ex.what() << ")\n";
    return 2;
  }
  Tally tally;
  tally.sumW.assign(cfg.paddlesCm.size(), 0.0);
  tally.sumW2.assign(cfg.paddlesCm.size(), 0.0);
  EventData ev;

  G4Random::setTheSeed(static_cast<long>(cfg.seed));
  auto* rm = G4RunManagerFactory::CreateRunManager(G4RunManagerType::SerialOnly);
  auto* det = new Detector(cfg);
  rm->SetUserInitialization(det);
  G4VModularPhysicsList* pl = nullptr;
  if (cfg.physics == "QGSP_BERT") pl = new QGSP_BERT(0); else pl = new FTFP_BERT(0);
  rm->SetUserInitialization(pl);
  rm->SetUserInitialization(new Actions(cfg, det, &ev, &tally));
  G4UImanager::GetUIpointer()->ApplyCommand("/run/verbose 0");
  rm->Initialize();
  rm->BeamOn(static_cast<G4int>(cfg.nmuons));

  std::ofstream os(cfg.out);
  os.precision(12);
  os << "{\n  \"geant4_version\": \"" << G4Version << "\",\n  \"physics_list\": \"" << cfg.physics
     << "\",\n  \"generator\": \"gaisser_plane\",\n  \"seed\": " << cfg.seed
     << ",\n  \"steel_cm\": " << cfg.steelCm << ",\n  \"concrete_cm\": " << cfg.concreteCm
     << ",\n  \"sep_cm\": " << cfg.sepCm << ",\n  \"paddle_thick_cm\": " << cfg.paddleThickCm
     << ",\n  \"edep_thr_mev\": " << cfg.edepThrMeV << ",\n  \"n_primaries\": " << tally.nPrimaries
     << ",\n  \"n_top\": " << tally.nTop << ",\n  \"n_bottom\": " << tally.nBottom
     << ",\n  \"n_both\": " << tally.nBoth << ",\n  \"paddles\": [";
  for (std::size_t i = 0; i < cfg.paddlesCm.size(); ++i) {
    os << (i ? ", " : "") << "{\"paddle_cm\": " << cfg.paddlesCm[i] << ", \"sum_w_cm2\": " << tally.sumW[i]
       << ", \"sum_w2_cm4\": " << tally.sumW2[i] << "}";
  }
  os << "]\n}\n";
  os.close();
  std::cout << "tabletop: " << tally.nPrimaries << " primaries, " << tally.nBoth
            << " crossed both sheets; wrote " << cfg.out << "\n";
  delete rm;
  return os ? 0 : 1;
}
