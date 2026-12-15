#!/usr/bin/env python3
"""Logger for the two-paddle coincidence counter (prompt B (f)).

    python scripts/paddle_logger.py --source /dev/tty.usbserial-XXXX --out data_tabletop --interval 600
    some_reader | python scripts/paddle_logger.py --source - --out data_tabletop
    python scripts/paddle_logger.py --simulate 400 --out /tmp/demo --interval 5 --duration 30

Reads counter lines (``C n_a n_b n_coinc``, cumulative) and sensor lines
(``S pressure_hPa temp_C [rh]``), and appends one CSV row per interval to
``<out>/paddle_YYYY-MM-DD.csv`` (UTC day), flushed to disk row by row, so a
power cut loses at most the running interval. Format and conventions:
``vega4d.nuisance.counter``. Stop with Ctrl-C: the running interval is
written with the live time it actually had.

The serial device is opened as a plain file; set the baud rate beforehand
(macOS: ``stty -f /dev/tty.usbserial-XXXX 115200 raw``; Linux: ``stty -F``).
``--note "plate on"`` marks every row written by this run.
"""
from __future__ import annotations

import argparse
import math
import random
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from vega4d.nuisance.counter import IntervalAccumulator, append_row  # noqa: E402


def _simulated(rate_per_hour: float, tick_s: float, seed: int):
    """Fake device: Poisson coincidences at the given rate, singles 50x, a slow pressure wave."""
    rng = random.Random(seed)
    na = nb = nc = 0
    t0 = time.time()
    while True:
        time.sleep(tick_s)
        lam = rate_per_hour / 3600.0 * tick_s
        k = sum(1 for _ in range(int(lam * 10) + 20) if rng.random() < lam / (int(lam * 10) + 20))
        nc += k
        na += k + int(50 * lam + rng.random())
        nb += k + int(50 * lam + rng.random())
        yield f"C {na} {nb} {nc}"
        yield f"S {1010 + 3 * math.sin((time.time() - t0) / 600):.2f} {22.0 + rng.random() * 0.1:.2f} 45"


def _lines(source: str):
    fh = sys.stdin if source == "-" else open(source, "r", errors="replace")
    while True:
        line = fh.readline()
        if not line:
            if source == "-" or not Path(source).is_char_device():
                return
            time.sleep(0.05)
            continue
        yield line


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default=None, help="serial device, file, or - for stdin")
    ap.add_argument("--simulate", type=float, default=None, metavar="RATE_PER_HOUR")
    ap.add_argument("--out", required=True, help="directory for the daily CSV files")
    ap.add_argument("--interval", type=float, default=600.0, help="seconds per row (default 600)")
    ap.add_argument("--note", default="")
    ap.add_argument("--duration", type=float, default=None, help="stop after this many seconds")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    if (a.source is None) == (a.simulate is None):
        ap.error("give exactly one of --source and --simulate")
    acc = IntervalAccumulator(interval_s=a.interval, note=a.note)
    out = Path(a.out)
    stop = {"now": False}
    signal.signal(signal.SIGINT, lambda *_: stop.update(now=True))
    signal.signal(signal.SIGTERM, lambda *_: stop.update(now=True))

    def write(row):
        append_row(out / f"paddle_{row['t_start_utc'][:10]}.csv", row)
        rate = 3600.0 * row["n_coinc"] / row["live_s"] if row["live_s"] else float("nan")
        print(f"{row['t_start_utc']}  live {row['live_s']:.0f} s  coinc {row['n_coinc']}  "
              f"({rate:.1f}/h)  P {row['pressure_hpa']}  T {row['temperature_c']}", flush=True)

    src = _simulated(a.simulate, min(1.0, a.interval / 5), a.seed) if a.simulate else _lines(a.source)
    t_end = time.time() + a.duration if a.duration else None
    for line in src:
        now = datetime.now(timezone.utc)
        for row in acc.feed(line, now):
            write(row)
        if stop["now"] or (t_end and time.time() >= t_end):
            break
    last = acc.flush(datetime.now(timezone.utc))
    if last:
        write(last)
    if acc.garbage or acc.resets:
        print(f"ignored {acc.garbage} unreadable lines; {acc.resets} counter resets", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
