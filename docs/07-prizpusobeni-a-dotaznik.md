# Přizpůsobení aplikace a úvodní dotazník

> Stav: **implementováno** ve větvi `feat/prizpusobeni` (2026-11-28). Rozhodnutí a odchylky od tohoto návrhu jsou v `docs/adr/0002-prizpusobeni-a-dotaznik.md`; kde se liší, platí ADR a kód. Hlavní rozdíly: moduly jsou samostatné přepínače `modules.*` (ne seznam `modules.enabled`), otázka „různě podle místa“ nastaví podrobnost „důležité zvlášť“ a založí vypnutou šablonu pravidla, a navíc přibyly doplňující otázky k zatřídění (viz ADR, bod 6).

## 1. Proč

Cíl projektu je, aby se databáze věcí v domě dala **snadno naplnit hlasem, fotkou a textem**. Stavební kameny už existují (asistent, čtení fotek, „Jsem tady“, knihovna znalostí, registr nastavení). Chybí vrstva, která je **poskládá podle toho, jak konkrétní domácnost svůj majetek vede**:

- Po vytvoření administrátora (`SetupPage`) končí uživatel na prázdném přehledu. Žádný průvodce, žádná kostra domu.
- Nastavení má ~100 technických položek v jednom seznamu. Kdo neví, co je `ai.trust_level`, nic nepřizpůsobí.
- Chování AI je zčásti natvrdo v `SYSTEM_BASE` (`ai/agent.py`), např. „značku a model dávej do polí, ne do názvu“ – někomu to nevyhovuje a nejde to změnit jinak než volným textem.
- Formulář věci má ~25 polí pro každého, přehled má pevné dlaždice, hlavní akce je vždy „Přidat z fotky“.
- AI neví, **jak podrobně** má evidovat. Někdo chce „krabice Vánoce“, jiný každou ozdobu zvlášť. Dnes to rozhoduje model náhodně.

## 2. Princip řešení

**Dotazník není nová logika, je to generátor předvoleb.** Odpovědi → deterministická tabulka pravidel v kódu → *plán*:

1. hodnoty v **registru nastavení** (existující i nové klíče),
2. záznamy v **knihovně znalostí** (pravidla pro AI),
3. **kostra domu a kategorií** jako balíček změn (jde vrátit zpět),
4. **profil** (4 skóre) – jen pro zobrazení a doporučení.

Plán se před použitím ukáže („Tohle nastavím“), každou položku jde odškrtnout. Vše se dá později změnit v Nastavení a dotazník jde spustit znovu (ukáže rozdíl proti aktuálnímu stavu). Vyhodnocení **nepoužívá AI** – funguje bez API klíče, je předvídatelné a testovatelné.

Dvě úrovně:
- **Domácnost** (vyplní admin, jednou): otázky 1–12.
- **Osobní** (každý uživatel, i partnerka): otázky 13–16; ukládá se do nastavení se `scope="user"`.

## 3. Profily („jak vedeš svůj majetek“)

Výsledek je mix, ne škatulka – zobrazí se jako čtyři pruhy a jedna věta shrnutí.

| Profil | Co chce | Co mu aplikace přizpůsobí |
|---|---|---|
| **H – Hledač** | Rychle najít, kde co je | Minimum polí, evidence po krabicích, fotky polic, hledání a hlas na prvním místě |
| **S – Skladník** | Mít přehled o zásobách | Množství, jednotky, minimální zásoba, expirace, upozornění, (nákupní seznam) |
| **M – Správce majetku** | Hodnota, záruky, doklady | Ceny, sériová čísla, účtenky, záruky, (pojistný report) |
| **O – Organizátor** | Pořádek, vyřazování | Domovská místa, nezařazené, nepoužívané věci, plán uložení, inventura |

## 4. Dotazník

Pravidla: jedna otázka na obrazovku, velké dlaždice na klepnutí, ukazatel postupu, **Zpět** a **Přeskočit** (= výchozí hodnota) vždy dostupné. Cíl: do 3 minut.
Značení dopadu: ✔ = klíč v registru už existuje, ＋ = nový klíč, 📚 = záznam do knihovny znalostí, 🏠 = balíček změn (struktura).

### A. Cíl a rozsah (domácnost)

**1. Proč si chcete věci evidovat?** *(více možností, nejvýš 3)*
- a) Abych rychle našel, kde co je → H+2
- b) Abych věděl, co dochází a co mám v zásobě → S+2
- c) Kvůli hodnotě, zárukám a pojištění → M+2
- d) Chci si udělat pořádek a zbavit se zbytečností → O+2
- e) Půjčuji věci a chci vědět komu → O+1, M+1
- f) Čeká mě stěhování / rekonstrukce → O+1, H+1

Dopad: ＋ `ui.dashboard_widgets`, ＋ `modules.enabled` (zásoby, záruky, zápůjčky, úklid), pořadí doporučení na konci.

**2. Co všechno budete evidovat?** *(více možností)*
Nářadí a dílna · Elektronika a kabely · Kuchyň a nádobí · Zásoby (potraviny, drogerie) · Oblečení a obuv · Sezónní věci (sport, Vánoce, kempování) · Dokumenty a doklady · Knihy a hry · Dětské věci · Zahrada · Auto a kolo · Hobby a sbírky

Dopad: 🏠 startovní strom kategorií (jen zaškrtnuté oblasti; u „Zásoby“ S+1, u „Dokumenty“ a „Elektronika“ M+1).

**3. Jak podrobně chcete evidovat?**
- a) Stačí krabice a police – „Krabice Vánoce“, obsah jen fotkou → H+2
- b) Důležité věci zvlášť, drobnosti hromadně („Šroubky – směs“) → H+1, O+1 *(výchozí)*
- c) Každou věc zvlášť, včetně počtu kusů → S+1, M+1
- d) Různě podle místa (v dílně detailně, na půdě po krabicích)

Dopad: ＋ `items.granularity` = `container | important | everything`; u d) 📚 pravidla po místnostech (doplňující otázka „kde detailně?“). Řídí prompt pro čtení fotek i asistenta – viz §6.1.

**4. Kolik údajů chcete u věci vyplňovat?**
- a) Jen název a místo → H+2
- b) Název, místo, kategorie, fotka *(výchozí)*
- c) Navíc značka, model, cena, záruka → M+2
- d) Všechno, co jde → M+2, S+1

Dopad: ＋ `ui.item_fields` = `minimal | standard | full` (viditelnost polí ve formuláři a detailu), ✔ `items.require_category` (zapne se u c, d).

### B. Dům a pořádek (domácnost)

**5. Kde věci máte?**
Byt · Dům · Dům s dílnou / garáží / zahradou · Více míst (chata, sklep jinde, garáž u rodičů)

Dopad: 🏠 kořen stromu umístění (jedna nebo více budov).

**6. Které prostory chcete založit?** *(zaškrtávací seznam, předvyplněný podle ot. 5)*
Předsíň · Kuchyň · Obývací pokoj · Ložnice · Dětský pokoj · Pracovna · Koupelna · Komora / spíž · Sklep · Půda · Garáž · Dílna · Zahradní domek · + vlastní

Dopad: 🏠 místnosti jako `create_location` (druh `room`) v jednom balíčku změn. Nábytek a police se nezakládají – ty vzniknou při obchůzce (§6.2).

**7. Mají u vás věci své stálé místo?**
- a) Ano, většinou → O+1
- b) Zčásti *(výchozí)*
- c) Spíš ne, často hledám → H+1, O+2

Dopad: ＋ `items.use_home_location` (a: zapnuto, AI při zakládání vyplní domovské místo a hlídá „není na svém místě“); u c) doporučení Plán uložení a nabídka pravidel typu „co kam patří“ 📚.

**8. Značíte krabice a police?**
- a) Ano, chci tisknout QR štítky → O+1
- b) Jen popisky rukou / fixou
- c) Ne *(výchozí)*

Dopad: ＋ `modules.enabled` ± `labels`; a) po založení umístění nabídka tisku, Skenovat ve spodní liště; b) 📚 „Krabice mají ručně psané popisky – přečti je z fotky a použij jako název umístění“.

### C. Práce s AI (domácnost)

**9. Kolik má AI dělat sama?**
- a) Všechno mi nejdřív ukaž ke schválení *(výchozí)*
- b) Drobnosti udělej sama, větší změny ukaž
- c) Dělej vše, vrátit to umím

Dopad: ✔ `ai.trust_level` = `ask | auto_small | auto_all`. (Mazání a slučování kategorií se potvrzuje vždy, to dotazník nemění.)

**10. Když si AI není jistá (kam věc patří, jak se jmenuje)?**
- a) Ať se zeptá *(výchozí)*
- b) Ať odhadne a označí „ke kontrole“ – projdu to později

Dopad: ＋ `ai.uncertainty` = `ask | guess_and_flag`. Varianta b) je důležitá pro diktování bez rukou a dávkové focení (§6.3).

**11. Jak pojmenovávat věci?**
- a) Stručně: „Kladivo“ → H+1
- b) Popisně: „Kladivo zámečnické 500 g“ *(výchozí)*
- c) Se značkou: „Kladivo Narex 500 g“ → M+1

Dopad: ＋ `ai.naming_style` = `short | descriptive | branded`. Nahrazuje natvrdo psanou větu v `SYSTEM_BASE`.

**12. O čem chcete vědět?** *(více možností)*
Dochází zásoba (S+1) · Blíží se expirace (S+1) · Končí záruka (M+1) · Věc je dlouho půjčená (O+1) · Věc jsem dlouho nepoužil (O+1) · Nic, jen hledám (H+1)

Dopad: ✔ `notifications.low_stock`, ✔ `notifications.expiry_days`, ✔ `notifications.warranty_days`, ＋ `ui.dashboard_widgets`; ✔ `items.show_prices` (vypne se, když není zvoleno nic z M a v ot. 4 je a/b).

### D. Osobní (každý uživatel)

**13. Jak budete věci nejčastěji zadávat?**
Fotit · Diktovat · Psát · Jak kdy

Dopad: ＋ `ui.primary_input` = `photo | voice | text | mixed` – hlavní tlačítko na přehledu a prostřední tlačítko spodní lišty; ✔ `voice.speak_replies`.

**14. Kdy budete evidovat?**
- a) Jednou to projdu celé, místnost po místnosti
- b) Průběžně po troškách, když něco držím v ruce
- c) Obojí *(výchozí)*

Dopad: a/c → po dotazníku nabídka **Obchůzky** (§6.2); b/c → **Rychlý příjem** (§6.4) na přehledu.

**15. Na čem budete aplikaci používat?**
Hlavně telefon · Hlavně počítač · Obojí

Dopad: ✔ `ui.default_view` (telefon → `cards`, počítač → `table`), ✔ `ui.density`.

**16. Pracujete u toho v dílně / v rukavicích / se špinavýma rukama?**
Ano · Ne

Dopad: ✔ `ui.large_buttons`; při „Ano“ + diktování ✔ `voice.speak_replies = always`.

### Vyhodnocení
- Skóre H/S/M/O se sečtou a normalizují na 0–100 %. Shrnutí: nejsilnější profil + druhý, pokud má aspoň 70 % prvního („Hledač se sklonem k pořádku“).
- Obrazovka výsledku: profil, seznam „Tohle nastavím“ (nastavení · pravidla · struktura, každé s přepínačem), tlačítka **Použít** a **Upravit odpovědi**.
- Konflikty řeší pevné pořadí: přímá odpověď na konkrétní otázku má přednost před odvozením z profilu.

## 5. Doporučení podle profilu (co aplikace nabídne po dotazníku)

| Profil | První kroky | Co schovat |
|---|---|---|
| Hledač | Obchůzka po krabicích: vyfoť krabici, řekni název, hotovo. Štítky jen když chce. | Ceny, záruky, minimální zásoby, většinu polí |
| Skladník | Začni spíží a drogerií; u spotřebních věcí rovnou množství a minimum. Týdenní „co dochází“. | Sériová čísla, hodnoty |
| Správce majetku | Začni elektronikou a spotřebiči: fotka věci + typového štítku + účtenky. | Nic, plný formulář |
| Organizátor | Začni nejhorším místem: fotka hromady → plán uložení. Měsíční „nezařazené“ a „nepoužívané“. | Ceny (pokud nechce) |

## 6. Nové funkce (mimo dotazník), seřazené podle přínosu pro plnění databáze

### 6.1 Úroveň podrobnosti (`items.granularity`)
Čtení fotek i asistent dostanou jednu z pevných vět (ne volný text, takže žádné riziko podstrčeného pokynu):
- `container`: „Nevypisuj jednotlivé drobnosti. Krabici / zásuvku zapiš jako umístění, obsah shrň do poznámky.“
- `important`: „Samostatné předměty zapiš zvlášť, drobný materiál sluč do jedné položky s odhadem množství.“
- `everything`: „Zapiš každou věc včetně počtu kusů.“ (tady se vyplatí doplnit dlaždice 2×2 z `01-navrh.md` §5.3, které zatím chybí)

### 6.2 Obchůzka (průvodce plněním po místnostech)
Největší páka na adopci. Vybereš místnost → aplikace vede: „Co je tu za nábytek?“ (řekni / vyfoť celek) → pro každý kus „vyfoť nebo nadiktuj obsah“ → kontrola → další. Ukazuje postup (Kuchyň 3/7 hotovo), jde kdykoli přerušit a pokračovat. Staví na existujícím „Jsem tady“, čtení fotek a kontrole nálezů; nové je jen vedení a stav rozpracovanosti.

### 6.3 Diktování bez rukou („další… další… hotovo“)
Dnes rozpoznávání skončí po první větě (`continuous = false` ve `voice.ts`). Nový režim: mikrofon zůstává zapnutý, každá věta přibude do konceptu na obrazovce, „oprav poslední“, „hotovo“ → jeden balíček změn. S `ai.uncertainty = guess_and_flag` se AI neptá a nejisté položky označí.

### 6.4 Rychlý příjem (zachyť teď, roztřiď později)
Jedno klepnutí = fotka nebo hlasová poznámka uložená bez čekání na AI. Zpracuje se dávkově (šetří limity free tieru), večer projdeš kontrolu na počítači. Přirozeně navazuje na chybějící offline frontu.

### 6.5 Viditelnost polí a přizpůsobený přehled
`ui.item_fields` schová pole ve formuláři a detailu (data zůstávají). `ui.dashboard_widgets` a `ui.primary_input` určí dlaždice a hlavní tlačítko přehledu.

### 6.6 Jednoduché / pokročilé nastavení
`SettingDef.tags` už existuje – označit ~15 položek jako `basic` a stránku Nastavení otevírat v jednoduchém režimu.

### 6.7 Učení ze zvyků
Dotazník je jednorázový, zvyky se mění. Když uživatel při kontrole opakovaně opraví totéž (kabely vždy přesune do krabice Elektro, názvy zkracuje), asistent nabídne pravidlo do knihovny znalostí. Mechanismus `add_knowledge` s potvrzením už existuje; chybí jen sledování opakovaných oprav. Pravidlo se odvozuje z **akcí uživatele**, nikdy z textu na fotkách.

### 6.8 Zdraví inventáře
Jedno číslo a tři úkoly na dnes („6 věcí bez místa“, „Garáž nezkontrolovaná 8 měsíců“), váhy podle profilu.

## 7. Jak se to udělá

| Vrstva | Co vznikne |
|---|---|
| **Služba** `services/onboarding.py` | Definice dotazníku v kódu (verzovaná, texty přes i18n klíče); čistá funkce `evaluate(answers) → Plan`; `preview()` vrátí rozdíl proti aktuálnímu stavu; `apply()` volá existující služby nastavení a znalostí a pro strukturu vytvoří balíček změn (stejné operace `create_location` / `create_category` jako AI → undo zdarma). Vše s `ActorContext`, `source = ui`. |
| **DB** (Alembic) | Tabulka `onboarding_responses` (id, user_id – NULL = domácnost, verze dotazníku, `answers` jsonb, `profile` jsonb, `applied_at`). Žádné jiné změny schématu. |
| **Registr nastavení** | Nové klíče: `items.granularity`, `items.use_home_location`, `ui.item_fields`, `ui.primary_input`, `ui.dashboard_widgets`, `modules.enabled`, `ai.uncertainty`, `ai.naming_style`. Výchozí hodnoty = dnešní chování, takže bez dotazníku se nic nezmění. |
| **API** | `GET /onboarding/questionnaire`, `POST /onboarding/preview`, `POST /onboarding/apply`, `GET /onboarding/status`. Tenké routery, problem+json. |
| **AI** | `build_system_prompt` a prompt pro fotky skládají věty podle výčtových hodnot (`naming_style`, `granularity`, `uncertainty`); pevná věta o názvech ze `SYSTEM_BASE` se přesune tam. |
| **Web** `features/onboarding/` | Průvodce (krok = otázka), obrazovka výsledku; vstupy: po `SetupPage`, pruh na přehledu „Dokonči nastavení (3 min)“, Nastavení → „Spustit průvodce znovu“. Osobní část se nabídne každému novému uživateli při prvním přihlášení. |
| **Testy** | Tabulkové testy pravidel (odpověď → očekávaný plán), integrační test `apply` + vrácení struktury, test, že výchozí odpovědi nemění chování; web: průchod průvodcem; Playwright 1440 / 390 px. |

### Navržené pořadí
1. **Dotazník + vyhodnocení + existující klíče + kostra domu a kategorií** – malé PR, užitek hned.
2. **Nové klíče spotřebované v UI** (pole formuláře, přehled, hlavní tlačítko, jednoduché nastavení).
3. **Chování AI** (podrobnost, nejistota, názvy) + evaluační fotky pro každou úroveň podrobnosti.
4. **Obchůzka a diktování bez rukou** – největší přínos pro plnění, ale i nejvíc práce.
5. **Rychlý příjem, učení ze zvyků, zdraví inventáře.**

## 8. Otevřené otázky
- Má dotazník vyplňovat i partnerka (domácí část), nebo jen osobní čtyři otázky? *(Návrh: jen osobní.)*
- Otázka 3 d) „různě podle místa“ – stačí pravidla v knihovně znalostí, nebo má mít podrobnost každé umístění zvlášť (dědičně ve stromu)? *(Návrh: nejdřív knihovna, pole na umístění až když to nebude stačit.)*
- Moduly Zápůjčky, Nákupní seznam a Pojistný report zatím neexistují – dotazník o ně jen projeví zájem a určí, co stavět dřív.
