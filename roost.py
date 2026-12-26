#!/usr/bin/env python3
"""roost.py - bookkeeping for the nightly corvid roost job. Offline: makes no network calls.

  gate                     trud launch gate: exit 0 only in the evening, when unhandled night photos exist
  pending                  JSON: unhandled night photos, grouped into roost candidates, with thumbnails
  count OUT FILE...        run the bird detector (slow: 2-4 min per photo)
  overlap OUT FILE...      after count: which photos show the same trees, combined counts (fast)
  where LAT LON            district, nearest park and street
  prepare SPEC.json        write a report folder (answers, photo copies, review page) and mark photos handled
  skip FILE...             mark photos handled without recording anything about them
  finish                   tonight's run is complete
  answer REPORT_ID K=V...  record the observer's answers in a report and rebuild its page
  submitted REPORT_ID      mark a report as sent to the city
  declined REPORT_ID       the observer said no to a report
  log                      rebuild and print LOG.md, one line per evening

Settings (photo folder) are in settings.toml, see settings.example.toml.
Photos are never changed. state/processed holds only SHA-256 hashes of file names.
"""
import datetime as dt, hashlib, html, json, math, os, re, shutil, subprocess, sys, tomllib
from pathlib import Path

try:
    import pillow_heif; pillow_heif.register_heif_opener()
except ImportError:
    pass

ROOT = Path(__file__).resolve().parent
STATE, REPORTS, DATA = ROOT / "state", ROOT / "reports", ROOT / "data"
LOG = ROOT / "LOG.md"
SETTINGS = ROOT / "settings.toml"
FORM_CLOSES = dt.datetime(2027, 1, 31, 23, 59)
RUN_FROM = dt.time(21, 0)
RUN_FROM_LAST_DAY = dt.time(17, 45)    # 31 Jan: leave time to say yes before the form closes
SETTLE_S = 600                         # let a sync that is under way finish first
MAX_TRIES = 3                          # worker launches per evening
# Warsaw, local time, from timeanddate.com (read 2026-12-25). Per period: the LATEST sunset and
# the EARLIEST sunrise in it, so a photo counted as "night" really is.
SUN = [  # last day of period, sunset, sunrise
    (dt.date(2026, 12, 31), dt.time(15, 32), dt.time(7, 44)),
    (dt.date(2027, 1, 7), dt.time(15, 40), dt.time(7, 43)),
    (dt.date(2027, 1, 14), dt.time(15, 51), dt.time(7, 39)),
    (dt.date(2027, 1, 21), dt.time(16, 2), dt.time(7, 32)),
    (dt.date(2027, 1, 28), dt.time(16, 15), dt.time(7, 23)),
    (dt.date(2027, 1, 31), dt.time(16, 20), dt.time(7, 18)),
]
BANDS = [(1, 50, "1-50"), (51, 100, "51-100"), (101, 200, "101-200"), (201, 500, "201-500"),
         (501, 10**9, "over 500")]


def settings():
    return tomllib.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}


def photo_dir():
    """state/test_photos (a path) redirects the job to test photos; everything is then marked TEST."""
    t = STATE / "test_photos"
    if t.exists(): return Path(t.read_text().strip()), True
    folder = settings().get("photo_dir")
    if not folder: raise FileNotFoundError("no photo_dir: copy settings.example.toml to settings.toml and set it")
    return Path(folder).expanduser(), False


def sun(day):
    return next(((s, r) for last, s, r in SUN if day <= last), (SUN[-1][1], SUN[-1][2]))


def is_night(t):
    sunset, sunrise = sun(t.date())
    return t.time() > sunset or t.time() < sunrise


GRID = 2000 / 111000   # degrees


def approximate(lat):
    """True if Android only gave the camera its approximate location. Android then snaps latitude to
    a 2 km grid, so the point can be over 1 km off."""
    return abs(lat / GRID - round(lat / GRID)) * GRID < 4e-6


def meta(p):
    """(local capture time, lat, lon). Falls back to the time in the file name.
    An approximate location counts as no location: it would put the roost in the wrong district."""
    from PIL import Image
    t = lat = lon = None
    try:
        ex = Image.open(p).getexif()
        raw = ex.get_ifd(0x8769).get(36867) or ex.get(306)
        if raw:
            t = dt.datetime.strptime(str(raw).strip("\0 ")[:19], "%Y:%m:%d %H:%M:%S")
        g = ex.get_ifd(0x8825)
        if g.get(2) and g.get(4):
            d = lambda v, ref: (float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600) * (-1 if ref in ("S", "W") else 1)
            lat, lon = round(d(g[2], g.get(1)), 6), round(d(g[4], g.get(3)), 6)
            if not (math.isfinite(lat) and math.isfinite(lon)) or (lat == 0 and lon == 0) or approximate(lat):
                lat = lon = None
    except Exception:
        pass
    if t is None and (m := re.match(r"IMG(\d{14})", p.name)):
        try: t = dt.datetime.strptime(m[1], "%Y%m%d%H%M%S")
        except ValueError: pass
    return t, lat, lon


def key(name): return hashlib.sha256(name.encode()).hexdigest()


def processed():
    f = STATE / "processed"
    return set(f.read_text().split()) if f.exists() else set()


def mark(names):
    STATE.mkdir(exist_ok=True)
    new = [key(n) for n in names if key(n) not in processed()]
    with open(STATE / "processed", "a") as f:
        f.writelines(k + "\n" for k in new)


def night_photos():
    folder, test = photo_dir()
    if not folder.is_dir():
        raise FileNotFoundError(f"photo folder missing: {folder}")
    done, now, out = processed(), dt.datetime.now().timestamp(), []
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() not in (".jpg", ".jpeg", ".heic") or p.name.startswith(".") or key(p.name) in done:
            continue
        t, lat, lon = meta(p)
        if t and is_night(t):
            out.append(dict(file=str(p), t=t, lat=lat, lon=lon, fresh=not test and now - p.stat().st_ctime < SETTLE_S))
    return out, test


def metres(a, b, c, d):
    x = math.radians(d - b) * math.cos(math.radians((a + c) / 2))
    return 6371000 * math.hypot(math.radians(c - a), x)


def groups(ph):
    """Join photos within 150 m and 45 min; a photo without GPS stays with other no-GPS ones within 10 min."""
    gs = []
    for p in sorted(ph, key=lambda p: p["t"]):
        for g in gs:
            if any((abs((p["t"] - q["t"]).total_seconds()) <= 2700 and p["lat"] is not None and q["lat"] is not None
                    and metres(p["lat"], p["lon"], q["lat"], q["lon"]) <= 150)
                   or (p["lat"] is None and q["lat"] is None and abs((p["t"] - q["t"]).total_seconds()) <= 600)
                   for q in g):
                g.append(p); break
        else:
            gs.append([p])
    return gs


def runlog():
    f = STATE / "runs.json"
    return json.loads(f.read_text()) if f.exists() else {}


def evening_of(t):
    """The evening a night photo belongs to: 00:30 on the 27th is still the evening of the 26th."""
    return str((t - dt.timedelta(hours=12)).date())


def evenings():
    f = STATE / "evenings.json"
    return json.loads(f.read_text()) if f.exists() else {}


def note_evening(day, skipped=0, checked=None):
    """Remember that an evening was checked and how many photos were skipped (a count, nothing else)."""
    ev = evenings(); e = ev.setdefault(day, dict(checked=None, skipped=0)); before = dict(e)
    e["skipped"] += skipped; e["checked"] = e["checked"] or checked
    if e != before or not LOG.exists():
        STATE.mkdir(exist_ok=True); f = STATE / "evenings.json"; f.with_suffix(".tmp").write_text(json.dumps(ev, indent=1))
        os.replace(f.with_suffix(".tmp"), f); write_log()


def all_reports():
    out = [json.loads(f.read_text()) for f in sorted(REPORTS.glob("[!.]*/answers.json"))]
    return [a for a in out if not a["id"].startswith("TEST-")]


def report_time(a): return dt.datetime.fromisoformat(f"{a['form']['date']}T{a['form']['time']}")


def write_log():
    """LOG.md: one line per evening, rebuilt each time from the reports and state/evenings.json."""
    ev, by = evenings(), {}
    for a in all_reports(): by.setdefault(evening_of(report_time(a)), []).append(a)
    days = sorted(set(ev) | set(by)); rows = []
    if days:
        d, last = dt.date.fromisoformat(days[0]), dt.date.fromisoformat(days[-1])
        while d <= last:
            k = str(d); e = ev.get(k); rs = by.get(k, []); d += dt.timedelta(days=1)
            cell = "; ".join("{} at {}, about {} ({}-{}), band {}: **{}**".format(
                a["form"]["place"] or "place missing", a["form"]["time"], a["estimate"], a["low"], a["high"], a["form"]["number"],
                {"waiting for yes": "waiting", "submitted": "submitted " + a.get("submitted_at", "")[:16].replace("T", " ")}.get(a["status"], a["status"]))
                for a in rs)
            sk = e["skipped"] if e else 0
            if not cell: cell = "no roost in the photos" if sk else "no new night photos" if e and e["checked"] else "not checked (computer off or the job didn't run)"
            rows.append(f"| {dt.date.fromisoformat(k):%a %d %b %Y} | {cell} | {sk} |")
    tmp = LOG.with_suffix(".tmp")
    tmp.write_text("# Corvid roosts, evening by evening\n\n| Evening | Roosts | Other night photos skipped |\n|---|---|---|\n" + "\n".join(reversed(rows)) + "\n")
    os.replace(tmp, LOG)


def same_roost(a):
    """Earlier evenings with a report within 200 m. Coming back is the point of the survey: information, not a warning."""
    if a.get("lat") is None: return [], []
    me = evening_of(report_time(a))
    near = [b for b in all_reports() if b["id"] != a["id"] and b["status"] != "declined" and b.get("lat") is not None
            and metres(a["lat"], a["lon"], b["lat"], b["lon"]) <= 200]
    return (sorted({evening_of(report_time(b)) for b in near if evening_of(report_time(b)) < me}),
            [b["id"] for b in near if evening_of(report_time(b)) == me])


def note_same_roost(a):
    a["same_roost"], twice = same_roost(a)
    if twice: a["flags"].append("Jest już raport z tego samego wieczoru w tym miejscu: " + ", ".join(twice))
    if a["same_roost"] and not a["form"]["comments"]:
        a["form"]["comments"] = "Noclegowisko cykliczne, wcześniejsze obserwacje: " + ", ".join(
            f"{dt.date.fromisoformat(d):%d.%m.%Y}" for d in a["same_roost"]) + "."


def cmd_gate(now=None):
    now = now or dt.datetime.now()
    def hold(why, until=None):
        print(why)
        if until: print(f"retry_after={max(60, int((until - now).total_seconds()))}")
        return 1
    if now > FORM_CLOSES:
        return hold("the form closed on 31 Jan 2027, job is over", now + dt.timedelta(days=7))
    start = RUN_FROM_LAST_DAY if now.date() == FORM_CLOSES.date() else RUN_FROM
    tomorrow = now.date() + dt.timedelta(days=1)
    nxt = dt.datetime.combine(tomorrow, RUN_FROM_LAST_DAY if tomorrow == FORM_CLOSES.date() else RUN_FROM)
    if now.time() < start:
        return hold(f"waiting for {start:%H:%M}", dt.datetime.combine(now.date(), start))
    r = runlog()
    if r.get("finished") == str(now.date()):
        return hold("already ran this evening", nxt)
    if r.get("day") == str(now.date()) and r.get("tries", 0) >= MAX_TRIES:
        return hold("gave up for this evening after 3 tries", nxt)
    ph, test = night_photos()
    if not ph:
        if not test: note_evening(str(now.date()), checked=now.strftime("%H:%M"))
        return hold("no new night photos")   # looked at again each tick until midnight, costs nothing
    if any(p["fresh"] for p in ph):
        return hold("night photos are still arriving")
    print(f"{len(ph)} new night photo(s)")
    return 0


def cmd_pending():
    from PIL import Image, ImageOps
    r, today = runlog(), str(dt.date.today())
    r = dict(r, day=today, tries=(r.get("tries", 0) if r.get("day") == today else 0) + 1)
    STATE.mkdir(exist_ok=True); (STATE / "runs.json").write_text(json.dumps(r))
    ph, test = night_photos()
    th = STATE / "thumbs"; shutil.rmtree(th, ignore_errors=True); th.mkdir()
    out = []
    for g in groups(ph):
        items = []
        for p in g:
            tp = th / (Path(p["file"]).stem + ".jpg")
            try:
                im = ImageOps.exif_transpose(Image.open(p["file"])).convert("RGB"); im.thumbnail((1400, 1400)); im.save(tp, quality=85)
                tp = str(tp)
            except Exception as e:
                tp = f"UNREADABLE: {e}"
            items.append(dict(file=p["file"], thumb=tp, time=p["t"].isoformat(), lat=p["lat"], lon=p["lon"]))
        out.append(items)
    print(json.dumps(dict(test=test, form_closed=dt.datetime.now() > FORM_CLOSES, candidates=out), indent=1))


def cmd_count(out, *files):
    env = dict(os.environ, HF_HUB_OFFLINE="1", OMP_NUM_THREADS="2")
    return subprocess.run(["systemd-run", "--user", "--scope", "-q", "-p", "MemoryMax=6G", "nice", "-n", "19",
                           "ionice", "-c3", str(ROOT / ".venv/bin/python"), str(ROOT / "count_birds.py"),
                           *files, "--out", out], env=env).returncode


def inside(lat, lon, rings):
    c = False
    for r in rings:
        for (y1, x1), (y2, x2) in zip(r, r[1:]):
            if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1: c = not c
    return c


def seg(lat, lon, line):
    k, best = math.cos(math.radians(lat)), 1e12
    P = [((y - lat) * 111195, (x - lon) * 111195 * k) for y, x in line]
    for (a, b), (c, d) in zip(P, P[1:]):
        L = (c - a) ** 2 + (d - b) ** 2
        t = 0 if L == 0 else max(0, min(1, -(a * (c - a) + b * (d - b)) / L))
        best = min(best, math.hypot(a + t * (c - a), b + t * (d - b)))
    return best


def where(lat, lon):
    m = json.loads((DATA / "warsaw.json").read_text())
    district = next((d["name"] for d in m["districts"] if inside(lat, lon, d["rings"])), None)
    parks = sorted((0 if inside(lat, lon, p["rings"]) else min(seg(lat, lon, r) for r in p["rings"]), p["name"]) for p in m["parks"])
    best = {}
    for n, line in m["streets"]:
        if abs(line[0][0] - lat) < .03 and abs(line[0][1] - lon) < .05:
            best[n] = min(best.get(n, 1e12), seg(lat, lon, line))
    st = sorted((d, n) for n, d in best.items())[:3]
    return dict(district=district, park=[dict(name=n, metres=round(d)) for d, n in parks[:2] if d < 150],
                streets=[dict(name=n, metres=round(d)) for d, n in st])


def band(n): return next(b for lo, hi, b in BANDS if lo <= n <= hi)


def render(folder, a):
    same = "" if not a.get("same_roost") else "<p>To samo noclegowisko co: " + ", ".join(f"{dt.date.fromisoformat(d):%d.%m.%Y}" for d in a["same_roost"]) + ".</p>"
    e = lambda x: html.escape(str(x)) if x not in (None, "") else "<b>?</b>"
    names = dict(first_report="Pierwsze zgłoszenie", place="Miejsce", coordinates="Współrzędne", number="Liczba ptaków",
                 date="Data", time="Godzina", district="Dzielnica", comments="Uwagi")
    tree_html = "" if not a.get("trees") else "<h2>Które zdjęcia pokazują te same drzewa</h2><table><tr><th>Drzewa<th>Zdjęcia<th>Ptaki<th>Jak policzone" + "".join(
        f"<tr><td>{e(t['name'])}<td>{'<br>'.join(e(Path(f).name) for f in t['photos'])}<td>{e(t['count'])}<td>{e(t.get('how'))}" for t in a["trees"]) + f"<tr><td><b>Razem</b><td><td><b>{a['estimate']}</b><td></table>"
    (folder / "review.html").write_text(f"""<!DOCTYPE html><html lang=pl><meta charset=utf-8><meta name=viewport content="width=device-width"><title>{e(a['id'])}</title>
<style>:root{{color-scheme:light dark}}body{{font:16px system-ui;max-width:1100px;margin:2rem auto;padding:0 1rem}}th{{text-align:left;padding-right:1rem}}td{{padding:.3rem 1rem .3rem 0;vertical-align:top}}img{{max-width:100%;margin:.5rem 0}}</style>
<h1>{e(a['id'])}</h1><p>Szacunek: {a['estimate']} (od {a['low']} do {a['high']}). Nic nie zostało wysłane.</p>{same}<table>
{''.join(f'<tr><td>{names[k]}<td>{e(v)}' for k, v in a['form'].items())}</table>
<ul>{''.join(f'<li>{e(f)}' for f in a["flags"])}</ul>{tree_html}{''.join(f'<h3>{e(m)}</h3><img src="{html.escape(m)}">' for m in a.get("marked") or a['photos'])}""")


def cmd_answer(rid, *pairs):
    """The observer's own answers, e.g. place=... coordinates="52.1, 21.0" number=51-100; note=... replaces the flags."""
    f = REPORTS / rid / "answers.json"; a = json.loads(f.read_text())
    if a["status"] == "submitted": raise SystemExit("already submitted")
    for p in pairs:
        k, v = p.split("=", 1)
        if k == "note": a["flags"] = [x for x in v.split("|") if x]; continue
        if k not in a["form"]: raise SystemExit(f"no such answer: {k}")
        if k == "number" and v not in [b for *_, b in BANDS]: raise SystemExit("unknown number band")
        a["form"][k] = v
        if k == "coordinates": a["lat"], a["lon"] = map(float, v.split(","))
    if any(p.startswith("coordinates=") for p in pairs): note_same_roost(a)
    f.write_text(json.dumps(a, indent=1, ensure_ascii=False)); render(f.parent, a); write_log()
    print(json.dumps(a["form"], indent=1, ensure_ascii=False))


def cmd_prepare(spec):
    """SPEC: {photos:[file], marked:[file], trees:[{name, photos:[file], count:int, how}], unsettled:[str],
    estimate:int, low:int, high:int, place, notes:[str], comment}
    trees: one entry per distinct part of the roost; "count" is what it adds to the total, each bird once.
    Without usable GPS, place and district may come from something readable in the photo (say what in notes)."""
    s = json.loads(Path(spec).read_text()); test = photo_dir()[1]
    est, low, high = int(s["estimate"]), int(s["low"]), int(s["high"])
    if not 1 <= low <= est <= high: raise SystemExit("need 1 <= low <= estimate <= high")
    trees, unsettled = s.get("trees", []), s.get("unsettled", [])
    if len(s["photos"]) > 1:
        if {Path(f).name for t in trees for f in t["photos"]} != {Path(f).name for f in s["photos"]}:
            raise SystemExit("trees must cover exactly the photos in this report")
        if sum(int(t["count"]) for t in trees) != est: raise SystemExit("tree counts must add up to estimate")
        if unsettled and low == high: raise SystemExit("an unsettled overlap needs a range: low < high")
    ms = sorted((meta(Path(f)) + (f,) for f in s["photos"]), key=lambda m: m[0])
    if any(key(Path(f).name) in processed() for f in s["photos"]): raise SystemExit("a photo in this report was already handled")
    t = ms[0][0]; g = next((m for m in ms if m[1] is not None), None)
    loc = where(g[1], g[2]) if g else None
    flags = list(s.get("notes", []))
    if not g: flags.insert(0, "Brak dokładnego GPS w zdjęciu: zapytaj obserwatora o dokładne miejsce")
    if g and not loc["district"]: flags.append("Punkt jest poza Warszawą")
    if band(low) != band(high): flags.append(f"Liczba blisko granicy przedziału: {low}-{high} to {band(low)} albo {band(high)}")
    if t.time() < dt.time(12): flags.append("Zdjęcie po północy: formularz chce godziny po zachodzie słońca, sprawdź datę i godzinę")
    flags += ["Nie wiadomo, czy zdjęcia się pokrywają: " + u for u in unsettled]
    first = settings().get("first_report")   # "tak" or "nie"; unset: the observer must say
    if first not in ("tak", "nie"): first = None; flags.append("Zapytaj obserwatora, czy to pierwsze zgłoszenie")
    rid = ("TEST-" if test else "") + t.strftime("%Y-%m-%d_%H%M"); n = 2; base = rid
    while (REPORTS / rid).exists(): rid = f"{base}-{n}"; n += 1
    tmp = REPORTS / (".tmp-" + rid); shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir(parents=True)
    for f in s["photos"]: shutil.copy2(f, tmp)
    marked = []
    for f in s.get("marked", []): shutil.copy2(f, tmp); marked.append(Path(f).name)
    a = dict(id=rid, status="waiting for yes", lat=g and g[1], lon=g and g[2], form=dict(
        first_report=first, place=s.get("place") or None,
        coordinates=f"{g[1]}, {g[2]}" if g else None, number=band(est), date=str(t.date()), time=t.strftime("%H:%M"),
        district=loc["district"] if loc else s.get("district") or None, comments=s.get("comment", "")),
        estimate=est, low=low, high=high, flags=flags, trees=[dict(t, photos=[Path(f).name for f in t["photos"]]) for t in trees], photos=[Path(f).name for f in s["photos"]], marked=marked)
    if not test: note_same_roost(a)
    (tmp / "answers.json").write_text(json.dumps(a, indent=1, ensure_ascii=False)); render(tmp, a)
    os.rename(tmp, REPORTS / rid)
    mark(Path(f).name for f in s["photos"])
    if not test: write_log()
    print(json.dumps(a, indent=1, ensure_ascii=False)); print("review page:", REPORTS / rid / "review.html")


def main():
    c, a = (sys.argv[1:2] or ["help"])[0], sys.argv[2:]
    if c == "gate":
        try: return cmd_gate()
        except Exception as e: print(f"gate error: {e}"); return 2
    if c == "pending": return cmd_pending()
    if c == "count": return cmd_count(*a)
    if c == "overlap":
        return subprocess.run([str(ROOT / ".venv/bin/python"), str(ROOT / "overlap.py"), *a], env=dict(os.environ, OMP_NUM_THREADS="2")).returncode
    if c == "where": return print(json.dumps(where(float(a[0]), float(a[1])), ensure_ascii=False))
    if c == "prepare": return cmd_prepare(a[0])
    if c == "answer": return cmd_answer(*a)
    if c == "skip":
        test = photo_dir()[1]
        for f in map(Path, a):
            if key(f.name) in processed(): continue
            t = meta(f)[0]; mark([f.name])
            if t and not test: note_evening(evening_of(t), skipped=1)
        return
    if c == "log": write_log(); return print(LOG.read_text())
    if c == "finish":
        if not photo_dir()[1]: note_evening(str(dt.date.today()), checked=dt.datetime.now().strftime("%H:%M"))
        r = runlog(); r["finished"] = str(dt.date.today()); (STATE / "runs.json").write_text(json.dumps(r))
        return shutil.rmtree(STATE / "thumbs", ignore_errors=True)
    if c in ("submitted", "declined"):
        f = REPORTS / a[0] / "answers.json"; d = json.loads(f.read_text()); d["status"] = c
        d[c + "_at"] = dt.datetime.now().isoformat(timespec="seconds")
        f.write_text(json.dumps(d, indent=1, ensure_ascii=False)); return write_log()
    print(__doc__); return 2


if __name__ == "__main__": sys.exit(main())
