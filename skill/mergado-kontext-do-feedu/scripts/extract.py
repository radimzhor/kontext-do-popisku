#!/usr/bin/env python3
"""Vrstva 4: extrakce kontextu.

Z profilu produktu vytahne strukturovana FAKTA, ne vety do feedu:
use_cases, strengths, weaknesses, audience, caveats.
Teprve vrstva 5 z nich sklada text pro konkretni pole konkretniho kanalu.

Tenhle skript zamerne NEVOLA zadny model. Umi dve veci:

    prepare  - pripravi davku k predlozeni libovolnemu jazykovemu modelu
    ingest   - prijme odpoved, overi ji proti profilum a ulozi fakta

Diky tomu je vrstva nezavisla na tom, cim se extrakce provede (Claude, jiny model,
clovek). Vymena nastroje znamena jiny zpusob vyplneni odpovedi, ne zmenu pipeline.

Dve pojistky, ktere validace vynucuje:

1. Kazdy fakt musi mit evidence[] s review_id, ktere u toho produktu skutecne
   existuje. Fakt bez dokladu se zahodi. To je obrana proti vymyslu.
2. Model nedostane zadna cisla a zadne nedodava. Rating, pocty i confidence
   dopocita tenhle skript z profilu.

Pouziti:
    python3 <skill>/scripts/extract.py prepare
    python3 <skill>/scripts/extract.py ingest responses/extract-001.json
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path.cwd()  # spoustej ze slozky klienta
DATA_DIR = ROOT / "data"
PROFILES = DATA_DIR / "profiles.json"
EXTRACT_DIR = DATA_DIR / "extract"
FACTS = DATA_DIR / "facts.json"

SCHEMA_VERSION = 1
BATCH_SIZE = 25
FACT_KINDS = ["use_cases", "strengths", "weaknesses", "audience", "caveats"]

INSTRUCTIONS = {
    "ukol": (
        "Z vyroku zakazniku u kazdeho produktu vytahni fakta o produktu. "
        "Nepis vety do feedu, nepis marketingovy text, necituj recenze."
    ),
    "pole": {
        "use_cases": "K cemu produkt lide realne pouzivaji. Situace, ne vlastnost.",
        "strengths": "Co na produktu funguje. Vlastnost, ne chvala.",
        "weaknesses": "Co na produktu nefunguje nebo omezuje.",
        "audience": "Pro koho se hodi, pokud to z vyroku plyne.",
        "caveats": "Na co si dat pozor pri pouziti.",
    },
    "pravidla": [
        "Kazdy fakt musi mit evidence[] se seznamem review_id, ze kterych plyne. "
        "Fakt bez dokladu bude pri validaci zahozen.",
        "Neuvadej zadna cisla, hodnoceni ani pocty recenzi. Doplni se automaticky.",
        "Kdyz z vyroku nic pouzitelneho neplyne, vrat u produktu prazdna pole. "
        "Prazdny vystup je lepsi nez domysleny.",
        "Piso cesky, strucne, v malych pismenech krome vlastnich jmen. "
        "Formulace jako popis situace, napr. 'vybarvovani a kresleni drobnych modelu'.",
        "Neopakuj tentyz fakt ve vice polich.",
    ],
    "format_odpovedi": {
        "products": [
            {
                "product_key": "<klic z davky>",
                "use_cases": [{"text": "<fakt>", "evidence": ["<review_id>"]}],
                "strengths": [],
                "weaknesses": [],
                "audience": [],
                "caveats": [],
            }
        ]
    },
}


def load_profiles() -> list[dict]:
    if not PROFILES.exists():
        raise SystemExit("data/profiles.json neexistuje. Spust nejdriv src/aggregate.py.")
    return json.loads(PROFILES.read_text(encoding="utf-8"))


def profile_to_task(profile: dict) -> dict:
    """Do davky jde jen to, co model potrebuje k praci.
    Zadne hodnoceni, zadne pocty - aby je nemohl pouzit v textu."""
    statements = []
    for kind, items in (("pro", profile["positives"]),
                        ("proti", profile["negatives"]),
                        ("shrnuti", profile["summaries"])):
        for item in items:
            statements.append({"typ": kind, "text": item["text"], "review_id": item["review_id"]})
    return {
        "product_key": profile["product_key"],
        "product_name": (profile["product_names"] or [None])[0],
        "statements": statements,
    }


def cmd_prepare() -> int:
    profiles = [p for p in load_profiles() if p["has_text"]]
    if not profiles:
        print("Zadny profil s textem, neni co extrahovat.")
        return 1

    EXTRACT_DIR.mkdir(parents=True, exist_ok=True)
    for old in EXTRACT_DIR.glob("request-*.json"):
        old.unlink()

    batches = [profiles[i:i + BATCH_SIZE] for i in range(0, len(profiles), BATCH_SIZE)]
    for n, batch in enumerate(batches, 1):
        path = EXTRACT_DIR / f"request-{n:03d}.json"
        path.write_text(
            json.dumps(
                {"instructions": INSTRUCTIONS, "products": [profile_to_task(p) for p in batch]},
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        print(f"  {path.relative_to(ROOT)}: {len(batch)} produktu")

    print(
        f"\nPripraveno {len(batches)} davek pro {len(profiles)} produktu.\n"
        f"Predloz je modelu a odpovedi uloz jako responses/extract-NNN.json,\n"
        f"pak spust: python3 <skill>/scripts/extract.py ingest responses/extract-*.json"
    )
    return 0


SHARED_IDS: set[str] = set()


def confidence(evidence: list[str]) -> str:
    """Silu dokladu urcuje skript, ne model. Recenze sdilena s jinym produktem
    neni o tomhle produktu, takze se do sily dokladu nepocita."""
    own = [rid for rid in evidence if rid not in SHARED_IDS]
    if len(own) >= 2:
        return "high"
    if len(own) == 1:
        return "medium"
    return "low"


def collect_entries(target: Path, paths: list[str]) -> tuple[dict[str, dict], int]:
    """Odpovedi k jednotlivym produktum, doplnene o to, co uz je ulozene.

    Davky se tak daji nacitat postupne: produkt z nove odpovedi nahradi svuj
    starsi zaznam, ostatni produkty zustanou. Ulozene zaznamy projdou stejnou
    kontrolou jako nove, takze ztrati doklady, ktere uz v datech nejsou.
    Pro cisty start staci ulozeny soubor smazat."""
    entries: dict[str, dict] = {}
    if target.exists():
        entries = {r["product_key"]: r for r in json.loads(target.read_text(encoding="utf-8"))}
    saved = set(entries)
    for raw_path in paths:
        payload = json.loads(Path(raw_path).read_text(encoding="utf-8"))
        for entry in payload.get("products", []):
            entries[entry.get("product_key")] = entry
            saved.discard(entry.get("product_key"))
    return entries, len(saved)


def cmd_ingest(paths: list[str]) -> int:
    global SHARED_IDS
    profiles = {p["product_key"]: p for p in load_profiles()}

    seen: dict[str, int] = {}
    for p in profiles.values():
        for rid in p["evidence"]:
            seen[rid] = seen.get(rid, 0) + 1
    SHARED_IDS = {rid for rid, c in seen.items() if c > 1}

    facts, dropped = [], []
    entries, kept_before = collect_entries(FACTS, paths)
    for entry in entries.values():
        key = entry.get("product_key")
        profile = profiles.get(key)
        if not profile:
            dropped.append((key, "neznamy product_key"))
            continue
        valid_ids = set(profile["evidence"])

        record = {
            "schema_version": SCHEMA_VERSION,
            "product_key": key,
            "product_key_type": profile["product_key_type"],
            "product_name": (profile["product_names"] or [None])[0],
            # cisla se berou z profilu, model je nedodava
            "review_count": profile["review_count"],
            "rating_avg": profile["rating_avg"],
            "rating_distribution": profile["rating_distribution"],
            "shared_review_count": profile["shared_review_count"],
            "extracted_at": entry.get("extracted_at") or datetime.now(timezone.utc).isoformat(),
        }
        total = 0
        for kind in FACT_KINDS:
            kept = []
            for fact in entry.get(kind) or []:
                text = " ".join((fact.get("text") or "").split())
                evidence = [e for e in (fact.get("evidence") or []) if e in valid_ids]
                if not text:
                    continue
                if not evidence:
                    dropped.append((key, f"{kind}: '{text[:40]}' bez platneho dokladu"))
                    continue
                kept.append(
                    {"text": text, "evidence": evidence,
                     "confidence": confidence(evidence)}
                )
            record[kind] = kept
            total += len(kept)
        record["fact_count"] = total
        facts.append(record)

    facts.sort(key=lambda f: (-f["fact_count"], f["product_key"]))
    FACTS.write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")

    by_kind = {k: sum(len(f[k]) for f in facts) for k in FACT_KINDS}
    conf = {"high": 0, "medium": 0, "low": 0}
    for f in facts:
        for k in FACT_KINDS:
            for item in f[k]:
                conf[item["confidence"]] += 1

    print(f"Produktu s fakty:   {sum(1 for f in facts if f['fact_count'])} / {len(facts)}")
    print(f"  z drivejska:      {kept_before}")
    print(f"Faktu celkem:       {sum(by_kind.values())}")
    for k in FACT_KINDS:
        print(f"  {k:<12}      {by_kind[k]}")
    print(f"Sila dokladu:       {conf}")
    if dropped:
        print(f"\nZahozeno {len(dropped)} faktu bez platneho dokladu:")
        for key, why in dropped[:10]:
            print(f"  {key}: {why}")
    print(f"\n-> {FACTS.relative_to(ROOT)}")
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "prepare":
        return cmd_prepare()
    if cmd == "ingest":
        if len(argv) < 3:
            print("Uved soubory s odpovedmi.")
            return 1
        return cmd_ingest(argv[2:])
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
