# AP-TG Area Finder

A static site for searching every district, mandal, city, ward, village, post-office area and PIN code in
**Andhra Pradesh** and **Telangana**, with the number of people living in each. Results download as CSV. It's
plain HTML + JS + JSON on Cloudflare Pages. There's no backend and no personal data: only area-level counts.

Suggested Cloudflare Pages project name: **`aptg-area-finder`** (→ `aptg-area-finder.pages.dev`).

```
scripts/
  sources.py              dataset catalogue: URLs, file names, sizes, licences
  download.py             downloader (asks before each file, resumes, prints manual links on failure)
  gov_projection.py       Census 2011 + official state projection -> people raster for the current year
  build_areas.py          post offices + PIN boundaries  ->  site/data/areas.json  (+ summary)
  build_places.py         districts, mandals, cities, wards, villages  ->  site/data/places.json + full CSV
  validate_areas.py       schema / sanity / no-PII check (stdlib only; used by CI)
  build_area_list.py      optional: your own ward lists (data_manual/wards) matched to PIN codes
  make_sample_inputs.py   tiny synthetic inputs for a pipeline smoke test
site/                     what Cloudflare Pages serves
  index.html  app.js  style.css  _headers
  data/areas.json  data/places.json  data/ap-tg-all-areas.csv
.github/workflows/        validate.yml (every push), update-data.yml (monthly rebuild)
```

## How the people counts are made

Every count starts from a **Government of India** figure:

1. **Census of India 2011** official counts for every village, and for every mandal (whose towns and cities are
   the mandal count minus its villages).
2. The WorldPop 100 m population map is corrected against those counts, area by area: each census area's factor
   is its census count divided by the map's people there in 2015 (the map's earliest year, closest to the census).
3. That factor is applied to the map for the current year. So places that grew fast since (Hyderabad's outer
   towns) keep their growth, and places that shrank keep their decline.
4. Each state is then scaled to the **official state projection**: *Population Projections for India and
   States 2011–2036*, Technical Group report, National Commission on Population, MoHFW (2020), Table 21.
   For 2026: Andhra Pradesh **53,709,000**, Telangana **38,636,000**. The state totals on the site equal these.
5. The people inside any shape (PIN code, city, ward, village, mandal) are added up from that map.

| Level | Count shown | What it is |
|---|---|---|
| District (23, 2011 layout), mandal (1,130), village (28,153) | People (Census 2011) | Official census count |
| Same | People now | Census grown to this year with the official state projection |
| City / town (185), ward (4,128), PIN code (1,887) | People now | Estimate: the government doesn't publish counts at these levels |

Age groups aren't shown. Set age targeting (e.g. 30+) in Meta / Google Ads' own audience settings.

### Known gaps
- **Wards:** the government ward file (Swachh Bharat Mission – Urban) has wards for 109 AP and 38 TG towns.
  Another 55 Telangana towns have only a city outline, so they appear as cities with 0 wards. Some towns name
  wards by number only.
- **PIN codes:** 15 directory PINs have no published boundary, so they show "—".
- **Districts** follow the 2011 census layout (13 AP + 10 TG); 2011 Khammam still includes the seven mandals that
  moved to Andhra Pradesh in 2014. State totals are added up from mandals, which carry today's state. New district names (Kakinada, NTR, Medchal-
  Malkajgiri, …) are searchable through mandals, cities and the post-office directory.
- The post-office directory copy is from mid-2024; add a data.gov.in API key for the latest monthly one.

## 1. Set up Python

Python 3.10–3.12. On Windows the wheels bundle GDAL, so no OSGeo4W or conda is needed.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## 2. Get the data (about 1.9 GB, into `data_raw/`, git-ignored)

`python scripts/download.py --list` shows each dataset, its size and whether it's present. Download them all:

```powershell
python scripts/download.py worldpop boundaries pincode_directory_mirror census_mandals census_districts census_villages sbm_wards sbm_ulbs
$env:POP_YEAR="2015"; python scripts/download.py worldpop; Remove-Item Env:POP_YEAR
```

Each file's source, size and licence is shown before a `y/N` prompt. Interrupted downloads resume on rerun. If
one fails, the script prints the direct link and the exact path to save it to.

| Key | What | Size |
|---|---|---|
| `worldpop` | WorldPop R2025A, India, 100 m constrained: the current year, plus 2015 (`POP_YEAR=2015`) | ~750 MB each |
| `boundaries` | India Post delivery-office PIN boundaries (data.gov.in, mirrored) | 25 MB |
| `pincode_directory_mirror` | India Post All India Pincode Directory (data.gov.in CSV, mirrored) | 24 MB |
| `census_mandals` / `census_districts` / `census_villages` | Census 2011 boundaries with official counts | 53 / 24 / 29 MB |
| `sbm_wards` / `sbm_ulbs` | City ward and city outline boundaries (SBM-Urban, MoHUA) | 70 / 15 MB |

## 3. Build

```powershell
python scripts/build_areas.py --boundaries data_raw/pincode_boundaries.parquet --boundary-label "India Post delivery-office PIN boundaries (data.gov.in)"
python scripts/build_places.py
python scripts/validate_areas.py
```

About 15 minutes and 2–3 GB of RAM in total. Both builds print a summary: people per state, top PIN codes and
top cities, and a check against the census and projection totals.

## 4. Test the site locally

```powershell
python -m http.server 8788 --bind 127.0.0.1 --directory site
# open http://127.0.0.1:8788
```

## 5. Push to GitHub

```powershell
git init; git add .; git commit -m "AP-TG Area Finder"
git branch -M main
git remote add origin https://github.com/<you>/aptg-area-finder.git
git push -u origin main
```

`data_raw/` and `data_work/` are git-ignored; the built files in `site/data/` are committed.

## 6. Deploy on Cloudflare Pages

Cloudflare dashboard → Workers & Pages → Create → Pages → *Connect to Git* → pick the repo, then:
- Framework preset: **None**
- Build command: *(leave empty)*
- Build output directory: **`site`**

Every push to `main` redeploys. `site/_headers` sets security and cache headers.

## Keeping the numbers up to date

`.github/workflows/update-data.yml` rebuilds everything on the 5th of each month (or on *Run workflow*) and opens
a pull request; merge it to publish.
- **Post offices / PIN codes:** India Post's latest monthly directory if the secret `DATA_GOV_IN_API_KEY` is set
  (free key from data.gov.in → My Account), otherwise the mirror.
- **People now:** moves to the new year each January, along the official projection and WorldPop's map for that
  year (available through 2030).
- **Census 2027:** when its village and ward counts are published, swap them in for the 2011 counts in
  `gov_projection.py` and update `PROJECTION`.

Enable Settings → Actions → General → *Allow GitHub Actions to create and approve pull requests*.

## Data sources and licences
- Census of India 2011 village, mandal and district counts and boundaries (Office of the Registrar General &
  Census Commissioner, Government of India), via the india-geodata compilation.
- National Commission on Population, MoHFW, *Population Projections for India and States 2011–2036* (2020).
- Swachh Bharat Mission – Urban (MoHUA): city and ward boundaries.
- India Post: All India Pincode Directory and PIN boundaries, data.gov.in, Government Open Data License – India.
- WorldPop (University of Southampton), R2025A 100 m population: CC BY 4.0.
