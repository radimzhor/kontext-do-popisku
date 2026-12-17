#!/usr/bin/env python3
"""Vrstva 6: sleti zdroju na produkt a export tabulky pro kanal.

Vrstvy 1 az 5 zpracuji KAZDY ZDROJ ZVLAST. Recenze koncí jako atributy na
produkt (data/attributes.json), segmentova tvrzeni z clanku jako tvrzeni na
SEGMENT (claims/*.json). Tahle vrstva je slije dohromady, protoze feed nezajima,
odkud veta prisla - zajima ho, co u produktu stoji.

Bez teto vrstvy vznikaji dve nezavisle sady pravidel, ktere si ve feedu perou o
tytez pozice: Q&A z recenzi i Q&A z clanku mirí na pozici 1 a kdo bezi pozdeji,
prepise toho druheho. Tady se ten spor rozhodne jednou a nad daty, ne ve feedu.

CO TAHLE VRSTVA DELA

1. Rozpusti segmentova tvrzeni na produkty. Selektor v claims/*.json je
   deklarativni (pole, regex, contains), takze stejny zapis jde prelozit do MQL
   pro Mergado i vyhodnotit lokalne. Oboji musi dat stejny pocet produktu - to je
   kontrola, kterou skript vypisuje.
2. Priradi pozice. Poradi zdroju urcuje SOURCE_PRIORITY: recenze od zakaznika je
   konkretnejsi nez tvrzeni platne pro cely segment, takze bere prvni pozice.
3. Overi limity kanalu podle channels.json. Neplatne hodnoty do importniho rezu
   nejdou, ale v pracovni tabulce zustavaji s poznamkou, aby bylo videt, co
   dopsat.
4. Vyexportuje dve tabulky. Pracovni je zdroj pravdy pro cloveka, importni je
   strojovy rez pro feedovy nastroj.

PROC DVE TABULKY A NE JEDNA

Importni rez smi obsahovat VYHRADNE sloupce, jejichz nazev je cesta k elementu.
Mergado pri importu s politikou "all" zalozi element pro kazdy neznamy sloupec,
takze pomocny sloupec typu "zdroj" by ve feedu vyrobil element, ktery nikam
nevede a nikdo si ho nevsimne. Dohledatelnost proto zustava v pracovni tabulce.

ZAPIS POZICE

Hlavicka sloupce je cela cesta k elementu vcetne pozice:

    g:question_and_answer { @@POSITION = 2 } | g:answer

Pozice patri na opakovany KONTEJNER, ne na jeho deti. Import takovou hlavicku
prijme a blok na pozici 2 zalozi i tehdy, kdyz pozice 1 jeste neexistuje - to je
rozdil proti pravidlu Hromadne prepisovani podle hodnot, kde pozice N vyzaduje
existujici N-1 a zalezi na poradi pravidel. Jedna tabulka a jedno importni
pravidlo proto nahradi cele hnizdo pravidel na jednotlive pozice a segmenty.

Pouziti:
    python3 <skill>/scripts/merge.py --channel google
    python3 <skill>/scripts/merge.py --channel google --feed collect/feed-google.xml

Bez --feed si skript stahne produktovy feed z adresy v channels.json
(klic product_feed_url) a ulozi ho do collect/.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path.cwd()  # spoustej ze slozky klienta
DATA_DIR = ROOT / "data"
COLLECT_DIR = ROOT / "collect"
CLAIMS_DIR = ROOT / "claims"
PUBLISH_DIR = DATA_DIR / "publish"
CHANNELS = ROOT / "channels.json"
ATTRIBUTES = DATA_DIR / "attributes.json"

# Poradi zdroju pri prideleni pozic. Nizsi cislo bere drivejsi pozici.
# Recenze je konkretnejsi dokladem (rekl to kupujici o tomhle produktu) nez
# tvrzeni z clanku, ktere plati pro cely segment.
SOURCE_PRIORITY = {"recenze": 0, "blog": 1}

GOOGLE_NS = "{http://base.google.com/ns/1.0}"


# --------------------------------------------------------------------------
# produktovy index
# --------------------------------------------------------------------------

def load_products(feed_path: Path) -> list[dict]:
    """Precte produktovy feed a vrati plochy seznam produktu.

    Zajimaji nas jen parovaci klice a pole, nad kterymi se vyhodnocuji
    selektory. Zbytek feedu se ignoruje, aby se index vesel do pameti i u
    velkych katalogu.
    """
    root = ET.parse(feed_path).getroot()
    products = []
    for item in root.iter("item"):
        def text(tag: str) -> str:
            el = item.find(GOOGLE_NS + tag)
            return (el.text or "").strip() if el is not None and el.text else ""

        ptypes = [(el.text or "").strip() for el in item.findall(GOOGLE_NS + "product_type")]
        products.append({
            "item_id": text("id"),
            "gtin": text("gtin"),
            "url": text("link"),
            "title": text("title"),
            "product_type": " ;; ".join(ptypes),
        })
    return products


def index_products(products: list[dict]) -> dict[str, dict[str, list[dict]]]:
    idx: dict[str, dict[str, list[dict]]] = {"item_id": {}, "gtin": {}, "url": {}}
    for p in products:
        for key_type in idx:
            value = p[key_type]
            if value:
                idx[key_type].setdefault(value, []).append(p)
    return idx


# --------------------------------------------------------------------------
# selektory segmentu
# --------------------------------------------------------------------------

def _cond(product: dict, cond: dict) -> bool:
    value = product.get(cond["field"], "")
    if "regex" in cond:
        return re.search(cond["regex"], value, re.IGNORECASE) is not None
    if "contains" in cond:
        return cond["contains"] in value
    raise ValueError(f"neznama podminka: {cond}")


def _group_matches(product: dict, group: dict) -> bool:
    """Skupina plati, kdyz sedi aspon jedna z match, vsechny require a zadna z exclude."""
    match = group.get("match") or []
    if match and not any(_cond(product, c) for c in match):
        return False
    if not all(_cond(product, c) for c in group.get("require") or []):
        return False
    if any(_cond(product, c) for c in group.get("exclude") or []):
        return False
    return True


def selector_matches(product: dict, selector: dict) -> bool:
    if _group_matches(product, selector):
        return True
    return any(_group_matches(product, g) for g in selector.get("or_groups") or [])


# --------------------------------------------------------------------------
# sber tvrzeni
# --------------------------------------------------------------------------

def new_slot() -> dict:
    return {"qa": [], "highlights": [], "description_supplement": None,
            "rating": None, "sources": set()}


def collect_reviews(acc: dict, idx: dict, channel: dict) -> int:
    """Atributy z vrstvy 5 (recenze) priradi produktum podle jejich klice."""
    if not ATTRIBUTES.exists():
        print(f"  poznamka: {ATTRIBUTES.relative_to(ROOT)} neexistuje, recenze se preskoci")
        return 0

    rows = json.loads(ATTRIBUTES.read_text(encoding="utf-8"))
    matched = 0
    unmatched: list[str] = []
    for row in rows:
        key, key_type = row.get("product_key"), row.get("product_key_type")
        candidates = idx.get(key_type, {}).get(key, [])
        if not candidates:
            unmatched.append(f"{key_type}:{key}")
            continue
        matched += 1
        for product in candidates:
            slot = acc.setdefault(product["item_id"], new_slot())
            slot["sources"].add("recenze")
            for pair in row.get("qa") or []:
                slot["qa"].append({
                    "question": pair["question"], "answer": pair["answer"],
                    "source": "recenze", "evidence": ";".join(pair.get("evidence") or []),
                })
            for hl in row.get("highlights") or []:
                text = hl["text"] if isinstance(hl, dict) else hl
                evidence = ";".join(hl.get("evidence") or []) if isinstance(hl, dict) else ""
                slot["highlights"].append({"text": text, "source": "recenze", "evidence": evidence})
            if row.get("rating_value"):
                slot["rating"] = (row["rating_value"], row.get("rating_count"))

    if unmatched:
        print(f"  pozor: {len(unmatched)} klicu z recenzi nema protejsek ve feedu")
    return matched


def collect_claims(acc: dict, products: list[dict]) -> dict[str, int]:
    """Segmentova tvrzeni rozpusti na jednotlive produkty."""
    counts: dict[str, int] = {}
    for path in sorted(CLAIMS_DIR.glob("*.json")) if CLAIMS_DIR.exists() else []:
        doc = json.loads(path.read_text(encoding="utf-8"))
        source_id = doc.get("source_id", path.stem)
        label = "blog" if "blog" in source_id else source_id
        for segment in doc["segments"]:
            hits = [p for p in products if selector_matches(p, segment["selector"])]
            counts[segment["name"]] = len(hits)
            for product in hits:
                slot = acc.setdefault(product["item_id"], new_slot())
                slot["sources"].add(label)
                evidence = f"{source_id}#{segment['id']}"
                for pair in segment.get("qa") or []:
                    slot["qa"].append({
                        "question": pair["question"], "answer": pair["answer"],
                        "source": label, "evidence": evidence,
                    })
                for text in segment.get("highlights") or []:
                    slot["highlights"].append({"text": text, "source": label, "evidence": evidence})
                if segment.get("description_supplement"):
                    slot["description_supplement"] = {
                        "text": segment["description_supplement"],
                        "source": label, "evidence": evidence,
                    }
    return counts


# --------------------------------------------------------------------------
# pozice a validace kanalu
# --------------------------------------------------------------------------

def order_and_validate(acc: dict, channel: dict) -> dict:
    """Priradi poradi podle zdroje a oddeli hodnoty, ktere kanal neprijme."""
    qa_target = channel["targets"]["qa"]
    hl_target = channel["targets"]["highlights"]
    stats = Counter()

    for slot in acc.values():
        for bucket in ("qa", "highlights"):
            slot[bucket].sort(key=lambda x: SOURCE_PRIORITY.get(x["source"], 99))

        valid_qa = []
        for pair in slot["qa"][: qa_target["max_pairs"]]:
            if len(pair["question"]) > qa_target["max_question_chars"] or \
               len(pair["answer"]) > qa_target["max_answer_chars"]:
                stats["qa_prilis_dlouhe"] += 1
                continue
            valid_qa.append(pair)
        total = sum(len(p["question"]) + len(p["answer"]) for p in valid_qa)
        while valid_qa and total > qa_target["max_total_chars"]:
            removed = valid_qa.pop()
            total -= len(removed["question"]) + len(removed["answer"])
            stats["qa_nad_limit_produktu"] += 1
        slot["qa_valid"] = valid_qa

        valid_hl = [h for h in slot["highlights"][: hl_target["max_values"]]
                    if 1 <= len(h["text"]) <= hl_target["max_chars"]]
        # Google odmitne cely atribut, kdyz je hodnota jen jedna. Radsi zadny
        # highlight nez neplatny - v pracovni tabulce zustane s poznamkou.
        if len(valid_hl) < hl_target["min_values"]:
            stats["highlight_pod_minimem"] += len(valid_hl)
            valid_hl = []
        slot["highlights_valid"] = valid_hl

        notes = []
        if slot["highlights"] and not slot["highlights_valid"]:
            notes.append(f"highlight vyrazen, kanal chce minimalne {hl_target['min_values']}")
        if not slot["qa_valid"]:
            notes.append("zadne platne Q&A")
        slot["validace"] = "; ".join(notes) if notes else "ok"

    return dict(stats)


# --------------------------------------------------------------------------
# export
# --------------------------------------------------------------------------

def qa_paths(channel: dict, position: int) -> tuple[str, str]:
    t = channel["targets"]["qa"]
    prefix = f"{t['container_element']} {{ @@POSITION = {position} }}"
    return f"{prefix} | {t['question_child']}", f"{prefix} | {t['answer_child']}"


def highlight_path(channel: dict, position: int) -> str:
    return f"{channel['targets']['highlights']['element']} {{ @@POSITION = {position} }}"


def write_import_csv(path: Path, acc: dict, channel: dict, key_element: str) -> tuple[int, int]:
    qa_max = max((len(s["qa_valid"]) for s in acc.values()), default=0)
    hl_max = max((len(s["highlights_valid"]) for s in acc.values()), default=0)

    columns = [key_element]
    for i in range(1, qa_max + 1):
        columns.extend(qa_paths(channel, i))
    for i in range(1, hl_max + 1):
        columns.append(highlight_path(channel, i))

    written = 0
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for item_id in sorted(acc):
            slot = acc[item_id]
            row = {key_element: item_id}
            for i, pair in enumerate(slot["qa_valid"], 1):
                q_path, a_path = qa_paths(channel, i)
                row[q_path] = pair["question"]
                row[a_path] = pair["answer"]
            for i, hl in enumerate(slot["highlights_valid"], 1):
                row[highlight_path(channel, i)] = hl["text"]
            if len(row) > 1:
                writer.writerow(row)
                written += 1
    return len(columns), written


GENERATED_COLUMN = re.compile(r"^(qa\d+_(otazka|odpoved|zdroj|doklad)|highlight\d+(_zdroj)?)$")
HUMAN_COLUMN = re.compile(r"^(qa\d+_(otazka|odpoved)|highlight\d+|doplnek_popisu)$")


def fingerprint(slot: dict) -> str:
    """Otisk textu, ktere clovek schvaluje. Doklady a hodnoceni v nem nejsou,
    ty se mohou zmenit, aniz by se zmenilo, co pujde do feedu."""
    supplement = slot["description_supplement"]
    texts = [
        [[p["question"], p["answer"]] for p in slot["qa"]],
        [h["text"] for h in slot["highlights"]],
        supplement["text"] if supplement else None,
    ]
    return hashlib.sha256(json.dumps(texts, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def load_previous(path: Path, channel_name: str) -> tuple[list[str], dict[str, dict]]:
    """Pracovni tabulka z minula i s tim, co do ni dopsal clovek. Tabulky ze
    starsi verze nemaji sloupec otisk, dopocita se z merged.json."""
    if not path.exists():
        return [], {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = {r["item_id"]: r for r in reader if r.get("item_id")}
        fields = list(reader.fieldnames or [])
    merged_path = DATA_DIR / "merged.json"
    if "otisk" not in fields and merged_path.exists():
        merged = json.loads(merged_path.read_text(encoding="utf-8"))
        if merged.get("channel") == channel_name:
            for item_id, slot in merged["products"].items():
                if item_id in rows:
                    rows[item_id]["otisk"] = fingerprint(slot)
    return fields, rows


def write_working_csv(path: Path, acc: dict, by_id: dict, channel_name: str) -> tuple[int, int]:
    old_fields, old_rows = load_previous(path, channel_name)
    qa_max = max((len(s["qa"]) for s in acc.values()), default=0)
    hl_max = max((len(s["highlights"]) for s in acc.values()), default=0)

    columns = ["item_id", "gtin", "url", "title", "zdroje"]
    for i in range(1, qa_max + 1):
        columns += [f"qa{i}_otazka", f"qa{i}_odpoved", f"qa{i}_zdroj", f"qa{i}_doklad"]
    for i in range(1, hl_max + 1):
        columns += [f"highlight{i}", f"highlight{i}_zdroj"]
    columns += ["doplnek_popisu", "doplnek_popisu_zdroj", "rating_value", "rating_count", "validace", "otisk"]
    # sloupce, ktere pridal clovek nebo approve.py (schvaleno, komentar...)
    extra = [f for f in old_fields if f and f not in columns and not GENERATED_COLUMN.match(f)]
    columns += extra

    changed = [i for i in old_rows if i in acc and old_rows[i].get("otisk") != fingerprint(acc[i])]
    gone = [i for i in old_rows if i not in acc]
    if changed or gone:
        stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
        backup = path.with_name(f"{path.stem}-zaloha-{stamp}.csv")
        shutil.copy2(path, backup)
        print(f"\nzmenene produkty, schvaleni je potreba zopakovat: {len(changed)}")
        for item_id in changed[:10]:
            print(f"  {item_id}")
        print(f"produkty, ktere z tabulky vypadly: {len(gone)}")
        print(f"puvodni tabulka vcetne schvaleni: {backup.relative_to(ROOT)}")

    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for item_id in sorted(acc):
            slot, product = acc[item_id], by_id[item_id]
            row = {
                "item_id": item_id, "gtin": product["gtin"], "url": product["url"],
                "title": product["title"], "zdroje": "+".join(sorted(slot["sources"])),
                "validace": slot["validace"], "otisk": fingerprint(slot),
            }
            for i, pair in enumerate(slot["qa"], 1):
                row[f"qa{i}_otazka"] = pair["question"]
                row[f"qa{i}_odpoved"] = pair["answer"]
                row[f"qa{i}_zdroj"] = pair["source"]
                row[f"qa{i}_doklad"] = pair["evidence"]
            for i, hl in enumerate(slot["highlights"], 1):
                row[f"highlight{i}"] = hl["text"]
                row[f"highlight{i}_zdroj"] = hl["source"]
            if slot["description_supplement"]:
                row["doplnek_popisu"] = slot["description_supplement"]["text"]
                row["doplnek_popisu_zdroj"] = slot["description_supplement"]["source"]
            if slot["rating"]:
                row["rating_value"], row["rating_count"] = slot["rating"]
            old = old_rows.get(item_id)
            if old and old.get("otisk") == row["otisk"]:
                # text je stejny jako pri kontrole: plati rozhodnuti cloveka,
                # tedy schvaleni, opravy textu i smazane bunky
                for col in columns:
                    if col in old and (col in extra or HUMAN_COLUMN.match(col)):
                        row[col] = old[col]
            writer.writerow(row)
    return len(columns), len(acc)


# --------------------------------------------------------------------------

def resolve_feed(channel: dict, given: str | None) -> Path:
    if given:
        return Path(given) if Path(given).is_absolute() else ROOT / given
    url = channel.get("product_feed_url")
    if not url:
        sys.exit("chybi --feed a channels.json nema product_feed_url")
    COLLECT_DIR.mkdir(exist_ok=True)
    target = COLLECT_DIR / f"feed-{channel.get('slug', 'produkty')}.xml"
    print(f"stahuji produktovy feed do {target.relative_to(ROOT)}")
    urllib.request.urlretrieve(url, target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Vrstva 6: sleti zdroju a export tabulky")
    parser.add_argument("--channel", default="google")
    parser.add_argument("--feed", default=None, help="cesta k produktovemu feedu (jinak se stahne)")
    parser.add_argument("--key", default="item_id", choices=["item_id", "gtin", "url"],
                        help="cim se tabulka paruje na produkty (vychozi item_id, ma ho kazdy produkt)")
    args = parser.parse_args()

    channels = json.loads(CHANNELS.read_text(encoding="utf-8"))
    if args.channel not in channels:
        sys.exit(f"kanal {args.channel} v channels.json neni")
    channel = channels[args.channel]
    key_element = channel["match_elements"][args.key]

    feed_path = resolve_feed(channel, args.feed)
    products = load_products(feed_path)
    idx = index_products(products)
    by_id = {p["item_id"]: p for p in products}
    print(f"feed: {len(products)} produktu, klic {key_element} ma {len(idx[args.key])} unikatnich hodnot")
    if len(idx[args.key]) < len(products):
        print(f"  pozor: {len(products) - len(idx[args.key])} produktu nema hodnotu klice nebo ji sdili")

    acc: dict[str, dict] = {}
    matched_reviews = collect_reviews(acc, idx, channel)
    claim_counts = collect_claims(acc, products)

    print(f"recenze: {matched_reviews} produktu")
    for name, count in claim_counts.items():
        print(f"  segment {name}: {count} produktu")
    print(f"  segmenty celkem: {sum(claim_counts.values())}")

    both = [s for s in acc.values() if len(s["sources"]) > 1]
    print(f"produktu v tabulce: {len(acc)}, z toho z vice zdroju: {len(both)}")

    stats = order_and_validate(acc, channel)
    for key, value in stats.items():
        print(f"  validace, {key}: {value}")

    PUBLISH_DIR.mkdir(parents=True, exist_ok=True)
    import_path = PUBLISH_DIR / f"{args.channel}-import.csv"
    working_path = PUBLISH_DIR / f"{args.channel}-pracovni.csv"
    cols_i, rows_i = write_import_csv(import_path, acc, channel, key_element)
    cols_w, rows_w = write_working_csv(working_path, acc, by_id, args.channel)

    merged_path = DATA_DIR / "merged.json"
    merged_path.write_text(json.dumps({
        "schema_version": 1,
        "channel": args.channel,
        "key_element": key_element,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_priority": SOURCE_PRIORITY,
        "products": {
            item_id: {
                "sources": sorted(slot["sources"]),
                "qa": slot["qa"], "highlights": slot["highlights"],
                "description_supplement": slot["description_supplement"],
                "rating": slot["rating"], "validace": slot["validace"],
            } for item_id, slot in sorted(acc.items())
        },
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n{import_path.relative_to(ROOT)}   {cols_i} sloupcu, {rows_i} radku")
    print(f"{working_path.relative_to(ROOT)} {cols_w} sloupcu, {rows_w} radku")
    print(f"{merged_path.relative_to(ROOT)}          slouceny stav na produkt")


if __name__ == "__main__":
    main()
