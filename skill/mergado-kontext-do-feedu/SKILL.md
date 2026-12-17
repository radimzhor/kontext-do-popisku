---
name: mergado-kontext-do-feedu
description: Obohatí produktová data o ověřený kontext z recenzí, článků a dalších zdrojů a dostane ho do produktového feedu (Google konverzační atributy - otázky a odpovědi, product highlights, doplněk popisku) přes Mergado. Postup recenze a články → tvrzení s doklady → kontrola člověkem → importní tabulka → pravidlo v Mergadu. Použij vždy, když uživatel chce doplnit do feedu kontext (pro koho, k čemu, v jaké situaci, kdy ne), vytáhnout z recenzí nebo blogu informace pro feed, naplnit g:question_and_answer nebo g:product_highlight, obohatit popisky pro AI asistenty (ChatGPT, Gemini, AI Mode), řeší viditelnost produktů v AI z pohledu produktových dat, nebo se ptá, jak kontext validovat a škálovat na celý katalog. Použij i tehdy, když slovo Mergado nezazní.
---

# Kontext do feedu: recenze a články → ověřená tvrzení → feed

Feed a popisek obvykle řeknou, **co** produkt je. AI asistent ale potřebuje vědět, **pro koho** je, **k čemu**, **v jaké situaci** a **kdy ne**. Tyhle informace leží v recenzích, článcích na blogu, technických listech a dotazech na podporu. Skill je z nich vytáhne tak, aby u každé věty ve feedu šlo dohledat, odkud pochází, a aby o tom, co do feedu půjde, rozhodl člověk.

Tři zásady, na kterých to stojí:

1. **Nepřepisuj popisky naslepo.** Mezi zdroje a feed patří mezivrstva tvrzení. Model nedostane pokyn „přepiš popisky", ale vytahuje fakta s doklady.
2. **Bez dokladu nic.** Každé tvrzení odkazuje na recenzi nebo článek, ze kterého vzniklo. Skripty tvrzení bez platného dokladu zahodí. Čísla (hodnocení, počty, parametry) se negenerují, jen přenášejí.
3. **Člověk rozhoduje.** Shoda zdrojů → do feedu. Rozpor → nepoužít a ověřit. Jediný slabý zdroj → nepoužít, hledat další doklad. Do Mergada se zapisuje jen schválená tabulka.

## Co je potřeba

- Python 3.9+ (jen standardní knihovna, nic se neinstaluje).
- Zdroje kontextu: export recenzí (Heureka XML, nebo CSV z e-shopu), texty článků či návodů.
- Výstupní produktový feed projektu (XML pro Google) kvůli párování produktů.
- Pro zápis: přístup do Mergada, ideálně přes Mergado MCP. Bez MCP uživatel založí pravidlo ručně podle `references/zapis-do-mergada.md`.

Skripty jsou v `scripts/` a **spouští se ze složky klienta** (pracovní adresář = složka klienta). V příkazech níže je `<skill>` cesta k tomuto skillu.

## Rychlá ukázka

Na smyšleném e-shopu s trekovou obuví proběhne celý řetězec bez modelu i bez Mergada (odpovědi modelu jsou předpřipravené):

```bash
bash <skill>/assets/ukazka/ukazka.sh
```

Když uživatel chce „nejdřív vidět, jak to funguje", pusť ukázku a projdi s ním výstupy v `assets/ukazka/data/publish/`.

## Postup

Na začátku se zeptej (pokud to není jasné): jaký e-shop a projekt v Mergadu, jaké zdroje kontextu má, pro jaký kanál (výchozí Google) a na jakém segmentu chce začít. **Začínej malým segmentem s hodně kontextem**: bestsellery, vlastní značka, kategorie s nejvíc recenzemi. Prvních pár produktů klidně projdi ručně, škáluj až potom.

### 1. Složka klienta

Zkopíruj `<skill>/assets/sablona/` do nové složky klienta a vyplň:

- `sources.json`: zdroje recenzí. Formáty `heureka_product_review` (XML export Heureky) a `csv_product_review` (obecné CSV, sloupce v `scripts/normalize.py`). Adresy s klíči do sdílených souborů nepiš.
- `channels.json`: kanál a jeho limity. Pro Google je hotový; doplň `product_feed_url` výstupního feedu, nebo feed předávej parametrem `--feed`.

### 2. Sběr a profil produktu

```bash
python3 <skill>/scripts/collect.py      # stáhne zdroje s url, jinak soubory vlož do collect/ ručně
python3 <skill>/scripts/normalize.py    # jednotný tvar recenze -> data/reviews.jsonl
python3 <skill>/scripts/aggregate.py    # profil produktu -> data/profiles.json
```

Zkontroluj výpis: kolik recenzí je bez klíče produktu (agregace je vynechá) a kolik jich je sdílených mezi variantami (slabší doklad). Když se počty liší od toho, co uživatel čeká, řekni mu to.

### 3. Fakta z recenzí (dělá model, hlídá skript)

```bash
python3 <skill>/scripts/extract.py prepare
```

Vzniknou dávky `data/extract/request-NNN.json` s instrukcemi a výroky zákazníků (jen text a ID recenze, žádná čísla). Zpracuj každou dávku **sám podle instrukcí v ní** a odpověď ulož jako `responses/extract-NNN.json` ve formátu z `format_odpovedi`. Piš jen to, co ve výrocích opravdu je; prázdný výstup je lepší než domyšlený. Pak:

```bash
python3 <skill>/scripts/extract.py ingest responses/extract-*.json
```

Dávky jde načítat i postupně: produkt z nové odpovědi nahradí svůj starší záznam, ostatní produkty zůstanou. Totéž platí pro `generate.py ingest`. Pro čistý start smaž `data/facts.json` a `data/attributes.json`.

Skript zahodí fakta bez platného dokladu a dopočítá sílu dokladu (`high` od dvou nezávislých recenzí, `medium` jedna, `low` jen recenze sdílená s jinou variantou).

### 4. Tvrzení z článků (segmenty)

Pro články, návody a technické listy postupuj podle `references/tvrzeni-z-clanku.md`: tvrzení platné pro celou skupinu produktů, selektor ověřený na feedu, výsledek do `claims/<zdroj>.json`. Článek typicky pokryje mnohem víc produktů než recenze, ale jen obecnějšími tvrzeními (podmínky použití, údržba, kompatibilita, kdy ne).

### 5. Atributy pro feed

```bash
python3 <skill>/scripts/generate.py prepare
# zpracuj data/generate/request-NNN.json, odpovědi do responses/generate-NNN.json
python3 <skill>/scripts/generate.py ingest responses/generate-*.json
python3 <skill>/scripts/merge.py --channel google --feed feed-google.xml
```

Pravidla pro text: otázka popisuje situaci zákazníka („Hodí se na mokré skalnaté stezky?"), ne recenze („Co říkají zákazníci?"). Odpověď začíná Ano/Ne, když to jde, a uvádí podmínku. **Limity („kdy ne") nevynechávej**: agent, který limit nezná, doporučí produkt špatnému zákazníkovi. Pokud e-shop limity zveřejňovat nechce, je to jeho obchodní rozhodnutí: přepni `INCLUDE_LIMITS` v `scripts/generate.py`.

`merge.py` slije recenze s články, přidělí pozice (recenze první), ohlídá limity kanálu a vyrobí:

- `data/publish/google-pracovni.csv`: pro člověka, u každé hodnoty zdroj a doklad;
- `data/publish/google-import.csv`: strojový řez (do Mergada nenahrávej, použij schválenou verzi z kroku 6).

### 6. Kontrola člověkem

Předej uživateli pracovní tabulku a shrnutí: kolik produktů, z jakých zdrojů, co je slabě doložené, kde se zdroje rozcházejí s popiskem nebo parametry. Pomoz mu s rozhodnutím, ale nerozhoduj za něj.

- Ve sloupci `schvaleno` napíše `ano` u produktů, které jdou do feedu (sloupec doplní první běh `approve.py`).
- Hodnoty, které nechce, smaže; text může opravit přímo v buňce.

```bash
python3 <skill>/scripts/approve.py --channel google
```

Výsledek je `data/publish/google-import-schvaleno.csv`. Pozice se složí znovu a znovu se ohlídá minimum dvou highlightů.

Když `merge.py` pustíš znovu, schválení, opravy textu i smazané buňky zůstanou u produktů, kterým se vygenerovaný text nezměnil (pozná to podle sloupce `otisk`, ten neměň). Změněné produkty čekají na novou kontrolu a původní tabulka se uloží jako `google-pracovni-zaloha-<datum>.csv`. Vypiš uživateli, kterých produktů se to týká.

### 7. Zápis do Mergada

Postupuj podle `references/zapis-do-mergada.md`: nejdřív plán (projekt, pravidlo Import dat, dopad na produkty, jak to vrátit), **souhlas uživatele**, pak pravidlo, kontrola na sledovaných produktech a rozdíl před a po. Přegenerování feedu spouští uživatel.

### 8. Opakovat

Recenze a články přibývají. Doporuč pravidelný běh (třeba měsíčně) a rozšiřování na další segmenty.

## Jak hlásit výsledky

Po každém kroku krátce: co vzniklo (soubor, počet produktů a tvrzení), co z toho plyne, co má udělat uživatel. Na konci nabídni jeden další krok (další segment, další zdroj, doplněk popisku pro OpenAI Ads).

## Reference

- `references/tvrzeni-schema.md`: sedm polí tvrzení a pravidla (ruční práce, tabulka tvrzení)
- `references/tvrzeni-z-clanku.md`: tvrzení na segment z článků, formát `claims/*.json`, selektory
- `references/zapis-do-mergada.md`: import do Mergada, pozice, limity Googlu, doplněk popisku
- `references/datove-kontrakty.md`: tvar souborů mezi kroky a validace
- Průvodce celým postupem: https://radimzhor.github.io/kontext-do-popisku/
