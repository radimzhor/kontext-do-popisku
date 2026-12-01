#!/usr/bin/env python3
"""Vrstva 1: sber.

Stahne kazdy zapnuty zdroj ze sources.json a ulozi ho do collect/ tak, jak prisel.
Nic neinterpretuje a nic neprepisuje - kazdy beh zaklada novy soubor s datem,
takze se da kdykoli vratit k tomu, co zdroj tvrdil v konkretni den.

Pouziti:
    python3 <skill>/scripts/collect.py                 # vsechny zapnute zdroje
    python3 <skill>/scripts/collect.py heureka-cz-product
"""

from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path.cwd()  # spoustej ze slozky klienta
COLLECT_DIR = ROOT / "collect"

EXT = {
    "heureka_product_review": "xml",
    "heureka_eshop_review": "xml",
    "csv_product_review": "csv",
}


def fetch(url: str, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "kontext-do-feedu/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def collect_source(src: dict, stamp: str) -> Path | None:
    if not src.get("url"):
        print(f"  {src['id']}: preskoceno, chybi url")
        return None
    data = fetch(src["url"])
    ext = EXT.get(src["format"], "dat")
    out = COLLECT_DIR / f"{src['id']}-{stamp}.{ext}"
    out.write_bytes(data)
    print(f"  {src['id']}: {len(data)} B -> {out.relative_to(ROOT)}")
    return out


def main(argv: list[str]) -> int:
    cfg = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    wanted = set(argv[1:])
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    COLLECT_DIR.mkdir(exist_ok=True)

    todo = [s for s in cfg["sources"] if (s["id"] in wanted) or (not wanted and s.get("enabled"))]
    if not todo:
        print("Zadny zdroj k stazeni. Zapni ho v sources.json nebo uved jeho id.")
        return 1

    print(f"Sber {stamp}:")
    failed = 0
    for src in todo:
        try:
            collect_source(src, stamp)
        except Exception as exc:  # zdroj muze byt docasne mimo, ostatni tim nesmi spadnout
            failed += 1
            print(f"  {src['id']}: CHYBA {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
