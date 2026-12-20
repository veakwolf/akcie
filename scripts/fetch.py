"""Weekly flyer fetcher.

Finds the current Tesco (hypermarket), Billa and Lidl flyers, downloads the PDFs,
extracts the text of food pages into weeks/<date>/<store>/, and writes a
rule-based fallback docs/deals.json so the app has data even before the
weekly AI pass.

Run:  python3 scripts/fetch.py            (uses today's date)
      python3 scripts/fetch.py --local tesco=a.pdf billa=b.pdf lidl=c.pdf
"""
import datetime as dt
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEEKS = ROOT / "weeks"
KEEP_DAYS = 3  # weeks/ has one folder per daily run
UA = {"User-Agent": "Mozilla/5.0 (akcie weekly flyer reader; personal use)"}

FOOD = re.compile(r"(\b\d+(?:[,.]\d+)? ?(?:g|kg|ml|l)\b|cena za|chladen|mrazen|pultov|voľn|čerstv|mäso|syr|"
                  r"jogurt|pivo|víno|káva|čokolád|ovoc|zelenin|pečivo|nápoj|prac[íi]|praní|aviváž|toaletn|"
                  r"papierov|čistiac|umývačk|šampón|sprchov|zubn|plienk|vrecia na odpad)", re.I)


def get(url, binary=False, tries=3):
    """Download a URL. Non-ASCII characters in it (Biedronka's file names contain "–") are percent-encoded;
    a refused or failed request (Tesco sometimes answers GitHub's servers with 403) is retried twice."""
    url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%~")
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                data = r.read()
            return data if binary else data.decode("utf-8", "replace")
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as e:
            code = getattr(e, "code", None)
            if attempt == tries - 1 or (code is not None and code not in (403, 408, 429) and code < 500):
                raise
            time.sleep(10 * (attempt + 1))


def iso(d):
    return d.isoformat() if d else None


# ---------------------------------------------------------------- discovery

def find_tesco(today, upcoming=False):
    html = get("https://www.tesco.sk/akciove-ponuky/letaky-a-katalogy")
    slugs = sorted(set(re.findall(r"hypermarkety/tesco-letak-(\d{4}-\d{2}-\d{2})", html)))
    if upcoming:
        future = [s for s in slugs if dt.date.fromisoformat(s) > today]
        if not future:
            return None
        slug = future[0]
    else:
        started = [s for s in slugs if dt.date.fromisoformat(s) <= today] or slugs
        slug = started[-1]
    page = get(f"https://www.tesco.sk/akciove-ponuky/letaky-a-katalogy/hypermarkety/tesco-letak-{slug}/1")
    pdf = re.search(r'"leafletUrl":"([^"]+\.pdf)"', page).group(1)
    vf = re.search(r'"validFrom":"(\d{4}-\d{2}-\d{2})', page)
    vt = re.search(r'"validTo":"(\d{4}-\d{2}-\d{2})', page)
    return dict(pdf=pdf, valid_from=vf and vf.group(1), valid_to=vt and vt.group(1),
                web=f"https://www.tesco.sk/akciove-ponuky/letaky-a-katalogy/hypermarkety/tesco-letak-{slug}/1")


def find_billa(today, upcoming=False):
    html = get("https://www.billa.sk/letaky-a-akcie/letaky").replace("\\u002F", "/")
    found = []
    for m in re.finditer(r"view\.publitas\.com/\d+/\d+/pdfs/[0-9a-f\-]+\.pdf", html):
        before = html[max(0, m.start() - 800):m.start()]
        d = re.findall(r"od (\d{1,2})\. ?(\d{1,2})\. do (\d{1,2})\. ?(\d{1,2})\. (\d{4})", before)
        if not d:
            continue
        d1, m1, d2, m2, y = map(int, d[-1])
        start = dt.date(y if m1 <= m2 else y - 1, m1, d1)
        found.append((start, dt.date(y, m2, d2), "https://" + m.group(0)))
    found = sorted(set(found))
    if upcoming:
        future = [f for f in found if f[0] > today]
        if not future:
            return None
        start, end, pdf = future[0]
    else:
        current = [f for f in found if f[0] <= today <= f[1]] or [f for f in found if f[0] > today] or found
        start, end, pdf = current[0]
    return dict(pdf=pdf, valid_from=iso(start), valid_to=iso(end), web="https://www.billa.sk/letaky-a-akcie/letaky")


def find_lidl(today, upcoming=False):
    if upcoming:
        return None  # Lidl publishes only the current flyer
    html = get("https://www.lidl.sk/c/online-letak/s10008489")
    ids = set(re.findall(r"/l/sk/letak/(online-letak-platny-od-(\d{2})-(\d{2})-(\d{4}))", html))
    dated = sorted((dt.date(int(y), int(m), int(d)), slug) for slug, d, m, y in ids)
    started = [x for x in dated if x[0] <= today] or dated
    _, slug = started[-1]
    api = json.loads(get(f"https://endpoints.leaflets.schwarz/v4/flyer?flyer_identifier={slug}&region_id=0&region_code=0"))
    f = api["flyer"]
    return dict(pdf=f["pdfUrl"], valid_from=f.get("offerStartDate") or f.get("startDate"),
                valid_to=f.get("offerEndDate") or f.get("endDate"),
                web=f"https://www.lidl.sk/l/sk/letak/{slug}/ar/0")


def find_kaufland(today, upcoming=False):
    """Kaufland's shop site lists flyer IDs (same Schwarz flyer system as Lidl); the weekly one is *_KDZ_*.
    The default store on the page is Poprad; the weekly KDZ flyer is the same nationwide."""
    html = get("https://predajne.kaufland.sk/aktualna-ponuka/letak.html")
    ids = sorted(set(re.findall(r"SK_sk_KDZ_\d+_[A-Za-z0-9\-]+", html)))
    flyers = []
    for fid in ids:
        region = fid.split("_")[3]
        f = json.loads(get(f"https://endpoints.leaflets.schwarz/v4/flyer?flyer_identifier={fid}"
                           f"&region_id={region}&region_code={region}"))["flyer"]
        start = dt.date.fromisoformat(f.get("offerStartDate") or f["startDate"])
        end = dt.date.fromisoformat(f.get("offerEndDate") or f["endDate"])
        flyers.append((start, end, f["pdfUrl"], fid, region))
    flyers.sort()
    if upcoming:
        pick = [x for x in flyers if x[0] > today]
    else:
        pick = [x for x in flyers if x[0] <= today <= x[1]] or [x for x in flyers if x[0] <= today]
        pick = pick[-1:] if pick else []
    if not pick:
        return None
    start, end, pdf, fid, region = pick[0]
    return dict(pdf=pdf, valid_from=iso(start), valid_to=iso(end),
                web=f"https://leaflets.kaufland.com/sk-SK/{fid}/ar/{region}")


FINDERS = {"tesco": find_tesco, "billa": find_billa, "lidl": find_lidl, "kaufland": find_kaufland}
# (folder, store, upcoming): current flyers plus next week's Tesco and Billa when already published.
TARGETS = [("tesco", "tesco", False), ("billa", "billa", False), ("lidl", "lidl", False),
           ("tesco_next", "tesco", True), ("billa_next", "billa", True)]
IMAGE_STORES = {"lidl"}  # text order doesn't match the price boxes: never process these pages without the image
NAMES = {"tesco": "Tesco", "billa": "Billa", "lidl": "Lidl", "kaufland": "Kaufland", "biedronka": "Biedronka"}

# ---------------------------------------------------------------- Biedronka
# Its flyers are only page images in a Flexpaper viewer (the text layer is empty), so we save the
# page images and the AI step reads the deals straight from them.
BIEDRONKA = "https://www.biedronka.sk"


def find_biedronka(today):
    """{folder: (press_url, start, end)} for the current and next weekly flyer and the current "fresh" flyer."""
    html = get(BIEDRONKA + "/sk/letaky")
    found = set()
    for pid, slug, fresh, d1, m1, d2, m2, y in re.findall(
            r"press,id,([a-z0-9]+),title,(w\d+-\d{4}-(fresh-)?letak-(\d{1,2})-(\d{1,2})-(\d{1,2})-(\d{1,2})-(\d{4}))", html):
        start = dt.date(int(y) if int(m1) <= int(m2) else int(y) - 1, int(m1), int(d1))
        found.add((bool(fresh), start, dt.date(int(y), int(m2), int(d2)), f"{BIEDRONKA}/sk/press,id,{pid},title,{slug}"))
    weekly = sorted(f for f in found if not f[0])
    fresh = sorted(f for f in found if f[0] and f[2] >= today)
    out = {}
    cur = [f for f in weekly if f[1] <= today <= f[2]]
    if cur:
        out["biedronka"] = cur[-1]
    nxt = [f for f in weekly if f[1] > today]
    if nxt:
        out["biedronka_next"] = nxt[0]
    if fresh:
        out["biedronka_fresh"] = fresh[0]
    return {k: (v[3], v[1], v[2]) for k, v in out.items()}


def biedronka_images(press_url, img_dir):
    """Download all page images of one flyer; returns the page count."""
    page = get(press_url)
    doc = re.search(r'startDocument\s*=\s*"([^"]+)"', page).group(1)
    sub = re.search(r'subfolder\s*=\s*"([^"]+)"', page).group(1)
    base = f"{BIEDRONKA}/flexpaper/view?subfolder={sub}&doc={doc}"
    pages = json.loads(get(base + "&format=json&page=1"))[0]["pages"]
    img_dir.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image
    except ImportError:
        Image = None
    import io
    for p in range(1, pages + 1):
        data = get(f"{base}&format=jpg&page={p}", binary=True)
        target = img_dir / f"p{p:03d}.jpg"
        if Image:  # ~1000 px wide; re-save smaller so the weekly image branch stays light
            Image.open(io.BytesIO(data)).convert("RGB").save(target, "JPEG", quality=72, optimize=True)
        else:
            target.write_bytes(data)
    return pages


def fetch_biedronka(today, week_dir, metas, errors):
    try:
        flyers = find_biedronka(today)
    except Exception as e:
        errors["biedronka"] = f"{type(e).__name__}: {e}"
        print(f"biedronka: FAILED {errors['biedronka']}", file=sys.stderr)
        return
    for folder in ("biedronka", "biedronka_next", "biedronka_fresh"):
        if folder not in flyers:
            print(f"{folder}: not published")
            continue
        url, start, end = flyers[folder]
        try:
            here = week_dir / folder / "meta.json"
            meta = json.loads(here.read_text(encoding="utf-8")) if here.exists() else None
            if not (meta and meta.get("pdf") == url):
                meta, _ = reuse(folder, url, week_dir)  # same flyer seen earlier: keep its AI results
            out = week_dir / folder
            if not meta:
                if out.exists():
                    shutil.rmtree(out)
                out.mkdir(parents=True)
            pages = biedronka_images(url, out / "img")  # images are not in git, so always (re)download them
            if not meta:
                meta = dict(store="Biedronka", pdf=url, valid_from=iso(start), valid_to=iso(end), web=url,
                            pages_total=pages, pages_kept=list(range(1, pages + 1)), images=True, image_only=True)
                (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
            metas[folder] = meta
            print(f"{folder}: {pages} page images, valid {iso(start)} – {iso(end)}")
        except Exception as e:
            errors[folder] = f"{type(e).__name__}: {e}"
            print(f"{folder}: FAILED {errors[folder]}", file=sys.stderr)
            if not (week_dir / folder / "meta.json").exists():  # never leave a half-made folder behind
                shutil.rmtree(week_dir / folder, ignore_errors=True)
                meta = carry_over(folder, week_dir, today)
                if meta:
                    metas[folder] = meta


# ---------------------------------------------------------------- extraction

def page_count(pdf):
    out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    return int(re.search(r"Pages:\s+(\d+)", out).group(1))


def page_text(pdf, p):
    return subprocess.run(["pdftotext", "-f", str(p), "-l", str(p), "-raw", str(pdf), "-"],
                          capture_output=True, text=True).stdout


def carry_over(folder, week_dir, today):
    """After a failed download, keep the newest earlier copy of this folder if its flyer is still valid,
    so a store doesn't vanish from the app for a day."""
    if (week_dir / folder / "meta.json").exists():
        return None
    for old in sorted((p for p in WEEKS.iterdir() if p.is_dir() and p != week_dir), reverse=True):
        meta_file = old / folder / "meta.json"
        if not meta_file.exists():
            continue
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        if (meta.get("valid_to") or "") < today.isoformat():
            return None
        shutil.copytree(old / folder, week_dir / folder, ignore=shutil.ignore_patterns("img"))
        print(f"{folder}: kept the copy from {old.name} (valid to {meta['valid_to']})")
        return meta
    return None


def reuse(folder, pdf_url, week_dir):
    """If an earlier week already has this exact flyer (e.g. Monday's *_next that started on
    Wednesday), copy that folder, including its AI results, instead of processing it again."""
    for old in sorted((p for p in WEEKS.iterdir() if p.is_dir() and p != week_dir), reverse=True):
        for cand in old.iterdir():
            meta = cand / "meta.json"
            if cand.is_dir() and meta.exists() and json.loads(meta.read_text(encoding="utf-8")).get("pdf") == pdf_url:
                out = week_dir / folder
                if out.exists():
                    shutil.rmtree(out)
                shutil.copytree(cand, out)
                return json.loads(meta.read_text(encoding="utf-8")), cand
    return None, None


# Lines that change when a store re-uploads the same flyer (date banner, legal text, issue number).
BOILERPLATE = re.compile(r"vplatnostido|^od(pondelka|utorka|stredy|štvrtka|piatka|soboty|nedele)\d|ponukatovaru|chybyvtlač|"
                         r"cenysúbez|firmalidl|vbaleniach|odbermožn|^regiónsk|^\d\d/20\d\d$|^fotografieprod|\.indd", re.I)


DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def content_key(text):
    """The page's lines without boilerplate, spacing and order: equal keys mean the same products and prices."""
    lines = (re.sub(r"\s+", "", x) for x in text.translate(DIGITS).splitlines())
    return tuple(sorted(x for x in lines if x and not BOILERPLATE.search(x)))


def confirmed(rows, text):
    """Share of the rows whose price is printed on the page ("1.29", "1,29" or Billa's "129" / "069").
    Catches rows saved under a wrong page number, which must not be copied to another flyer."""
    text = text.translate(DIGITS)
    hit = sum(any(x in text for x in (f"{r['price']:.2f}", f"{r['price']:.2f}".replace(".", ","),
                                      f"{round(r['price'] * 100):03d}")) for r in rows)
    return hit / len(rows) if rows else 1


def carry_ai(pages, sources):
    """Take over finished AI results page by page. Stores re-upload the same flyer with small changes, often
    under a new URL (Lidl every Thursday), so only pages whose content really changed need processing again.
    sources: [(page texts, deal rows, processed pages)], best first. Returns (rows, processed pages)."""
    keys, rows, done = {p: content_key(t) for p, t in pages.items()}, [], set()
    for old_pages, old_rows, old_done in sources:
        on = {q: [r for r in old_rows if r.get("page") == q] for q in old_done if q in old_pages}
        shares = {q: confirmed(r, old_pages[q]) for q, r in on.items()}
        with_rows = [q for q in on if on[q]]
        # A page without deals proves nothing by itself, so trust it only if the numbering is right elsewhere.
        reliable = sum(shares[q] >= 0.8 for q in with_rows) >= 0.9 * len(with_rows)
        old = {}
        for q in on:
            if shares[q] >= 0.8 and (on[q] or reliable):
                old.setdefault(content_key(old_pages[q]), []).append(q)
        for p, k in keys.items():
            if p in done or not k or k not in old:
                continue
            q = p if p in old[k] else old[k][0]
            rows += [dict(r, page=p) for r in on[q]]
            done.add(p)
    return sorted(rows, key=lambda r: r["page"]), sorted(done)


def earlier_copies(store, info, week_dir):
    """Processed folders of the same store and the same validity from earlier days (also its *_next folder)."""
    for old in sorted((p for p in WEEKS.iterdir() if p.is_dir() and p != week_dir), reverse=True):
        for cand in sorted(old.glob(f"{store}*")):
            if not (cand / "ai_pages.txt").exists() or not (cand / "meta.json").exists():
                continue
            meta = printed_dates(json.loads((cand / "meta.json").read_text(encoding="utf-8")), saved_pages(cand))
            if meta["store"] == NAMES[store] and info["valid_to"] and (meta["valid_from"], meta["valid_to"]) == (info["valid_from"], info["valid_to"]):
                yield (saved_pages(cand), *saved_ai(cand))


def render_images(pdf, out, kept):
    """Page images for the AI step, only of pages it hasn't processed yet. Small prices need about 1500 px."""
    todo = set(kept) - set(saved_ai(out)[1])
    (out / "img").mkdir(exist_ok=True)
    for p in sorted(todo):
        subprocess.run(["pdftoppm", "-f", str(p), "-l", str(p), "-scale-to", "1500", "-jpeg", "-jpegopt", "quality=80",
                        "-singlefile", str(pdf), str(out / "img" / f"p{p:03d}")], capture_output=True)


def food_pages(pdf):
    """{page number: text} of the pages worth processing."""
    texts = {p: page_text(pdf, p) for p in range(1, page_count(pdf) + 1)}
    return {p: t for p, t in texts.items() if len(FOOD.findall(t)) >= 3}


def saved_pages(out):
    return {int(f.stem[1:]): f.read_text(encoding="utf-8") for f in (out / "pages").glob("p*.txt")}


def saved_ai(out):
    """(deal rows, processed page numbers) of a store folder."""
    ai, done = out / "ai.jsonl", out / "ai_pages.txt"
    rows = [json.loads(x) for x in ai.read_text(encoding="utf-8").splitlines() if x.strip()] if ai.exists() else []
    return rows, [int(p) for p in done.read_text().split()] if done.exists() else []


RANGE = re.compile(r"(\d{1,2})\. ?(\d{1,2})\. ?(?:–|-|do) ?(\d{1,2})\. ?(\d{1,2})\. ?(\d{4})")


def printed_dates(info, pages):
    """Tesco's website gave 26. 12. as the end of a flyer that says 24. 12. on nearly every page (December 2026).
    If at least a third of the pages print the same range with the known start, its end wins."""
    seen = {}
    for text in pages.values():
        for d1, m1, d2, m2, y in set(RANGE.findall(text)):
            try:
                end = dt.date(int(y), int(m2), int(d2))
                start = dt.date(int(y) - (int(m1) > int(m2)), int(m1), int(d1))
            except ValueError:
                continue
            if start.isoformat() == info["valid_from"]:
                seen[end.isoformat()] = seen.get(end.isoformat(), 0) + 1
    end = max(seen, key=seen.get) if seen else None
    if end and end != info["valid_to"] and seen[end] >= len(pages) / 3:
        print(f"printed end date {end} replaces {info['valid_to']} from the website")
        return dict(info, valid_to=end)
    return info


def extract(store, pdf, info, week_dir, folder=None):
    out = week_dir / (folder or store)
    pages = food_pages(pdf)
    info = printed_dates(info, pages)
    rows, done = carry_ai(pages, [(saved_pages(out), *saved_ai(out)), *earlier_copies(store, info, week_dir)])
    if out.exists():
        shutil.rmtree(out)
    (out / "pages").mkdir(parents=True)
    for p, t in pages.items():
        (out / "pages" / f"p{p:03d}.txt").write_text(t, encoding="utf-8")
    kept = list(pages)
    if done:
        (out / "ai.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        (out / "ai_pages.txt").write_text(" ".join(map(str, done)) + "\n", encoding="utf-8")
        print(f"{out.name}: kept {len(rows)} AI deals from {len(done)}/{len(kept)} unchanged pages")
    render_images(pdf, out, kept)
    meta = dict(store=NAMES[store], **info, pages_total=page_count(pdf), pages_kept=kept,
                images=store in IMAGE_STORES)
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


def refresh(store, info, week_dir, folder, tmp):
    """The folder already holds this PDF URL, but stores sometimes replace the file behind the same URL
    (Lidl, December 2026). Compare the texts and extract again if they differ."""
    out = week_dir / folder
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    fixed = printed_dates(meta, saved_pages(out))
    if fixed != meta:
        meta = fixed
        (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        pdf = pathlib.Path(tmp) / f"{folder}.pdf"
        pdf.write_bytes(get(info["pdf"], binary=True))
        changed = food_pages(pdf) != saved_pages(out)
    except Exception as e:  # the saved copy is still good
        print(f"{folder}: could not check for changes, kept the saved copy ({type(e).__name__}: {e})", file=sys.stderr)
        return meta
    if changed:
        meta = extract(store, pdf, info, week_dir, folder)
        todo = sorted(set(meta["pages_kept"]) - set(saved_ai(out)[1]))
        print(f"{folder}: the flyer changed behind the same URL, extracted again; pages to process: {todo}")
    else:  # images are not in git, so render them again
        render_images(pdf, out, meta["pages_kept"])
    return meta


def main():
    today = dt.date.today()
    local = {}
    if "--local" in sys.argv:
        for a in sys.argv[sys.argv.index("--local") + 1:]:
            k, v = a.split("=", 1)
            local[k] = pathlib.Path(v)

    week_dir = WEEKS / today.isoformat()
    week_dir.mkdir(parents=True, exist_ok=True)
    metas, errors = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        for folder, store, upcoming in TARGETS:
            try:
                if store in local:
                    if upcoming:
                        continue
                    info, pdf = dict(pdf=str(local[store]), valid_from=None, valid_to=None, web=None), local[store]
                else:
                    info = FINDERS[store](today, upcoming=upcoming)
                    if info is None:
                        print(f"{folder}: not published yet")
                        continue
                    here = week_dir / folder / "meta.json"
                    if here.exists() and json.loads(here.read_text(encoding="utf-8")).get("pdf") == info["pdf"]:
                        print(f"{folder}: already downloaded today (incl. AI results)")
                        metas[folder] = refresh(store, info, week_dir, folder, tmp)
                        continue
                    meta, src = reuse(folder, info["pdf"], week_dir)
                    if meta:
                        print(f"{folder}: same flyer as {src.parent.name}/{src.name}, reused (incl. AI results)")
                        metas[folder] = refresh(store, info, week_dir, folder, tmp)
                        continue
                    pdf = pathlib.Path(tmp) / f"{folder}.pdf"
                    pdf.write_bytes(get(info["pdf"], binary=True))
                metas[folder] = extract(store, pdf, info, week_dir, folder)
                print(f"{folder}: {len(metas[folder]['pages_kept'])}/{metas[folder]['pages_total']} pages, "
                      f"valid {info['valid_from']} – {info['valid_to']}")
            except Exception as e:  # one broken store must not stop the others
                errors[folder] = f"{type(e).__name__}: {e}"
                print(f"{folder}: FAILED {errors[folder]}", file=sys.stderr)
                meta = carry_over(folder, week_dir, today)
                if meta:
                    metas[folder] = meta
    # Kaufland: read the offers straight from its website (structured, no AI step needed).
    for folder, week in (("kaufland", "current"), ("kaufland_next", "next")):
        try:
            sys.path.insert(0, str(ROOT / "scripts"))
            import kaufland_web, rules
            deals, vf, vt = kaufland_web.parse(get(kaufland_web.URL.format(week=week)), today,
                                               rules.categorize, rules.DURABLE)
            if folder == "kaufland_next" and (not vf or vf <= today.isoformat() or vf == metas.get("kaufland", {}).get("valid_from")):
                print("kaufland_next: not published yet")
                continue
            out = week_dir / folder
            if out.exists():
                shutil.rmtree(out)
            out.mkdir(parents=True)
            (out / "ai.jsonl").write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in deals), encoding="utf-8")
            (out / "ai_pages.txt").write_text("", encoding="utf-8")
            metas[folder] = dict(store="Kaufland", pdf=None, valid_from=vf, valid_to=vt, web=kaufland_web.URL.format(week=week),
                                 pages_total=0, pages_kept=[], images=False, source="web")
            (out / "meta.json").write_text(json.dumps(metas[folder], ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"{folder}: {len(deals)} deals from the website, valid {vf} – {vt}")
        except Exception as e:
            errors[folder] = f"{type(e).__name__}: {e}"
            print(f"{folder}: FAILED {errors[folder]}", file=sys.stderr)
            meta = carry_over(folder, week_dir, today)
            if meta:
                metas[folder] = meta

    fetch_biedronka(today, week_dir, metas, errors)

    (week_dir / "status.json").write_text(json.dumps(dict(fetched=today.isoformat(), errors=errors),
                                                      ensure_ascii=False, indent=1), encoding="utf-8")

    # Publish what we have: reused AI results where available, rule-based fallback elsewhere.
    # merge.py keeps every processed (AI) result and marks the week incomplete if any flyer still needs processing.
    subprocess.run([sys.executable, str(ROOT / "scripts" / "merge.py"), str(week_dir)], check=False)

    for old in sorted(p for p in WEEKS.iterdir() if p.is_dir())[:-KEEP_DAYS]:
        shutil.rmtree(old)
    if errors and not metas:
        sys.exit(1)


if __name__ == "__main__":
    main()
