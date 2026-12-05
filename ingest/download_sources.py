"""Download the two source files and record their provenance.

Usage:  python ingest/download_sources.py [--raw ../data/raw]

For each source: download in resumable byte-range pieces, join them, check the byte count against
Content-Length, check every ZIP member's CRC, compute SHA-256, and append one row per source version to
governance/source_register.csv. A file is only registered once its contents are proven intact: the right
size is not enough (a power cut once left zeroed blocks inside a full-size file, see ISS-009).
A file that is already present with the expected size is not downloaded again.
Needs only the Python standard library and curl (built into Windows 10+, macOS and Linux).
"""
import argparse
import csv
import hashlib
import shutil
import subprocess
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

USER_AGENT = "open-payments-governance/0.1 (portfolio data-governance project)"

# Pinned versions. A newer publication is a NEW source version: change it here, on purpose.
SOURCES = [
    {
        "source_id": "open_payments_dictionary_2026_01",
        "publisher": "CMS Open Payments",
        "description": "Methodology and data dictionary document, January 2026 (defines every column)",
        "url": "https://www.cms.gov/files/document/open-payments-methodology-data-dictionary-document-january-2026.pdf",
        "published": "2026-01",
        "licence": "US federal government document, public domain",
    },
    {
        "source_id": "open_payments_py2025",
        "publisher": "CMS Open Payments",
        "description": "Program Year 2025 full data set: general, research and ownership payments + readme",
        "url": "https://download.cms.gov/openpayments/PGYR2025_P06302026_06032026.zip",
        "published": "2026-06-30",
        "licence": "US federal government data, public domain (published under the Sunshine Act)",
    },
    {
        "source_id": "nppes_2026_11",
        "publisher": "CMS NPPES",
        "description": "NPI registry, full replacement monthly file, November 2026, V2 layout",
        "url": "https://download.cms.gov/nppes/NPPES_Data_Dissemination_November_2026_V2.zip",
        "published": "2026-11",
        "licence": "US federal government data, FOIA-disclosable NPPES data",
    },
]

REGISTER = Path(__file__).resolve().parent.parent / "governance" / "source_register.csv"
FIELDS = ["source_id", "publisher", "description", "url", "published", "licence",
          "file_name", "bytes", "sha256", "downloaded_at_utc"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def remote_size(url: str) -> int:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(r.headers.get("Content-Length", 0))


def fetch_segment(url: str, seg: Path, first: int, last: int, max_tries: int = 500) -> None:
    """Download bytes first..last (inclusive) into `seg`, resuming after any drop.

    Each curl attempt asks only for the bytes still missing (-r first+have..last) and writes them to
    `<seg>.tmp`, which is then appended to `seg`. The loop keeps going until the segment has exactly
    the expected length."""
    want = last - first + 1
    chunk = seg.with_suffix(seg.suffix + ".tmp")
    for attempt in range(1, max_tries + 1):
        if chunk.exists():                                         # bytes left by an interrupted run: keep them
            with open(seg, "ab") as out, open(chunk, "rb") as f:
                shutil.copyfileobj(f, out, 8 << 20)
            chunk.unlink()
        have = seg.stat().st_size if seg.exists() else 0
        if have == want:
            return
        if have > want:                                            # should never happen: start this piece again
            seg.unlink()
            have = 0
        subprocess.run(                                            # this attempt's bytes go to `chunk`, appended below
                       ["curl", "-s", "-L", "--fail", "-A", USER_AGENT, "--connect-timeout", "30",
                        "--speed-limit", "1024", "--speed-time", "120",   # stalled for 2 min = reconnect
                        "-r", f"{first + have}-{last}", "-o", str(chunk), url], check=False)
        got = chunk.stat().st_size if chunk.exists() else 0
        if got:
            with open(seg, "ab") as out, open(chunk, "rb") as f:
                shutil.copyfileobj(f, out, 8 << 20)
        chunk.unlink(missing_ok=True)
        if not got:
            time.sleep(min(60, 5 * attempt))
    raise IOError(f"{seg.name}: still incomplete after {max_tries} tries")


def download(url: str, target: Path, expected: int, parts: int = 3) -> None:
    """Resumable, segmented download.

    The line here is slow (~170 KB/s) and CMS caps each connection well below that, so the file is
    fetched as `parts` byte ranges in parallel. Each range is its own .partN file and resumes on its
    own, so a dropped connection or a restarted script loses seconds, not hours."""
    if not expected:                                               # size unknown: one plain request
        subprocess.run(["curl", "-s", "-L", "--fail", "-A", USER_AGENT, "--retry", "20",
                        "--retry-all-errors", "-o", str(target), url], check=True)
        return
    size = -(-expected // parts)                                   # ceiling division
    ranges = [(i * size, min(expected, (i + 1) * size) - 1) for i in range(parts)]
    segs = [target.with_suffix(target.suffix + f".part{i}") for i in range(parts)]
    with ThreadPoolExecutor(parts) as pool:
        jobs = [pool.submit(fetch_segment, url, s, a, b) for s, (a, b) in zip(segs, ranges)]
        while not all(j.done() for j in jobs):
            time.sleep(60)
            got = sum(p.stat().st_size for s in segs for p in (s, s.with_suffix(s.suffix + ".tmp")) if p.exists())
            print(f"  {target.name}: {got / 2**20:,.0f} / {expected / 2**20:,.0f} MB", flush=True)
        for j in jobs:
            j.result()                                             # re-raise any segment failure
    tmp = target.with_suffix(target.suffix + ".part")
    with open(tmp, "wb") as out:                                   # join the pieces in order
        for s in segs:
            with open(s, "rb") as f:
                shutil.copyfileobj(f, out, 8 << 20)
    if tmp.stat().st_size != expected:
        raise IOError(f"{target.name}: joined {tmp.stat().st_size:,} bytes, expected {expected:,}")
    tmp.replace(target)
    for s in segs:
        s.unlink()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=str(Path(__file__).resolve().parents[2] / "data" / "raw"))
    raw = Path(ap.parse_args().raw)
    raw.mkdir(parents=True, exist_ok=True)
    REGISTER.parent.mkdir(parents=True, exist_ok=True)
    new_register = not REGISTER.exists()

    for s in SOURCES:
        name = s["url"].rsplit("/", 1)[1]
        target = raw / name
        expected = remote_size(s["url"])
        if target.exists() and (not expected or target.stat().st_size == expected):
            print(f"{name}: already present, {expected:,} bytes")
        else:
            print(f"{name}: downloading {expected / 2**20:,.0f} MB")
            download(s["url"], target, expected)
        if name.lower().endswith(".zip"):                          # size proves nothing about the bytes
            with zipfile.ZipFile(target) as z:
                bad = z.testzip()                                  # decompresses every member, checks its CRC
            if bad:
                raise SystemExit(f"{name}: member {bad} fails its CRC check; file not registered")
            print(f"{name}: CRC of every member OK")
        row ={**s, "file_name": name, "bytes": target.stat().st_size, "sha256": sha256(target),
               "downloaded_at_utc": datetime.fromtimestamp(target.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")}
        print(f"{name}: sha256 {row['sha256']}")
        if not new_register:                                       # one row per source VERSION, not per run
            with open(REGISTER, newline="", encoding="utf-8") as f:
                if any(r["source_id"] == s["source_id"] and r["sha256"] == row["sha256"] for r in csv.DictReader(f)):
                    continue
        with open(REGISTER, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if new_register:
                w.writeheader()
                new_register = False
            w.writerow(row)


if __name__ == "__main__":
    main()
