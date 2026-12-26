"""One-off: cut Warsaw's districts, parks and streets out of a Geofabrik extract into data/warsaw.json.
   uv run --no-project --with osmium build_map.py data/maz.osm.pbf"""
import json, sys, osmium
D, P, S = [], [], []
box = lambda y, x: 52.09 < y < 52.38 and 20.84 < x < 21.29
def rings(a): return [[(round(n.lat, 6), round(n.lon, 6)) for n in r] for o in a.outer_rings() for r in [o, *a.inner_rings(o)]]
class H(osmium.SimpleHandler):
    def area(self, a):
        t = a.tags; n = t.get("name")
        if not n: return
        dist = t.get("boundary") == "administrative" and t.get("admin_level") == "9"
        park = t.get("leisure") in ("park", "garden", "nature_reserve") or t.get("landuse") in ("cemetery", "forest")
        if dist or park:
            r = rings(a)
            if r and box(*r[0][0]): (D if dist else P).append(dict(name=n, rings=r))
    def way(self, w):
        n = w.tags.get("name")
        if n and w.tags.get("highway") not in (None, "platform", "construction", "proposed"):
            l = [(round(x.lat, 6), round(x.lon, 6)) for x in w.nodes if x.location.valid()]
            if len(l) > 1 and box(*l[0]): S.append((n, l))
N = "Bemowo Białołęka Bielany Mokotów Ochota Praga-Południe Praga-Północ Rembertów Śródmieście Targówek Ursus Ursynów Wawer Wesoła Wilanów Włochy Wola Żoliborz".split()
H().apply_file(sys.argv[1], locations=True, idx="flex_mem")
D = [d for d in D if d["name"] in N]
json.dump(dict(districts=D, parks=P, streets=S), open("data/warsaw.json", "w"), ensure_ascii=False)
print(len(D), sorted(d["name"] for d in D)); print(len(P), "parks", len(S), "streets")
