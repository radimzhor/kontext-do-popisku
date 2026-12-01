#!/usr/bin/env python3
"""Vrstva 3: agregace na produkt.

Z jednotlivych recenzi udela profil produktu, tedy prechod z granularity
"jeden clovek, jeden nakup" na granularitu "co o tomhle produktu plati".
Tohle je ta vrstva, ktera v retezci chybela a kvuli ktere kazdy pokus koncil
bud citaci recenze, nebo vymyslem.

Profil zamerne NEOBSAHUJE zadny vygenerovany text. Jen scitani, prumery a
prehazene vyroky zakazniku, kazdy s odkazem na recenzi, ze ktere pochazi.
Interpretace je az vrstva 4, a diky evidence[] pujde u kazdeho tvrzeni
dohledat, z ceho vzniklo.

Pouziti:
    python3 <skill>/scripts/aggregate.py
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path.cwd()  # spoustej ze slozky klienta
DATA_DIR = ROOT / "data"
REVIEWS = DATA_DIR / "reviews.jsonl"
PROFILES = DATA_DIR / "profiles.json"
ESHOP_PROFILE = DATA_DIR / "eshop_profile.json"

SCHEMA_VERSION = 1


def load_reviews() -> list[dict]:
    if not REVIEWS.exists():
        raise SystemExit("data/reviews.jsonl neexistuje. Spust nejdriv src/normalize.py.")
    return [json.loads(l) for l in REVIEWS.read_text(encoding="utf-8").splitlines() if l.strip()]


def avg(values):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def statement(text, review):
    """Vyrok zakaznika i s dokladem, odkud pochazi."""
    return {
        "text": text,
        "review_id": review["review_id"],
        "rating": review.get("rating"),
        "created_at": review.get("created_at"),
        "platform": review.get("platform"),
    }


def build_profile(key, reviews, shared_ids=frozenset()) -> dict:
    reviews = sorted(reviews, key=lambda r: r.get("created_at") or "")
    ratings = [r.get("rating") for r in reviews if r.get("rating") is not None]
    recommends = [r.get("recommends") for r in reviews if isinstance(r.get("recommends"), bool)]

    positives, negatives, summaries = [], [], []
    for r in reviews:
        for t in r.get("text_pros") or []:
            positives.append(statement(t, r))
        for t in r.get("text_cons") or []:
            negatives.append(statement(t, r))
        if r.get("text_summary"):
            summaries.append(statement(r["text_summary"], r))

    dist = Counter(f"{r:g}" for r in ratings)
    names = list(dict.fromkeys(r["product_name"] for r in reviews if r.get("product_name")))
    urls = list(dict.fromkeys(r["product_url"] for r in reviews if r.get("product_url")))

    return {
        "schema_version": SCHEMA_VERSION,
        "product_key": key,
        "product_key_type": reviews[0].get("product_key_type"),
        "product_names": names,
        "product_urls": urls,
        "sources": sorted({r["platform"] for r in reviews if r.get("platform")}),
        "review_count": len(reviews),
        "rating_avg": avg(ratings),
        "rating_scale": 5,
        "rating_distribution": dict(sorted(dist.items(), reverse=True)),
        "rating_min": min(ratings) if ratings else None,
        "rating_max": max(ratings) if ratings else None,
        "recommend_rate": round(sum(recommends) / len(recommends), 2) if recommends else None,
        "verified_count": sum(1 for r in reviews if r.get("verified") is True),
        "first_review_at": reviews[0].get("created_at"),
        "last_review_at": reviews[-1].get("created_at"),
        # vyroky zakazniku, nic vygenerovaneho
        "positives": positives,
        "negatives": negatives,
        "summaries": summaries,
        "has_text": bool(positives or negatives or summaries),
        # recenze, kterou zdroj vede i u jineho produktu (varianty tehoz zbozi).
        # Tvrzeni z ni neni o tomhle konkretnim produktu, takze je slabsi doklad.
        "shared_review_count": sum(1 for r in reviews if r["review_id"] in shared_ids),
        "evidence": [r["review_id"] for r in reviews],
        "aggregated_at": datetime.now(timezone.utc).isoformat(),
    }


def build_eshop_profile(reviews) -> dict:
    ratings = [r.get("rating") for r in reviews if r.get("rating") is not None]
    positives, negatives, summaries = [], [], []
    for r in reviews:
        for t in r.get("text_pros") or []:
            positives.append(statement(t, r))
        for t in r.get("text_cons") or []:
            negatives.append(statement(t, r))
        if r.get("text_summary"):
            summaries.append(statement(r["text_summary"], r))
    return {
        "schema_version": SCHEMA_VERSION,
        "scope": "eshop",
        "sources": sorted({r["platform"] for r in reviews if r.get("platform")}),
        "review_count": len(reviews),
        "rating_avg": avg(ratings),
        "rating_scale": 5,
        "rating_distribution": dict(sorted(Counter(f"{r:g}" for r in ratings).items(), reverse=True)),
        "positives": positives,
        "negatives": negatives,
        "summaries": summaries,
        "aggregated_at": datetime.now(timezone.utc).isoformat(),
    }


def main() -> int:
    reviews = load_reviews()
    product_reviews = [r for r in reviews if r.get("scope") == "product"]
    eshop_reviews = [r for r in reviews if r.get("scope") == "eshop"]

    keyed = [r for r in product_reviews if r.get("product_key")]
    unkeyed = [r for r in product_reviews if not r.get("product_key")]

    groups = defaultdict(list)
    for r in keyed:
        groups[r["product_key"]].append(r)

    shared_ids = {rid for rid, c in Counter(r["review_id"] for r in keyed).items() if c > 1}

    profiles = [build_profile(k, v, shared_ids) for k, v in groups.items()]
    profiles.sort(key=lambda p: (-p["review_count"], p["product_key"]))

    DATA_DIR.mkdir(exist_ok=True)
    PROFILES.write_text(json.dumps(profiles, ensure_ascii=False, indent=1), encoding="utf-8")
    if eshop_reviews:
        ESHOP_PROFILE.write_text(
            json.dumps(build_eshop_profile(eshop_reviews), ensure_ascii=False, indent=1),
            encoding="utf-8",
        )

    multi = [p for p in profiles if p["review_count"] > 1]
    with_text = [p for p in profiles if p["has_text"]]
    with_neg = [p for p in profiles if p["negatives"]]
    key_types = Counter(p["product_key_type"] for p in profiles)

    print(f"Recenzi na vstupu:        {len(reviews)} (produkt {len(product_reviews)}, eshop {len(eshop_reviews)})")
    print(f"Bez product_key:          {len(unkeyed)} - vynechano")
    print(f"Profilu produktu:         {len(profiles)}")
    print(f"  typ klice:              {dict(key_types)}")
    print(f"  s textem:               {len(with_text)}")
    print(f"  s vice recenzemi:       {len(multi)}")
    print(f"  s vyhradami:            {len(with_neg)}")
    print(f"  opirajici se jen o sdilenou recenzi: "
          f"{sum(1 for p in profiles if p['shared_review_count'] == p['review_count'])}")
    if profiles:
        print(f"  prumerne hodnoceni:     {avg([p['rating_avg'] for p in profiles])}")
    print(f"\n-> {PROFILES.relative_to(ROOT)}")
    if eshop_reviews:
        print(f"-> {ESHOP_PROFILE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
