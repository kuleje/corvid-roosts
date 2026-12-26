import datetime as dt, json, tempfile, unittest, io, contextlib
from pathlib import Path
from unittest import mock
import numpy as np
import overlap, roost
D = dt.datetime
class T(unittest.TestCase):
    def test_night(self):
        for t, want in [(D(2026,12,25,15,20),0),(D(2026,12,25,15,33),1),(D(2026,12,26,1,0),1),(D(2026,12,26,7,50),0),
                        (D(2027,1,1,0,5),1),(D(2027,1,20,15,55),0),(D(2027,1,20,16,3),1),(D(2027,1,31,16,15),0),(D(2027,1,31,16,21),1),(D(2027,1,31,12,0),0)]:
            self.assertEqual(roost.is_night(t), bool(want), t)
    def gate(self, now, photos=(), runs=None):
        o = io.StringIO()
        with mock.patch.object(roost, "night_photos", lambda: ([dict(fresh=p == "fresh") for p in photos], False)), \
             mock.patch.object(roost, "note_evening", lambda *a, **k: None), \
             mock.patch.object(roost, "runlog", lambda: runs or {}), contextlib.redirect_stdout(o):
            return roost.cmd_gate(now), o.getvalue()
    def test_gate(self):
        self.assertEqual(self.gate(D(2026,12,26,12), [1])[0], 1)
        self.assertEqual(self.gate(D(2026,12,26,21,5), [1])[0], 0)
        self.assertEqual(self.gate(D(2026,12,26,21,5))[0], 1)
        self.assertEqual(self.gate(D(2026,12,26,21,5), [1, "fresh"])[0], 1)
        self.assertEqual(self.gate(D(2026,12,26,22), [1], {"finished": "2026-12-26"})[0], 1)
        self.assertEqual(self.gate(D(2026,12,27,21,1), [1], {"finished": "2026-12-26", "day": "2026-12-26", "tries": 3})[0], 0)
        self.assertEqual(self.gate(D(2026,12,26,22), [1], {"day": "2026-12-26", "tries": 3})[0], 1)
        self.assertEqual(self.gate(D(2027,1,31,17,50), [1])[0], 0)
        self.assertEqual(self.gate(D(2027,1,31,23,59), [1])[0], 0)
        self.assertEqual(self.gate(D(2027,2,1,0,0), [1])[0], 1)
        self.assertEqual(self.gate(D(2027,2,1,21,0), [1])[0], 1)
        rc, o = self.gate(D(2027,1,30,21,30), [1], {"finished": "2027-01-30"})
        self.assertIn(f"retry_after={int((D(2027,1,31,17,45)-D(2027,1,30,21,30)).total_seconds())}", o)
    def test_groups(self):
        p = lambda m, lat, lon=21.0: dict(t=D(2026,12,26,17,0)+dt.timedelta(minutes=m), lat=lat, lon=lon if lat else None)
        g = roost.groups([p(0,52.2), p(5,52.2005), p(6,52.21), p(7,None), p(9,None), p(200,52.2)])
        self.assertEqual(sorted(map(len, g)), [1, 1, 2, 2])
    def test_processed(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(roost, "STATE", Path(d)):
            roost.mark(["a.jpg"]); roost.mark(["a.jpg", "b.jpg"]); t = (Path(d)/"processed").read_text()
            self.assertEqual(len(t.split()), 2); self.assertNotIn("jpg", t)
    def test_approximate(self):
        for k in (2890, 2900, 2910):   # points on Android's 2 km grid, then 6 decimals like meta()
            self.assertTrue(roost.approximate(round(k * roost.GRID, 6)))
            for off in (.00001, .0001, .008): self.assertFalse(roost.approximate(round(k * roost.GRID + off, 6)))
    def test_settings(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(roost, STATE=Path(d), SETTINGS=Path(d)/"settings.toml"):
            self.assertRaises(FileNotFoundError, roost.photo_dir)
            roost.SETTINGS.write_text('photo_dir = "~/x"'); self.assertEqual(roost.photo_dir(), (Path.home()/"x", False))
            (Path(d)/"test_photos").write_text("/t\n"); self.assertEqual(roost.photo_dir(), (Path("/t"), True))
    def test_overlap_counts(self):
        # 10 birds in a row, 100 px apart. Photo a sees birds 0-6, b (shifted 300 px) sees 3-9, c is unrelated.
        box = lambda xs: [[x-10, 90, x+10, 110] for x in xs]
        birds = [50 + 100*k for k in range(10)]; sh = np.array([[1,0,-300],[0,1,0],[0,0,1]], float)
        a, b, c = box(birds[:7]), box([x-300 for x in birds[3:]]), box([100, 200])
        r = overlap.analyse("abc", [[700,200]]*3, [a, b, c], {(0,1): sh})
        self.assertEqual([(g["photos"], g["best_view"], g["union"]) for g in r], [(["a","b"], 10, 10), (["c"], 2, 2)])
        # b misses one shared bird: still 10. b alone sees one extra shared bird: only the upper figure grows
        self.assertEqual(overlap.analyse("ab", [[700,200]]*2, [a, b[1:]], {(0,1): sh})[0]["best_view"], 10)
        r = overlap.analyse("ab", [[700,200]]*2, [a, b + [[140,20,160,40]]], {(0,1): sh})[0]
        self.assertEqual(r["union"], 11)
        # three photos chained a-b-d: a and d never matched directly
        d = box([x-600 for x in birds[6:]])
        self.assertEqual(overlap.analyse("abd", [[700,200]]*3, [a, b, d], {(0,1): sh, (1,2): sh})[0]["best_view"], 10)
        self.assertEqual(overlap.analyse("ab", [[700,200]]*2, [[], b], {(0,1): sh})[0]["best_view"], 7)
    def test_log_and_same_roost(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(roost, STATE=Path(d)/"s", REPORTS=Path(d)/"r", LOG=Path(d)/"LOG.md"):
            def rep(i, date, time, lat, status="waiting for yes", **k):
                a = dict(id=i, status=status, lat=lat, lon=21.0, estimate=70, low=60, high=80, flags=[], photos=[], **k,
                         form=dict(place="X", number="51-100", date=date, time=time, comments=""))
                (Path(d)/"r"/i).mkdir(parents=True); (Path(d)/"r"/i/"answers.json").write_text(json.dumps(a)); return a
            rep("a", "2027-01-10", "19:00", 52.2); rep("TEST-x", "2027-01-10", "19:00", 52.2)
            roost.note_evening("2027-01-10", skipped=3); roost.note_evening("2027-01-11", checked="21:00"); roost.note_evening("2027-01-11", checked="21:10")
            b = rep("b", "2027-01-14", "00:30", 52.2005, "submitted", submitted_at="2027-01-14T10:00:00")
            roost.note_same_roost(b); roost.write_log()
            self.assertEqual((b["same_roost"], b["flags"]), (["2027-01-10"], [])); self.assertIn("10.01.2027", b["form"]["comments"])
            rows = [l for l in (Path(d)/"LOG.md").read_text().splitlines() if "2027 |" in l]
            self.assertEqual(len(rows), 4)
            self.assertIn("13 Jan", rows[0]); self.assertIn("submitted 2027-01-14 10:00", rows[0]); self.assertIn("not checked", rows[1])
            self.assertIn("no new night photos", rows[2]); self.assertIn("about 70 (60-80), band 51-100: **waiting** | 3 |", rows[3])
            c = rep("c", "2027-01-13", "23:00", 52.2); roost.note_same_roost(c); self.assertEqual(len(c["flags"]), 1)
            e = rep("e", "2027-01-15", "20:00", 52.3); roost.note_same_roost(e); self.assertEqual((e["same_roost"], e["form"]["comments"]), ([], ""))
    def test_bands(self):
        self.assertEqual([roost.band(n) for n in (1,50,51,100,200,201,500,501)], ["1-50","1-50","51-100","51-100","101-200","201-500","201-500","over 500"])
unittest.main()
