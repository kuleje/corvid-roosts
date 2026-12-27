# corvid-roosts

[Wersja polska](README.pl.md)

A small helper for people who report where rooks, jackdaws and crows sleep in Warsaw. It takes the phone photos from
your evening walk, finds the ones with birds sleeping in trees, helps count the birds, works out the street and
district, and prepares the answers for the city's survey. You check every report, and nothing is sent without your yes.

**This is a private hobby project. It is not an official project of the City of Warsaw or its greenery authority, and
they have not reviewed it.** Parts of the code and this text were written with Claude, Anthropic's AI model.

## The city's roost count

In winter, large numbers of corvids (the crow family) spend the night together in Warsaw's trees. Such a sleeping place
is called a roost. Warsaw's greenery authority, Zarząd Zieleni m.st. Warszawy, wants to know where the roosts are, how
many birds use them, and whether the birds keep coming back to the same places. From 2 November 2026 to the end of
January 2027 it asks residents to help: if you see corvids sitting together after sunset, you fill in an online form
with the place and a rough number of birds.

- City page, with the form (in Polish):
  [Gdzie śpią krukowate?](https://zzw.waw.pl/2026/11/02/gdzie-spia-krukowate-pomoz-nam-w-obserwacjach-ich-noclegowisk)
- If you go in a group, only one of you should send the form.

You don't need this program to take part. The form alone is enough.

## How it works

1. **Photos arrive.** You photograph the trees with your phone. The photos reach a folder on your computer, for example
   through [Syncthing](https://syncthing.net/).
2. **Night check.** From 21:00, `roost.py gate` looks at file names, times and GPS data only. It asks: are there new
   photos taken between sunset and sunrise?
3. **Sorting.** `roost.py pending` groups photos taken close together in place and time. An AI agent (or you) looks at
   small previews and skips everything that doesn't show roosting birds.
4. **Counting.** `count_birds.py` cuts each photo into tiles and runs [OWLv2](https://huggingface.co/google/owlv2-base-patch16-ensemble),
   a model that finds objects described in words, such as "a crow". Simple checks on size and darkness remove some
   false hits. It saves a copy of the photo with a red box around each counted bird.
5. **Same tree twice?** `overlap.py` tries to line up photos of the same trees, so that a bird in two photos is counted
   once. When it can't tell, it says "unknown" and someone has to compare the photos by eye.
6. **Correction by eye.** The agent (or you) looks at the marked photos, adds missed birds and removes false hits. The
   result is an estimate with a low and a high figure.
7. **Place.** `roost.py where` finds the district, park and nearest street in a map file on your computer.
8. **Report.** `roost.py prepare` writes a folder with the answers, copies of the photos and a review page.
9. **You decide.** You open the review page, compare it with what you saw, and correct it. Only after your yes is the
   form filled in and sent. `LOG.md` keeps one line per evening.

The program has no code that sends anything to the city. The form is a separate step: you do it, or an agent does it
in a browser after you approve that report.

## How good are the counts?

Not good enough to use unchecked. These are the corrections recorded for one observer's photos in December 2026:

| Photo | Boxes from the program | After correction by eye |
|---|---|---|
| A | 61 | about 54 |
| B | 16 | about 72 |
| C | 85 | about 75 |
| D | 43 | about 41 |
| E | 50 | about 75 |
| F | 46 | about 39 |

In photo B the program boxed 16 of about 72 birds in one tree. The rest were counted by eye. In another photo it boxed two
seed clusters and no birds, where about four birds were sitting.

The corrected numbers are not the truth either. An AI agent made most of them from enlarged photos, and nobody
checked them against a separate count on the spot. The city's form asks only for a range (1-50, 51-100, 101-200,
201-500 or more), which is about as precise as this method can be.

## Limits

- It misses birds that overlap, sit deep in the crown, or sit in haze near a street lamp. It mistakes knots of twigs,
  old nests and seed clusters for birds.
- It doesn't tell rooks, jackdaws and crows apart.
- A photo shows one side of a tree at one moment. Around dusk the birds may still be moving, so the same birds can
  turn up in two places.
- Photo GPS shows where you stood, not where the tree is. Some phones give the camera only an approximate location.
  Android's 2 km grid is detected and ignored, and then you type the place yourself.
- Sunset times, districts and the closing date are written for Warsaw, winter 2026/27. The review page is in Polish.

## Use it honestly

- **A person must confirm every report.** That person should be the one who saw the birds.
- **Don't use it to send automatic, bulk or invented reports.** The city is trying to learn where real birds sleep.
  False data harms the survey and may harm the birds.
- Don't disturb sleeping birds. No flash, no noise.

## Privacy

`roost.py`, `count_birds.py` and `overlap.py` run on your computer. The one download is the model, before the first count.

An AI agent is different. If you use one, it looks at previews of **all** new night photos in the folder, not only the
ones with birds, and those previews go to the company that runs the agent. If you don't want that, sort the photos
yourself or point the program at a folder that holds only bird photos.

Photos and reports contain exact places and times. Git ignores them here. Keep it that way in your own copy.

## Set it up

You need Linux with systemd, Python 3.12 or 3.13, [uv](https://docs.astral.sh/uv/), and about 3 GB of free disk space. The
counter is limited to 6 GB of memory. No graphics card is needed. HEIC photos work too.

```sh
git clone https://github.com/kuleje/corvid-roosts.git
cd corvid-roosts
uv sync
cp settings.example.toml settings.toml     # then set photo_dir to your photo folder
.venv/bin/hf download google/owlv2-base-patch16-ensemble --exclude pytorch_model.bin   # about 620 MB
```

Build the map file. It isn't in the repository. This downloads OpenStreetMap data for the Mazovia region (about 290 MB)
and cuts out Warsaw's districts, parks and streets:

```sh
mkdir -p data
curl -L -o data/maz.osm.pbf https://download.geofabrik.de/europe/poland/mazowieckie-latest.osm.pbf
uv run --no-project --with osmium build_map.py data/maz.osm.pbf
rm data/maz.osm.pbf
```

Check that it works:

```sh
.venv/bin/python test_roost.py
.venv/bin/python roost.py where 52.2403 21.0085     # a point in Ogród Saski
```

## Use it by hand

To count birds in some photos, without the rest:

```sh
.venv/bin/python count_birds.py photo1.jpg photo2.jpg --out results
```

This takes 2-4 minutes per photo without a graphics card. Look at `results/*_marked.jpg` before you trust a number.

The full evening, step by step:

```sh
.venv/bin/python roost.py pending                      # new night photos, grouped
.venv/bin/python roost.py skip FILE...                 # not birds
.venv/bin/python roost.py count state/out FILE...      # run the detector
.venv/bin/python roost.py overlap state/out FILE...    # two or more photos: same trees?
.venv/bin/python roost.py prepare state/spec.json      # write the report; fields are described in the code
.venv/bin/python roost.py answer REPORT_ID place="..." # correct an answer
.venv/bin/python roost.py submitted REPORT_ID          # after you sent the form (or: declined)
.venv/bin/python roost.py finish                       # done for this evening
```

## Run it every evening with an agent

`.trud/worker-prompt.md` holds the instructions for an AI coding agent that does steps 3 to 8 and then tells you a report is
ready. The author runs it with Claude Code and a personal job scheduler called `trud`. With another scheduler, run
`roost.py gate` first, start the agent only if it exits with 0, and replace the `trud worker` commands in the prompt.
`CLAUDE.md` tells an agent what to do after you approve a report.

| File | What it does |
|---|---|
| `roost.py` | everything except finding birds: night check, grouping, places, reports, log |
| `count_birds.py` | finds and counts birds in a photo |
| `overlap.py` | finds photos that show the same trees |
| `build_map.py` | builds `data/warsaw.json` |
| `test_roost.py` | tests |
| `camera.stignore.example` | optional Syncthing filter for the photo folder |

## Licences

- **This code:** [MIT](LICENSE), © 2026 Filip Stachnik.
- **Map data:** © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the
  [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/), from an extract by
  [Geofabrik](https://download.geofabrik.de/europe/poland/mazowieckie.html). `data/warsaw.json` is made from it, so if
  you share that file, keep this credit and the same licence.
- **Model:** OWLv2 (`google/owlv2-base-patch16-ensemble`) by Google, Apache 2.0. It is downloaded, not included. Its
  authors describe it as a research output.
- **Libraries:** installed by `uv`, not included. The direct ones have permissive licences (OpenCV and Transformers: Apache 2.0;
  NumPy, SciPy, PyTorch: mainly BSD; Pillow: MIT-CMU). One exception: `pillow-heif`, used for HEIC photos, is BSD,
  but its ready-made packages include GPLv2 and LGPLv3 parts. That matters if you bundle and redistribute everything together.
