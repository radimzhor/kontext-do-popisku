#!/usr/bin/env python3
"""Kontrola clovekem: z pracovni tabulky po kontrole vyrobi importni tabulku.

merge.py vyrobi dve tabulky. Pracovni (data/publish/<kanal>-pracovni.csv) je pro
cloveka: u kazde hodnoty je zdroj a doklad. Importni je strojovy rez pro Mergado.
Tenhle skript zajisti, ze do importu jde jen to, co clovek schvalil.

Jak kontrolovat pracovni tabulku (v Excelu, Google Sheets, nebo s agentem):

1. Sloupec "schvaleno": "ano" = produkt jde do importu, cokoli jineho nebo
   prazdne = nejde. Pri prvnim spusteni skript sloupec doplni prazdny.
2. Jednotlive hodnoty, ktere nechcete (rozpor mezi zdroji, slaby doklad,
   nesmysl), smazte - staci vymazat bunku s otazkou, odpovedi nebo highlightem.
   Smazana otazka vyradi i svou odpoved a naopak.
3. Text muzete opravit primo v bunce. Doklad zustava, takze je pak videt, ze
   hodnota je upravena rucne.

Skript pozice slozi znovu od jednicky (mezery po smazanych hodnotach zmizi) a
znovu ohlida limity kanalu, hlavne minimum dvou highlightu u Googlu.

Pouziti:
    python3 <skill>/scripts/approve.py --channel google
    python3 <skill>/scripts/approve.py --channel google --input kontrola/pracovni.csv
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ROOT = Path.cwd()  # spoustej ze slozky klienta
PUBLISH_DIR = ROOT / "data" / "publish"
CHANNELS = ROOT / "channels.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", default="google")
    ap.add_argument("--input", help="pracovni tabulka po kontrole")
    ap.add_argument("--output", help="kam ulozit importni tabulku")
    args = ap.parse_args()

    channel = json.loads(CHANNELS.read_text(encoding="utf-8"))[args.channel]
    slug = channel.get("slug", args.channel)
    qa_t = channel["targets"]["qa"]
    hl_t = channel["targets"]["highlights"]
    id_col = channel["match_elements"]["item_id"]

    src = Path(args.input) if args.input else PUBLISH_DIR / f"{args.channel}-pracovni.csv"
    out = Path(args.output) if args.output else PUBLISH_DIR / f"{args.channel}-import-schvaleno.csv"
    if not src.exists():
        raise SystemExit(f"{src} neexistuje. Spust nejdriv merge.py.")

    with src.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        fields = list(reader.fieldnames or [])

    if "schvaleno" not in fields:
        fields.append("schvaleno")
        for r in rows:
            r["schvaleno"] = ""
        with src.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        print(f"Do {src} pribyl sloupec 'schvaleno'. Vyplnte 'ano' u produktu, ktere maji jit do feedu, a spustte znovu.")
        return 1

    qa_slots = sorted({int(f[2:].split("_")[0]) for f in fields if f.startswith("qa") and f.endswith("_otazka")})
    hl_slots = sorted({int(f[9:]) for f in fields if f.startswith("highlight") and f[9:].isdigit()})

    approved, skipped, notes = [], 0, []
    for r in rows:
        if (r.get("schvaleno") or "").strip().lower() not in {"ano", "a", "yes", "ok", "1"}:
            skipped += 1
            continue
        qa = []
        for n in qa_slots:
            q, a = (r.get(f"qa{n}_otazka") or "").strip(), (r.get(f"qa{n}_odpoved") or "").strip()
            if q and a and len(q) <= qa_t["max_question_chars"] and len(a) <= qa_t["max_answer_chars"]:
                qa.append((q, a))
        qa = qa[: qa_t["max_pairs"]]
        hls = [(r.get(f"highlight{n}") or "").strip() for n in hl_slots]
        hls = [h for h in hls if 1 <= len(h) <= hl_t["max_chars"]][: hl_t["max_values"]]
        if len(hls) < hl_t["min_values"]:
            if hls:
                notes.append(f"{r['item_id']}: jen {len(hls)} highlight, kanal chce aspon {hl_t['min_values']} - vynechan")
            hls = []
        if not qa and not hls:
            notes.append(f"{r['item_id']}: po kontrole nezbyla zadna hodnota")
            continue
        approved.append((r["item_id"], qa, hls))

    max_qa = max((len(q) for _, q, _ in approved), default=0)
    max_hl = max((len(h) for _, _, h in approved), default=0)
    qa_el, hl_el = qa_t["container_element"], hl_t["element"]
    header = [id_col]
    for n in range(1, max_qa + 1):
        header += [f"{qa_el} {{ @@POSITION = {n} }} | {qa_t['question_child']}",
                   f"{qa_el} {{ @@POSITION = {n} }} | {qa_t['answer_child']}"]
    header += [f"{hl_el} {{ @@POSITION = {n} }}" for n in range(1, max_hl + 1)]

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for item_id, qa, hls in approved:
            line = [item_id]
            for n in range(max_qa):
                line += list(qa[n]) if n < len(qa) else ["", ""]
            line += [hls[n] if n < len(hls) else "" for n in range(max_hl)]
            w.writerow(line)

    print(f"Schvaleno produktu: {len(approved)}, neschvaleno: {skipped}")
    for n in notes:
        print(f"  {n}")
    print(f"\n-> {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}  ({len(header)} sloupcu)")
    print(f"Slug kanalu: {slug}. Tabulku zverejnete na adrese, kterou Mergado umi stahnout, a pouzijte v pravidle Import dat.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
