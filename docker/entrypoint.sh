#!/usr/bin/env bash
# =============================================================================
# Vega-4D container entrypoint.
#
# Modes:
#   sim <args...>
#       Argument passthrough to the Geant4 binary `vega4d_sim`
#       (CONTRACTS.md §10: --scene S.json --out hits.csv.gz --nmuons N --seed S
#        [--generator gaisser_plane]).
#
#   pipeline --scene SCENE.json --out OUTDIR --nmuons N --windows K --seed S
#            [--generator NAME] [--featurize]
#       Runs vega4d_sim once per window w=0..K-1 with seed S+w, writing
#       contract-named files hits_{scene_id}_w{www}.csv.gz (+ .meta.json
#       sidecars, written by the engine). With --featurize, then runs
#       vega4d-featurize --scenes dirname(SCENE) --hits OUTDIR --out OUTDIR/datasets.
#
#   single SCENE_S3 OUT_S3 NMUONS WINDOW SEED
#       One S3-backed window: download scene, simulate, upload hits + meta.
#       This is the AWS Batch job-definition parameter form (Ref::scene ...).
#
#   batch
#       S3-backed array-job worker. Reads the task manifest at
#       $VEGA4D_TASKS_S3 and executes the task selected by
#       $AWS_BATCH_JOB_ARRAY_INDEX (fallback $VEGA4D_TASK_INDEX, default 0)
#       plus $VEGA4D_TASK_OFFSET (for campaigns chunked over multiple array
#       jobs). See aws/submit_campaign.py.
#
#   test [pytest args...]
#       Runs the repository pytest suite baked into the image (/app/tests).
#
#   shell [cmd...]
#       Debug shell inside the fully configured environment.
#
#   help
#       This text.
#
# Env: VEGA4D_S3UTIL overrides the S3 helper path (tests substitute a fake).
# =============================================================================
set -euo pipefail
# Make `set -e` apply inside $(...) too (bash >= 4.4; the image has 5.x).
shopt -s inherit_errexit 2>/dev/null || true

log() { printf '[vega4d] %s\n' "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

S3UTIL="${VEGA4D_S3UTIL:-/usr/local/bin/vega4d-s3util}"

usage() {
    cat <<'EOF'
Vega-4D container entrypoint. Modes:

  sim <args...>                          passthrough to vega4d_sim
  pipeline --scene S.json --out DIR --nmuons N --windows K --seed S
           [--generator NAME] [--featurize]
                                         K Geant4 windows (seed S+w) + optional featurize
  single SCENE_S3 OUT_S3 NMUONS WINDOW SEED
                                         one S3-backed window (AWS Batch parameters form)
  batch                                  S3 array-job worker (env: VEGA4D_TASKS_S3,
                                         AWS_BATCH_JOB_ARRAY_INDEX, VEGA4D_TASK_OFFSET)
  test [pytest args...]                  run the bundled pytest suite
  shell [cmd...]                         debug shell
  help                                   this text

Examples:
  docker run --rm -v "$PWD/data:/work/data" vega4d:latest \
    pipeline --scene data/scenes/traj_0001_t05.json --out data/hits \
    --nmuons 20000 --windows 4 --seed 42 --featurize
EOF
}

# --- Geant4 environment: PATH/LD_LIBRARY_PATH + all G4*DATA dataset vars -----
if [[ -f /opt/geant4/bin/geant4.sh ]]; then
    set +u  # geant4.sh may reference unset variables
    # shellcheck disable=SC1091
    source /opt/geant4/bin/geant4.sh
    set -u
else
    log "WARNING: /opt/geant4/bin/geant4.sh not found — G4*DATA variables are not set"
fi

require_uint() {  # require_uint NAME VALUE
    [[ "$2" =~ ^[0-9]+$ ]] || die "$1 must be a non-negative integer (got '$2')"
}

# run_window SCENE_FILE OUT_DIR SCENE_ID WINDOW NMUONS SEED [GENERATOR]
# Prints ONLY the produced hits path on stdout; everything else (our logs and
# the engine's own stdout banner/progress lines) goes to stderr. Callers
# capture stdout with $(...), so the engine must never write to it.
# Fails (non-zero) unless the window is complete: hits present and a valid
# gzip stream, sidecar present with n_primaries equal to the request. This is
# what stops a crashed engine from uploading a truncated window.
run_window() {
    local scene_file="$1" out_dir="$2" scene_id="$3" window="$4" nmuons="$5" seed="$6" generator="${7:-}"
    local wtag hits meta
    wtag="$(printf 'w%03d' "$window")"
    hits="${out_dir}/hits_${scene_id}_${wtag}.csv.gz"
    local -a cmd=(vega4d_sim --scene "$scene_file" --out "$hits" --nmuons "$nmuons" --seed "$seed")
    if [[ -n "$generator" ]]; then
        cmd+=(--generator "$generator")
    fi
    log "running: ${cmd[*]}"
    # The engine chatters on stdout, but this function's stdout is reserved for
    # the produced path (callers capture it with $(...)): send the engine to
    # stderr and fail loudly on a non-zero exit (errexit alone does not stop a
    # command substitution). Stale outputs are removed first so a crashed
    # engine can never leave a previous window's files behind.
    rm -f "$hits" "${hits%.csv.gz}.meta.json"
    "${cmd[@]}" 1>&2 || die "vega4d_sim failed (rc=$?) for ${scene_id} ${wtag}"
    [[ -f "$hits" ]] || die "engine did not produce ${hits}"
    gzip -t "$hits" 2>/dev/null || die "hits file ${hits} is not a complete gzip stream"
    meta="${hits%.csv.gz}.meta.json"
    # The sidecar is written last by the engine, so it is the completion marker
    # (CONTRACTS.md §6): without it the hits file may be truncated.
    [[ -f "$meta" ]] || die "engine did not produce the sidecar ${meta}"
    python3 - "$meta" "$nmuons" "$seed" <<'PYEOF' 1>&2 || die "sidecar ${meta} failed validation"
import json, sys
m = json.load(open(sys.argv[1]))
n_req, seed_req = int(sys.argv[2]), int(sys.argv[3])
n = int(m.get("n_primaries", -1))
if n != n_req:
    raise SystemExit(f"n_primaries {n} != requested {n_req} (truncated or wrong window)")
if int(m.get("seed", -1)) != seed_req:
    raise SystemExit(f"seed {m.get('seed')} != requested {seed_req}")
if "equivalent_livetime_days" not in m:
    raise SystemExit("equivalent_livetime_days missing")
PYEOF
    printf '%s\n' "$hits"
}

mode_pipeline() {
    local scene="" out="" nmuons=2000 windows=1 seed=1234 generator="" featurize=0
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --scene)     scene="${2:?--scene needs a value}"; shift 2 ;;
            --out)       out="${2:?--out needs a value}"; shift 2 ;;
            --nmuons)    nmuons="${2:?--nmuons needs a value}"; shift 2 ;;
            --windows)   windows="${2:?--windows needs a value}"; shift 2 ;;
            --seed)      seed="${2:?--seed needs a value}"; shift 2 ;;
            --generator) generator="${2:?--generator needs a value}"; shift 2 ;;
            --featurize) featurize=1; shift ;;
            *)           die "pipeline: unknown argument '$1' (see 'help')" ;;
        esac
    done
    [[ -n "$scene" ]] || die "pipeline: --scene is required"
    [[ -n "$out"   ]] || die "pipeline: --out is required"
    [[ -f "$scene" ]] || die "pipeline: scene file not found: $scene"
    require_uint --nmuons "$nmuons"
    require_uint --windows "$windows"
    require_uint --seed "$seed"
    (( windows >= 1 )) || die "pipeline: --windows must be >= 1"

    mkdir -p "$out"
    local scene_id w
    scene_id="$(basename "$scene")"
    scene_id="${scene_id%.json}"

    for (( w = 0; w < windows; w++ )); do
        run_window "$scene" "$out" "$scene_id" "$w" "$nmuons" "$(( seed + w ))" "$generator" > /dev/null
    done
    log "wrote ${windows} window(s) for scene '${scene_id}' to ${out}"

    if (( featurize )); then
        local scenes_dir
        scenes_dir="$(dirname "$scene")"
        log "featurizing: vega4d-featurize --scenes ${scenes_dir} --hits ${out} --out ${out}/datasets"
        vega4d-featurize --scenes "$scenes_dir" --hits "$out" --out "${out}/datasets"
    fi
}

# run_s3_task SCENE_S3 OUT_S3 NMUONS WINDOW SEED [SCENE_ID]
run_s3_task() {
    local scene_s3="$1" out_s3="$2" nmuons="$3" window="$4" seed="$5" scene_id="${6:-}"
    require_uint NMUONS "$nmuons"
    require_uint WINDOW "$window"
    require_uint SEED "$seed"
    if [[ -z "$scene_id" ]]; then
        scene_id="$(basename "$scene_s3")"
        scene_id="${scene_id%.json}"
    fi
    local wd scene_file hits meta wtag
    wd="$(mktemp -d)"
    scene_file="${wd}/${scene_id}.json"
    log "fetching scene ${scene_s3}"
    "$S3UTIL" get "$scene_s3" "$scene_file"

    hits="$(run_window "$scene_file" "$wd" "$scene_id" "$window" "$nmuons" "$seed")"
    meta="${hits%.csv.gz}.meta.json"
    wtag="$(printf 'w%03d' "$window")"
    out_s3="${out_s3%/}"

    log "uploading $(basename "$hits") -> ${out_s3}/"
    "$S3UTIL" put "$hits" "${out_s3}/hits_${scene_id}_${wtag}.csv.gz"
    "$S3UTIL" put "$meta" "${out_s3}/hits_${scene_id}_${wtag}.meta.json"
    rm -rf "$wd"
    log "task done: scene=${scene_id} window=${window}"
}

mode_batch() {
    : "${VEGA4D_TASKS_S3:?batch mode requires VEGA4D_TASKS_S3 (s3://.../tasks-*.json)}"
    local index wd task_line
    index=$(( ${AWS_BATCH_JOB_ARRAY_INDEX:-${VEGA4D_TASK_INDEX:-0}} + ${VEGA4D_TASK_OFFSET:-0} ))
    wd="$(mktemp -d)"
    log "fetching task manifest ${VEGA4D_TASKS_S3} (task index ${index})"
    "$S3UTIL" get "$VEGA4D_TASKS_S3" "${wd}/tasks.json"

    task_line="$(python3 - "${wd}/tasks.json" "$index" <<'PYEOF'
import json
import sys

with open(sys.argv[1]) as fh:
    tasks = json.load(fh)["tasks"]
i = int(sys.argv[2])
if not 0 <= i < len(tasks):
    raise SystemExit(f"task index {i} out of range (0..{len(tasks) - 1})")
t = tasks[i]
print("\t".join(str(t[k]) for k in ("scene_id", "scene_s3", "out_s3", "window", "seed", "nmuons")))
PYEOF
)"
    local scene_id scene_s3 out_s3 window seed nmuons
    IFS=$'\t' read -r scene_id scene_s3 out_s3 window seed nmuons <<< "$task_line"
    log "batch task ${index}: scene=${scene_id} window=${window} seed=${seed} nmuons=${nmuons}"
    run_s3_task "$scene_s3" "$out_s3" "$nmuons" "$window" "$seed" "$scene_id"
    rm -rf "$wd"
}

MODE="${1:-help}"
shift || true

case "$MODE" in
    sim)
        exec vega4d_sim "$@"
        ;;
    pipeline)
        mode_pipeline "$@"
        ;;
    single)
        [[ $# -ge 5 ]] || die "single needs: SCENE_S3 OUT_S3 NMUONS WINDOW SEED"
        run_s3_task "$1" "$2" "$3" "$4" "$5"
        ;;
    batch)
        mode_batch "$@"
        ;;
    test)
        cd /app
        exec python3 -m pytest -q "$@"
        ;;
    shell)
        exec bash "$@"
        ;;
    help|--help|-h)
        usage
        ;;
    *)
        usage
        die "unknown mode '$MODE'"
        ;;
esac
