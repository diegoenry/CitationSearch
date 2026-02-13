# R24 WebSearch v4: OpenAlex Citation Analysis

Citation analysis tool for molecular dynamics engines and molecular visualization software, powered by the [OpenAlex](https://openalex.org/) API, DuckDB, and Streamlit.

## Tracked Software

**MD Engines:** NAMD, GROMACS, AMBER, OpenMM, LAMMPS, Tinker-HP

**Visualization Tools:** VMD, ChimeraX, Chimera, PyMOL, VTX

## Quick Start

### 1. Install dependencies

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure your API key (optional but recommended)

OpenAlex works without an API key but is rate-limited. A free API key gives you 100K requests/day.

Register at https://openalex.org/users/me and then:

```bash
cp .env.example .env
# Edit .env and add your key (and optionally your email)
```

### 3. Collect data

Fetch aggregation data for all software packages (~99 API calls, under 2 minutes):

```bash
python cli.py refresh
```

Or for specific packages only:

```bash
python cli.py refresh --software NAMD VMD GROMACS
```

### 4. Launch the dashboard

```bash
streamlit run app.py
```

Open http://localhost:8501 in your browser.

## Dashboard Pages

| Page | Description |
|------|-------------|
| **Overview** | KPI cards, summary table, citation timeline preview |
| **Manage Papers** | Add/remove tracked papers per software, DOI resolution, deduplication stats |
| **Citation Timeline** | Year-by-year trends with absolute, normalized, cumulative, and growth rate views |
| **Institutions** | Top 30 citing institutions, single or comparison mode (up to 4 software) |
| **Authors** | Top 50 citing authors with h-index enrichment, multi-software overlap analysis |
| **Research Fields** | Topic bar charts, treemaps, cross-software field comparison |
| **Geographic** | Choropleth world maps, top countries, continent breakdown, side-by-side comparison |
| **Software Comparison** | Radar charts, citation share over time, growth rate tables |
| **About & Methodology** | Data pipeline overview, deduplication explanation, API details, limitations |
| **Time to Citation** | Citation rate calculation, bar/line charts, live countdown clocks |
| **Grants & Funding** | Funder distribution, grant details, funding trends (requires full download) |
| **Journals & Venues** | Journal distribution, impact metrics scatter plots, journal trends over time |

### Cross-Page Features

Every analysis page includes sidebar controls for:

- **Time Range Filter** — restrict results to a year/month window (client-side or one cached API call)
- **Journal Impact Filter** — filter citations to high-impact journals (by 2yr citedness, h-index, or JCR IF)
- **Chart Settings** — adjustable chart height, categorical/sequential color palettes, axis ranges

The Authors page additionally supports an **Author Filter** (by h-index, i10-index, or 2yr citedness).

## CLI Reference

```bash
# Refresh aggregation data (fast — uses group_by queries)
python cli.py refresh
python cli.py refresh --software NAMD VMD
python cli.py refresh --force              # ignore cache, re-fetch everything

# Download full citing works for deep analysis (slow — pages through all results)
python cli.py download --software NAMD
python cli.py download --software NAMD --max-results 1000

# Export summary data
python cli.py export --format xlsx --output citations_report.xlsx
python cli.py export --format csv --output citations_report.csv

# Import JCR Impact Factor data from CSV
python cli.py import-jif journal_impact_factors.csv

# Check cache and download status
python cli.py status
```

## Jupyter Notebooks

For ad-hoc analysis and custom queries:

```bash
cd notebooks
jupyter notebook
```

- **01_quick_start.ipynb** — Setup, basic API queries, time-range filtering, impact/author filters, journal queries
- **02_deep_analysis.ipynb** — Full citation download, custom DuckDB SQL, author/institution/topic analysis, journal trends, author metadata

## How It Works

The tool uses two data collection strategies:

- **Aggregation mode** (default): Uses OpenAlex `group_by` queries to get pre-aggregated counts (citations by year, by country, by institution, etc.) in a single API call per metric. This powers the dashboard with ~9 calls per software package. Source (journal) and author metadata are also batch-fetched during refresh.

- **Full download mode** (`cli.py download`): Downloads every individual citing work via cursor pagination for deep-dive analysis (grants, journal trends, detailed author queries). Stored in DuckDB for fast SQL queries.

All data is cached locally in a DuckDB database (`citations.duckdb`) with a 24-hour TTL on aggregation results. When a software has multiple foundational papers, citation counts are **deduplicated** using OpenAlex's native OR filter.

## Project Structure

```
app.py                        # Streamlit main page (Overview)
pages/
  0_Manage_Papers.py          # Add/remove tracked papers per software
  1_Citation_Timeline.py      # Year-by-year citation trends
  2_Institutions.py           # Top citing institutions
  3_Authors.py                # Top citing authors, overlap analysis
  4_Research_Fields.py        # Topics, domains, subfields
  5_Geographic.py             # Country/continent maps
  6_Software_Comparison.py    # Radar charts, market share
  7_About.py                  # Methodology, data sources, auditability
  8_Time_to_Citation.py       # Citation rate, live countdown clocks
  9_Grants_Funding.py         # Funder distribution, grant details, trends
  10_Journals.py              # Journal distribution, impact metrics, trends
cli.py                        # Command-line interface
config.py                     # Software definitions, DOIs, OpenAlex IDs
openalex_client.py            # OpenAlex API client with rate limiting
database.py                   # DuckDB schema, storage, and query layer
data_access.py                # Bridge layer for filtered data access
collectors.py                 # Data collection and aggregation logic
chart_utils.py                # Shared chart settings, palettes, filters
notebooks/
  01_quick_start.ipynb        # Basic exploration, filtering examples
  02_deep_analysis.ipynb      # Full citation deep dives, SQL queries
requirements.txt              # Python dependencies
.env.example                  # Environment variable template
```
