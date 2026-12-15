#!/usr/bin/env bash
# Fetch the Geant4 physics datasets listed in docker/g4datasets.txt into
# docker/g4data/ (host side, resumable, MD5-verified). The Docker build COPYs
# them in instead of downloading from CERN inside the build, which proved slow
# and flaky. Safe to re-run: verified files are skipped, partial files resume.
#
#   bash scripts/fetch_g4data.sh            # ~2.5 GB total
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LIST="${ROOT}/docker/g4datasets.txt"
DEST="${ROOT}/docker/g4data"
mkdir -p "$DEST"

# The redirect target first (one hop less), then the canonical alias.
HOSTS=(https://geant4-data.web.cern.ch/datasets https://cern.ch/geant4-data/datasets)

md5_of() {  # portable (macOS has md5, Linux md5sum): stream through python
  python3 - "$1" <<'PY'
import hashlib, sys
h = hashlib.md5()
with open(sys.argv[1], "rb") as fh:
    for chunk in iter(lambda: fh.read(1 << 20), b""):
        h.update(chunk)
print(h.hexdigest())
PY
}

ok_count=0
while read -r file md5; do
  [[ -z "$file" || "$file" == \#* ]] && continue
  out="${DEST}/${file}"
  if [[ -f "$out" ]] && [[ "$(md5_of "$out")" == "$md5" ]]; then
    echo "ok       $file (verified)"; ok_count=$((ok_count + 1)); continue
  fi
  echo "fetching $file"
  got=0
  for attempt in $(seq 1 30); do
    for base in "${HOSTS[@]}"; do
      # -C - resumes a partial file; -f fails on HTTP errors; each loop
      # iteration re-resumes, so a dropped connection costs nothing.
      if curl -fL -sS -C - --connect-timeout 30 --speed-time 60 --speed-limit 1024 \
           -o "$out" "${base}/${file}"; then
        if [[ "$(md5_of "$out")" == "$md5" ]]; then got=1; break; fi
        echo "  checksum mismatch after download, retrying from scratch"; rm -f "$out"
      fi
    done
    [[ "$got" == 1 ]] && break
    echo "  attempt $attempt failed, retrying in 10 s"; sleep 10
  done
  [[ "$got" == 1 ]] || { echo "ERROR: could not fetch $file" >&2; exit 1; }
  echo "ok       $file ($(du -h "$out" | cut -f1))"; ok_count=$((ok_count + 1))
done < "$LIST"

echo "all $ok_count datasets present and verified in $DEST"
du -sh "$DEST"
