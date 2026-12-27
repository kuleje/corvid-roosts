# corvid-roosts

[English version](README.md)

Małe narzędzie dla osób, które zgłaszają, gdzie w Warszawie śpią gawrony, kawki i wrony. Bierze zdjęcia z telefonu
z wieczornego spaceru, wybiera te, na których ptaki śpią na drzewach, pomaga je policzyć, ustala ulicę i dzielnicę
i przygotowuje odpowiedzi do miejskiej ankiety. Każde zgłoszenie sprawdzasz samodzielnie. Bez twojej zgody nic nie
zostaje wysłane.

**To prywatny projekt hobbystyczny. Nie jest to oficjalny projekt m.st. Warszawy ani Zarządu Zieleni i żadna z tych
instytucji go nie sprawdzała.** Część kodu i tego tekstu powstała z pomocą Claude, modelu AI firmy Anthropic.

## Miejskie liczenie noclegowisk

Zimą duże stada ptaków krukowatych spędzają noce razem na warszawskich drzewach. Takie miejsce to noclegowisko.
Zarząd Zieleni m.st. Warszawy chce wiedzieć, gdzie są noclegowiska, ile ptaków z nich korzysta i czy ptaki wracają
w te same miejsca. Od 2 listopada 2026 do końca stycznia 2027 prosi o pomoc mieszkańców: jeśli po zachodzie słońca
zobaczysz krukowate siedzące razem, wypełniasz ankietę online i podajesz miejsce oraz przybliżoną liczbę ptaków.

- Strona Zarządu Zieleni z ankietą:
  [Gdzie śpią krukowate?](https://zzw.waw.pl/2026/11/02/gdzie-spia-krukowate-pomoz-nam-w-obserwacjach-ich-noclegowisk)
- Jeśli idziecie w grupie, ankietę wysyła tylko jedna osoba.

Ten program nie jest potrzebny, żeby wziąć udział. Wystarczy sama ankieta.

## Jak to działa

1. **Zdjęcia trafiają na komputer.** Fotografujesz drzewa telefonem. Zdjęcia lądują w folderze na komputerze, na
   przykład przez [Syncthing](https://syncthing.net/).
2. **Sprawdzenie pory.** Od 21:00 `roost.py gate` patrzy tylko na nazwy plików, godziny i dane GPS. Sprawdza, czy są
   nowe zdjęcia zrobione między zachodem a wschodem słońca.
3. **Wybór zdjęć.** `roost.py pending` grupuje zdjęcia zrobione blisko siebie i w podobnym czasie. Agent AI (albo ty)
   ogląda małe podglądy i odrzuca wszystko, na czym nie widać śpiących ptaków.
4. **Liczenie.** `count_birds.py` dzieli zdjęcie na kawałki i uruchamia
   [OWLv2](https://huggingface.co/google/owlv2-base-patch16-ensemble), model, który szuka obiektów opisanych słowami,
   np. „a crow”. Proste testy wielkości i jasności usuwają część pomyłek. Program zapisuje kopię zdjęcia z czerwoną
   ramką wokół każdego policzonego ptaka.
5. **Czy to to samo drzewo?** `overlap.py` próbuje dopasować do siebie zdjęcia tych samych drzew, żeby ptak widoczny
   na dwóch zdjęciach był policzony raz. Gdy nie potrafi tego ocenić, pisze „unknown” i ktoś musi porównać zdjęcia
   na oko.
6. **Poprawki na oko.** Agent (albo ty) ogląda oznaczone zdjęcia, dodaje pominięte ptaki i usuwa pomyłki. Wynik to
   szacunek z dolną i górną granicą.
7. **Miejsce.** `roost.py where` znajduje dzielnicę, park i najbliższą ulicę w pliku z mapą na twoim komputerze.
8. **Raport.** `roost.py prepare` tworzy folder z odpowiedziami, kopiami zdjęć i stroną do sprawdzenia.
9. **Ty decydujesz.** Otwierasz tę stronę, porównujesz ją z tym, co było widać na miejscu, i poprawiasz. Dopiero po
   twojej zgodzie ankieta jest wypełniana i wysyłana. `LOG.md` ma jeden wiersz na każdy wieczór.

W programie nie ma kodu, który wysyła cokolwiek do miasta. Ankieta to osobny krok: wypełniasz ją samodzielnie albo
robi to agent w przeglądarce, gdy zatwierdzisz dany raport.

## Jak dokładne jest liczenie?

Za mało, żeby używać wyników bez sprawdzenia. Oto poprawki zapisane dla zdjęć jednej osoby z grudnia 2026:

| Zdjęcie | Ramki programu | Po poprawkach na oko |
|---|---|---|
| A | 61 | ok. 54 |
| B | 16 | ok. 72 |
| C | 85 | ok. 75 |
| D | 43 | ok. 41 |
| E | 50 | ok. 75 |
| F | 46 | ok. 39 |

Na zdjęciu B program zaznaczył 16 z około 72 ptaków na jednym drzewie. Resztę policzono na oko. Na innym zdjęciu
zaznaczył dwie kępki nasion i ani jednego ptaka, a siedziały tam około cztery.

Poprawione liczby też nie są pewne. Większość poprawek zrobił agent AI na powiększonych zdjęciach i nikt nie porównał
ich z osobnym liczeniem na miejscu. Miejska ankieta pyta tylko o przedział (1-50, 51-100, 101-200, 201-500 albo
więcej) i mniej więcej na taką dokładność pozwala ta metoda.

## Ograniczenia

- Program pomija ptaki, które się zasłaniają, siedzą głęboko w koronie albo w poświacie latarni. Myli z ptakami
  zgrubienia gałęzi, stare gniazda i kępki nasion.
- Nie odróżnia gawronów, kawek i wron.
- Zdjęcie pokazuje jedną stronę drzewa w jednej chwili. O zmierzchu ptaki mogą się jeszcze przemieszczać, więc te
  same ptaki mogą trafić do dwóch miejsc.
- GPS w zdjęciu pokazuje, gdzie stoisz, a nie gdzie jest drzewo. Niektóre telefony podają aparatowi tylko przybliżone
  położenie. Program rozpoznaje dwukilometrową siatkę Androida i pomija takie dane, a miejsce wpisujesz wtedy ręcznie.
- Godziny zachodu słońca, dzielnice i data końca ankiety są wpisane dla Warszawy na zimę 2026/27.

## Używaj uczciwie

- **Każde zgłoszenie musi potwierdzić człowiek.** Najlepiej ten, kto widział ptaki.
- **Nie używaj programu do wysyłania zgłoszeń automatycznych, masowych ani zmyślonych.** Miasto chce się dowiedzieć,
  gdzie naprawdę śpią ptaki. Fałszywe dane szkodzą badaniu i mogą zaszkodzić ptakom.
- Nie płosz śpiących ptaków. Bez lampy błyskowej i bez hałasu.

## Prywatność

`roost.py`, `count_birds.py` i `overlap.py` działają na twoim komputerze. Pobierają tylko model, przed pierwszym
liczeniem.

Z agentem AI jest inaczej. Jeśli go używasz, ogląda podglądy **wszystkich** nowych nocnych zdjęć z folderu, nie tylko
tych z ptakami, a podglądy trafiają do firmy, która prowadzi agenta. Jeśli tego nie chcesz, wybieraj zdjęcia
samodzielnie albo wskaż programowi folder, w którym są tylko zdjęcia ptaków.

Zdjęcia i raporty zawierają dokładne miejsca i godziny. Git je tutaj pomija. Zostaw to tak również w swojej kopii.

## Instalacja

Potrzebujesz Linuksa z systemd, Pythona 3.12 lub 3.13, [uv](https://docs.astral.sh/uv/) i około 3 GB wolnego miejsca
na dysku. Liczenie może zająć najwyżej 6 GB pamięci. Karta graficzna nie jest potrzebna. Zdjęcia HEIC też działają.

```sh
git clone https://github.com/kuleje/corvid-roosts.git
cd corvid-roosts
uv sync
cp settings.example.toml settings.toml     # potem ustaw w nim photo_dir na swój folder ze zdjęciami
.venv/bin/hf download google/owlv2-base-patch16-ensemble --exclude pytorch_model.bin   # około 620 MB
```

Zbuduj plik z mapą. Nie ma go w repozytorium. Te polecenia pobierają dane OpenStreetMap dla Mazowsza (około 290 MB)
i wycinają z nich warszawskie dzielnice, parki i ulice:

```sh
mkdir -p data
curl -L -o data/maz.osm.pbf https://download.geofabrik.de/europe/poland/mazowieckie-latest.osm.pbf
uv run --no-project --with osmium build_map.py data/maz.osm.pbf
rm data/maz.osm.pbf
```

Sprawdź, czy działa:

```sh
.venv/bin/python test_roost.py
.venv/bin/python roost.py where 52.2403 21.0085     # punkt w Ogrodzie Saskim
```

## Ręczne użycie

Samo liczenie ptaków na wybranych zdjęciach:

```sh
.venv/bin/python count_birds.py zdjecie1.jpg zdjecie2.jpg --out results
```

Bez karty graficznej trwa to 2-4 minuty na zdjęcie. Zanim zaufasz liczbie, obejrzyj `results/*_marked.jpg`.

Cały wieczór krok po kroku:

```sh
.venv/bin/python roost.py pending                      # nowe nocne zdjęcia, pogrupowane
.venv/bin/python roost.py skip PLIK...                 # to nie ptaki
.venv/bin/python roost.py count state/out PLIK...      # uruchom liczenie
.venv/bin/python roost.py overlap state/out PLIK...    # co najmniej dwa zdjęcia: czy to te same drzewa?
.venv/bin/python roost.py prepare state/spec.json      # zapisz raport; pola są opisane w kodzie
.venv/bin/python roost.py answer ID_RAPORTU place="..." # popraw odpowiedź
.venv/bin/python roost.py submitted ID_RAPORTU         # po wysłaniu ankiety (albo: declined)
.venv/bin/python roost.py finish                       # koniec na dziś
```

## Codzienne uruchamianie z agentem

W `.trud/worker-prompt.md` są instrukcje (po angielsku) dla agenta AI, który wykonuje kroki 3-8 i daje znać, że raport
jest gotowy. Autor uruchamia go w Claude Code przez własny program do planowania zadań o nazwie `trud`. Jeśli używasz
innego, najpierw uruchom `roost.py gate`, włącz agenta tylko wtedy, gdy kod wyjścia to 0, i zamień w instrukcji
polecenia `trud worker`. `CLAUDE.md` mówi agentowi, co zrobić, gdy zatwierdzisz raport.

| Plik | Co robi |
|---|---|
| `roost.py` | wszystko oprócz szukania ptaków: pora, grupowanie, miejsca, raporty, dziennik |
| `count_birds.py` | znajduje i liczy ptaki na zdjęciu |
| `overlap.py` | znajduje zdjęcia tych samych drzew |
| `build_map.py` | buduje `data/warsaw.json` |
| `test_roost.py` | testy |
| `camera.stignore.example` | opcjonalny filtr Syncthing dla folderu ze zdjęciami |

## Licencje

- **Ten kod:** [MIT](LICENSE), © 2026 Filip Stachnik.
- **Dane mapy:** © [autorzy OpenStreetMap](https://www.openstreetmap.org/copyright), dostępne na licencji
  [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/), z wycinka przygotowanego przez
  [Geofabrik](https://download.geofabrik.de/europe/poland/mazowieckie.html). Z tych danych powstaje `data/warsaw.json`,
  więc jeśli udostępniasz ten plik, zachowaj tę informację i tę samą licencję.
- **Model:** OWLv2 (`google/owlv2-base-patch16-ensemble`) firmy Google, Apache 2.0. Jest pobierany osobno, nie ma go
  w repozytorium. Autorzy opisują go jako wynik badań naukowych.
- **Biblioteki:** instaluje je `uv`, nie ma ich w repozytorium. Te używane bezpośrednio mają swobodne licencje (OpenCV
  i Transformers: Apache 2.0; NumPy, SciPy, PyTorch: głównie BSD; Pillow: MIT-CMU). Wyjątek to `pillow-heif` do zdjęć
  HEIC: sam jest na licencji BSD, ale jego gotowe paczki zawierają części na GPLv2 i LGPLv3. Ma to znaczenie, jeśli
  rozpowszechniasz wszystko razem w jednej paczce.
