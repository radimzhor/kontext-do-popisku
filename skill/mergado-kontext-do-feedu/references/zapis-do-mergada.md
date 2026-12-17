# Zápis do Mergada

Vstupem je schválená importní tabulka `data/publish/google-import-schvaleno.csv`. Každý sloupec kromě klíče je cesta k elementu včetně pozice:

```
g:id,g:question_and_answer { @@POSITION = 1 } | g:question,g:question_and_answer { @@POSITION = 1 } | g:answer,...,g:product_highlight { @@POSITION = 1 },...
```

## Plán (nejdřív ho ukaž uživateli a počkej na souhlas)

1. **Projekt.** Ověř, že jde o projekt s výstupem pro Google (nebo kanál z `channels.json`) a že klíč v tabulce (`g:id`) odpovídá elementu v projektu. Názvy elementů nehádej, zjisti je z projektu.
2. **Zkušební běh.** Pokud projekt už elementy `g:question_and_answer` nebo `g:product_highlight` plní jiným pravidlem, upozorni na to a dohodni, co má přednost. Import by hodnoty na stejných pozicích přepsal.
3. **Pravidlo Import dat** nad všemi produkty:
   - typ souboru CSV, oddělovač čárka;
   - zdroj: nahraný soubor, nebo veřejná adresa (např. Google Sheets publikovaný jako CSV);
   - párování přesnou shodou sloupce `g:id` na element `g:id` projektu;
   - import elementů: všechny sloupce z tabulky. Tabulka smí obsahovat jen sloupce, které jsou cestou k elementu, jinak by import založil element navíc. Proto se importuje schválená tabulka, ne pracovní.
4. **Kontrola na sledovaných produktech** ještě před přegenerováním feedu: produkt s tvrzeními z recenzí, produkt jen ze segmentu, produkt se dvěma zdroji a produkt bez tvrzení (ten se nesmí změnit). Ukaž rozdíl před a po.
5. **Přegenerování feedu spouští uživatel**, ne agent.

## Pozice: proč se píšou na kontejner

U otázek a odpovědí se opakuje celý blok `g:question_and_answer` a každý blok nese právě jednu otázku a jednu odpověď. Pozice proto patří na kontejner:

- správně: `g:question_and_answer { @@POSITION = 2 } | g:question`
- špatně: `g:question_and_answer | g:question { @@POSITION = 2 }` (druhá otázka uvnitř jednoho bloku neexistuje)

Import s takovou hlavičkou založí blok na pozici 2 i tehdy, když pozice 1 ještě neexistuje. Jedna tabulka a jedno importní pravidlo tak nahradí celou sadu pravidel na jednotlivé pozice a segmenty.

## Limity Googlu (ověřeno proti specifikaci)

| Cíl | Element | Limit |
|---|---|---|
| Otázky a odpovědi | `g:question_and_answer` (`g:question`, `g:answer`) | otázka i odpověď do 1 000 znaků, max. 30 párů, celkem do 10 000 znaků na produkt |
| Highlighty | `g:product_highlight` | 1 až 150 znaků, **minimálně 2**, max. 100 |
| Popisek | `g:description` | do 5 000 znaků; doplněk se připojuje, stávající text se nepřepisuje |

Produkt s jediným highlightem Google zamítne, proto ho skripty vynechají. Když vyjde jen jedno tvrzení, dej ho raději do otázky a odpovědi nebo do doplňku popisku.

## Doplněk popisku (volitelně)

Když chce uživatel kontext i v popisku (např. pro OpenAI Ads, kde je popis jediné místo pro kontext):

1. Skrytý element, třeba `DOPLNEK_POPISU`, naplněný stejným importem (sloupec `DOPLNEK_POPISU` v tabulce).
2. Výběr „DOPLNEK_POPISU není prázdný".
3. Pravidlo Přepisování na `g:description` nad tímto výběrem: `%g:description%`, prázdný řádek, nadpis bloku, `%DOPLNEK_POPISU%`.
4. Import musí běžet před přepisováním. Hlídej, aby se popisek i s doplňkem vešel do limitu kanálu.

## Opakování

Recenze a články přibývají. Při dalším běhu se `collect/` doplní a skripty se pustí znovu. Složku `data/publish/` přitom nemaž, je v ní pracovní tabulka se schválením. Odpovědi modelu z minula zůstávají v `responses/`, nové nebo změněné produkty potřebují novou dávku a novou kontrolu člověkem. Importní pravidlo zůstává, mění se jen tabulka.
