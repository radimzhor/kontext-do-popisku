#!/usr/bin/env python3
"""Vrstva 5: generovani atributu.

Z faktu o produktu sklada text pro feedove atributy:
qa (otazka a odpoved), highlights, description_supplement,
plus ciselna pole rating_value a rating_count.

Vystup je zamerne KANALOVE NEUTRALNI. Mapovani na g:question_and_answer,
g:product_highlight nebo na pole jineho kanalu je az vrstva 6, protoze kazdy kanal
ma jine nazvy a jine limity, ale text je v jadru tentyz.

Stejne jako vrstva 4 tenhle skript NEVOLA zadny model:

    prepare  - pripravi davku k predlozeni libovolnemu modelu
    ingest   - prijme odpoved, overi ji proti faktum a ulozi atributy

Validace vynucuje ctyri veci:

1. Kazdy atribut musi mit evidence[] s review_id, ktere u produktu existuje.
2. Otazka musi byt otazka, tedy koncit otaznikem.
3. Otazka nesmi byt metaotazka o recenzich. Zakaznik se nepta "co o produktu
   rikaji zakaznici", pta se na svou situaci. Formulace o recenzich, hodnoceni
   a spokojenosti se v otazce odmitaji.
4. Cisla do textu nepatri. Hodnoceni a pocty recenzi jsou samostatna pole,
   ktera se berou z profilu.

Pouziti:
    python3 <skill>/scripts/generate.py prepare
    python3 <skill>/scripts/generate.py ingest responses/generate-001.json
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path.cwd()  # spoustej ze slozky klienta
DATA_DIR = ROOT / "data"
FACTS = DATA_DIR / "facts.json"
GEN_DIR = DATA_DIR / "generate"
ATTRIBUTES = DATA_DIR / "attributes.json"

SCHEMA_VERSION = 1
BATCH_SIZE = 25

# --- pravidla kvality -----------------------------------------------------

# Fakta s touhle silou dokladu se do generovani nepousti.
# "low" = fakt stoji jen na recenzi sdilene s jinou variantou zbozi.
SKIP_CONFIDENCE = {"low"}

# Limity ("kdy ne") a vyhrady se do atributu promitaji: agent, ktery limit nezna,
# produkt doporuci spatnemu zakaznikovi. Je to ale obchodni rozhodnuti - prepni
# na False, kdyz je e-shop zverejnovat nechce. Bez nich zustanou jen silne stranky.
INCLUDE_LIMITS = True

MAX_QUESTION = 120
MAX_ANSWER = 300
MAX_HIGHLIGHT = 80
MAX_SUPPLEMENT = 300
MAX_QA_PER_PRODUCT = 2
MAX_HIGHLIGHTS_PER_PRODUCT = 4

# Otazka o recenzich neni otazka zakaznika. Tohle je obrana proti nejcastejsi
# chybe pri teto uloze - preleplit citaci recenze a vydavat ji za Q&A.
BANNED_IN_QUESTION = [
    "recenz", "hodnocen", "zákazníc", "zakaznic", "zákazník", "zakaznik",
    "spokojen", "hvězd", "hvezd", "co říkaj", "co rikaj", "jak hodnot",
]

INSTRUCTIONS = {
    "ukol": (
        "Z faktu o produktu sestav feedove atributy. Fakta uz jsou overena, "
        "nepridavej nic, co v nich neni."
    ),
    "pole": {
        "qa": (
            "Otazka a odpoved. Otazka musi popisovat SITUACI ZAKAZNIKA, ne recenze. "
            "Spravne: 'Hodi se tahle bota na celodenni turu?'. "
            "Spatne: 'Co o produktu rikaji zakaznici?'. "
            "Odpoved odpovida na polozenou otazku a opira se o fakta. "
            "Kdyz fakta nesou limit (weaknesses, caveats), jedna otazka ma pokryt "
            "'kdy ne' a idealne i co misto toho, pokud to fakta rikaji."
        ),
        "highlights": "Kratke vlastnosti produktu. Bez hodnoceni, bez uvozovek, bez sloves v 1. osobe.",
        "description_supplement": "Jedna veta o tom, k cemu se produkt pouziva. Vynech, kdyz nejsou use_cases.",
    },
    "pravidla": [
        "Kazdy atribut musi mit evidence[] slozenou z review_id tech faktu, "
        "ze kterych vychazi. Bez platneho dokladu bude zahozen.",
        "Neuvadej zadna cisla, hodnoceni ani pocty recenzi. Jsou to samostatna pole.",
        "Otazka musi koncit otaznikem a nesmi se ptat na recenze ani na spokojenost.",
        "Necituj recenze a nepis v uvozovkach. Formuluj jako tvrzeni o produktu.",
        f"Nejvyse {MAX_QA_PER_PRODUCT} qa a {MAX_HIGHLIGHTS_PER_PRODUCT} highlights na produkt.",
        "Kdyz fakta na otazku nestaci, vrat prazdne qa. Prazdne je lepsi nez domyslene.",
        "Pis cesky, prirozene, bez marketingovych superlativu.",
    ],
    "format_odpovedi": {
        "products": [
            {
                "product_key": "<klic z davky>",
                "qa": [{"question": "<otazka>", "answer": "<odpoved>", "evidence": ["<review_id>"]}],
                "highlights": [{"text": "<vlastnost>", "evidence": ["<review_id>"]}],
                "description_supplement": {"text": "<veta>", "evidence": ["<review_id>"]},
            }
        ]
    },
}


def load_facts() -> list[dict]:
    if not FACTS.exists():
        raise SystemExit("data/facts.json neexistuje. Spust nejdriv src/extract.py ingest.")
    return json.loads(FACTS.read_text(encoding="utf-8"))


def usable(items: list[dict]) -> list[dict]:
    return [i for i in items if i.get("confidence") not in SKIP_CONFIDENCE]


def facts_to_task(record: dict) -> dict | None:
    kinds = ["use_cases", "strengths", "audience"] + (["weaknesses", "caveats"] if INCLUDE_LIMITS else [])
    payload = {k: usable(record.get(k) or []) for k in kinds}
    if not any(payload.values()):
        return None
    return {
        "product_key": record["product_key"],
        "product_name": record["product_name"],
        **{k: [{"text": i["text"], "evidence": i["evidence"]} for i in v] for k, v in payload.items()},
    }


def cmd_prepare() -> int:
    tasks = [t for t in (facts_to_task(r) for r in load_facts()) if t]
    if not tasks:
        print("Zadna pouzitelna fakta. Zkontroluj SKIP_CONFIDENCE.")
        return 1

    GEN_DIR.mkdir(parents=True, exist_ok=True)
    for old in GEN_DIR.glob("request-*.json"):
        old.unlink()

    batches = [tasks[i:i + BATCH_SIZE] for i in range(0, len(tasks), BATCH_SIZE)]
    for n, batch in enumerate(batches, 1):
        path = GEN_DIR / f"request-{n:03d}.json"
        path.write_text(
            json.dumps({"instructions": INSTRUCTIONS, "products": batch}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(f"  {path.relative_to(ROOT)}: {len(batch)} produktu")

    skipped = len(load_facts()) - len(tasks)
    print(
        f"\nPripraveno {len(batches)} davek pro {len(tasks)} produktu"
        f" ({skipped} vynechano pro slaby doklad nebo prazdna fakta).\n"
        f"Odpovedi uloz jako responses/generate-NNN.json, pak spust:\n"
        f"  python3 <skill>/scripts/generate.py ingest responses/generate-*.json"
    )
    return 0


# --- validace -------------------------------------------------------------


def check_question(text: str) -> str | None:
    if not text.endswith("?"):
        return "otazka nekonci otaznikem"
    low = text.lower()
    for bad in BANNED_IN_QUESTION:
        if bad in low:
            return f"metaotazka o recenzich ('{bad}')"
    if len(text) > MAX_QUESTION:
        return f"otazka delsi nez {MAX_QUESTION} znaku"
    return None


def check_text(text: str, limit: int, label: str) -> str | None:
    if not text:
        return f"{label} je prazdny"
    if len(text) > limit:
        return f"{label} delsi nez {limit} znaku"
    if re.search(r"\d+\s*/\s*\d|\b\d+\s*(hvězd|hvezd|recenz)", text.lower()):
        return f"{label} obsahuje hodnoceni, to patri do samostatneho pole"
    return None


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
    facts = {r["product_key"]: r for r in load_facts()}
    out, dropped = [], []

    entries, kept_before = collect_entries(ATTRIBUTES, paths)
    for entry in entries.values():
        key = entry.get("product_key")
        record = facts.get(key)
        if not record:
            dropped.append((key, "neznamy product_key"))
            continue

        valid_ids = {
            rid
            for kind in ["use_cases", "strengths", "weaknesses", "audience", "caveats"]
            for item in record.get(kind) or []
            for rid in item["evidence"]
        }

        def take_evidence(item):
            return [e for e in (item.get("evidence") or []) if e in valid_ids]

        # nejdriv se validuje a teprve pak orezava na maximum, jinak by
        # vadne polozky vytlacily platne, ktere prisly za nimi
        qa = []
        for item in entry.get("qa") or []:
            q = " ".join((item.get("question") or "").split())
            a = " ".join((item.get("answer") or "").split())
            ev = take_evidence(item)
            problem = check_question(q) or check_text(a, MAX_ANSWER, "odpoved")
            if not ev:
                problem = problem or "bez platneho dokladu"
            if problem:
                dropped.append((key, f"qa: '{q[:45]}' - {problem}"))
                continue
            qa.append({"question": q, "answer": a, "evidence": ev})

        highlights = []
        for item in entry.get("highlights") or []:
            t = " ".join((item.get("text") or "").split())
            ev = take_evidence(item)
            problem = check_text(t, MAX_HIGHLIGHT, "highlight") or (
                None if ev else "bez platneho dokladu"
            )
            if problem:
                dropped.append((key, f"highlight: '{t[:45]}' - {problem}"))
                continue
            highlights.append({"text": t, "evidence": ev})

        supplement = None
        raw_sup = entry.get("description_supplement") or {}
        if raw_sup.get("text"):
            t = " ".join(raw_sup["text"].split())
            ev = take_evidence(raw_sup)
            problem = check_text(t, MAX_SUPPLEMENT, "doplnek popisku") or (
                None if ev else "bez platneho dokladu"
            )
            if problem:
                dropped.append((key, f"supplement: '{t[:45]}' - {problem}"))
            else:
                supplement = {"text": t, "evidence": ev}

        out.append(
            {
                "schema_version": SCHEMA_VERSION,
                "product_key": key,
                "product_key_type": record.get("product_key_type"),
                "product_name": record["product_name"],
                "qa": qa[:MAX_QA_PER_PRODUCT],
                "highlights": highlights[:MAX_HIGHLIGHTS_PER_PRODUCT],
                "description_supplement": supplement,
                # ciselna pole se nikdy negeneruji, jdou z profilu
                "rating_value": record["rating_avg"],
                "rating_count": record["review_count"],
                "generated_at": entry.get("generated_at") or datetime.now(timezone.utc).isoformat(),
            }
        )

    out.sort(key=lambda r: (-len(r["qa"]), -len(r["highlights"]), r["product_key"]))
    ATTRIBUTES.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"Produktu s atributy:  {sum(1 for r in out if r['qa'] or r['highlights'])} / {len(out)}")
    print(f"  z drivejska:        {kept_before}")
    print(f"  qa:                 {sum(len(r['qa']) for r in out)}")
    print(f"  highlights:         {sum(len(r['highlights']) for r in out)}")
    print(f"  doplnku popisku:    {sum(1 for r in out if r['description_supplement'])}")
    print(f"  s ciselnym hodnocenim: {sum(1 for r in out if r['rating_value'] is not None)}")
    if dropped:
        print(f"\nZahozeno {len(dropped)}:")
        for key, why in dropped[:12]:
            print(f"  {key}: {why}")
    print(f"\n-> {ATTRIBUTES.relative_to(ROOT)}")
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
