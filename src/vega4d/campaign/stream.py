"""Featurize a hits file while it is being written.

The Geant4 application writes ``hits.csv.gz`` strictly in event order, every
row of an event together. :class:`HitStream` takes the decompressed text in
arbitrary pieces, cuts it into blocks that end on an event boundary, and
feeds each block to a :class:`~vega4d.features.voxelize.WindowAccumulator`.
The result is bit-identical to reading the whole file and calling
``featurize_window`` (same events, same order, same float64 sums).

It can also keep a QC sample of the hits: every row of a deterministic
fraction of the events (chosen by a hash of the event id and the window
seed), written as the original text lines, so the sample is itself a valid
hits file of complete events.
"""

from __future__ import annotations

import gzip
import io
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

from ..features.voxelize import WindowAccumulator, _hash_uniform

__all__ = ["HitStream", "featurize_gz_stream", "qc_event_mask"]


def qc_event_mask(event_id: np.ndarray, seed: int, fraction: float) -> np.ndarray:
    """Which events belong to the QC sample (deterministic, order-free)."""
    if fraction >= 1.0:
        return np.ones(len(event_id), dtype=bool)
    if fraction <= 0.0:
        return np.zeros(len(event_id), dtype=bool)
    u = _hash_uniform(event_id, np.full(len(event_id), int(seed) & 0xFFFFFFFF), 0)
    return u < float(fraction)


class HitStream:
    def __init__(self, acc: WindowAccumulator, qc_path: Path | None = None,
                 qc_fraction: float = 0.0, seed: int = 0, block_bytes: int = 32 << 20) -> None:
        self.acc = acc
        self.block_bytes = int(block_bytes)
        self.qc_fraction = float(qc_fraction) if qc_path is not None else 0.0
        self.seed = int(seed)
        self._buf = bytearray()
        self._header: bytes | None = None
        self._qc = None
        self._qc_raw = None
        if self.qc_fraction > 0.0:
            qc_path = Path(qc_path)
            qc_path.parent.mkdir(parents=True, exist_ok=True)
            self._qc_raw = open(qc_path, "wb")
            # mtime=0 and no filename: reproducible bytes
            self._qc = gzip.GzipFile(fileobj=self._qc_raw, mode="wb", mtime=0, filename="")
        self.rows = 0
        self.qc_rows = 0
        self.max_event_id = -1

    # -- input ---------------------------------------------------------------
    def feed(self, text: bytes) -> None:
        self._buf += text
        if self._header is None:
            nl = self._buf.find(b"\n")
            if nl < 0:
                return
            self._header = bytes(self._buf[: nl + 1])
            del self._buf[: nl + 1]
            if self._qc is not None:
                self._qc.write(self._header)
        if len(self._buf) >= self.block_bytes:
            self._flush(final=False)

    def flush_partial(self) -> None:
        """Parse what has arrived so far (complete events only). Used by the
        throughput probe, which stops a window long before a block fills."""
        if self._header is not None:
            self._flush(final=False)

    def close(self) -> None:
        if self._header is None and self._buf:
            raise ValueError("hits stream ended inside the header line")
        self._flush(final=True)
        if self._qc is not None:
            self._qc.close()
            self._qc_raw.close()
            self._qc = self._qc_raw = None

    # -- blocks --------------------------------------------------------------
    def _flush(self, final: bool) -> None:
        if not self._buf:
            return
        end = len(self._buf) if final else self._buf.rfind(b"\n") + 1
        if end <= 0:
            return
        block = bytes(self._buf[:end])
        if final and not block.endswith(b"\n"):
            raise ValueError("hits stream ended in the middle of a row (truncated file?)")
        df = pd.read_csv(io.BytesIO(self._header + block))
        ev = df["event_id"].to_numpy()
        if len(ev) and (np.diff(ev) < 0).any():
            raise ValueError("hits are not in event order; cannot featurize as a stream")
        n_keep = len(df)
        if not final and len(ev):
            n_carry = int(len(ev) - np.searchsorted(ev, ev[-1], side="left"))
            n_keep = len(df) - n_carry
            # byte offset of the first carried row: n_carry newlines from the end
            cut = len(block)
            for _ in range(n_carry):
                cut = block.rfind(b"\n", 0, cut - 1) + 1
            block = block[:cut]
            df = df.iloc[:n_keep]
            ev = ev[:n_keep]
        del self._buf[: len(block)]
        if n_keep == 0:
            if not final:
                # one event larger than a block: wait for more data
                self.block_bytes *= 2
            return
        self.acc.add(df)
        self.rows += n_keep
        self.max_event_id = int(ev[-1])
        if self._qc is not None:
            mask = qc_event_mask(ev, self.seed, self.qc_fraction)
            if mask.any():
                lines = block.split(b"\n")
                idx = np.flatnonzero(mask)
                self._qc.write(b"\n".join(lines[i] for i in idx) + b"\n")
                self.qc_rows += int(len(idx))


def featurize_gz_stream(chunks, acc: WindowAccumulator, **kw) -> HitStream:
    """Feed an iterable of COMPRESSED gzip chunks through a HitStream."""
    stream = HitStream(acc, **kw)
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    for chunk in chunks:
        if chunk:
            stream.feed(dec.decompress(chunk))
    stream.feed(dec.flush())
    stream.close()
    return stream
