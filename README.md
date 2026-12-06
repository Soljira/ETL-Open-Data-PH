# ETL for Open Data Philippines Datasets

**Clean, integrated Philippine government statistics — explore them in the browser, query them through an API, or download them as CSV.**

This project automatically collects open datasets from Philippine government sources, converts their very different file layouts into **one consistent table**, checks the data quality, and stores it in a PostgreSQL database. On top of that sits a web app where anyone can browse, chart, and export the data **without writing code or using a BI tool such as Tableau**.

🌐 **Live demo:** <https://etl-for-philippine-open-data.onrender.com/>

> ⏱️ The demo runs on a free Render plan, so the first visit after a quiet period can take up to a minute while the server wakes up.

---

## Table of contents

1. [Who is this for?](#who-is-this-for)
2. [Take a tour of the web app](#take-a-tour-of-the-web-app)
3. [How it works](#how-it-works)
4. [Run it yourself](#run-it-yourself)
5. [Running the pipeline](#running-the-pipeline)
6. [REST API](#rest-api)
7. [Project structure](#project-structure)
8. [Testing](#testing)
9. [Data sources and notes](#data-sources-and-notes)
10. [License](#license)

---

## Who is this for?

| If you are a… | You can… |
| :-- | :-- |
| **Student, journalist, or policymaker** | Chart prices, budgets, and other statistics in the **Visualize** page and download the chart or the numbers. No setup. |
| **Researcher or analyst** | Filter the full dataset in **Data Explorer**, or grab the raw and cleaned CSV files from **Downloads**. |
| **Developer** | Pull data from the **REST API** (`/api/v1/…`) as JSON, or fork the pipeline to add a new data source. |

---

## Take a tour of the web app

Everything below is available on the live demo and in any local install. The top navigation bar links to every page.

### 1. Dashboard — start here

The home page ("Pipeline Overview & Metrics") shows how much data is loaded (observations, datasets, categories), whether the database is connected, and shortcuts to the other pages.

![Dashboard](docs/images/screenshots/dashboard.png)

### 2. Visualize — charts without Tableau

Open **Visualize** (`/visualize/`) to turn any loaded dataset into a chart in a few clicks.

1. **Dataset** – search the list (try "rice", "tax", or "peso") and click one.
2. **Measure** – if the dataset has several measures (for example, different commodities), pick one.
3. **Series to compare** – type to search areas or items (a region, a province, a product) and add up to 8.
4. **Choose a view**
   - **Trend over time** – lines or bars; switch between monthly/quarterly and yearly; set a year range. A table under the chart shows the latest value, change since the first point, minimum, and maximum.
   - **Ranking** – the highest or lowest N for a chosen year and period; filter by level (national / region / province).

Use the buttons above the chart to **download a PNG**, **download the plotted data as CSV**, or **copy a link** that reopens the exact same chart (handy for sharing).

![Visualize Trend](docs/images/screenshots/visualize-trend.png)

![Visualize Ranking](docs/images/screenshots/visualize-ranking.png)

### 3. Data Explorer — browse and filter raw rows

**Data Explorer** (`/observations/`) is a searchable table of every observation in the database. Filter by **category**, **dataset ID**, **year**, or search for an entity or metric by name (for example "Region I" or "Palay"), and page through the results.

![Data Explorer](docs/images/screenshots/data-explorer.png)

### 4. Pipeline Control — refresh the data

**Pipeline Control** (`/pipeline/`) lets you refresh the data from the browser and watch a live log. Choose a source (**PSA OpenSTAT**, **BetterGov**, or **Both Sources**), then run the **Full Pipeline** or one step at a time: **1. Extract Data**, **2. Transform & Validate**, **3. Load to Database**. Categories can be selected for extraction.

![Pipeline Control](docs/images/screenshots/pipeline-control.png)

### 5. Downloads — get the files

**Downloads** (`/downloads/`) lists the **raw** files exactly as they were extracted and the **processed** files after cleaning. Download a single file or a whole folder as a ZIP.

> 📸 **Input screenshot here:** Downloads page listing raw and processed files (`/downloads/`) — suggested file: `docs/images/screenshots/downloads.png`

![Downloads](docs/images/screenshots/downloads.png)

### 6. API Reference — for developers

**API Reference** (`/api-docs/`) documents every REST endpoint with examples.

> 📸 **Input screenshot here:** API Reference page (`/api-docs/`) — suggested file: `docs/images/screenshots/api-reference.png`

![API Reference](docs/images/screenshots/api-reference.png)

---

## How it works

```text
Government data sources
 (PSA OpenSTAT, BetterGov Open Data Portal)
        │
        ▼
  Extractors      Download the original CSV files          → data/raw/
        │
        ▼
  Transformers    Reshape every file into one standard     → data/processed/
        │         "long" format
        ▼
  Validator       Completeness, consistency & anomaly checks, quality metrics
        │
        ▼
  PostgreSQL      One `observations` table
        │
        ├──► Django web app   (Dashboard · Visualize · Data Explorer · Pipeline · Downloads)
        └──► REST API         (/api/v1/…  — JSON)
```

### The unified data format

Source files come in many shapes (wide tables, months as columns, regions encoded in labels, and so on). Every file is converted into the same structure, so a single query or chart works across all datasets:

| Column | Meaning | Example |
| :-- | :-- | :-- |
| `dataset_id` | The source table or file | `0012M4ACPI8` |
| `category` | Topic grouping | `Prices`, `Government` |
| `entity_name` | *What* is measured: an area, item, or group | `NATIONAL CAPITAL REGION (NCR)` |
| `variable_name` | *Which* measure | `RAW PEANUT, SHELLED, 1 KG` |
| `year` | Year (empty if the data has no time axis) | `2021` |
| `period` | Month, quarter, or `Annual` if the source gives one | `January` |
| `value` | The number | `98.68` |

<details>
<summary>More diagrams (data model, extraction, transformation, API flow)</summary>

![Entity relationship diagram](docs/images/erd.png)
![Extraction flowchart](docs/images/extraction_flowchart.png)
![Transformation flowchart](docs/images/transformation_flowchart.png)
![API query flowchart](docs/images/api_query_flowchart.png)

</details>

---

## Run it yourself

You have three ways to run the system. **Docker is the easiest.**

| Option | Best for | What you get |
| :-- | :-- | :-- |
| [A. Docker Compose](#option-a--docker-compose-recommended) | Trying it locally with no setup | Database + web app + REST API + DB viewer |
| [B. Local Python](#option-b--local-python-without-docker) | Development | Full control, your own PostgreSQL |
| [C. Render](#option-c--deploy-to-render) | Hosting it online | A public web app, like the live demo |

### Option A — Docker Compose (recommended)

**Requirements:** Docker and Docker Compose.

```bash
# 1. Start everything
docker-compose up --build -d

# 2. Load the sample data that ships with the repo (data/processed → database)
docker-compose exec api python scripts/run_loader.py
```

Then open:

| Service | URL | What it is |
| :-- | :-- | :-- |
| **Web app** | <http://localhost:8000> | Dashboard, Visualize, Data Explorer, … |
| REST API (Flask) | <http://localhost:5000/api/v1/health> | Standalone API server |
| WhoDB | <http://localhost:8080> | Optional browser-based database viewer |
| PostgreSQL | `localhost:5432` | User `user`, password `password`, database `opendata_ph` |

> The web app also serves the same REST API under `/api/v1/…` (for example <http://localhost:8000/api/v1/health>), which is how the Render deployment exposes it.

Stop the services with `docker-compose down` (add `-v` to also delete the database volume). Ports can be changed with the `WEB_PORT`, `API_PORT`, `DB_PORT`, and `WHODB_PORT` environment variables.

### Option B — Local Python (without Docker)

**Requirements:** Python 3.11+ and PostgreSQL 14+.

```bash
python -m venv venv
source venv/bin/activate            # Windows: venv\Scripts\activate
pip install -r requirements.txt

# Point the app at your database (copy and edit)
cp .env.example .env
#   DATABASE_URL=postgresql+pg8000://user:password@localhost:5432/opendata_ph

# Create the tables and load the sample data
python scripts/run_loader.py

# Start the web app
python gui/manage.py migrate --run-syncdb
python gui/manage.py runserver        # → http://localhost:8000

# (optional) start the standalone Flask API on :5000
python main.py
```

If you use [mise](https://mise.jdx.dev/), a local database can be started with `mise exec -- pg_ctl -D .pgdata -l .pgdata/logfile start`.

### Option C — Deploy to Render

The repository includes a `render.yaml` blueprint, which is how the live demo is deployed.

1. Push the repository to GitHub.
2. In Render, choose **New → Blueprint** and select the repository.
3. Render creates a **web service** (the Django app, served by Gunicorn) and a **PostgreSQL database**, and wires `DATABASE_URL` automatically. A persistent disk is mounted for the `data/` folder.
4. Once it is live, open **Pipeline Control** and run **3. Load to Database** (this loads the processed sample files in `data/processed/`) or run the **Full Pipeline** to fetch fresh data. Without this step the Dashboard and Visualize pages will be empty.

> 🔒 The web app has **no login**. On a public deployment, anyone who knows the URL can open **Pipeline Control** and start a run. If that is a concern, put the site behind access control (for example, Render's private service options or a reverse proxy) or remove the `pipeline/` routes.

---

## Running the pipeline

You can run the pipeline from the **Pipeline Control** page or from the command line. Inside Docker, prefix commands with `docker-compose exec api`.

```bash
# Everything: extract → transform → validate → load
python scripts/run_full_pipeline.py                     # both sources
python scripts/run_full_pipeline.py --source psa        # PSA only
python scripts/run_full_pipeline.py --source bettergov  # BetterGov only

# Or step by step
python scripts/run_psa_extraction.py --categories 2M 2E   # download raw files
python scripts/run_bettergov_extraction.py
python scripts/run_transformers.py                        # raw → processed
python scripts/run_validation.py                          # quality report
python scripts/run_loader.py                              # processed → database
```

PSA data is organised by category code (for example `2M` = Prices, `2E` = Agriculture, Forestry, Fisheries). The full list is in `categories.json`.

> **Tip:** extracting every PSA category downloads hundreds of files and makes many requests to the PSA API. Start with a few categories using `--categories`.

---

## REST API

The API returns JSON. Use `http://localhost:8000/api/v1` locally or `https://etl-for-philippine-open-data.onrender.com/api/v1` on the live demo.

| Endpoint | Description |
| :-- | :-- |
| `GET /health` | Service and database status |
| `GET /datasets` | List all datasets |
| `GET /datasets/<dataset_id>` | Details for one dataset |
| `GET /categories` | List all categories |
| `GET /observations` | Query data points (see filters below) |
| `GET /files/<raw\|processed>` | List downloadable files |
| `GET /download/<raw\|processed>.zip` | Download a folder as a ZIP |

**Filters for `/observations`:** `category`, `dataset_id`, `entity_name`, `variable_name`, `year`, `page` (default 1), `per_page` (default 50, max 500).

```bash
# Prices data for 2021, 100 rows per page
curl "https://etl-for-philippine-open-data.onrender.com/api/v1/observations?category=Prices&year=2021&per_page=100"
```

```python
import requests

r = requests.get(
    "https://etl-for-philippine-open-data.onrender.com/api/v1/observations",
    params={"category": "Government", "year": 2023, "per_page": 200},
    timeout=60,
)
r.raise_for_status()
print(r.json())
```

Full, interactive documentation is on the **API Reference** page of the web app.

---

## Project structure

```text
.
├── src/
│   ├── extractors/     # PSA, BetterGov (and DOH) downloaders
│   ├── transformers/   # Convert each source into the unified format
│   ├── validators/     # Data-quality checks
│   ├── loaders/        # Bulk insert into PostgreSQL
│   ├── db/             # Database engine and models
│   └── api/            # Standalone Flask REST API
├── gui/                # Django web app
│   └── dashboard/      #   views, templates, Visualize page (viz.py, viz_views.py)
├── scripts/            # Command-line entry points for each pipeline step
├── data/
│   ├── raw/            # Files exactly as downloaded
│   └── processed/      # Cleaned files in the unified format
├── tests/              # Automated tests
├── docs/               # Design documents and diagrams
├── categories.json     # PSA category codes and names
├── docker-compose.yml  # Local stack: database, web, API, DB viewer
└── render.yaml         # Render deployment blueprint
```

---

## Testing

```bash
pip install -r requirements.txt
pytest                      # run all tests
pytest --cov=src            # with coverage
```

---

## Data sources and notes

- **PSA OpenSTAT** — Philippine Statistics Authority open statistical database (<https://openstat.psa.gov.ph>).
- **BetterGov Open Data Portal** — national budget and tax-collection datasets (<https://data.bettergov.ph>).
- The repository ships with already-processed sample data under `data/processed/` so you can load it straight away with `python scripts/run_loader.py`, without calling any external API.
- Data is shown as published by the sources. Some source tables are not labelled with a human-friendly title, so on the **Visualize** page PSA datasets are identified by their table code plus a sample series name.
- Always check the original source before citing figures in official or published work.

## License

Released under the [MIT License](LICENSE).
