# Skill: Kontext do feedu

Skill pro Claude (a další agenty, které umí skilly): z recenzí a článků vytáhne tvrzení s doklady, nechá je zkontrolovat člověkem a připraví importní tabulku pro Mergado (Google: otázky a odpovědi, product highlights, případně doplněk popisku).

## Instalace

- **Claude Desktop / claude.ai:** v levém panelu Plugins > Add > Upload plugin (ve starším rozhraní Customize > Skills > Add > Upload skill) a přetáhnout `mergado-kontext-do-feedu.zip` z [Releases](https://github.com/radimzhor/kontext-do-popisku/releases). Skill potřebuje zapnuté spouštění kódu (Nastavení > „Code execution and file creation“).
- **Claude Code:** rozbalit složku `mergado-kontext-do-feedu` do `~/.claude/skills/`.
- Jiný agent: obsah `SKILL.md` použijte jako instrukce, skripty v `scripts/` jsou čistý Python 3.9+ bez závislostí.

Pro zápis do Mergada se hodí Mergado MCP, bez něj skill připraví tabulku a postup pro ruční založení pravidla.

## Vyzkoušení

Řekněte agentovi „ukaž mi ukázku kontextu do feedu", nebo spusťte `bash mergado-kontext-do-feedu/assets/ukazka/ukazka.sh`. Ukázka běží na smyšleném e-shopu, bez modelu i bez Mergada.

## Obsah

| Cesta | K čemu |
|---|---|
| `SKILL.md` | postup v 8 krocích pro agenta |
| `scripts/` | sběr a normalizace recenzí, profil produktu, validace odpovědí modelu, slití zdrojů, schválení |
| `references/` | schéma tvrzení, tvrzení z článků, zápis do Mergada, datové kontrakty |
| `assets/sablona/` | prázdná složka klienta |
| `assets/ukazka/` | smyšlený e-shop s trekovou obuví, celý řetězec |
