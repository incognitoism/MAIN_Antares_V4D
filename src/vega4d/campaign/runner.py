"""Resumable campaign runner with featurize-as-you-go.

One task = one window of one scene. A worker process runs the engine,
featurizes the hits while they are produced and writes

    {root}/features/{tag}/feat_{scene_id}_w{window:03d}.npz   s1, s2, record (JSON)
    {root}/features/{tag}/feat_{scene_id}_w{window:03d}.done  the done-marker

The marker is written last, after the feature file has been renamed into
place; a window without a marker is simulated again on ``--resume``. Hits are
not stored, except a QC sample (``keep_hits`` = fraction of events, complete
events only; 1.0 keeps the engine's file byte for byte) under
``{root}/hits_qc/{tag}/``. Labels are never part of a feature file: they are
attached from the gt files when the h5 is assembled (``campaign.assemble``).

Geant4: the binary writes its gzip CSV into a named pipe that the worker
reads, so a 10^7-muon window (about 470 MB of hits) never touches the disk.

Stopping: SIGINT or SIGTERM sets a flag; every worker kills its engine,
removes its temporary directory and returns. Finished windows keep their
markers, unfinished ones leave nothing behind.
"""

from __future__ import annotations

import hashlib
import io
import json
import multiprocessing as mp
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
import zlib
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..features.dataset import window_record
from ..features.voxelize import WindowAccumulator
from .plan import Plan, Task
from .stream import HitStream

__all__ = ["run", "probe", "pending_tasks", "disk_estimate", "is_done", "feat_path",
           "done_path", "geant4_env", "BYTES_PER_MUON_HITS", "BYTES_PER_WINDOW_FEATURES"]

#: Disk model. Hits: 9.32 MB gzip for 2e5 primaries (Geant4, 0.1 mm cut) = 46.6 B per
#: primary. Features: 49 x 8000 float32, compressed; measured about 0.9 MB, budget 1.6.
BYTES_PER_MUON_HITS = 47.0
BYTES_PER_WINDOW_FEATURES = 1.6e6
BYTES_PER_WINDOW_LOG = 0.1e6
FASTSIM_BATCH = 250_000

_STOP = None          # mp.Event, set in each worker by _init_worker


def _init_worker(stop_event) -> None:
    global _STOP
    _STOP = stop_event
    signal.signal(signal.SIGINT, signal.SIG_IGN)      # the parent decides


def _stopping(parent_pid: int) -> bool:
    return (_STOP is not None and _STOP.is_set()) or os.getppid() != parent_pid


class Interrupted(Exception):
    pass


# --------------------------------------------------------------------------- paths

def feat_path(root: Path, task: Task) -> Path:
    return Path(root) / "features" / task.tag / f"feat_{task.name}.npz"


def done_path(root: Path, task: Task) -> Path:
    return feat_path(root, task).with_suffix(".done")


def is_done(root: Path, task: Task) -> bool:
    d = done_path(root, task)
    if not d.exists() or not feat_path(root, task).exists():
        return False
    try:
        rec = json.loads(d.read_text())
    except (OSError, json.JSONDecodeError):
        return False
    return rec.get("n_primaries") == task.n_muons and rec.get("task_seed") == task.seed


def pending_tasks(plan: Plan, resume: bool = True) -> list[Task]:
    return [t for t in plan.tasks if not (resume and is_done(plan.root, t))]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_features(root: Path, task: Task, s1, s2, record: dict) -> None:
    fp = feat_path(root, task)
    fp.parent.mkdir(parents=True, exist_ok=True)
    tmp = fp.with_name(fp.name + f".tmp{os.getpid()}")
    with open(tmp, "wb") as fh:
        np.savez_compressed(fh, s1=s1, s2=s2,
                            record=np.frombuffer(json.dumps(record, sort_keys=True).encode(),
                                                 dtype=np.uint8))
    os.replace(tmp, fp)
    marker = {"scene_id": task.scene_id, "window": task.window, "tag": task.tag,
              "n_primaries": task.n_muons, "seed": record.get("seed"), "task_seed": task.seed,
              "sha256": _sha256(fp), "wall_seconds": record.get("runner_wall_seconds"),
              "block": task.block}
    dp = done_path(root, task)
    tmpd = dp.with_name(dp.name + f".tmp{os.getpid()}")
    tmpd.write_text(json.dumps(marker, sort_keys=True) + "\n")
    os.replace(tmpd, dp)


def read_features(root: Path, task_or_path) -> tuple[np.ndarray, np.ndarray, dict]:
    p = task_or_path if isinstance(task_or_path, Path) else feat_path(root, task_or_path)
    with np.load(p) as z:
        return z["s1"], z["s2"], json.loads(bytes(z["record"]).decode())


# --------------------------------------------------------------------------- Geant4

_ENV_CACHE: dict[str, dict] = {}


def geant4_env(env_script: str | None = None) -> dict[str, str]:
    """Environment for the Geant4 binary: the current one if the data
    variables are set, else the one ``geant4.sh`` exports."""
    env = dict(os.environ)
    if "G4ENSDFSTATEDATA" in env and "G4LEDATA" in env:
        return env
    script = env_script
    if script is None:
        cfg = shutil.which("geant4-config")
        if cfg:
            script = str(Path(cfg).resolve().parent / "geant4.sh")
    if not script or not Path(script).exists():
        raise RuntimeError("Geant4 environment not found: set G4*DATA variables, or "
                           "geant4.env_script in the campaign YAML")
    if script not in _ENV_CACHE:
        out = subprocess.run(["bash", "-c", f'source "{script}" >/dev/null 2>&1 && env -0'],
                             capture_output=True, check=True).stdout
        _ENV_CACHE[script] = dict(kv.split("=", 1) for kv in out.decode().split("\0") if "=" in kv)
    return dict(_ENV_CACHE[script])


_GEOM_BAD = ("geomnav", "overlap is detected", "overlapping with", "stuck track")


def geometry_warnings(log_path: Path) -> list[str]:
    """Lines of a Geant4 log that report an overlap or a navigation problem.
    ("Checking overlaps for volume ... OK!" is the check passing, not a warning.)
    Any such line fails the window: a STOP condition of the campaign."""
    out = []
    with open(log_path, "r", errors="replace") as fh:
        for line in fh:
            low = line.lower()
            if any(k in low for k in _GEOM_BAD):
                out.append(line)
    return out


def _kill(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.wait()


def _pump(fd: int, proc: subprocess.Popen, q: "queue.Queue[bytes | None]") -> None:
    """Drain the pipe as soon as bytes arrive, so the engine never waits for
    the featurizer. A named pipe holds only a few kilobytes: the reader must
    wake on data (select), not on a timer, or the engine stalls on every fill
    (measured 2026-12-15: a 10 ms polling sleep cost 30 % of the throughput)."""
    import select

    try:
        while True:
            ready, _, _ = select.select([fd], [], [], 0.25)
            if not ready:
                if proc.poll() is not None:
                    break
                continue
            try:
                data = os.read(fd, 1 << 20)
            except BlockingIOError:
                continue
            if data:
                q.put(data)
            elif proc.poll() is not None:
                break                      # writer closed and gone: end of stream
            else:
                time.sleep(0.02)           # no writer yet (engine still initialising)
    finally:
        q.put(None)


def _run_geant4(task: Task, root: Path, features: dict, parent_pid: int,
                deadline: float | None, repo: Path) -> dict:
    g4 = dict(task.g4)
    binary = Path(g4["binary"])
    if not binary.is_absolute():
        binary = repo / binary
    if not binary.exists():
        raise FileNotFoundError(f"Geant4 binary not found: {binary} (build sim/ first)")
    tmp = root / "tmp" / f"{task.tag}_{task.name}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    fifo = tmp / "hits.csv.gz"
    os.mkfifo(fifo)
    log_path = root / "logs" / task.tag / f"{task.name}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    qc_dir = root / "hits_qc" / task.tag
    qc_file = qc_dir / f"hits_{task.name}.csv.gz"
    full_copy = task.keep_hits >= 1.0 and deadline is None
    sample = 0.0 < task.keep_hits < 1.0 and deadline is None

    cmd = [str(binary), "--scene", task.scene_path, "--out", str(fifo),
           "--nmuons", str(task.n_muons), "--seed", str(task.seed),
           "--cut-mm", str(g4["cut_mm"]), "--em-option", str(g4["em_option"]),
           "--physics", str(g4.get("physics", "FTFP_BERT"))]
    if g4.get("generator", "gaisser_plane") != "gaisser_plane":
        cmd += ["--generator", str(g4["generator"])]      # targeted: --nmuons = candidates drawn
    acc = WindowAccumulator(**features)
    stream = HitStream(acc, qc_path=qc_file if sample else None,
                       qc_fraction=task.keep_hits if sample else 0.0, seed=task.seed)
    raw_out = None
    if full_copy:
        qc_dir.mkdir(parents=True, exist_ok=True)
        raw_out = open(qc_file.with_name(qc_file.name + ".part"), "wb")
    t0 = time.time()
    fd = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
    log = open(log_path, "wb")
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT,
                            env=geant4_env(g4.get("env_script")), start_new_session=True)
    q: "queue.Queue[bytes | None]" = queue.Queue()
    pump = threading.Thread(target=_pump, args=(fd, proc, q), daemon=True)
    pump.start()
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    status = "ok"
    try:
        while True:
            try:
                data = q.get(timeout=0.5)
            except queue.Empty:
                data = b""
            if data is None:
                break
            if data:
                if raw_out is not None:
                    raw_out.write(data)
                stream.feed(dec.decompress(data))
            if _stopping(parent_pid):
                raise Interrupted()
            if deadline is not None and time.time() >= deadline:
                status = "probe"
                break
        if status == "ok":
            rc = proc.wait()
            if rc != 0:
                raise RuntimeError(f"vega4d_sim exited {rc}; see {log_path}")
            stream.feed(dec.flush())
            stream.close()
    except BaseException:
        _kill(proc)
        # nothing half-written stays behind
        for leftover in (qc_file, qc_file.with_name(qc_file.name + ".part")):
            if (sample or full_copy) and leftover.exists():
                if raw_out is not None:
                    raw_out.close()
                    raw_out = None
                leftover.unlink()
        raise
    finally:
        _kill(proc)
        pump.join(timeout=5)
        os.close(fd)
        log.close()
        if raw_out is not None:
            raw_out.close()

    wall = time.time() - t0
    if status == "probe":
        stream.flush_partial()
        shutil.rmtree(tmp, ignore_errors=True)
        return {"status": "probe", "task": task.name, "tag": task.tag,
                "events": stream.max_event_id + 1, "wall": wall, "rows": stream.rows}

    bad = geometry_warnings(log_path)
    if bad:
        raise RuntimeError(f"{task.name}: geometry warning in the Geant4 log ({bad[0].strip()!r}, "
                           f"{len(bad)} line(s)); see {log_path}")
    meta = json.loads((tmp / "hits.meta.json").read_text())
    drawn = int(meta.get("n_candidates", meta.get("n_primaries", -1)))
    if drawn != task.n_muons:
        raise RuntimeError(f"{task.name}: sidecar reports {drawn} primaries drawn, "
                           f"expected {task.n_muons}")
    s1, s2, qc = acc.finalize()
    record = window_record(meta, qc)
    record.update(scene_id=task.scene_id, window=task.window, tag=task.tag,
                  runner_wall_seconds=wall, hits_rows=stream.rows,
                  keep_hits=task.keep_hits, meta=meta)
    if full_copy or sample:
        if full_copy:
            os.replace(qc_file.with_name(qc_file.name + ".part"), qc_file)
        side = dict(meta, qc_fraction=float(task.keep_hits), window=task.window)
        (qc_dir / f"hits_{task.name}.meta.json").write_text(
            json.dumps(side, indent=2, sort_keys=True) + "\n")
    _write_features(root, task, s1, s2, record)
    shutil.rmtree(tmp, ignore_errors=True)
    return {"status": "ok", "task": task.name, "tag": task.tag, "block": task.block,
            "n_muons": task.n_muons, "wall": wall, "rate": task.n_muons / wall,
            "six_plane": record["n_six_plane"], "relative_speed": task.relative_speed}


# --------------------------------------------------------------------------- fast engine

def _run_fastsim(task: Task, root: Path, features: dict, parent_pid: int,
                 deadline: float | None, generator: dict) -> dict:
    from ..fastsim import engine

    t0 = time.time()
    scene = engine._load_scene_object(Path(task.scene_path))
    material_fn, ids = engine.resolve_material_fn(scene)
    kw = dict(e_range_gev=(float(generator.get("e_min_gev", 0.2)),
                           float(generator.get("e_max_gev", 500.0))),
              zen_max_deg=float(generator.get("zenith_max_deg", 70.0)))
    gen = str(generator.get("type", "gaisser_plane"))
    if gen.startswith("gaisser_targeted"):
        raise NotImplementedError("the fast engine has no targeted generator yet (contract §5); "
                                  "use engine: geant4")
    acc = WindowAccumulator(**features)
    qc_dir = root / "hits_qc" / task.tag
    keep = task.keep_hits if deadline is None else 0.0
    stream = HitStream(acc, qc_path=(qc_dir / f"hits_{task.name}.csv.gz") if keep > 0 else None,
                       qc_fraction=keep, seed=task.seed)
    n_batches = max(1, -(-task.n_muons // FASTSIM_BATCH))
    done = 0
    meta: dict[str, Any] = {}
    stats: dict[str, Any] = {}
    livetime = 0.0
    header_sent = False
    for b in range(n_batches):
        if _stopping(parent_pid):
            raise Interrupted()
        if deadline is not None and time.time() >= deadline:
            return {"status": "probe", "task": task.name, "tag": task.tag, "events": done,
                    "wall": time.time() - t0, "rows": stream.rows}
        n = min(FASTSIM_BATCH, task.n_muons - done)
        df, m = engine.simulate_window(material_fn, ids, task.scene_id, task.window, n,
                                       task.campaign_seed, gen,
                                       batch=None if n_batches == 1 else b, **kw)
        if done:
            df = df.copy()
            df["event_id"] += done
        # through the CSV text, exactly as the hits path sees it
        text = engine.hits_csv_bytes(df)
        if header_sent:
            text = text[text.index(b"\n") + 1:]
        header_sent = True
        stream.feed(text)
        for k, v in m["stats"].items():
            if isinstance(v, (int, float)):
                stats[k] = stats.get(k, 0) + v
        livetime += m["equivalent_livetime_days"]
        meta = m
        done += n
    stream.close()
    wall = time.time() - t0
    if n_batches == 1:
        meta = dict(meta, wall_seconds=wall)        # sidecar as the hits path writes it
    else:
        meta = dict(meta, n_primaries=task.n_muons, stats=stats, wall_seconds=wall,
                    equivalent_livetime_days=livetime, n_batches=n_batches)
    s1, s2, qc = acc.finalize()
    record = window_record(meta, qc)
    record.update(scene_id=task.scene_id, window=task.window, tag=task.tag,
                  runner_wall_seconds=wall, hits_rows=stream.rows, keep_hits=task.keep_hits,
                  meta=meta)
    if keep > 0:
        (qc_dir / f"hits_{task.name}.meta.json").write_text(
            json.dumps(dict(meta, qc_fraction=float(keep)), indent=2, sort_keys=True) + "\n")
    _write_features(root, task, s1, s2, record)
    return {"status": "ok", "task": task.name, "tag": task.tag, "block": task.block,
            "n_muons": task.n_muons, "wall": wall, "rate": task.n_muons / wall,
            "six_plane": record["n_six_plane"], "relative_speed": task.relative_speed}


def _worker(task: Task, root: str, features: dict, parent_pid: int,
            deadline: float | None, repo: str, generator: dict) -> dict:
    try:
        if task.engine == "geant4":
            return _run_geant4(task, Path(root), features, parent_pid, deadline, Path(repo))
        return _run_fastsim(task, Path(root), features, parent_pid, deadline, generator)
    except Interrupted:
        shutil.rmtree(Path(root) / "tmp" / f"{task.tag}_{task.name}", ignore_errors=True)
        return {"status": "interrupted", "task": task.name, "tag": task.tag}
    except Exception as exc:  # noqa: BLE001 - reported to the parent, which decides
        shutil.rmtree(Path(root) / "tmp" / f"{task.tag}_{task.name}", ignore_errors=True)
        return {"status": "failed", "task": task.name, "tag": task.tag,
                "error": f"{type(exc).__name__}: {exc}"}


# --------------------------------------------------------------------------- planning helpers

def disk_estimate(plan: Plan, tasks: list[Task]) -> dict[str, float]:
    """Bytes this run will add under the campaign root."""
    feats = len(tasks) * BYTES_PER_WINDOW_FEATURES
    hits = sum(t.n_muons * BYTES_PER_MUON_HITS * min(1.0, t.keep_hits) for t in tasks)
    logs = len(tasks) * BYTES_PER_WINDOW_LOG
    h5 = sum(len(b.scene_order) * b.windows for b in plan.blocks) * BYTES_PER_WINDOW_FEATURES
    # aggregates over within-state window prefixes add about log2(W)+1 windows per state
    h5 += sum(len(b.scene_order) * (int(np.log2(max(1, b.windows))) + 1)
              for b in plan.blocks) * BYTES_PER_WINDOW_FEATURES
    total = feats + hits + logs + h5
    return {"features": feats, "hits_qc": hits, "logs": logs, "datasets": h5, "total": total}


def check_disk(plan: Plan, tasks: list[Task]) -> tuple[bool, dict[str, float]]:
    est = disk_estimate(plan, tasks)
    plan.root.mkdir(parents=True, exist_ok=True)
    est["free"] = float(shutil.disk_usage(plan.root).free)
    est["required"] = 2.0 * est["total"]
    return est["free"] >= est["required"], est


def standard_muons(tasks: list[Task]) -> float:
    """Work in units of standard-speed muons (a slower physics option counts more)."""
    return float(sum(t.n_muons / t.relative_speed for t in tasks))


def _fmt_h(seconds: float) -> str:
    return f"{seconds / 3600.0:.1f} h" if seconds >= 5400 else f"{seconds / 60.0:.0f} min"


def _pool(jobs: int, stop):
    ctx = mp.get_context("spawn")
    return ProcessPoolExecutor(max_workers=jobs, mp_context=ctx, initializer=_init_worker,
                               initargs=(stop,))


def _install_stop(stop) -> None:
    def handler(signum, frame):
        if not stop.is_set():
            print("\n[campaign] stop requested: ending the running windows cleanly "
                  "(finished windows are kept)", flush=True)
        stop.set()
    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)


# --------------------------------------------------------------------------- probe

def probe(plan: Plan, jobs: int, seconds: float, repo: Path, resume: bool = True,
          out=None) -> dict:
    """Run the first ``jobs`` pending windows for ``seconds``, then stop them and
    report the throughput and the time the whole plan would take. Nothing is
    saved: the probed windows are not marked done."""
    out = out or sys.stdout
    tasks = pending_tasks(plan, resume)
    if not tasks:
        print("[probe] nothing pending", file=out)
        return {"rate_total": 0.0, "eta_seconds": 0.0, "jobs": []}
    # spread over the pending list, so the sample is a mix of the blocks to come
    # and not only the first block's scenes
    stride = max(1, len(tasks) // jobs)
    first = tasks[::stride][:jobs]
    ctx = mp.get_context("spawn")
    stop = ctx.Event()
    _install_stop(stop)
    deadline = time.time() + float(seconds)
    gen = plan.config.get("generator", {}) or {}
    print(f"[probe] {len(first)} window(s) in parallel for {seconds:.0f} s, taken evenly from "
          f"the {len(tasks)} pending windows (results are discarded)",
          file=out, flush=True)
    with _pool(len(first), stop) as ex:
        futs = [ex.submit(_worker, t, str(plan.root), plan.features, os.getpid(), deadline,
                          str(repo), gen) for t in first]
        results = [f.result() for f in futs]
    bad = [r for r in results if r["status"] not in ("probe", "ok")]
    rows = []
    for t, r in zip(first, results):
        if r["status"] == "probe":
            rate = r["events"] / r["wall"] * 1.0
        elif r["status"] == "ok":
            rate = r["rate"]
        else:
            rate = 0.0
        # standard-speed rate: a slower physics option counts for more work
        rows.append({"task": f"{t.block} {r['task']}", "status": r["status"],
                     "rate": rate / t.relative_speed, "raw_rate": rate,
                     "error": r.get("error")})
    total = sum(x["rate"] for x in rows)
    work = standard_muons(tasks)
    eta = work / total if total > 0 else float("inf")
    for x in rows:
        print(f"[probe]   {x['task']}: {x['rate']:,.0f} muons/s"
              + (f"  ({x['status']}: {x['error']})" if x["error"] else ""), file=out)
    print(f"[probe] total {total:,.0f} muons/s over {len(first)} jobs "
          f"(mean {total / max(1, len(first)):,.0f} per job)", file=out)
    print(f"[probe] pending: {len(tasks)} windows, {sum(t.n_muons for t in tasks):.3e} primaries "
          f"({work:.3e} at standard speed) -> ETA {_fmt_h(eta)}", file=out)
    by_block: dict[str, float] = {}
    for t in tasks:
        by_block[t.block] = by_block.get(t.block, 0.0) + t.n_muons / t.relative_speed
    acc = 0.0
    for name, w in by_block.items():
        acc += w
        print(f"[probe]   {name:28s} {_fmt_h(w / total) if total else 'inf':>8s}   "
              f"done after {_fmt_h(acc / total) if total else 'inf'}", file=out)
    shutil.rmtree(plan.root / "tmp", ignore_errors=True)
    return {"rate_total": total, "eta_seconds": eta, "jobs": rows, "failed": bad,
            "pending_windows": len(tasks), "pending_muons": float(sum(t.n_muons for t in tasks)),
            "by_block_seconds": {k: v / total for k, v in by_block.items()} if total else {}}


# --------------------------------------------------------------------------- run

def run(plan: Plan, jobs: int, repo: Path, resume: bool = True, max_tasks: int | None = None,
        out=None, assemble: bool = True) -> int:
    """Execute the plan. Returns 0 when every task is done, 130 after a stop,
    1 if a window failed (the run stops submitting and ends cleanly), 3 if the
    disk check refuses."""
    from .assemble import assemble_block, block_complete

    out = out or sys.stdout
    plan.root.mkdir(parents=True, exist_ok=True)
    (plan.root / "plan.json").write_text(plan.to_json() + "\n")
    shutil.rmtree(plan.root / "tmp", ignore_errors=True)
    tasks = pending_tasks(plan, resume)
    n_all = len(plan.tasks)
    print(f"[campaign] {plan.name}: {n_all} windows in the plan, {n_all - len(tasks)} done, "
          f"{len(tasks)} to run, {jobs} jobs", file=out, flush=True)
    ok, est = check_disk(plan, tasks)
    print(f"[campaign] disk: this run adds about {est['total'] / 1e9:.1f} GB "
          f"(features {est['features'] / 1e9:.1f}, hits kept {est['hits_qc'] / 1e9:.1f}, "
          f"datasets {est['datasets'] / 1e9:.1f}); free {est['free'] / 1e9:.1f} GB, "
          f"required 2x = {est['required'] / 1e9:.1f} GB", file=out, flush=True)
    if not ok:
        print("[campaign] REFUSED: less than twice the estimated size is free", file=out)
        return 3
    if max_tasks is not None:
        tasks = tasks[:max_tasks]

    ctx = mp.get_context("spawn")
    stop = ctx.Event()
    _install_stop(stop)
    gen = plan.config.get("generator", {}) or {}
    progress = open(plan.root / "progress.jsonl", "a")
    t_start = time.time()
    work_total = standard_muons(tasks)
    work_done = 0.0
    failed: list[dict] = []
    interrupted = False
    assembled: set[str] = set()

    def maybe_assemble() -> None:
        if not assemble:
            return
        for b in plan.blocks:
            if b.name not in assembled and block_complete(plan, b):
                paths = assemble_block(plan, b)
                assembled.add(b.name)
                print(f"[campaign] block {b.name} complete: {len(paths)} dataset file(s) -> "
                      f"{paths[0].parent if paths else ''}", file=out, flush=True)

    maybe_assemble()
    it = iter(tasks)
    running: dict = {}
    with _pool(jobs, stop) as ex:
        def submit_next() -> bool:
            if stop.is_set() or failed:
                return False
            t = next(it, None)
            if t is None:
                return False
            f = ex.submit(_worker, t, str(plan.root), plan.features, os.getpid(), None,
                          str(repo), gen)
            running[f] = t
            return True

        for _ in range(jobs):
            if not submit_next():
                break
        n_done = 0
        while running:
            done, _ = wait(list(running), timeout=1.0, return_when=FIRST_COMPLETED)
            for f in done:
                t = running.pop(f)
                r = f.result()
                r["time"] = time.time()
                progress.write(json.dumps(r, sort_keys=True) + "\n")
                progress.flush()
                if r["status"] == "ok":
                    n_done += 1
                    work_done += t.n_muons / t.relative_speed
                    elapsed = time.time() - t_start
                    rate = work_done / elapsed
                    eta = (work_total - work_done) / rate if rate > 0 else float("inf")
                    print(f"[campaign] {n_done}/{len(tasks)} {t.block} {t.name} "
                          f"{r['rate']:,.0f} muons/s, six-plane {r['six_plane'] / t.n_muons:.4f}; "
                          f"overall {rate:,.0f} muons/s, ETA {_fmt_h(eta)}",
                          file=out, flush=True)
                    maybe_assemble()
                elif r["status"] == "interrupted":
                    interrupted = True
                else:
                    failed.append(r)
                    print(f"[campaign] FAILED {t.block} {t.name}: {r.get('error')}",
                          file=out, flush=True)
                    stop.set()               # end the other windows cleanly
                submit_next()
    progress.close()
    shutil.rmtree(plan.root / "tmp", ignore_errors=True)
    left = len(pending_tasks(plan, True))
    if failed:
        print(f"[campaign] stopped after a failed window; {left} windows remain. "
              f"Fix the cause and rerun with --resume.", file=out)
        return 1
    if interrupted or stop.is_set():
        print(f"[campaign] stopped cleanly; {left} windows remain. Rerun with --resume.",
              file=out)
        return 130
    print(f"[campaign] run finished in {_fmt_h(time.time() - t_start)}; {left} windows remain",
          file=out)
    return 0
