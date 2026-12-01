## Datové kontrakty

### Normalizovaná recenze (`data/reviews.jsonl`)

```
record_id        klíč úložiště, "<review_id>@<product_key>"
review_id        identita recenze u zdroje, "<platforma>:<id>"
source_id        zdroj ze sources.json
platform         heureka.cz | heureka.sk | zbozi.cz | ...
scope            product | eshop
product_key      GTIN / URL / interní ID, null u recenzí e-shopu
product_key_type gtin | url | item_id | none
created_at       ISO 8601
rating           číslo
rating_scale     5
recommends       bool
verified         bool nebo null
text_summary     string nebo null
text_pros[]      výroky
text_cons[]      výroky
```

`product_key` je páteř. Záznam bez něj se uloží, označí `none` a agregace ho
vynechá, ale nikdy nezmizí potichu, aby bylo vidět, kolik dat se takhle ztrácí.
Pořadí klíčů je záměrné: GTIN je globální, URL lokální, interní ID poslední.

### Profil produktu (`data/profiles.json`)

```
product_key, product_key_type, product_names[], product_urls[], sources[]
review_count, rating_avg, rating_distribution, rating_min, rating_max
recommend_rate, verified_count, first_review_at, last_review_at
positives[], negatives[], summaries[]   výroky s doložením (review_id, rating, datum)
shared_review_count                     recenze vedené i u jiného produktu
has_text, evidence[]
```

`shared_review_count` je signál kvality. Výrok z recenze sdílené mezi variantami
není o tomhle konkrétním produktu, takže je slabší doklad a vrstva 4 by ho měla
vážit níž.

`rating_distribution` je důležitější než `rating_avg`. Produkt se dvěma recenzemi
5 a 1 má průměr 3, což o něm neříká nic užitečného, zatímco rozložení ano.

### Fakta o produktu (`data/facts.json`)

```
product_key, product_name
review_count, rating_avg, rating_distribution, shared_review_count   z profilu
use_cases[], strengths[], weaknesses[], audience[], caveats[]
   každá položka: { text, evidence[], confidence }
fact_count
```

Vrstva 4 vynucuje dvě pojistky:

1. **Fakt bez platného dokladu se zahodí.** `evidence[]` musí obsahovat `review_id`,
   které u toho produktu skutečně existuje. Ověřeno testem: vymyšlený use case
   s neexistujícím `review_id`, fakt s prázdnou evidencí i neznámý `product_key`
   byly odmítnuty.
2. **Model nedostane žádná čísla a žádná nedodává.** Do dávky jde jen text výroků
   a jejich `review_id`. Hodnocení, počty i `confidence` dopočítá skript z profilu.

`confidence` se odvozuje od počtu nesdílených recenzí za faktem: `high` od dvou,
`medium` při jedné, `low` když fakt stojí jen na recenzi sdílené s jinou variantou
zboží. Vrstva 5 by měla `low` vážit níž nebo ho nepoužít.

### Atributy (`data/attributes.json`)

```
product_key, product_name
qa[]                      { question, answer, evidence[] }
highlights[]              { text, evidence[] }
description_supplement    { text, evidence[] } nebo null
rating_value, rating_count   z profilu, nikdy se negenerují
```

Výstup je **kanálově neutrální**. Mapování na `g:question_and_answer`,
`g:product_highlight` nebo na pole jiného kanálu je až vrstva 6, protože každý
kanál má jiné názvy polí a jiné limity, ale text je v jádru tentýž.

Validace odmítne:

| Co | Proč |
|---|---|
| otázku bez otazníku | není to otázka |
| otázku obsahující „recenze", „hodnocení", „zákazníci", „spokojen", „hvězd" | metaotázka o recenzích není otázka zákazníka |
| text s hodnocením typu `4.5/5` nebo „5 hvězd" | čísla patří do samostatných polí |
| cokoli bez platné `evidence` | obrana proti výmyslu |

Ověřeno testem: podstrčené „Co na produkt říkají zákazníci, kteří si ho koupili?",
„Jak jsou zákazníci spokojení?", věta bez otazníku, highlight „produkt má 5 hvězd
od zákazníků" i highlight s neexistujícím `review_id` byly odmítnuty.

Prahy v hlavičce `scripts/generate.py`: `SKIP_CONFIDENCE` (které fakty nepouštět dál),
`INCLUDE_LIMITS` (zda do atributů jdou limity a výhrady; obchodní rozhodnutí, výchozí ano) a limity délek.

