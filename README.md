# Akcie

**Appka:** https://veakwolf.github.io/akcie/ (v Browseri → Share → Add to Desktop)

## Čo appka vie

- **Čo kúpiť**: pri každej z vašich vecí najlepšia ponuka,
  obchod, kde celý zoznam vyjde najlacnejšie, porovnanie obchodov a čo končí
  dnes alebo zajtra. Veci sa vyberajú ťuknutím a sú uložené len v telefóne.
- **Všetky akcie** (úvodná obrazovka) podľa obchodu, vyhľadávanie (rozumie aj iným tvarom slov: „kurča“
  nájde „kuracie“), cena za kg/l, „najlacnejšie“, „končí zajtra“.
- **Filtre** (rýchle filtre, kategória, zoradenie) sú pod tlačidlom vedľa
  vyhľadávania; číslo ukazuje, koľko je zapnutých.
- Ceny len s kartou („len s Clubcard“…) majú štítok priamo pri cene.
- Ak leták obchodu ešte nie je spracovaný, appka ho menuje.
- Detail akcie má **graf ceny** z predošlých letákov.
- **Nastavenia** (ozubené koliesko): zamestnanecká karta Tesco, či počítať
  s cenami na karty obchodov, obchody, kam
  chodíš (ostatné sa skryjú), tmavý / svetlý vzhľad.
- **Režim v obchode** v Nákupe: väčšie riadky, poradie podľa uličiek,
  odškrtnuté idú do „V košíku“ a displej nezhasne.
- História cien a detail akcie (spodný panel).
- Prepínač **tento / budúci týždeň** (keď sú budúce letáky už zverejnené).
- **Môj zoznam** – nákupný zoznam uložený v telefóne.
- **Spoločný zoznam** – zdieľaný cez Supabase, pripája sa kódom alebo
  pozvánkou. Schéma databázy je v [`db/schema.sql`](db/schema.sql). Zdieľa sa
  len nákupný zoznam.
- Akcie „pri kúpe od 2 ks“ sa do nákupu pridajú rovno s 2 ks; pri menšom počte
  appka upozorní a počíta bežnú cenu.
- Skončené akcie sú skryté (tlačidlo „Zobraziť skončené“ pod obchodom).
- **Funguje aj offline** – `docs/sw.js` si v telefóne drží appku a posledné
  akcie. Online sa všetko berie najprv zo siete (max. 4 s), takže zmeny sa
  prejavia hneď.

Appka je `docs/index.html` + `docs/sw.js` (GitHub Pages z priečinka `docs/`).
Pred zmenou appky spusti testy: `cd tests`, `npm install`,
`npx playwright install chromium`, `npm test`. Testy spracovania:
`python tests/test_ai.py`.

## Odkiaľ sú dáta

1. **Každé ráno (~6:17)** GitHub Action „Stiahnuť letáky“
   (`.github/workflows/letaky.yml`) spustí `scripts/fetch.py`:
   - stiahne letáky Tesco, Billa a Lidl (PDF), vytiahne text strán s
     potravinami do `weeks/<dátum>/<obchod>/`; keď sú zverejnené, aj budúce
     letáky Tesco a Billa (`tesco_next`, `billa_next`),
   - Biedronka: leták je len v obrázkoch, ukladajú sa obrázky strán (aj „fresh“ leták) a AI číta akcie z nich,
   - Kaufland berie priamo z predajne.kaufland.sk (`scripts/kaufland_web.py`,
     bez AI) – aktuálny aj budúci týždeň; nespotrebný tovar (Silvercrest,
     Livarno, dózy, formy…) sa vyhadzuje,
   - leták, ktorý sa nezmenil, sa len prevezme z predošlého dňa, takže nové
     AI spracovanie netreba; keď obchod vymení PDF pod tou istou adresou, text sa
     stiahne nanovo a AI spracuje len zmenené strany,
   - keď obchod neodpovie (Tesco občas vráti GitHubu 403), skúsi to ešte 2× a
     potom ponechá včerajšiu kópiu, ak ešte platí,
   - obrázky strán (Lidl) idú do vetvy `stranky`, ktorá sa zakaždým prepíše.
2. **AI spracovanie** („spracuj akcie“) robí hneď po stiahnutí ten istý GitHub
   Action cez DeepSeek API (`scripts/ai.py`), PC nemusí byť zapnuté. Kľúč je v
   GitHub secrets ako `DEEPSEEK_API_KEY`. Číta len nové strany; čo sa nepodarí,
   skúsi pri ďalšom spustení. Záloha: v aplikácii Claude napíš „spracuj akcie“.
   Z textu a obrázkov
   letákov vytiahne akcie do `ai.jsonl` podľa [`AGENTS.md`](AGENTS.md) a
   [`SPRACOVANIE.md`](SPRACOVANIE.md). Berie sa len spotrebný tovar
   (potraviny, nápoje, drogéria, čistiace prostriedky).
3. `scripts/merge.py` skontroluje riadky, dopočíta cenu za kg/l, vyhodí
   Kaufland akcie, ktoré sú rovnaké v aktuálnom aj budúcom týždni, aktualizuje
   históriu cien (`docs/history.json`) a zapíše `docs/deals.json`. Keď je
   všetko spracované, má `"complete": true`. História páruje produkty podľa
   slov v názve (v ľubovoľnom poradí) a veľkosti balenia.

Kým AI spracovanie neprebehne, appka ukazuje len základný zoznam z pravidiel
(`scripts/rules.py`) a Kaufland.

## Fotky produktov

- Kaufland: fotka priamo z jeho webu (ranný Action).
- Ostatné obchody: `scripts/tesco_images.py` vyhľadá produkt v Tesco e-shope a
  URL fotky uloží do `docs/images.json`. Tesco blokuje servery GitHubu, preto sa
  spúšťa na domácom PC: `git pull` a potom `python scripts/tesco_images.py --push`.
  Pri slabej zhode sa fotka nedá.

## Keď niečo nefunguje

- GitHub pošle e-mail, keď sa niektoré strany nepodarilo prečítať (napr. prázdny
  kredit DeepSeek). Dôvod je v kroku „Read the new pages with DeepSeek“.

- **GitHub → Actions → Stiahnuť letáky → Run workflow** spustí sťahovanie ručne.
- Chyby jednotlivých obchodov sú v `weeks/<dátum>/status.json`. Ak obchod zmení
  web, treba upraviť príslušnú funkciu `find_*` v `scripts/fetch.py`
  (Kaufland: `scripts/kaufland_web.py`).
- `python3 scripts/merge.py` skontroluje a znova zloží `docs/deals.json`.

## Na neskôr

- Upozornenia na moje veci (týždenný e-mail alebo notifikácia).

Údaje pochádzajú z verejne dostupných letákov a webov obchodov a sú len na
osobné použitie.
