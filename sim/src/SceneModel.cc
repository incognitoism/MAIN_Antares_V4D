// SceneModel.cc — see SceneModel.hh. Geant4-free.

#include "SceneModel.hh"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <set>
#include <sstream>
#include <stdexcept>
#include <utility>

#include <nlohmann/json.hpp>

namespace vega4d {

namespace {

using nlohmann::json;

[[noreturn]] void fail(const std::string& src, const std::string& msg) {
  throw std::runtime_error("scene '" + src + "': " + msg);
}

const json& reqField(const json& j, const char* key, const std::string& src,
                     const std::string& ctx) {
  auto it = j.find(key);
  if (it == j.end()) fail(src, ctx + ": missing required field '" + key + "'");
  return *it;
}

double reqNum(const json& j, const char* key, const std::string& src,
              const std::string& ctx) {
  const json& v = reqField(j, key, src, ctx);
  if (!v.is_number()) fail(src, ctx + ": field '" + key + "' must be a number");
  return v.get<double>();
}

long long reqInt(const json& j, const char* key, const std::string& src,
                 const std::string& ctx) {
  const json& v = reqField(j, key, src, ctx);
  if (!v.is_number_integer())
    fail(src, ctx + ": field '" + key + "' must be an integer");
  return v.get<long long>();
}

std::string reqStr(const json& j, const char* key, const std::string& src,
                   const std::string& ctx) {
  const json& v = reqField(j, key, src, ctx);
  if (!v.is_string()) fail(src, ctx + ": field '" + key + "' must be a string");
  return v.get<std::string>();
}

std::array<double, 3> reqVec3(const json& j, const char* key,
                              const std::string& src, const std::string& ctx) {
  const json& v = reqField(j, key, src, ctx);
  if (!v.is_array() || v.size() != 3)
    fail(src, ctx + ": field '" + key + "' must be an array of 3 numbers");
  std::array<double, 3> out{};
  for (std::size_t i = 0; i < 3; ++i) {
    if (!v[i].is_number())
      fail(src, ctx + ": field '" + key + "' must contain only numbers");
    out[i] = v[i].get<double>();
  }
  return out;
}

std::array<double, 3> optVec3(const json& j, const char* key,
                              const std::string& src, const std::string& ctx,
                              std::array<double, 3> dflt) {
  if (j.find(key) == j.end()) return dflt;
  return reqVec3(j, key, src, ctx);
}

Mat3 matMul(const Mat3& a, const Mat3& b) {
  Mat3 r{};
  for (int i = 0; i < 3; ++i)
    for (int k = 0; k < 3; ++k) {
      double s = 0.0;
      for (int j = 0; j < 3; ++j) s += a[i][j] * b[j][k];
      r[i][k] = s;
    }
  return r;
}

}  // namespace

// --- struct helpers -----------------------------------------------------------

double Bar::maxRustRadiusMm() const {
  double r = 0.0;
  for (const auto& s : segments) r = std::max(r, s.r_rust_mm);
  return r;
}

bool Defect::hasRotation() const {
  return std::fabs(rot_deg[0]) > 1e-12 || std::fabs(rot_deg[1]) > 1e-12 ||
         std::fabs(rot_deg[2]) > 1e-12;
}

std::array<double, 3> Defect::aabbHalfMm() const {
  const Mat3 r = rotationMatrixZYX(rot_deg);
  std::array<double, 3> out{};
  for (int i = 0; i < 3; ++i) {
    out[i] = std::fabs(r[i][0]) * half_mm[0] + std::fabs(r[i][1]) * half_mm[1] +
             std::fabs(r[i][2]) * half_mm[2];
  }
  return out;
}

Mat3 rotationMatrixZYX(const std::array<double, 3>& rot_deg) {
  constexpr double kPi = 3.14159265358979323846;
  const double d2r = kPi / 180.0;
  const double cx = std::cos(rot_deg[0] * d2r), sx = std::sin(rot_deg[0] * d2r);
  const double cy = std::cos(rot_deg[1] * d2r), sy = std::sin(rot_deg[1] * d2r);
  const double cz = std::cos(rot_deg[2] * d2r), sz = std::sin(rot_deg[2] * d2r);
  const Mat3 rx{{{1, 0, 0}, {0, cx, -sx}, {0, sx, cx}}};
  const Mat3 ry{{{cy, 0, sy}, {0, 1, 0}, {-sy, 0, cy}}};
  const Mat3 rz{{{cz, -sz, 0}, {sz, cz, 0}, {0, 0, 1}}};
  return matMul(rz, matMul(ry, rx));  // active R = Rz * Ry * Rx
}

bool circleIntersectsRectXY(double cx, double cy, double r, double rx,
                            double ry, double hx, double hy) {
  const double dx = std::max(std::fabs(cx - rx) - hx, 0.0);
  const double dy = std::max(std::fabs(cy - ry) - hy, 0.0);
  return dx * dx + dy * dy <= r * r;
}

// --- enum sets ----------------------------------------------------------------

bool isKnownMaterial(const std::string& name) {
  static const std::set<std::string> k = {"AIR",   "CONCRETE", "CONCRETE_WET",
                                          "STEEL", "RUST",     "WATER",
                                          "CONCRETE_HONEY"};
  return k.count(name) != 0;
}

bool isKnownDefectType(const std::string& type) {
  static const std::set<std::string> k = {"honeycomb",      "shear",
                                          "corrosion_void", "delamination",
                                          "crack",          "moisture"};
  return k.count(type) != 0;
}

bool isKnownDefectShape(const std::string& shape) {
  return shape == "box" || shape == "ellipsoid";
}

// --- parsing ------------------------------------------------------------------

Scene parseScene(const std::string& jsonText, const std::string& sourceName) {
  json j;
  try {
    j = json::parse(jsonText);
  } catch (const json::exception& e) {
    fail(sourceName, std::string("JSON parse error: ") + e.what());
  }
  if (!j.is_object()) fail(sourceName, "top-level JSON must be an object");

  Scene s;
  s.schema_version = reqStr(j, "schema_version", sourceName, "root");

  // meta — scene_id and seed matter downstream; the rest default gracefully.
  const json& jm = reqField(j, "meta", sourceName, "root");
  if (!jm.is_object()) fail(sourceName, "'meta' must be an object");
  s.meta.scene_id = reqStr(jm, "scene_id", sourceName, "meta");
  s.meta.seed = jm.value("seed", 0LL);
  s.meta.trajectory_id = jm.value("trajectory_id", std::string{});
  s.meta.t_days = jm.value("t_days", 0.0);
  s.meta.step_index = jm.value("step_index", 0);
  s.meta.degradation_kind = jm.value("degradation_kind", std::string{});
  s.meta.notes = jm.value("notes", std::string{});

  // world
  const json& jw = reqField(j, "world", sourceName, "root");
  if (!jw.is_object()) fail(sourceName, "'world' must be an object");
  s.world.block_half_mm = reqNum(jw, "block_half_mm", sourceName, "world");
  s.world.material = reqStr(jw, "material", sourceName, "world");
  s.world.moisture_saturation =
      reqNum(jw, "moisture_saturation", sourceName, "world");
  s.world.chloride_front_mm = jw.value("chloride_front_mm", 0.0);

  // rebar
  const json& jr = reqField(j, "rebar", sourceName, "root");
  if (!jr.is_array()) fail(sourceName, "'rebar' must be an array");
  s.rebar.reserve(jr.size());
  for (std::size_t bi = 0; bi < jr.size(); ++bi) {
    const json& jb = jr[bi];
    const std::string ctx = "rebar[" + std::to_string(bi) + "]";
    if (!jb.is_object()) fail(sourceName, ctx + " must be an object");
    Bar bar;
    bar.bar_id = static_cast<int>(reqInt(jb, "bar_id", sourceName, ctx));
    bar.x_mm = reqNum(jb, "x_mm", sourceName, ctx);
    bar.y_mm = reqNum(jb, "y_mm", sourceName, ctx);
    const json& js = reqField(jb, "segments", sourceName, ctx);
    if (!js.is_array() || js.empty())
      fail(sourceName, ctx + ": 'segments' must be a non-empty array");
    bar.segments.reserve(js.size());
    for (std::size_t si = 0; si < js.size(); ++si) {
      const json& jseg = js[si];
      const std::string sctx = ctx + ".segments[" + std::to_string(si) + "]";
      if (!jseg.is_object()) fail(sourceName, sctx + " must be an object");
      Segment seg;
      seg.z0_mm = reqNum(jseg, "z0_mm", sourceName, sctx);
      seg.z1_mm = reqNum(jseg, "z1_mm", sourceName, sctx);
      seg.r_steel_mm = reqNum(jseg, "r_steel_mm", sourceName, sctx);
      seg.r_rust_mm = reqNum(jseg, "r_rust_mm", sourceName, sctx);
      bar.segments.push_back(seg);
    }
    std::sort(bar.segments.begin(), bar.segments.end(),
              [](const Segment& a, const Segment& b) { return a.z0_mm < b.z0_mm; });
    s.rebar.push_back(std::move(bar));
  }

  // defects
  const json& jd = reqField(j, "defects", sourceName, "root");
  if (!jd.is_array()) fail(sourceName, "'defects' must be an array");
  s.defects.reserve(jd.size());
  for (std::size_t di = 0; di < jd.size(); ++di) {
    const json& jdef = jd[di];
    const std::string ctx = "defects[" + std::to_string(di) + "]";
    if (!jdef.is_object()) fail(sourceName, ctx + " must be an object");
    Defect d;
    d.defect_id = static_cast<int>(reqInt(jdef, "defect_id", sourceName, ctx));
    d.type = reqStr(jdef, "type", sourceName, ctx);
    d.shape = reqStr(jdef, "shape", sourceName, ctx);
    d.material = reqStr(jdef, "material", sourceName, ctx);
    d.center_mm = reqVec3(jdef, "center_mm", sourceName, ctx);
    d.half_mm = reqVec3(jdef, "half_mm", sourceName, ctx);
    d.rot_deg = optVec3(jdef, "rot_deg", sourceName, ctx, {{0.0, 0.0, 0.0}});
    s.defects.push_back(std::move(d));
  }

  try {
    validateScene(s);
  } catch (const std::runtime_error& e) {
    fail(sourceName, std::string("validation failed: ") + e.what());
  }
  return s;
}

Scene loadScene(const std::string& path) {
  std::ifstream in(path, std::ios::binary);
  if (!in) fail(path, "cannot open file");
  std::ostringstream buf;
  buf << in.rdbuf();
  return parseScene(buf.str(), path);
}

// --- validation ---------------------------------------------------------------

void validateScene(const Scene& s) {
  auto err = [](const std::string& m) { throw std::runtime_error(m); };
  const double tol = kSceneTolMm;

  if (s.schema_version.rfind("0.1.", 0) != 0)
    err("unsupported schema_version '" + s.schema_version +
        "' (this build understands 0.1.x)");

  const double H = s.world.block_half_mm;
  if (!(H > 0.0)) err("world.block_half_mm must be > 0");
  if (!isKnownMaterial(s.world.material))
    err("unknown world.material '" + s.world.material + "'");
  if (s.world.moisture_saturation < -tol || s.world.moisture_saturation > 1.0 + tol)
    err("world.moisture_saturation must be in [0, 1]");

  // Bars
  std::set<int> barIds;
  for (const auto& bar : s.rebar) {
    const std::string who = "bar " + std::to_string(bar.bar_id);
    if (!barIds.insert(bar.bar_id).second) err("duplicate bar_id in " + who);
    if (bar.segments.empty()) err(who + ": no segments");

    // Segments must exactly partition [-H, +H] (they were sorted by z0).
    if (std::fabs(bar.segments.front().z0_mm + H) > tol)
      err(who + ": first segment z0 (" +
          std::to_string(bar.segments.front().z0_mm) + ") != -" +
          std::to_string(H));
    if (std::fabs(bar.segments.back().z1_mm - H) > tol)
      err(who + ": last segment z1 (" +
          std::to_string(bar.segments.back().z1_mm) + ") != +" +
          std::to_string(H));
    for (std::size_t i = 0; i < bar.segments.size(); ++i) {
      const Segment& seg = bar.segments[i];
      const std::string sw = who + " segment " + std::to_string(i);
      if (!(seg.z1_mm > seg.z0_mm + tol)) err(sw + ": z1 must exceed z0");
      if (seg.r_steel_mm < -tol) err(sw + ": r_steel_mm must be >= 0");
      if (seg.r_rust_mm + tol < seg.r_steel_mm)
        err(sw + ": r_rust_mm (" + std::to_string(seg.r_rust_mm) +
            ") must be >= r_steel_mm (" + std::to_string(seg.r_steel_mm) + ")");
      if (i + 1 < bar.segments.size()) {
        const double gap = bar.segments[i + 1].z0_mm - seg.z1_mm;
        if (std::fabs(gap) > tol)
          err(sw + ": segments must be contiguous (gap/overlap of " +
              std::to_string(gap) + " mm before segment " +
              std::to_string(i + 1) + ")");
      }
    }

    const double rmax = bar.maxRustRadiusMm();
    if (std::fabs(bar.x_mm) + rmax > H + tol ||
        std::fabs(bar.y_mm) + rmax > H + tol)
      err(who + ": footprint extends outside the block");
  }

  // No two bar footprints may overlap (they become sibling G4 daughters).
  for (std::size_t i = 0; i < s.rebar.size(); ++i)
    for (std::size_t k = i + 1; k < s.rebar.size(); ++k) {
      const auto& a = s.rebar[i];
      const auto& b = s.rebar[k];
      const double dx = a.x_mm - b.x_mm, dy = a.y_mm - b.y_mm;
      const double dmin = a.maxRustRadiusMm() + b.maxRustRadiusMm();
      if (dx * dx + dy * dy < (dmin - tol) * (dmin - tol))
        err("bars " + std::to_string(a.bar_id) + " and " +
            std::to_string(b.bar_id) + " overlap in (x, y)");
    }

  // Defects
  std::set<int> defIds;
  for (const auto& d : s.defects) {
    const std::string who = "defect " + std::to_string(d.defect_id);
    if (!defIds.insert(d.defect_id).second) err("duplicate defect_id in " + who);
    if (!isKnownDefectShape(d.shape)) err(who + ": unknown shape '" + d.shape + "'");
    if (!isKnownDefectType(d.type)) err(who + ": unknown type '" + d.type + "'");
    if (!isKnownMaterial(d.material))
      err(who + ": unknown material '" + d.material + "'");
    for (int i = 0; i < 3; ++i)
      if (!(d.half_mm[i] > 0.0)) err(who + ": half_mm must be > 0");
    // A defect may protrude beyond a block face: the Python engines clip it
    // implicitly (nothing outside the block is material) and the Geant4 app
    // clips the solid with the block (DetectorConstruction::buildDefectLV).
    // It must, however, reach into the block interior.
    const auto a = d.aabbHalfMm();
    for (int i = 0; i < 3; ++i)
      if (std::fabs(d.center_mm[i]) - a[i] >= H - tol)
        err(who + ": lies entirely outside the block (axis " +
            std::to_string(i) + ")");
  }
}

bool defectProtrudesBlock(const Defect& d, double blockHalfMm) {
  const auto a = d.aabbHalfMm();
  for (int i = 0; i < 3; ++i)
    if (std::fabs(d.center_mm[i]) + a[i] > blockHalfMm + kSceneTolMm) return true;
  return false;
}

}  // namespace vega4d
