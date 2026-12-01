#!/bin/bash
# Ukázka celého řetězce na smyšleném e-shopu: recenze + článek -> tvrzení -> kontrola -> importní tabulka.
# Odpovědi modelu jsou předpřipravené v responses/, takže ukázka běží bez modelu i bez Mergada.
set -e
cd "$(dirname "$0")"
S=../../scripts
rm -rf data
krok() { echo; echo "=== $1"; }
krok "1/7 Recenze z Heureky a z e-shopu do jednotného tvaru"
python3 $S/normalize.py
krok "2/7 Profil produktu: co platí pro produkt, ne pro jeden nákup"
python3 $S/aggregate.py
krok "3/7 Dávka pro model: jen výroky zákazníků a jejich ID, žádná čísla"
python3 $S/extract.py prepare
krok "4/7 Fakta od modelu: bez platného dokladu se zahodí"
python3 $S/extract.py ingest responses/extract-001.json
krok "5/7 Atributy: otázky, odpovědi, highlighty s dokladem"
python3 $S/generate.py prepare
python3 $S/generate.py ingest responses/generate-001.json
krok "6/7 Slít recenze s článkem a vyrobit pracovní tabulku pro člověka"
python3 $S/merge.py --channel google --feed feed-google.xml
krok "7/7 Kontrola člověkem (v ukázce už hotová v kontrola/) a importní tabulka"
python3 $S/approve.py --channel google --input kontrola/pracovni-po-kontrole.csv
echo
echo "Hotovo: data/publish/google-pracovni.csv (pro člověka) a google-import-schvaleno.csv (pro Mergado)."
