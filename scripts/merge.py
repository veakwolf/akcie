"""Validate the AI-extracted deals and publish docs/deals.json.

Each store folder of the latest week may contain ai.jsonl (one deal per line,
written during the weekly chat). Stores without ai.jsonl fall back to the
rule-based parser so the app never goes empty.

Run:  python3 scripts/merge.py            (latest week)
      python3 scripts/merge.py weeks/2026-11-04
"""
import datetime as dt
import difflib
import json
import pathlib
import re
import sys
import unicodedata

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import kaufland_web  # noqa: E402
import rules  # noqa: E402

CATEGORIES = ["Ovocie a zelenina", "Mäso a ryby", "Mliečne a vajcia", "Pečivo", "Trvanlivé potraviny",
              "Sladké a slané", "Nápoje", "Alkohol", "Mrazené", "Drogéria a čistenie", "Ostatné"]

SIZE = re.compile(r"(?<![\d×x] )(?<![\d,.])(\d+(?:[,.]\d+)?)\s?(kg|g|ml|l)\b", re.I)
EXPLICIT = re.compile(r"1\s?(kg|l)\s?=\s?(\d+(?:[,.]\d+)?)", re.I)
WASHES = re.compile(r"(\d+)\s?(?:praní|pracích dávok|PD)\b", re.I)


def unit_price(unit, price):
    """Price per kg / l / wash from the pack size text. Returns (value, basis) or (None, None).

    Only unambiguous cases: an explicit "1 kg = 4,48", "cena za 100 g", or one plain size
    ("500 g", "0,75 l"). Multipacks ("10 × 0,5 l") and ranges ("385–450 g") are skipped,
    because the flyer price is often per piece there.
    """
    u = (unit or "").replace("\u00a0", " ")
    m = EXPLICIT.search(u)
    if m:
        return round(float(m.group(2).replace(",", ".")), 2), m.group(1).lower()
    if re.search(r"cena za 100 ?g", u, re.I):
        return round(price * 10, 2), "kg"
    if re.search(r"cena za 1 ?kg|^1 ?kg\b", u, re.I):
        return round(price, 2), "kg"
    w = WASHES.search(u)
    if w and int(w.group(1)) > 0:
        return round(price / int(w.group(1)), 3), "pranie"
    if re.search(r"[×x]\s?\d|\d\s?[–-]\s?\d+\s?(g|kg|ml|l)\b", u, re.I):
        return None, None
    sizes = SIZE.findall(u)
    if len(sizes) != 1:
        return None, None
    qty, unit_ = float(sizes[0][0].replace(",", ".")), sizes[0][1].lower()
    factor = {"g": 1000, "kg": 1, "ml": 1000, "l": 1}[unit_]
    if qty <= 0:
        return None, None
    basis = "kg" if unit_ in ("g", "kg") else "l"
    return round(price / qty * factor, 2), basis


def _norm(s):
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(s.replace("&", "a").split())


def match_category(value):
    """Tolerate small spelling slips ("Ovocie a zeleniny") instead of dumping them into Ostatné."""
    if value in CATEGORIES:
        return value
    by_norm = {_norm(c): c for c in CATEGORIES}
    hit = difflib.get_close_matches(_norm(value), list(by_norm), n=1, cutoff=0.8)
    return by_norm[hit[0]] if hit else "Ostatné"


def check(row):
    """Return (clean_row, None) or (None, reason)."""
    try:
        name = " ".join(str(row["name"]).split())
        price = round(float(row["price"]), 2)
        old = row.get("old_price")
        old = round(float(old), 2) if old not in (None, "") else None
        club = row.get("club_price")
        club = round(float(club), 2) if club not in (None, "") else None
    except (KeyError, TypeError, ValueError) as e:
        return None, f"bad field: {e}"
    if not name or len(name) < 3:
        return None, "missing name"
    if not 0.01 <= price <= 2000:
        return None, f"price out of range: {price}"
    if old is not None and old <= price:
        return None, f"old_price {old} <= price {price}"
    disc = row.get("discount")
    if old:
        calc = round((1 - price / old) * 100)
        disc = calc if disc in (None, "") or abs(int(disc) - calc) > 3 else int(disc)
    cat = match_category(row.get("category"))
    return dict(name=name, brand=row.get("brand") or None, unit=(row.get("unit") or "").strip(),
                price=price, old_price=old, discount=disc, club_price=club, category=cat,
                note=row.get("note") or None, valid_from=row.get("valid_from"), valid_to=row.get("valid_to"),
                page=row.get("page"), **_image(row.get("image"))), None


def _image(url):
    """Optional product photo (only https URLs from the stores' own websites)."""
    return {"image": url} if isinstance(url, str) and url.startswith("https://") else {}


HISTORY = ROOT / "docs" / "history.json"
IMAGES = ROOT / "docs" / "images.json"
_STOP = {"a", "s", "so", "z", "zo", "v", "vo", "na", "do", "pre", "bez", "alebo", "rozne", "druhy", "vybrane", "ks",
         "g", "kg", "ml", "l", "cl", "x", "tesco", "billa", "lidl", "kaufland", "clever", "pilos", "akcia",
         "cena", "za", "balenie", "bal", "cca", "xxl", "mix", "chute", "slovenska", "finest", "premium", "classic"}


def _tokens(s):
    s = "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")
    return {w for w in re.findall(r"[a-z]+", s) if len(w) > 1 and w not in _STOP}


def add_images(deals):
    """Give deals without their own photo one from another deal or from docs/images.json (Tesco e-shop).

    Any store's photo of a matching product will do (a Billa salami may show Kaufland's or Tesco's)."""
    pool = [(_tokens(f"{d['name']} {d.get('brand') or ''}"), d["image"]) for d in deals if d.get("image")]
    if IMAGES.exists():
        for k, e in json.loads(IMAGES.read_text(encoding="utf-8")).items():
            if e.get("url"):
                pool.append((_tokens(k) | _tokens(e.get("match")), e["url"]))
    pool = [(toks, url) for toks, url in pool if toks]
    given = 0
    for d in deals:
        if d.get("image"):
            continue
        want = _tokens(f"{d['name']} {d.get('brand') or ''}")
        if not want:
            continue
        first = next(iter(_tokens(d["name"].split()[0])), None) if d["name"].split() else None
        best, url = 0, None
        for toks, u in pool:
            hit = len(want & toks)
            if not hit:
                continue
            s = hit / len(want) - 0.05 * len(toks - want) / len(toks)  # prefer candidates without extra words
            if first and first not in toks:
                s *= 0.8  # the first word is usually the brand or the main noun
            if s > best:
                best, url = s, u
        if best >= 0.6:
            d["image"] = url
            given += 1
    return given


PCT = re.compile(r"(\d+(?:[,.]\d+)?)\s?%")
SIZE_KEY = re.compile(r"(\d+(?:\.\d+)?)\s?(kg|g|ml|l|ks)\b")


def _size_key(unit):
    """Pack size in one spelling: "1 kg" / "1000 g" -> "1000g", "0,5 l" -> "500ml", "10 ks" -> "10ks"."""
    u = _norm(unit).replace(",", ".")
    m = SIZE_KEY.search(u)
    if not m:
        return u
    qty, unit_ = float(m.group(1)), m.group(2)
    if unit_ in ("kg", "l"):
        qty, unit_ = qty * 1000, "g" if unit_ == "kg" else "ml"
    return f"{qty:g}{unit_}"


def _hist_key(store, name, brand, unit):
    """Store + the product's words in any order + pack size, so small wording changes between flyers
    ("Maslo Tatranské 82 %" vs "Tatranské maslo 82%") still find the earlier prices."""
    text = f"{name} {brand or ''}"
    words = _tokens(text) | {p.replace(",", ".") + "%" for p in PCT.findall(text)}
    return f"{store}|{' '.join(sorted(words)) or _norm(name)}|{_size_key(unit)}"


def hist_keys(d):
    """The key a deal is saved under, then the key without the brand (older entries were saved by name only)."""
    keys = [_hist_key(d["store"], d["name"], d.get("brand"), d.get("unit")),
            _hist_key(d["store"], d["name"], None, d.get("unit"))]
    return list(dict.fromkeys(keys))


def _migrate(hist):
    """history.json before version 2 used "store|name|unit" keys: move the rows to the new keys."""
    if hist.get("_v") == 2:
        return hist
    new = {"_v": 2}
    for key, rows in hist.items():
        parts = key.split("|")
        if len(parts) < 3 or not isinstance(rows, list):
            continue
        nk = _hist_key(parts[0], "|".join(parts[1:-1]), None, parts[-1])
        by_date = {r[0]: r for r in new.get(nk, [])}
        for r in rows:
            if r[0] not in by_date or r[1] < by_date[r[0]][1]:
                by_date[r[0]] = r
        new[nk] = sorted(by_date.values())
    return new


def update_history(deals):
    """Remember each flyer's price per product, and attach a short summary of earlier flyers to each deal.

    history.json: {"_v": 2, key: [[valid_from, price, unit_price], ...]} with one entry per flyer (by start date).
    """
    hist = _migrate(json.loads(HISTORY.read_text(encoding="utf-8")) if HISTORY.exists() else {})
    written = set()  # (key, valid_from) set in this run: a second deal with the same key keeps the lower price
    for d in deals:
        if not d.get("valid_from"):
            continue
        key, vf = hist_keys(d)[0], d["valid_from"]
        rows = hist.setdefault(key, [])
        same = [r for r in rows if r[0] == vf]
        if (key, vf) in written and same and same[0][1] <= d["price"]:
            continue
        rows[:] = [r for r in rows if r[0] != vf] + [[vf, d["price"], d.get("unit_price")]]
        rows.sort()
        del rows[:-60]  # about a year
        written.add((key, vf))
    for d in deals:
        by_date = {}
        for key in hist_keys(d):
            for r in hist.get(key, []):
                if d.get("valid_from") and r[0] < d["valid_from"] and (r[0] not in by_date or r[1] < by_date[r[0]][1]):
                    by_date[r[0]] = r
        earlier = sorted(by_date.values())
        if earlier:
            d["hist"] = dict(n=len(earlier), min=min(r[1] for r in earlier), last=earlier[-1][1], since=earlier[0][0],
                             pts=[[r[0], r[1]] for r in earlier[-11:]])  # for the price chart in the app
    HISTORY.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def drop_repeats(deals):
    """Kaufland's long-running offers (e.g. a month of Christmas baking) are listed on both its current and
    next-week page. Keep one copy: drop the next-week row when the current row is the same product at the
    same price and its dates already cover the next-week ones."""
    current = {}
    for d in deals:
        if not d["upcoming"]:
            current.setdefault((d["store"], _norm(d["name"]), d["price"]), []).append(d)
    out, dropped = [], 0
    for d in deals:
        if d["upcoming"] and any((c["valid_from"] or "") <= (d["valid_from"] or "") and (c["valid_to"] or "") >= (d["valid_to"] or "")
                                 for c in current.get((d["store"], _norm(d["name"]), d["price"]), [])):
            dropped += 1
            continue
        out.append(d)
    return out, dropped


def main():
    week = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else sorted(p for p in (ROOT / "weeks").iterdir() if p.is_dir())[-1]
    fallback = rules.build(week)
    stores, deals, report = fallback["stores"], [], []
    any_ai, complete = False, True
    for store_dir in sorted(p for p in week.iterdir() if p.is_dir() and (p / "meta.json").exists()):
        meta = json.loads((store_dir / "meta.json").read_text(encoding="utf-8"))
        store, ai = meta["store"], store_dir / "ai.jsonl"
        upcoming = store_dir.name.endswith("_next")
        from_web = meta.get("source") == "web"  # Kaufland: saved rows get the current filter again
        if not ai.exists():
            complete = False
            rows = [d for d in fallback["deals"] if d["_dir"] == store_dir.name]
            deals += rows
            report.append(f"{store_dir.name}: no ai.jsonl, using {len(rows)} rule-based deals")
            if not upcoming:
                stores[store]["todo"] = len(meta["pages_kept"])  # the app names stores that aren't ready
            continue
        any_ai = True
        ok, bad, seen = 0, [], set()
        for n, line in enumerate(ai.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                row, why = check(json.loads(line))
            except json.JSONDecodeError as e:
                row, why = None, f"invalid JSON: {e}"
            if not row:
                bad.append(f"  line {n}: {why}")
                continue
            if from_web:
                row = kaufland_web.clean(row, rules.categorize)
                if not row:
                    continue
            key = (row["name"].lower(), row["price"])
            if key in seen:
                continue
            seen.add(key)
            row["valid_from"] = row["valid_from"] or meta.get("valid_from")
            row["valid_to"] = row["valid_to"] or meta.get("valid_to")
            deals.append(dict(store=store, upcoming=upcoming, **row))
            ok += 1
        done = sorted({int(p) for p in ([] if not (store_dir / "ai_pages.txt").exists() else
                                        (store_dir / "ai_pages.txt").read_text().split())})
        missing = [p for p in meta["pages_kept"] if p not in done]
        complete = complete and not missing
        if missing and not upcoming:
            stores[store]["todo"] = len(missing)
        # A page marked done without a single deal although it prints several offers was probably skipped.
        used = {d.get("page") for d in deals if d["store"] == store and d["upcoming"] == upcoming}
        empty = [p for p in done if p not in used and (store_dir / f"pages/p{p:03d}.txt").exists()
                 and len(re.findall(r"Bežná cena|−\d+ ?%", (store_dir / f"pages/p{p:03d}.txt").read_text(encoding="utf-8"))) >= 4]
        if empty:
            report.append(f"  check: pages with offers but no deals: {empty}")
        report.append(f"{store_dir.name}: {ok} deals, {len(bad)} rejected"
                      + (f", pages NOT processed: {missing}" if missing else ", all pages processed"))
        report += bad[:15]
    deals, dropped = drop_repeats(deals)
    if dropped:
        report.append(f"{dropped} next-week rows dropped: same offer already in the current week")
    for d in deals:
        d.pop("_dir", None)
        d["unit_price"], d["unit_basis"] = unit_price(d.get("unit"), d["price"])
    report.append(f"photos: {add_images(deals)} deals got a photo from another store")
    if any_ai:  # only learn prices from the checked AI list, not the rough fallback
        update_history(deals)
    out = dict(week=week.name, generated=dt.datetime.now().isoformat(timespec="seconds"),
               source="ai" if any_ai else "rules", complete=complete, stores=stores, deals=deals)
    (ROOT / "docs" / "deals.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("\n".join(report))
    print(f"TOTAL {len(deals)} deals -> docs/deals.json ({'all flyers processed' if complete else 'NOT all flyers processed yet'})")


if __name__ == "__main__":
    main()
