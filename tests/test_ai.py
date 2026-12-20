"""Offline tests of scripts/ai.py (no DeepSeek calls):  python3 tests/test_ai.py"""
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import ai  # noqa: E402

PAGE = "Maslo 250 g 1.05 1.39 -24% Banány 0.99 1.99 0.79"


def row(**kw):
    return dict({"name": "Maslo", "brand": None, "unit": "250 g", "price": 1.05, "old_price": 1.39, "discount": 24, "club_price": None,
                 "category": "Mliečne a vajcia", "note": None, "valid_from": None, "valid_to": None}, **kw)


def run(answers, store="Tesco", image=True, done="", pages=(1, 2)):
    """Runs main() on a made-up week. answers: page -> rows or an exception. Returns (exit code, rows, done pages)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        folder = root / "weeks" / "2026-12-19" / store.lower()
        (folder / "pages").mkdir(parents=True), (folder / "img").mkdir()
        for p in pages:
            (folder / "pages" / f"p{p:03d}.txt").write_text(PAGE, encoding="utf-8")
            if image:
                (folder / "img" / f"p{p:03d}.jpg").write_bytes(b"x")
        (folder / "meta.json").write_text(json.dumps(dict(store=store, pages_kept=list(pages), images=store == "Lidl")))
        (folder / "ai_pages.txt").write_text(done)
        (root / "SPRACOVANIE.md").write_text((ai.ROOT / "SPRACOVANIE.md").read_text(encoding="utf-8"), encoding="utf-8")

        def ask(key, system, text, image, usage):
            a = answers[int(text.split("Page ")[1].split(".")[0])]
            if isinstance(a, Exception):
                raise a
            return [dict(r) for r in a]

        old, ai.ROOT, ai.ask, argv, sys.argv = (ai.ROOT, ai.ask), root, ask, sys.argv, ["ai.py"]
        ai.os.environ["DEEPSEEK_API_KEY"] = "test"
        try:
            code = ai.main()
        finally:
            (ai.ROOT, ai.ask), sys.argv = old, argv
        f = folder / "ai.jsonl"
        rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []
        return code, rows, sorted(int(p) for p in (folder / "ai_pages.txt").read_text().split())


code, rows, done = run({1: [row()], 2: [row(price=9.99, old_price=None)]})
assert (code, [r["price"] for r in rows], done) == (0, [1.05], [1, 2]), "a price that isn't on the page is dropped"
code, rows, done = run({1: [row()], 2: RuntimeError("down")})
assert (code, len(rows), done) == (1, 1, [1]), "a failed page stays unprocessed"
code, rows, done = run({1: ai.Fatal("balance"), 2: ai.Fatal("balance")})
assert (code, rows, done) == (1, [], []), "an empty balance changes nothing"
code, rows, done = run({2: [row()]}, done="1\n")
assert (code, [r["page"] for r in rows], done) == (0, [2], [1, 2]), "finished pages are not read again"
for store in ("Lidl", "Billa", "Tesco"):
    code, rows, done = run({1: [row()], 2: [row()]}, store=store, image=False)
    assert (code, rows, done) == (1, [], []), f"{store} is never read without the page image"
bananas = dict(row(name="Banány", unit="1 kg"), crossed=1.99, everyone=0.99, plus=0.79)
for k in ("price", "old_price", "club_price"):
    del bananas[k]
_, rows, _ = run({1: [bananas], 2: [dict(bananas, everyone=None)]}, store="Lidl")
rows.sort(key=lambda r: r["page"])
assert [(r["price"], r["old_price"], r["club_price"], r["note"]) for r in rows] == [(0.99, 1.99, 0.79, None), (0.79, 1.99, None, "len s Lidl Plus")]
_, rows, _ = run({1: [row(price=1.39, old_price=None, club_price=1.05)], 2: []})
assert [(r["price"], r["old_price"], r["club_price"], r["note"]) for r in rows] == [(1.05, 1.39, None, "len s Clubcard")]
assert ai.tidy(row(unit="cena za 100 g", price=16.9), "Tesco", "1 kg = 16,90")["unit"] == "cena za 1 kg"
_, rows, _ = run({1: [row(), row(name="LIVARNO Posteľná bielizeň"), row(name="Pivo + pohár")], 2: []})
assert [r["name"] for r in rows] == ["Maslo", "Pivo + pohár"], "bed linen is dropped, beer with a glass is kept"
print("all OK")
