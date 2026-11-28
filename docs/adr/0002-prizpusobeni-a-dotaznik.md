# ADR 0002 – Přizpůsobení aplikace: dotazník, styl AI, doplňující otázky, rychlý příjem

Stav: přijato (2026-11-28). Rozšiřuje `docs/01-navrh.md` o vrstvu přizpůsobení, kterou původní návrh neobsahuje. Funkční popis je v `docs/07-prizpusobeni-a-dotaznik.md`.

## Rozhodnutí

1. **Dotazník je generátor předvoleb, ne nová logika.** `services/onboarding.py` má definici otázek v kódu a čistou funkci `evaluate(odpovědi) → plán` (nastavení, znalosti, kostra domu a kategorií, profil). Vyhodnocení **nepoužívá AI** – je předvídatelné, testovatelné tabulkou a funguje bez API klíče. Přeskočená otázka = žádná položka plánu.
2. **Použití plánu jde stávajícími službami.** Nastavení přes `settings.set_value`, znalosti přes `knowledge.create_entry`, struktura jako balíček změn (`changesets.propose` + `apply`) – tím má vrácení zpět zdarma. Nastavení se vrací zvlášť (`POST /onboarding/{id}/revert`); předchozí hodnoty drží `onboarding_responses.applied`, protože tabulka `settings` audit nemá.
3. **Domácí část vyplňuje jen admin**, osobní každý uživatel za sebe (nastavení se `scope="user"`).
4. **Do promptů jdou jen pevné věty vybrané výčtovou hodnotou** (`ai/style.py`): styl názvů, podrobnost evidence, chování při nejistotě, domovské místo. Žádný volný text z dat ani z dotazníku (pravidlo 4 v `CLAUDE.md`). Výchozí hodnoty dávají přesně původní znění promptů; hlídá to test.
5. **Nejistotu značí tag „ke kontrole“** (`services/tags.REVIEW_TAG`), ne nový sloupec. Stačí existující filtr `tag` a nevyžaduje migraci. Cena: uživatel může tag přejmenovat nebo sloučit; pak počítadlo ve zdraví inventáře ukáže nulu.
6. **Doplňující otázky vrací model ve stejném volání jako rozpoznání fotky** (pole `questions` ve schématu), takže nestojí další požadavek z limitu free tieru. K nim se přidávají otázky z pravidel bez AI. Každá možnost je jen sada úprav konceptu ve tvaru, jaký už vrací asistent při kontrole; nic se nezapisuje před závěrečným potvrzením. Otázky se ukládají do `photo_analyses.result` (JSONB, bez migrace). Text otázek od modelu se zobrazuje uživateli a do žádného promptu se nevrací.
7. **Rychlý příjem běží ve vlákně API, ne ve workeru.** `01-navrh.md` počítá s Procrastinate, ten ale v projektu zatím není. Do té doby: dávka ve vlákně se zámkem, atomické zabrání záznamu (`FOR UPDATE SKIP LOCKED`), jedna relace na záznam (auditní kontext je transakční) a návrat uvízlých záznamů při dalším běhu. Minutový limit AI dávka přečká, při denním skončí a zbytek nechá ve frontě. Až worker vznikne, přesune se do něj jen volání `capture.process_pending`.
8. **Učení ze zvyků vychází z akcí uživatele, ne z textu.** Počítají se opravy při kontrole nálezů z fotky (kategorie, umístění). Pravidlo má pevnou šablonu, názvy se do ní vkládají očištěné a do knihovny znalostí (tedy do promptu) se dostane až po výslovném přijetí adminem. Tabulka `ai_habits` je počítadlo bez audit triggeru; přijetí audituje `ai_knowledge`.
9. **Moduly (`modules.*`) jen skrývají části rozhraní.** API a data se nemění, takže vypnutí modulu nic nesmaže a jde kdykoli vrátit.
10. **Offline fronta jen pro rychlý příjem** (`lib/captureQueue.ts`, IndexedDB). Obecná offline fronta zápisů zůstává otevřený bod z `05-stav-projektu.md`.

## Nové tabulky a migrace

| Migrace | Tabulka | K čemu |
|---|---|---|
| 0007 | `onboarding_responses` | odpovědi dotazníku a co se podle nich nastavilo |
| 0008 | `walkthrough_marks` | zastávky obchůzky: hotovo / přeskočeno |
| 0009 | `captures` | fronta rychlého příjmu (cizí klíče `ON DELETE SET NULL`) |
| 0010 | `ai_habits` | počítadlo opakovaných oprav návrhů AI |

## Nová nastavení

`items.granularity`, `items.use_home_location`, `ui.item_fields`, `ui.primary_input`, `ui.dashboard_widgets`, `modules.labels`, `modules.inventory`, `modules.walkthrough`, `modules.capture`, `capture.auto_process`, `ai.uncertainty`, `ai.naming_style`, `ai.followup_max_questions`, `ai.habit_min_repeats`. Položky jednoduchého režimu stránky Nastavení nesou tag `basic` (`settings_registry.BASIC_KEYS`).

## Co se vědomě nedělá

- Zápůjčky, nákupní seznam a pojistný report: dotazník o ně umí projevit zájem, moduly ale neexistují.
- Učení názvů věcí ze zvyků: pokrývá ho nastavení `ai.naming_style`.
- Podrobnost evidence po jednotlivých umístěních: zatím jen jedno nastavení pro domácnost a případné pravidlo v knihovně znalostí.
