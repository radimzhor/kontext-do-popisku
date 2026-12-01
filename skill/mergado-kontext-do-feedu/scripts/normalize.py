#!/usr/bin/env python3
"""Vrstva 2: normalizace.

Prevede posbirane soubory na jednotny zaznam recenze bez ohledu na to, odkud prisel.
Kazdy zdroj ma svuj adapter, spolecny vystup je data/reviews.jsonl.

Dve veci, na kterych stoji zbytek retezce:

1. record_id je stabilni pres behy, takze opakovany beh recenze neduplikuje.
   POZOR: klicem NENI samotne review_id. Heureka tutez recenzi (stejne rating_id)
   vystavuje u vice produktu - u variant tehoz zbozi. Kdyby se dedupovalo podle
   review_id, prirazeni k ostatnim produktum by se ztratilo. Identitou zaznamu je
   proto dvojice recenze a produkt, zatimco review_id dal drzi vazbu na zdroj.
2. product_key je pater. Bez nej nejde recenzi priradit produktu, takze zaznam
   sice ulozime, ale oznacime ho product_key_type = "none" a agregace ho vynecha.
   Nikdy se nezahazuje potichu - at je videt, kolik dat se takhle ztraci.

Pouziti:
    python3 <skill>/scripts/normalize.py               # vsechny soubory v collect/
    python3 <skill>/scripts/normalize.py collect/heureka-cz-product-2026-09-16.xml
"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
from collections import Counter
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path.cwd()  # spoustej ze slozky klienta
DATA_DIR = ROOT / "data"
REVIEWS = DATA_DIR / "reviews.jsonl"

SCHEMA_VERSION = 1


def clean(value) -> str:
    return " ".join((value or "").split())


def split_lines(value) -> list[str]:
    """Heureka posila pros/cons jako vice radku v jednom uzlu."""
    return [clean(x) for x in (value or "").split("\n") if clean(x)]


def to_float(value):
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def iso_from_unix(value):
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None


def pick_product_key(gtin, url, item_id):
    """Poradi je zamerne: GTIN je globalni, URL je lokalni, ID je interni."""
    if gtin and re.fullmatch(r"\d{8,14}", gtin.strip()):
        return gtin.strip(), "gtin"
    if url and url.strip().startswith("http"):
        return url.strip(), "url"
    if item_id and item_id.strip():
        return item_id.strip(), "item_id"
    return None, "none"


def base_record(source_id, platform, scope, language):
    return {
        "schema_version": SCHEMA_VERSION,
        "source_id": source_id,
        "platform": platform,
        "scope": scope,
        "language": language,
        "normalized_at": datetime.now(timezone.utc).isoformat(),
    }


# --- adaptery -------------------------------------------------------------


def adapt_heureka_product_review(raw: bytes, src: dict, lang: str) -> list[dict]:
    """Heureka: jeden <product> blok nese jednu <review>. Vice recenzi tehoz
    produktu prijde jako vice bloku se stejnym EANem."""
    out = []
    root = ET.fromstring(raw)
    for product in root.findall("product"):
        name = clean(product.findtext("product_name"))
        url = clean(product.findtext("url"))
        ean = clean(product.findtext("ean"))
        order_id = clean(product.findtext("order_id"))
        key, key_type = pick_product_key(ean, url, None)

        for review in product.findall("reviews/review"):
            rid = clean(review.findtext("rating_id"))
            rec = base_record(src["id"], src["platform"], "product", lang)
            rec.update(
                {
                    "review_id": f"{src['platform']}:{rid}" if rid else None,
                    "product_key": key,
                    "product_key_type": key_type,
                    "product_name": name or None,
                    "product_url": url or None,
                    "created_at": iso_from_unix(review.findtext("unix_timestamp")),
                    "rating": to_float(review.findtext("rating")),
                    "rating_scale": 5,
                    "recommends": clean(review.findtext("recommends")) == "1",
                    "verified": None,  # Heureka v tomhle exportu neposila
                    "order_id": order_id or None,
                    "text_summary": clean(review.findtext("summary")) or None,
                    "text_pros": split_lines(review.findtext("pros")),
                    "text_cons": split_lines(review.findtext("cons")),
                }
            )
            out.append(rec)
    return out


def adapt_csv_product_review(raw: bytes, src: dict, lang: str) -> list[dict]:
    """Obecna tabulka recenzi (CSV, UTF-8, oddelovac carka nebo strednik).

    Pro recenze odjinud nez z Heureky: export z e-shopu, tabulka po migraci,
    rucne posbirane dotazy. Povinne sloupce: review_id a aspon jeden klic
    produktu (gtin, url, item_id). Volitelne: product_name, created_at,
    rating (0-5), recommends (1/0), summary, pros, cons. Vice vyroku v pros
    a cons oddelte novym radkem nebo svislitkem |.
    """
    text = raw.decode("utf-8-sig")
    dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;")
    out = []
    for row in csv.DictReader(io.StringIO(text), dialect=dialect):
        row = {(k or "").strip().lower(): (v or "") for k, v in row.items()}
        key, key_type = pick_product_key(row.get("gtin", ""), row.get("url", ""), row.get("item_id", ""))
        rec = base_record(src["id"], src["platform"], "product", lang)
        rec.update(
            {
                "review_id": f"{src['platform']}:{clean(row.get('review_id'))}",
                "product_key": key,
                "product_key_type": key_type,
                "product_name": clean(row.get("product_name")) or None,
                "product_url": clean(row.get("url")) or None,
                "created_at": clean(row.get("created_at")) or None,
                "rating": to_float(row.get("rating")),
                "rating_scale": 5,
                "recommends": (clean(row.get("recommends")) == "1") if row.get("recommends") else None,
                "verified": None,
                "text_summary": clean(row.get("summary")) or None,
                "text_pros": [clean(x) for x in re.split(r"[\n|]", row.get("pros", "")) if clean(x)],
                "text_cons": [clean(x) for x in re.split(r"[\n|]", row.get("cons", "")) if clean(x)],
            }
        )
        out.append(rec)
    return out


def adapt_heureka_eshop_review(raw: bytes, src: dict, lang: str) -> list[dict]:
    """Recenze obchodu, ne produktu. product_key zamerne zustava prazdny -
    tyhle recenze se neagreguji na produkt, ale na cely eshop.
    Kostra, neoverena na realnych datech."""
    out = []
    root = ET.fromstring(raw)
    for review in root.iter("review"):
        rid = clean(review.findtext("rating_id") or review.findtext("id"))
        rec = base_record(src["id"], src["platform"], "eshop", lang)
        rec.update(
            {
                "review_id": f"{src['platform']}:eshop:{rid}" if rid else None,
                "product_key": None,
                "product_key_type": "none",
                "created_at": iso_from_unix(review.findtext("unix_timestamp")),
                "rating": to_float(review.findtext("total_rating") or review.findtext("rating")),
                "rating_scale": 5,
                "recommends": clean(review.findtext("recommends")) == "1",
                "text_summary": clean(review.findtext("summary")) or None,
                "text_pros": split_lines(review.findtext("pros")),
                "text_cons": split_lines(review.findtext("cons")),
            }
        )
        out.append(rec)
    return out


ADAPTERS = {
    "heureka_product_review": adapt_heureka_product_review,
    "heureka_eshop_review": adapt_heureka_eshop_review,
    "csv_product_review": adapt_csv_product_review,
}


# --- slucovani ------------------------------------------------------------


def load_existing() -> dict:
    if not REVIEWS.exists():
        return {}
    store = {}
    for line in REVIEWS.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            store[rec["record_id"]] = rec
    return store


def make_record_id(rec: dict) -> str:
    """Identitou zaznamu je dvojice recenze a produkt, ne recenze sama.
    Tataz recenze u dvou variant zbozi jsou dva zaznamy."""
    return f"{rec['review_id']}@{rec.get('product_key') or '-'}"


def main(argv: list[str]) -> int:
    cfg = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    lang = cfg["eshop"].get("default_language", "cs")
    by_id = {s["id"]: s for s in cfg["sources"]}

    files = [Path(p) for p in argv[1:]] or sorted(p for p in (ROOT / "collect").glob("*.*") if p.suffix in {".xml", ".csv", ".json"})
    if not files:
        print("V collect/ nic neni. Spust nejdriv collect.py, nebo soubory vloz do collect/ rucne.")
        return 1

    store = load_existing()
    before = len(store)
    unkeyed = 0
    seen_files = 0

    for path in files:
        src_id = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", path.stem)
        src = by_id.get(src_id)
        if not src:
            print(f"  {path.name}: preskoceno, zdroj '{src_id}' neni v sources.json")
            continue
        adapter = ADAPTERS.get(src["format"])
        if not adapter:
            print(f"  {path.name}: preskoceno, nezname format '{src['format']}'")
            continue

        records = adapter(path.read_bytes(), src, lang)
        seen_files += 1
        kept = 0
        for rec in records:
            if not rec.get("review_id"):
                continue  # bez stabilniho id nejde deduplikovat
            if rec["product_key_type"] == "none" and rec["scope"] == "product":
                unkeyed += 1
            rec["record_id"] = make_record_id(rec)
            store[rec["record_id"]] = rec  # novejsi beh prepise starsi verzi
            kept += 1
        print(f"  {path.name}: {kept} zaznamu")

    DATA_DIR.mkdir(exist_ok=True)
    with REVIEWS.open("w", encoding="utf-8") as fh:
        for rec in sorted(store.values(), key=lambda r: (r.get("created_at") or "", r["record_id"])):
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    shared = sum(1 for c in Counter(r["review_id"] for r in store.values()).values() if c > 1)
    print(
        f"\nSouboru zpracovano: {seen_files}\n"
        f"Zaznamu v uloziste: {len(store)} (pribylo {len(store) - before})\n"
        f"Unikatnich recenzi: {len({r['review_id'] for r in store.values()})}"
        f" (z toho {shared} sdilenych mezi vice produkty)\n"
        f"Bez product_key: {unkeyed} - tyhle agregace vynecha"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
