// main.cc — vega4d_sim
//
// Geant4 11.x batch application of the Vega-4D muon tomography workbench.
// Reads a scene JSON (CONTRACTS.md §3), tracks cosmic muons (§5) through the
// degraded concrete block (§1, §2) and writes the (track, plane) hits CSV +
// meta sidecar (§6).
//
// CLI (contract §10):
//   vega4d_sim --scene scene.json --out hits.csv.gz --nmuons N --seed S
//              [--generator gaisser_plane|gaisser_targeted|
//                           gaisser_targeted_open|mono4gev_vertical]
//              [--physics FTFP_BERT|QGSP_BERT]
//
// With a targeted generator --nmuons is the number of CANDIDATES drawn (the
// exposure); the primaries tracked are the candidates kept (contract §5).
//
// Batch mode only — no visualization, no interactive UI. Strictly serial for
// deterministic, ordered output (same seed => same hits file).

#include <climits>
#include <cstdint>
#include <cstdlib>
#include <exception>
#include <iostream>
#include <string>

#include "FTFP_BERT.hh"
#include "G4RunManagerFactory.hh"
#include "G4UImanager.hh"
#include "G4VModularPhysicsList.hh"
#include "QGSP_BERT.hh"
#include "G4EmStandardPhysics_option3.hh"
#include "G4EmStandardPhysics_option4.hh"
#include "G4SystemOfUnits.hh"
#include "G4VPhysicsConstructor.hh"
#include "Randomize.hh"

#include "ActionInitialization.hh"
#include "DetectorConstruction.hh"
#include "MuonSampler.hh"
#include "SceneModel.hh"

namespace {

struct CliArgs {
  std::string scene;
  std::string out;
  long long nmuons = -1;
  std::uint64_t seed = 0;
  bool seedSet = false;
  std::string generator = "gaisser_plane";
  std::string physics = "FTFP_BERT";
  // Production cut (range) for gamma, e-, e+ and proton in the whole world.
  // Default 0.1 mm: chosen by convergence on calib_CAGE (docs/GEANT4_SETTINGS.md),
  // not Geant4's 0.7 mm default. 0.7 and 0.05 mm are the systematics pair.
  double cutMm = 0.1;
  // EM constructor: 0 = G4EmStandardPhysics (what the reference list ships),
  // 3 = _option3, 4 = _option4. Non-zero replaces the list's EM constructor.
  // Default 0: option 4 is 4.2x slower for the same yields within 4 % and is
  // kept as the systematic (docs/GEANT4_SETTINGS.md).
  int emOption = 0;
};

void printUsage(std::ostream& os) {
  os << "usage: vega4d_sim --scene scene.json --out hits.csv.gz --nmuons N "
        "--seed S\n"
        "                  [--generator gaisser_plane|gaisser_targeted|\n"
        "                               gaisser_targeted_open|mono4gev_vertical]\n"
        "                  (targeted: --nmuons counts candidates drawn)\n"
        "                  [--physics FTFP_BERT|QGSP_BERT]\n"
        "                  [--cut-mm 0.1]   production cut (range), all regions\n"
        "                  [--em-option 0|3|4]  G4EmStandardPhysics[_option3|_option4]\n"
        "\n"
        "Batch Geant4 engine of the Vega-4D workbench. Writes the contract §6\n"
        "hits CSV (gzip) and its .meta.json sidecar.\n";
}

// Returns true on success; on failure prints the reason + usage and returns
// false.
bool parseCli(int argc, char** argv, CliArgs& args) {
  auto need = [&](int i, const char* flag) -> const char* {
    if (i + 1 >= argc) {
      std::cerr << "error: missing value for " << flag << "\n";
      return nullptr;
    }
    return argv[i + 1];
  };

  for (int i = 1; i < argc; ++i) {
    const std::string a = argv[i];
    const char* v = nullptr;
    try {
      if (a == "--help" || a == "-h") {
        printUsage(std::cout);
        std::exit(0);
      } else if (a == "--scene") {
        if ((v = need(i, "--scene")) == nullptr) return false;
        args.scene = v;
        ++i;
      } else if (a == "--out") {
        if ((v = need(i, "--out")) == nullptr) return false;
        args.out = v;
        ++i;
      } else if (a == "--nmuons") {
        if ((v = need(i, "--nmuons")) == nullptr) return false;
        args.nmuons = std::stoll(v);
        ++i;
      } else if (a == "--seed") {
        if ((v = need(i, "--seed")) == nullptr) return false;
        args.seed = std::stoull(v);
        args.seedSet = true;
        ++i;
      } else if (a == "--generator") {
        if ((v = need(i, "--generator")) == nullptr) return false;
        args.generator = v;
        ++i;
      } else if (a == "--physics") {
        if ((v = need(i, "--physics")) == nullptr) return false;
        args.physics = v;
        ++i;
      } else if (a == "--em-option") {
        if ((v = need(i, "--em-option")) == nullptr) return false;
        args.emOption = std::stoi(v);
        ++i;
      } else if (a == "--cut-mm") {
        if ((v = need(i, "--cut-mm")) == nullptr) return false;
        args.cutMm = std::stod(v);
        ++i;
      } else {
        std::cerr << "error: unknown argument '" << a << "'\n";
        return false;
      }
    } catch (const std::exception&) {
      std::cerr << "error: cannot parse value for " << a << "\n";
      return false;
    }
  }

  if (args.scene.empty() || args.out.empty() || args.nmuons < 0 ||
      !args.seedSet) {
    std::cerr << "error: --scene, --out, --nmuons and --seed are required\n";
    return false;
  }
  if (args.nmuons <= 0 || args.nmuons > INT_MAX) {
    std::cerr << "error: --nmuons must be in [1, " << INT_MAX << "]\n";
    return false;
  }
  if (args.emOption != 0 && args.emOption != 3 && args.emOption != 4) {
    std::cerr << "error: --em-option must be 0, 3 or 4\n";
    return false;
  }
  if (!(args.cutMm > 0.0) || args.cutMm > 100.0) {
    std::cerr << "error: --cut-mm must be in (0, 100]\n";
    return false;
  }
  if (args.physics != "FTFP_BERT" && args.physics != "QGSP_BERT") {
    std::cerr << "error: --physics must be FTFP_BERT or QGSP_BERT\n";
    return false;
  }
  return true;
}

}  // namespace

int main(int argc, char** argv) {
  CliArgs args;
  if (!parseCli(argc, argv, args)) {
    printUsage(std::cerr);
    return 1;
  }

  // Generator mode (throws on unknown name).
  vega4d::GeneratorMode mode = vega4d::GeneratorMode::kGaisserPlane;
  try {
    mode = vega4d::generatorModeFromString(args.generator);
  } catch (const std::exception& e) {
    std::cerr << "error: " << e.what() << "\n";
    printUsage(std::cerr);
    return 1;
  }

  // Scene (parse + validate before touching Geant4 so bad scenes fail fast).
  vega4d::Scene scene;
  try {
    scene = vega4d::loadScene(args.scene);
  } catch (const std::exception& e) {
    std::cerr << "error: " << e.what() << "\n";
    return 2;
  }
  std::cout << "vega4d_sim: scene '" << scene.meta.scene_id << "' — "
            << scene.rebar.size() << " bars, " << scene.defects.size()
            << " defects, block material " << scene.world.material
            << " (moisture " << scene.world.moisture_saturation << ")\n"
            << "vega4d_sim: generator " << args.generator << ", physics "
            << args.physics << ", nmuons " << args.nmuons << ", seed "
            << args.seed << std::endl;

  // Seed Geant4's CLHEP engine (physics randomness). The PRIMARY sequence has
  // its own mt19937_64 inside MuonSampler, seeded with the same value, so it
  // is reproducible independently of the physics configuration.
  G4Random::setTheSeed(static_cast<long>(args.seed));

  // Strictly serial run manager: deterministic event order in the CSV.
  auto* runManager =
      G4RunManagerFactory::CreateRunManager(G4RunManagerType::SerialOnly);
  runManager->SetVerboseLevel(0);

  runManager->SetUserInitialization(new vega4d::DetectorConstruction(scene));

  G4VModularPhysicsList* physicsList = nullptr;
  if (args.physics == "QGSP_BERT") {
    physicsList = new QGSP_BERT(0);
  } else {
    physicsList = new FTFP_BERT(0);  // default
  }
  physicsList->SetVerboseLevel(0);
  // One production cut for every particle type in the default (only) region.
  // No G4UserLimits, no step limiter, no stacking or stepping action and no
  // tracking cut exist in this application: every track is followed until
  // Geant4 itself stops it.
  physicsList->SetDefaultCutValue(args.cutMm * mm);
  if (args.emOption == 3) {
    physicsList->ReplacePhysics(new G4EmStandardPhysics_option3(0));
  } else if (args.emOption == 4) {
    physicsList->ReplacePhysics(new G4EmStandardPhysics_option4(0));
  }
  runManager->SetUserInitialization(physicsList);

  // The constructors actually registered in the list (not what we assume).
  vega4d::RunSettings settings;
  settings.sceneId = scene.meta.scene_id;
  settings.physicsList = args.physics;
  settings.cutMm = args.cutMm;
  settings.blockHalfMm = scene.world.block_half_mm;
  settings.generationAreaCm2 = vega4d::MuonSampler::generationAreaCm2(mode);
  settings.targeted = vega4d::isTargeted(mode);
  // Targeted: the run tracks the candidates kept among the first --nmuons of
  // the (mode, seed) stream. Counted here with the same sampler, so the event
  // loop is an ordinary BeamOn and the exposure is fixed in advance.
  long long nTrack = args.nmuons;
  if (settings.targeted) {
    settings.nCandidates = args.nmuons;
    nTrack = static_cast<long long>(vega4d::MuonSampler::countKept(
        mode, args.seed, static_cast<std::uint64_t>(args.nmuons)));
    std::cout << "vega4d_sim: targeted generator — " << args.nmuons
              << " candidates over " << settings.generationAreaCm2
              << " cm^2, " << nTrack << " kept and tracked" << std::endl;
    if (nTrack <= 0) {
      std::cerr << "error: no candidate kept; raise --nmuons\n";
      return 1;
    }
  }
  for (G4int i = 0;; ++i) {
    const G4VPhysicsConstructor* pc = physicsList->GetPhysics(i);
    if (pc == nullptr) break;
    const std::string name = pc->GetPhysicsName();
    settings.physicsConstructors += (i ? "," : "") + name;
    if (pc->GetPhysicsType() == 2 /* bElectromagnetic */) settings.emConstructor = name;
  }
  std::cout << "vega4d_sim: physics constructors: " << settings.physicsConstructors
            << "\nvega4d_sim: EM constructor: " << settings.emConstructor
            << "; production cut " << args.cutMm << " mm (all particles, whole world)"
            << std::endl;

  runManager->SetUserInitialization(new vega4d::ActionInitialization(
      mode, args.seed, args.out, args.generator, settings));

  // Batch mode: silence the remaining chatter and run.
  G4UImanager* ui = G4UImanager::GetUIpointer();
  ui->ApplyCommand("/control/verbose 0");
  ui->ApplyCommand("/run/verbose 0");
  ui->ApplyCommand("/event/verbose 0");
  ui->ApplyCommand("/tracking/verbose 0");

  runManager->Initialize();
  physicsList->DumpCutValuesTable();  // Geant4 prints the per-material cuts at run start
  runManager->BeamOn(static_cast<G4int>(nTrack));

  delete runManager;  // closes down geometry/physics cleanly
  return 0;
}
