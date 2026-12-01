# Tvrzení z článků: soubor `claims/<zdroj>.json`

Recenze patří k jednomu produktu. Článek, návod nebo technický list platí pro skupinu produktů (segment). Proto se z něj nedělají tvrzení na produkt, ale tvrzení na segment se **selektorem**: podle čeho ve feedu poznáte produkty, kterých se týká.

## Postup

1. Text článku si stáhni nebo vlož (markdown stačí). Vytáhni z něj jen to, co zákazníkovi pomůže vybrat nebo správně použít produkt. Schéma tvrzení: `tvrzeni-schema.md`.
2. Do segmentu dej jen to, co platí **bez výjimky pro celou skupinu** (podmínky použití, údržba, kompatibilita, „kdy ne"). Vlastnosti, které se mezi produkty liší, do segmentu nepatří.
3. Navrhni selektor a ověř ho na feedu: kolik produktů vybere, 5 příkladů a hlavně produkty, které do něj spadly, ale tvrzení na ně neplatí (doplňky, náhradní díly, příbuzné zboží). Ty vyluč přes `exclude`.
4. Selektor zapiš dvakrát: deklarativně (`selector`, vyhodnotí `merge.py` lokálně) a jako MQL (`mql`, pro výběr v Mergadu). Obě verze musí vybrat stejný počet produktů, `merge.py` počet vypisuje.
5. Tvrzení rovnou přepiš do tvaru pro feed (`qa`, `highlights`, `description_supplement`). Člověk je zkontroluje v pracovní tabulce spolu s tvrzeními z recenzí.

## Formát

```json
{
  "schema_version": 1,
  "source_id": "blog-pece-o-obuv",
  "scope": "segment",
  "origin": {"name": "Jak pečovat o boty s membránou", "url": "https://...", "collected_at": "2026-11-30"},
  "segments": [
    {
      "id": "boty-s-membranou",
      "name": "Trekové boty s membránou",
      "selector": {
        "match":   [{"field": "title", "regex": "membrán"}],
        "require": [{"field": "product_type", "contains": "Trekové boty"}],
        "exclude": [{"field": "title", "regex": "impregnace"}]
      },
      "mql": "g:title ~ '(?i)membrán' AND g:product_type CONTAINS \"Trekové boty\" AND g:title !~ '(?i)impregnace'",
      "qa": [{"question": "...?", "answer": "..."}],
      "highlights": ["...", "..."],
      "description_supplement": "..."
    }
  ]
}
```

Selektor:

- `field`: `title` (g:title) nebo `product_type` (všechny g:product_type spojené).
- `match`: aspoň jedna podmínka musí platit. `require`: musí platit všechny. `exclude`: nesmí platit žádná.
- Podmínka je `regex` (bez ohledu na velikost písmen) nebo `contains` (přesný podřetězec).
- Pro víc alternativních skupin použij `or_groups: [ {match, require, exclude}, ... ]`.

Pořadí na produktu: tvrzení z recenzí berou první pozice (jsou konkrétnější), tvrzení ze segmentu se řadí za ně. Pořadí jde změnit v `SOURCE_PRIORITY` v `merge.py`. Zdroj se v tabulce označí jako `blog`, když `source_id` obsahuje „blog", jinak podle `source_id`.

## Pozor

- Čísla jen ta, která v článku jsou. Když si článek protiřečí, nech obě verze a nech rozhodnout člověka.
- Selektor podle názvu zradí u doplňků („impregnace na membránu" obsahuje „membrán"). Vždy se podívej na produkty, které vybral.
- Když článek tvrdí něco jiného než popis výrobce nebo parametr, nepoužij ani jedno a dej to člověku k rozhodnutí.
