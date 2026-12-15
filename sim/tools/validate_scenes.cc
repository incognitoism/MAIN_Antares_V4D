// validate_scenes — run the Geant4-free C++ scene validator over many files.
//
//   scripts/validate_scenes.sh data_full/scenes            # every *.json scene
//   scripts/validate_scenes.sh data_full/scenes/traj_0001_t00.json ...
//
// Prints one line per rejected scene (path: reason) and a summary; exit code 1
// if any scene is rejected. This is the contract gate between the Python
// generator (src/vega4d/scenes) and the Geant4 application: anything this
// program rejects would make a Batch child exit 2.
#include "SceneModel.hh"

#include <algorithm>
#include <filesystem>
#include <iostream>
#include <string>
#include <vector>

namespace fs = std::filesystem;

static bool isSceneJson(const fs::path& p) {
  if (p.extension() != ".json") return false;
  const std::string n = p.filename().string();
  return n.rfind("campaign_manifest", 0) != 0 && n.rfind("tasks-", 0) != 0 &&
         n.find("manifest") == std::string::npos;
}

int main(int argc, char** argv) {
  std::vector<fs::path> files;
  for (int i = 1; i < argc; ++i) {
    fs::path p(argv[i]);
    if (fs::is_directory(p)) {
      for (const auto& e : fs::directory_iterator(p))
        if (e.is_regular_file() && isSceneJson(e.path())) files.push_back(e.path());
    } else {
      files.push_back(p);
    }
  }
  if (files.empty()) {
    std::cerr << "usage: validate_scenes <scene.json | dir> ...\n";
    return 2;
  }
  std::sort(files.begin(), files.end());
  std::size_t ok = 0, bad = 0;
  for (const auto& f : files) {
    try {
      (void)vega4d::loadScene(f.string());
      ++ok;
    } catch (const std::exception& ex) {
      ++bad;
      std::cout << f.string() << ": " << ex.what() << "\n";
    }
  }
  std::cout << "validated " << files.size() << " scene(s): " << ok << " ok, " << bad
            << " rejected\n";
  return bad == 0 ? 0 : 1;
}
