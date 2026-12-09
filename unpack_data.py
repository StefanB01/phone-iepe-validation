"""Check and unpack the data archives of the release into original/buletin_testare/date.

  python unpack_data.py [folder with the archives]     (default: this folder)

Each data_*.tar.xz holds buletin_testare/date/<run>/... ; SHA256SUMS.txt gives the checksums.
The run folders stay where the lab code wrote them (original/buletin_testare/date), with their recorded
names and content. The English code reads them from there.
"""
import hashlib, sys, tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "original"
SRC = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT
sums = {}
if (SRC / "SHA256SUMS.txt").exists():
    for line in (SRC / "SHA256SUMS.txt").read_text().split("\n"):
        if line.strip():
            h, name = line.split()
            sums[name.lstrip("*")] = h
archives = sorted(SRC.glob("data_*.tar.xz"))
if not archives:
    sys.exit(f"No data_*.tar.xz in {SRC}. Download them from the release page of the repository.")
for a in archives:
    if a.name in sums:
        h = hashlib.sha256()
        with open(a, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        if h.hexdigest() != sums[a.name]:
            sys.exit(f"{a.name}: checksum does not match SHA256SUMS.txt (download it again)")
    with tarfile.open(a, "r:xz") as t:
        for m in t.getmembers():                      # only plain files and folders under buletin_testare/date
            p = Path(m.name)
            if p.is_absolute() or ".." in p.parts or p.parts[:2] != ("buletin_testare", "date") or not (m.isfile() or m.isdir()):
                sys.exit(f"{a.name}: unexpected member {m.name}")
        try:
            t.extractall(DEST, filter="data")
        except TypeError:                             # Python < 3.10.12 / 3.11.4
            t.extractall(DEST)
    print(f"{a.name}: unpacked{' (checksum ok)' if a.name in sums else ''}")
runs = [p for p in (DEST / "buletin_testare" / "date").iterdir() if p.is_dir()]
print(f"{len(runs)} run folders in original/buletin_testare/date (expected 210)")
