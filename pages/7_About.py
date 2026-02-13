"""About — methodology, data sources, and auditability."""

import streamlit as st
import pandas as pd
import time

from config import ALL_SOFTWARE, AGGREGATION_FIELDS
from data_access import get_db

st.set_page_config(page_title="About & Methodology", page_icon="Info", layout="wide")
st.title("About & Methodology")
st.caption(
    "How this application collects, processes, and presents bibliometric data. "
    "Designed for transparency and auditability."
)


db = get_db()

# =============================================================================
# Methodology Infographic
# =============================================================================
st.header("Data Pipeline Overview")
st.caption("How data flows from configuration through collection, storage, filtering, and visualization.")

try:
    st.graphviz_chart("""
    digraph pipeline {
        rankdir=LR
        bgcolor="transparent"
        node [fontname="Helvetica" fontsize=11 style="filled,rounded" shape=box]
        edge [fontname="Helvetica" fontsize=9 color="#666666"]

        // --- Layer 1: Configuration ---
        subgraph cluster_config {
            label="Configuration" style="rounded,dashed" color="#888888" fontname="Helvetica" fontsize=12
            config [label="config.py\\nSoftware &\\nPaper Definitions" fillcolor="#E3F2FD"]
            manage [label="Manage Papers\\n(Streamlit page)" fillcolor="#E3F2FD"]
        }

        // --- Layer 2: Collection ---
        subgraph cluster_collect {
            label="Data Collection  (cli.py refresh)" style="rounded,dashed" color="#888888" fontname="Helvetica" fontsize=12
            api [label="OpenAlex API\\n(REST)" fillcolor="#FFF3E0" shape=cylinder]
            agg [label="Aggregation\\nQueries\\n(group_by)" fillcolor="#FFF3E0"]
            full [label="Full Citation\\nDownload\\n(cursor pagination)" fillcolor="#FFF3E0"]
            src_api [label="Source &\\nAuthor Metadata\\n(/sources, /authors)" fillcolor="#FFF3E0"]
        }

        // --- Layer 3: Storage ---
        subgraph cluster_storage {
            label="Local Storage  (DuckDB)" style="rounded,dashed" color="#888888" fontname="Helvetica" fontsize=12
            cache [label="aggregation_cache\\n(JSON results)" fillcolor="#E8F5E9"]
            works [label="citing_works\\nwork_authors\\nwork_topics" fillcolor="#E8F5E9"]
            sources [label="sources\\n(journal metrics)" fillcolor="#E8F5E9"]
            authors [label="authors\\n(author metrics)" fillcolor="#E8F5E9"]
        }

        // --- Layer 4: Filters ---
        subgraph cluster_filters {
            label="Filters  (sidebar controls)" style="rounded,dashed" color="#888888" fontname="Helvetica" fontsize=12
            time_f [label="Time Range\\n(year / month)" fillcolor="#F3E5F5"]
            impact_f [label="Journal Impact\\n(2yr citedness,\\nh-index, JIF)" fillcolor="#F3E5F5"]
            author_f [label="Author Filter\\n(h-index, i10-index,\\n2yr citedness)" fillcolor="#F3E5F5"]
        }

        // --- Layer 5: Dashboard ---
        subgraph cluster_dash {
            label="Streamlit Dashboard" style="rounded,dashed" color="#888888" fontname="Helvetica" fontsize=12
            pages [label="Analysis Pages\\nTimeline | Authors |\\nInstitutions | Journals |\\nGeographic | Grants" fillcolor="#FCE4EC"]
        }

        // Edges
        config -> agg
        manage -> agg
        config -> full
        api -> agg [style=invis]
        agg -> api [dir=both label="  ~9 calls\\n  per software"]
        full -> api [dir=both label="  cursor\\n  pages"]
        src_api -> api [dir=both label="  /sources\\n  /authors"]

        agg -> cache
        full -> works
        src_api -> sources
        src_api -> authors

        cache -> time_f
        cache -> impact_f
        works -> time_f
        sources -> impact_f
        authors -> author_f

        time_f -> pages
        impact_f -> pages
        author_f -> pages
    }
    """, use_container_width=True)
except Exception:
    # Fallback if graphviz is not available
    st.info(
        "**Pipeline:** config.py  -->  OpenAlex API (aggregation + full download)  "
        "-->  DuckDB (cache, works, sources, authors)  -->  "
        "Filters (time, journal impact, author)  -->  Dashboard pages"
    )

st.markdown("---")

# =============================================================================
# 1. Data Source
# =============================================================================
st.header("1. Data Source: OpenAlex")

st.markdown("""
All bibliometric data in this application comes from
**[OpenAlex](https://openalex.org/)**, an open and comprehensive catalog of the
global research system maintained by [OurResearch](https://ourresearch.org/).

| Property | Detail |
|---|---|
| **Coverage** | 250M+ works, 90K+ sources, 100M+ authors |
| **Update frequency** | Daily |
| **License** | [CC0 (public domain)](https://creativecommons.org/publicdomain/zero/1.0/) |
| **API documentation** | [docs.openalex.org](https://docs.openalex.org/) |
| **Entity types used** | Works, Authors, Institutions, Topics, Countries |

OpenAlex indexes metadata from Crossref, PubMed, institutional repositories,
and other sources. It assigns each scholarly work a persistent identifier
(e.g., `W2150981663`) and links it to structured metadata including authors,
institutions, topics, and citation relationships.
""")

# =============================================================================
# 2. Software & Paper Definitions
# =============================================================================
st.header("2. Software Packages & Foundational Papers")

st.markdown("""
Each software package is represented by one or more **foundational papers** —
the publications that users are expected to cite when using the software. These
papers are identified by their **DOI** and/or **OpenAlex Work ID**.

Papers can be managed through the **Manage Papers** page. The initial set is
defined in `config.py` and seeded into the database on first run.
""")

# Show current tracked papers
papers_df = db.get_software_papers()
if not papers_df.empty:
    display = papers_df[
        ["software_name", "software_group", "openalex_id", "doi", "paper_year", "short_title"]
    ].copy()
    display.columns = ["Software", "Group", "OpenAlex ID", "DOI", "Year", "Title"]
    display["Group"] = display["Group"].map(
        {"md_engine": "MD Engine", "viz_tool": "Visualization"}
    )
    st.dataframe(display, use_container_width=True, hide_index=True)

    st.markdown(f"**Currently tracking {len(display)} papers across "
                f"{display['Software'].nunique()} software packages.**")

# =============================================================================
# 3. Citation Collection Method
# =============================================================================
st.header("3. Citation Collection Method")

st.markdown("""
This application uses an **aggregation-first** data strategy that minimizes API
calls while providing comprehensive analytics.

### 3.1. Aggregation Queries (Dashboard Views)

For each software package, we query the OpenAlex API using
[`group_by`](https://docs.openalex.org/how-to-use-the-api/get-groups-of-entities)
aggregations. This returns pre-computed counts grouped by a specified field —
equivalent to a SQL `GROUP BY` clause.

**API query pattern:**
```
GET https://api.openalex.org/works
    ?filter=cites:{work_id_1}|{work_id_2}|...
    &group_by={field}
```

The `cites:` filter selects all works that cite any of the listed paper IDs.
The `|` (OR) operator means a work citing *any* of the papers is included.
""")

st.markdown("**Aggregation fields collected per software:**")

field_descriptions = {
    "publication_year": "Citation counts by year of publication",
    "authorships.institutions.id": "Citation counts by citing institution",
    "authorships.author.id": "Citation counts by citing author",
    "primary_topic.id": "Citation counts by primary research topic",
    "authorships.institutions.country_code": "Citation counts by country of citing institution",
    "open_access.oa_status": "Citation counts by open access status (gold, green, hybrid, etc.)",
    "type": "Citation counts by work type (journal-article, proceedings-article, etc.)",
    "funders.id": "Citation counts by funding agency",
    "primary_location.source.id": "Citation counts by journal/publication venue",
}

field_rows = []
for f in AGGREGATION_FIELDS:
    field_rows.append({
        "API Field": f"`{f}`",
        "Description": field_descriptions.get(f, ""),
        "Dashboard Page": {
            "publication_year": "Timeline, Comparison",
            "authorships.institutions.id": "Institutions",
            "authorships.author.id": "Authors",
            "primary_topic.id": "Research Fields",
            "authorships.institutions.country_code": "Geographic",
            "open_access.oa_status": "Research Fields",
            "type": "Research Fields",
            "funders.id": "Grants & Funding",
            "primary_location.source.id": "Journals",
        }.get(f, ""),
    })

st.markdown(
    pd.DataFrame(field_rows).to_markdown(index=False),
    unsafe_allow_html=True,
)

st.markdown("""
Each aggregation query costs **1 API credit** and returns up to 200 groups.
With 9 fields per software and 11 software packages, a full refresh requires
approximately **99 API calls** plus source metadata fetches — completing in
under two minutes.

### 3.2. Full Citation Download (Deep Dives)

For detailed analysis beyond what aggregations provide, the application can
download **all citing works** for a software package using cursor-based
pagination. This retrieves the full metadata for each citing work, including:

- Work ID, DOI, title, publication year
- All authors with institutional affiliations
- All assigned topics (with relevance scores)
- Open access status and work type

Downloaded works are stored in the local DuckDB database for offline querying.
This is the "slow path" — a software with 60,000+ citations requires hundreds
of API calls — and is triggered only on-demand via the CLI:

```bash
python cli.py download --software NAMD
```
""")

# =============================================================================
# 4. Deduplication
# =============================================================================
st.header("4. Citation Deduplication")

st.markdown("""
When a software package has **multiple foundational papers** (e.g., GROMACS has
a 1995 and a 2015 paper), simply summing the individual `cited_by_count` values
**overcounts** citations. A single research paper that cites both the 1995 and
2015 GROMACS papers would be counted twice.

### How deduplication works

OpenAlex's `cites:` filter with the OR operator (`|`) handles deduplication
natively:

```
filter=cites:W1031578623|W1981021420
```

This returns all works that cite **at least one** of the listed papers. A work
citing both papers appears only once in the result set. The `meta.count` field
in the API response gives the **true deduplicated citation count**.

We store this deduplicated total alongside the individual paper counts, allowing
the dashboard to report:
- **Individual citation counts** per paper (as reported by OpenAlex)
- **Deduplicated total** for the software as a whole
- **Overlap percentage** — the fraction of citations that cite multiple papers
""")

# Show dedup stats for multi-paper software
summary = db.get_software_summary()
multi_paper = summary[summary["papers"] > 1].copy()
if not multi_paper.empty:
    st.markdown("**Current deduplication statistics for multi-paper software:**")
    for _, row in multi_paper.iterrows():
        sw_name = row["software_name"]
        sw_papers = db.get_software_papers(sw_name)
        individual_sum = sw_papers["total_citations"].sum()
        dedup = db.get_dedup_total(sw_name)
        if dedup is not None and individual_sum > 0:
            overlap = (1 - dedup / individual_sum) * 100
            st.markdown(
                f"- **{sw_name}** ({int(row['papers'])} papers): "
                f"individual sum = {individual_sum:,}, "
                f"deduplicated = {dedup:,}, "
                f"overlap = {overlap:.1f}%"
            )

# =============================================================================
# 5. Caching & Data Freshness
# =============================================================================
st.header("5. Caching & Data Freshness")

st.markdown("""
Aggregation results are cached locally in the DuckDB database with a
**configurable time-to-live (TTL)**, defaulting to **24 hours**. This means:

- **First query**: calls the OpenAlex API, stores the result with a timestamp.
- **Subsequent queries within TTL**: served from the local cache (no API call).
- **After TTL expires**: the cached result is considered stale and is refreshed
  on the next request.

The cache key is a SHA-256 hash of the sorted work IDs and the aggregation
field, ensuring that:
- Changing which papers are tracked for a software invalidates the cache.
- Different aggregation fields have independent cache entries.
- The cache is deterministic and reproducible.

**Cache management:**
- Adding or removing a paper automatically clears the cache for that software.
- The "Refresh" button on any page forces re-collection from OpenAlex.
- Cache status is visible in the **Cache & Download Status** expander on the
  Overview page.
""")

cache_df = db.cache_status()
if not cache_df.empty:
    st.markdown("**Current cache status:**")
    st.dataframe(cache_df, use_container_width=True, hide_index=True)

# =============================================================================
# 6. Journals & Impact Factor Analysis
# =============================================================================
st.header("6. Journals & Impact Factor Analysis")

st.markdown("""
The **Journals & Venues** page and the cross-page **Journal Impact Filter**
provide insight into where citing works are published and allow filtering all
analyses by journal quality.

### 6.1. Journal Distribution

The journal distribution is collected via the `primary_location.source.id`
aggregation field during `python cli.py refresh`. This provides the top 200
journals by citation count for each software — at zero additional cost beyond
the standard aggregation queries.

### 6.2. Source Metadata

After aggregation collection, the refresh process batch-fetches metadata for
all unique journals from the OpenAlex `/sources` API. This metadata includes:

| Field | Description |
|---|---|
| `display_name` | Journal or venue name |
| `issn_l` | Linking ISSN |
| `type` | Source type (journal, repository, conference, etc.) |
| `is_oa` | Whether the source is fully open access |
| `2yr_mean_citedness` | OpenAlex's 2-year mean citedness (free, approximate JIF) |
| `h_index` | Source h-index |
| `works_count` | Total works published |
| `cited_by_count` | Total citations to works in this source |

### 6.3. Impact Metrics

Three journal impact metrics are available:

1. **OpenAlex 2yr Mean Citedness** (free, always available): The mean number
   of citations received by works published in the source over the prior
   2 years, divided by the number of works published in that 2-year window.
   This is conceptually similar to the Journal Impact Factor but calculated
   from OpenAlex data.

2. **H-Index** (free, always available): The source's h-index as computed by
   OpenAlex. A source has an h-index of *h* if *h* of its publications have
   been cited at least *h* times.

3. **JCR Impact Factor** (proprietary, requires CSV import): The official
   Clarivate Journal Impact Factor. Available via institutional JCR access.
   Import using:
   ```bash
   python cli.py import-jif journal_impact_factors.csv
   ```
   Expected CSV columns: `issn` (or `journal_name`) + `impact_factor`.

### 6.4. Cross-Page Impact Filter

The **Journal Impact Filter** (available in the sidebar of every analysis page)
restricts results to citations published in journals meeting a minimum impact
threshold. It works differently depending on the page type:

| Page type | Mechanism | API cost |
|---|---|---|
| Aggregation pages (Institutions, Authors, etc.) | Qualifying source IDs passed as compound filter to `group_by` API | 1 per unique combo, cached |
| Full-download pages (Grant Details, Trends) | SQL JOIN with `sources` table + `WHERE` clause | 0 (free) |

**API query pattern with impact filter:**
```
GET https://api.openalex.org/works
    ?filter=cites:{work_ids},primary_location.source.id:S1|S2|S3
    &group_by=authorships.institutions.id
```

When the impact filter is disabled, all pages behave exactly as before.

**Note:** If the impact threshold matches too many journals (>400), the
aggregation path cannot be used (URL length limit). In this case, raise the
threshold or use the full download path for that analysis.

### 6.5. Author Filter (Authors Page)

The **Authors** page includes an additional **Author Filter** that restricts
which authors appear in results based on their bibliometric profile. Author
metadata (h-index, i10-index, 2yr mean citedness) is fetched from the OpenAlex
`/authors` API during `python cli.py refresh` and stored in the `authors` table.

Available author metrics:
- **H-Index**: The author's h-index
- **i10-Index**: Number of publications with at least 10 citations
- **2yr Mean Citedness**: Author-level 2-year mean citedness

The author filter is applied client-side by intersecting qualifying author IDs
with the aggregation results — no additional API calls are needed.
""")

# =============================================================================
# 7. Timeline Filtering
# =============================================================================
st.header("7. Timeline Filtering")

st.markdown("""
OpenAlex may report citations with publication years **before the foundational
paper was published**. This can occur when:

- A preprint was available before the journal publication date.
- OpenAlex metadata has an incorrect publication year.
- A retracted or corrected work references a later paper.

To avoid misleading results, all timeline-based visualizations filter out
citations from years **before the earliest foundational paper's publication
year** for each software package. This cutoff is determined by checking the
database first (for user-added papers), then falling back to the configured
defaults.

### 7.1. Time-Range Filtering

Every analysis page supports an optional **time-range filter** accessible via
the sidebar expander. When enabled, only citations published within the
specified range are shown. The filter supports both **year** and **month**
precision.

**How it works (by page type):**

| Page type | Mechanism | API cost |
|---|---|---|
| Timeline / Time-to-Citation (`publication_year`) | Client-side filtering of cached data | **0** (free) |
| Institutions, Authors, Fields, Geographic, Grants Tab 1, Comparison | One filtered `group_by` API call per (software, field, date range) | **1** per unique combo, cached |
| Grants Tabs 2-3 (full download) | SQL `WHERE` clause on local DuckDB | **0** (free) |

**Filtered API query pattern:**
```
GET https://api.openalex.org/works
    ?filter=cites:{work_ids},from_publication_date:2020-01-01,to_publication_date:2023-03-31
    &group_by=authorships.institutions.id
```

Filtered aggregation results are cached separately from unfiltered ones. The
cache key includes the date range, so the same filter applied twice will hit
the cache and cost zero API calls.

When the time-range filter is **disabled** (the default), all pages behave
exactly as before — reading from the existing aggregation cache with no API
cost.
""")

# =============================================================================
# 8. API Details
# =============================================================================
st.header("8. API Authentication & Rate Limiting")

st.markdown("""
The application accesses OpenAlex through its
[REST API](https://docs.openalex.org/). Key technical details:

| Parameter | Value |
|---|---|
| **Base URL** | `https://api.openalex.org` |
| **Authentication** | API key via `OPENALEX_API_KEY` environment variable |
| **Rate limit** | Self-imposed: ~83 requests/second (API limit: 100/s) |
| **Daily credit limit** | 100,000 credits/day (with API key) |
| **Retry strategy** | Exponential backoff on HTTP 429/5xx (up to 5 retries) |
| **Timeout** | 30 seconds per request |
| **Pagination** | Cursor-based for full downloads |

Without an API key, the application falls back to the polite pool (lower rate
limits, identified by `mailto` parameter).
""")

# =============================================================================
# 9. Storage
# =============================================================================
st.header("9. Local Storage: DuckDB")

st.markdown("""
All data is stored in a local **[DuckDB](https://duckdb.org/)** database file
(`citations.duckdb`). DuckDB is an embedded analytical database optimized for
columnar operations — similar in concept to SQLite but designed for analytics
workloads.

### Database schema

| Table | Purpose | Row count |
|---|---|---|
| `software_papers` | Foundational papers for each software | One per paper + dedup sentinel rows |
| `aggregation_cache` | Cached `group_by` API results (JSON) | One per software/field combination |
| `citing_works` | Full metadata for downloaded citing works | Populated on-demand via CLI |
| `work_authors` | Author-institution pairs from downloaded works | Populated on-demand |
| `work_topics` | Topic assignments from downloaded works | Populated on-demand |
| `work_funders` | Funder metadata from downloaded works | Populated on-demand |
| `work_awards` | Grant/award details from downloaded works | Populated on-demand |
| `sources` | Journal/venue metadata (impact, h-index, etc.) | Populated during refresh |
| `authors` | Author metadata (h-index, i10-index, etc.) | Populated during refresh |

The database file is fully portable — it can be copied to another machine and
used without any server or configuration.
""")

# Show actual table sizes
try:
    table_stats = []
    for table in ["software_papers", "aggregation_cache", "citing_works", "work_authors", "work_topics", "work_funders", "work_awards", "sources", "authors"]:
        count = db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        table_stats.append({"Table": table, "Row Count": f"{count:,}"})
    st.markdown("**Current database contents:**")
    st.dataframe(pd.DataFrame(table_stats), use_container_width=True, hide_index=True)
except Exception:
    pass

# =============================================================================
# 10. Verification & Auditability
# =============================================================================
st.header("10. Verification & Auditability")

st.markdown("""
Every data point in this dashboard can be independently verified:

### 10.1. Verify a citation count

For any software, you can verify the total citation count directly via the
OpenAlex API. For example, to check NAMD's deduplicated citation count:

```
https://api.openalex.org/works?filter=cites:W2150981663|W3046751266
```

The `meta.count` field in the JSON response should match the deduplicated total
shown in this dashboard.

### 10.2. Verify an aggregation

Each aggregation query can be reproduced. For example, to see NAMD's citations
by year:

```
https://api.openalex.org/works
    ?filter=cites:W2150981663|W3046751266
    &group_by=publication_year
```

### 10.3. Inspect the local database

The DuckDB database can be queried directly using Python or the DuckDB CLI:

```python
import duckdb
conn = duckdb.connect("citations.duckdb")
conn.execute("SELECT * FROM software_papers").fetchdf()
conn.execute("SELECT * FROM aggregation_cache WHERE software_name = 'NAMD'").fetchdf()
```

### 10.4. Cache key reproducibility

Cache keys are SHA-256 hashes of the sorted work IDs and aggregation field:

```python
import hashlib
key_str = "group_by:W2150981663,W3046751266:publication_year"
cache_key = hashlib.sha256(key_str.encode()).hexdigest()
```

This ensures cache entries are deterministic — the same set of papers and the
same field always produce the same cache key.

### 10.5. Source code

The complete source code for this application is available in the project
directory. Key files:

| File | Purpose |
|---|---|
| `config.py` | Software and paper definitions |
| `openalex_client.py` | API client with rate limiting and retries |
| `database.py` | DuckDB schema and query layer |
| `data_access.py` | Bridge layer for time-range-aware data access |
| `collectors.py` | Data collection and aggregation logic |
| `chart_utils.py` | Shared chart settings, palettes, and time-range widget |
| `app.py` + `pages/` | Streamlit dashboard |
| `cli.py` | Command-line interface for batch operations |
| `pages/10_Journals.py` | Journals & Venues analysis page |
""")

# =============================================================================
# 11. Limitations
# =============================================================================
st.header("11. Known Limitations")

st.markdown("""
1. **OpenAlex coverage is not exhaustive.** While OpenAlex indexes 250M+ works,
   some publications (especially non-English, non-indexed journals, and very
   recent papers) may be missing. Citation counts should be treated as lower
   bounds.

2. **Aggregation queries return at most 200 groups.** For fields with more than
   200 distinct values (e.g., institutions, authors), the API returns only the
   top 200 by count. The full distribution requires a complete citation download.

3. **Institution and author disambiguation is imperfect.** OpenAlex uses
   algorithmic author and institution matching, which may merge or split
   entities incorrectly. See
   [OpenAlex documentation on author disambiguation](https://docs.openalex.org/api-entities/authors).

4. **Topic classification is automated.** OpenAlex assigns topics using a
   machine learning model. Some assignments may not match human judgment,
   particularly for interdisciplinary work.

5. **Citation year filtering is approximate.** The earliest publication year
   cutoff removes pre-publication citations but cannot distinguish between
   legitimate early citations (e.g., citing a preprint) and metadata errors.

6. **Self-citations are included.** The citation counts include self-citations
   (i.e., papers by the software developers citing their own foundational
   papers). OpenAlex does not currently support filtering self-citations in
   `group_by` queries.

7. **Book chapters and software references may be undercounted.** Not all
   citation styles (e.g., citing a software URL rather than a DOI) are captured
   by OpenAlex.

8. **Funding metadata is incomplete.** OpenAlex has ~11.5M grants indexed, but
   fewer than 25% of Crossref articles include funder information. The
   Grants & Funding page shows coverage statistics to quantify this gap. Funding
   data should be treated as a lower bound, not a complete picture.
""")

# =============================================================================
# 12. Technology Stack
# =============================================================================
st.header("12. Technology Stack")

st.markdown("""
| Component | Technology | Version |
|---|---|---|
| **Data source** | [OpenAlex API](https://openalex.org/) | REST API v1 |
| **Database** | [DuckDB](https://duckdb.org/) | >= 1.0 |
| **Dashboard** | [Streamlit](https://streamlit.io/) | >= 1.38 |
| **Charts** | [Plotly](https://plotly.com/python/) | >= 5.22 |
| **HTTP client** | [httpx](https://www.python-httpx.org/) | >= 0.27 |
| **DataFrames** | [pandas](https://pandas.pydata.org/) | >= 2.2 |
| **Language** | Python | >= 3.10 |
""")
