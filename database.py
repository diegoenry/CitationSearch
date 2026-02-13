"""DuckDB schema, storage, caching, and query layer."""

import csv
import json
import time
from pathlib import Path

import duckdb
import pandas as pd

DB_PATH = Path(__file__).parent / "citations.duckdb"
DEFAULT_TTL_HOURS = 24


def _and(clause: str) -> str:
    """Prepend 'AND' to a non-empty SQL clause fragment."""
    return f"AND {clause}" if clause else ""


class Database:
    """DuckDB-based storage for citation data and aggregation cache."""

    def __init__(self, db_path: str | Path | None = None):
        self.db_path = str(db_path or DB_PATH)
        self.conn = duckdb.connect(self.db_path)
        self._create_tables()
        self._migrate_schema()

    def _create_tables(self):
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS software_papers (
                software_name VARCHAR,
                software_group VARCHAR,
                doi VARCHAR,
                openalex_id VARCHAR,
                paper_year INTEGER,
                short_title VARCHAR,
                total_citations INTEGER DEFAULT 0,
                last_updated DOUBLE,
                PRIMARY KEY (software_name, openalex_id)
            )
        """)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS aggregation_cache (
                query_hash VARCHAR PRIMARY KEY,
                software_name VARCHAR,
                field VARCHAR,
                result_json VARCHAR,
                timestamp DOUBLE,
                ttl_hours DOUBLE DEFAULT 24
            )
        """)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS citing_works (
                work_id VARCHAR,
                source_software VARCHAR,
                doi VARCHAR,
                display_name VARCHAR,
                publication_year INTEGER,
                cited_by_count INTEGER,
                primary_topic_id VARCHAR,
                primary_topic_name VARCHAR,
                primary_topic_subfield VARCHAR,
                primary_topic_field VARCHAR,
                primary_topic_domain VARCHAR,
                oa_status VARCHAR,
                work_type VARCHAR,
                PRIMARY KEY (work_id, source_software)
            )
        """)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS work_authors (
                work_id VARCHAR,
                author_id VARCHAR,
                author_name VARCHAR,
                institution_id VARCHAR,
                institution_name VARCHAR,
                institution_country VARCHAR,
                institution_type VARCHAR,
                author_position VARCHAR
            )
        """)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS work_topics (
                work_id VARCHAR,
                topic_id VARCHAR,
                topic_name VARCHAR,
                subfield_name VARCHAR,
                field_name VARCHAR,
                domain_name VARCHAR,
                score DOUBLE
            )
        """)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS work_funders (
                work_id VARCHAR,
                funder_id VARCHAR,
                funder_name VARCHAR,
                funder_ror VARCHAR
            )
        """)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS work_awards (
                work_id VARCHAR,
                award_id VARCHAR,
                award_name VARCHAR,
                funder_award_id VARCHAR,
                funder_id VARCHAR,
                funder_name VARCHAR,
                award_doi VARCHAR
            )
        """)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS sources (
                source_id VARCHAR PRIMARY KEY,
                display_name VARCHAR,
                issn_l VARCHAR,
                type VARCHAR,
                is_oa BOOLEAN,
                two_yr_mean_citedness DOUBLE,
                h_index INTEGER,
                i10_index INTEGER,
                works_count INTEGER,
                cited_by_count INTEGER,
                impact_factor DOUBLE,
                updated_at DOUBLE
            )
        """)

        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS authors (
                author_id VARCHAR PRIMARY KEY,
                display_name VARCHAR,
                orcid VARCHAR,
                works_count INTEGER,
                cited_by_count INTEGER,
                two_yr_mean_citedness DOUBLE,
                h_index INTEGER,
                i10_index INTEGER,
                updated_at DOUBLE
            )
        """)

    def _migrate_schema(self):
        """Add columns that may not exist in older databases."""
        try:
            cols = [
                r[0]
                for r in self.conn.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'citing_works'"
                ).fetchall()
            ]
            if "publication_date" not in cols:
                self.conn.execute(
                    "ALTER TABLE citing_works ADD COLUMN publication_date VARCHAR"
                )
            if "primary_source_id" not in cols:
                self.conn.execute(
                    "ALTER TABLE citing_works ADD COLUMN primary_source_id VARCHAR"
                )
            if "primary_source_name" not in cols:
                self.conn.execute(
                    "ALTER TABLE citing_works ADD COLUMN primary_source_name VARCHAR"
                )
        except Exception:
            pass  # table may not exist yet on first run

    # --- Software Papers ---

    def upsert_software_paper(
        self, software_name: str, group: str, doi: str | None,
        openalex_id: str, year: int, short_title: str, total_citations: int = 0,
    ):
        self.conn.execute("""
            INSERT OR REPLACE INTO software_papers
            (software_name, software_group, doi, openalex_id, paper_year,
             short_title, total_citations, last_updated)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, [software_name, group, doi, openalex_id, year, short_title,
              total_citations, time.time()])

    def delete_software_paper(self, software_name: str, openalex_id: str):
        """Remove a paper from a software's tracked papers."""
        self.conn.execute(
            "DELETE FROM software_papers WHERE software_name = ? AND openalex_id = ?",
            [software_name, openalex_id],
        )
        # Invalidate aggregation cache for this software
        self.clear_cache(software_name)

    def get_work_ids_for_software(self, software_name: str) -> list[str]:
        """Get all OpenAlex work IDs for a software from the database."""
        result = self.conn.execute(
            "SELECT openalex_id FROM software_papers "
            "WHERE software_name = ? AND openalex_id IS NOT NULL "
            "AND openalex_id != '__dedup_total__'",
            [software_name],
        ).fetchall()
        return [r[0] for r in result]

    def get_all_software_names(self) -> list[str]:
        """Get distinct software names from the database."""
        result = self.conn.execute(
            "SELECT DISTINCT software_name FROM software_papers ORDER BY software_name"
        ).fetchall()
        return [r[0] for r in result]

    def get_software_group(self, software_name: str) -> str | None:
        """Get the group for a software package."""
        result = self.conn.execute(
            "SELECT software_group FROM software_papers WHERE software_name = ? LIMIT 1",
            [software_name],
        ).fetchone()
        return result[0] if result else None

    def get_earliest_year(self, software_name: str) -> int:
        """Get the earliest publication year from DB papers for a software."""
        result = self.conn.execute(
            "SELECT MIN(paper_year) FROM software_papers "
            "WHERE software_name = ? AND openalex_id != '__dedup_total__'",
            [software_name],
        ).fetchone()
        return result[0] if result and result[0] else 0

    def set_dedup_total(self, software_name: str, dedup_count: int):
        """Store the deduplicated citation count for a software.

        Uses a special row with openalex_id='__dedup_total__'.
        """
        self.conn.execute("""
            INSERT OR REPLACE INTO software_papers
            (software_name, software_group, doi, openalex_id, paper_year,
             short_title, total_citations, last_updated)
            VALUES (?, (SELECT software_group FROM software_papers WHERE software_name = ? LIMIT 1),
                    NULL, '__dedup_total__', 0, 'Deduplicated total', ?, ?)
        """, [software_name, software_name, dedup_count, time.time()])

    def get_dedup_total(self, software_name: str) -> int | None:
        """Get the stored deduplicated citation count."""
        result = self.conn.execute(
            "SELECT total_citations FROM software_papers "
            "WHERE software_name = ? AND openalex_id = '__dedup_total__'",
            [software_name],
        ).fetchone()
        return result[0] if result else None

    def get_software_papers(self, software_name: str | None = None) -> pd.DataFrame:
        """Get papers, excluding the internal __dedup_total__ rows."""
        if software_name:
            return self.conn.execute(
                "SELECT * FROM software_papers WHERE software_name = ? "
                "AND openalex_id != '__dedup_total__' ORDER BY paper_year",
                [software_name],
            ).fetchdf()
        return self.conn.execute(
            "SELECT * FROM software_papers WHERE openalex_id != '__dedup_total__' "
            "ORDER BY software_name, paper_year"
        ).fetchdf()

    def get_software_summary(self) -> pd.DataFrame:
        """Get per-software summary with deduplicated totals."""
        return self.conn.execute("""
            SELECT
                sp.software_name,
                sp.software_group,
                COUNT(*) FILTER (WHERE sp.openalex_id != '__dedup_total__') AS papers,
                COALESCE(
                    MAX(sp.total_citations) FILTER (WHERE sp.openalex_id = '__dedup_total__'),
                    SUM(sp.total_citations) FILTER (WHERE sp.openalex_id != '__dedup_total__')
                ) AS total_citations,
                MIN(sp.paper_year) FILTER (WHERE sp.openalex_id != '__dedup_total__') AS earliest_year
            FROM software_papers sp
            GROUP BY sp.software_name, sp.software_group
            ORDER BY total_citations DESC
        """).fetchdf()

    # --- Aggregation Cache ---

    def cache_aggregation(
        self, query_hash: str, software_name: str, field: str,
        data: list[dict], ttl_hours: float = DEFAULT_TTL_HOURS,
    ):
        self.conn.execute("""
            INSERT OR REPLACE INTO aggregation_cache
            (query_hash, software_name, field, result_json, timestamp, ttl_hours)
            VALUES (?, ?, ?, ?, ?, ?)
        """, [query_hash, software_name, field, json.dumps(data), time.time(), ttl_hours])

    def get_cached_aggregation(self, query_hash: str) -> list[dict] | None:
        """Retrieve cached data if not expired."""
        result = self.conn.execute(
            "SELECT result_json, timestamp, ttl_hours FROM aggregation_cache WHERE query_hash = ?",
            [query_hash],
        ).fetchone()

        if result is None:
            return None

        result_json, timestamp, ttl_hours = result
        age_hours = (time.time() - timestamp) / 3600
        if age_hours > ttl_hours:
            return None

        return json.loads(result_json)

    def get_all_aggregations(self, software_name: str, field: str) -> list[dict] | None:
        """Get cached aggregation by software name and field (regardless of hash)."""
        result = self.conn.execute(
            "SELECT result_json, timestamp, ttl_hours FROM aggregation_cache "
            "WHERE software_name = ? AND field = ? ORDER BY timestamp DESC LIMIT 1",
            [software_name, field],
        ).fetchone()

        if result is None:
            return None

        result_json, timestamp, ttl_hours = result
        age_hours = (time.time() - timestamp) / 3600
        if age_hours > ttl_hours:
            return None

        return json.loads(result_json)

    # --- Citing Works (full download) ---

    def store_citing_works(self, software_name: str, works: list[dict]):
        """Bulk insert downloaded citing works."""
        if not works:
            return

        rows = []
        author_rows = []
        topic_rows = []
        funder_rows = []
        award_rows = []

        for w in works:
            work_id = w.get("id", "").replace("https://openalex.org/", "")
            topic = w.get("primary_topic") or {}
            subfield = topic.get("subfield") or {}
            field_info = topic.get("field") or {}
            domain = topic.get("domain") or {}
            oa = w.get("open_access") or {}

            # Extract primary source (journal/venue)
            primary_loc = w.get("primary_location") or {}
            source = primary_loc.get("source") or {}
            source_id = source.get("id", "").replace("https://openalex.org/", "") if source.get("id") else None
            source_name = source.get("display_name")

            rows.append((
                work_id,
                software_name,
                w.get("doi"),
                w.get("display_name"),
                w.get("publication_year"),
                w.get("cited_by_count", 0),
                topic.get("id", "").replace("https://openalex.org/", "") if topic.get("id") else None,
                topic.get("display_name"),
                subfield.get("display_name"),
                field_info.get("display_name"),
                domain.get("display_name"),
                oa.get("oa_status"),
                w.get("type"),
                w.get("publication_date"),
                source_id,
                source_name,
            ))

            # Extract authors
            for authorship in w.get("authorships", []):
                author = authorship.get("author") or {}
                author_id = author.get("id", "").replace("https://openalex.org/", "") if author.get("id") else None
                for inst in authorship.get("institutions", [{}]):
                    inst_id = inst.get("id", "").replace("https://openalex.org/", "") if inst.get("id") else None
                    author_rows.append((
                        work_id,
                        author_id,
                        author.get("display_name"),
                        inst_id,
                        inst.get("display_name"),
                        inst.get("country_code"),
                        inst.get("type"),
                        authorship.get("author_position"),
                    ))
                if not authorship.get("institutions"):
                    author_rows.append((
                        work_id,
                        author_id,
                        author.get("display_name"),
                        None, None, None, None,
                        authorship.get("author_position"),
                    ))

            # Extract topics
            for t in w.get("topics", []):
                t_subfield = t.get("subfield") or {}
                t_field = t.get("field") or {}
                t_domain = t.get("domain") or {}
                topic_rows.append((
                    work_id,
                    t.get("id", "").replace("https://openalex.org/", "") if t.get("id") else None,
                    t.get("display_name"),
                    t_subfield.get("display_name"),
                    t_field.get("display_name"),
                    t_domain.get("display_name"),
                    t.get("score"),
                ))

            # Extract funders
            for f in w.get("funders", []):
                funder_id = f.get("id", "").replace("https://openalex.org/", "") if f.get("id") else None
                funder_rows.append((
                    work_id,
                    funder_id,
                    f.get("display_name"),
                    f.get("ror"),
                ))

            # Extract awards (grants)
            for a in w.get("awards", []):
                a_funder_id = a.get("funder", "").replace("https://openalex.org/", "") if a.get("funder") else None
                award_rows.append((
                    work_id,
                    a.get("id", "").replace("https://openalex.org/", "") if a.get("id") else None,
                    a.get("display_name"),
                    a.get("funder_award_id"),
                    a_funder_id,
                    a.get("funder_display_name"),
                    a.get("doi"),
                ))

        # Bulk insert with conflict handling
        self.conn.executemany("""
            INSERT OR REPLACE INTO citing_works
            (work_id, source_software, doi, display_name, publication_year,
             cited_by_count, primary_topic_id, primary_topic_name,
             primary_topic_subfield, primary_topic_field, primary_topic_domain,
             oa_status, work_type, publication_date,
             primary_source_id, primary_source_name)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)

        if author_rows:
            # Clear old author data for these works
            work_ids = list({r[0] for r in author_rows})
            for wid in work_ids:
                self.conn.execute("DELETE FROM work_authors WHERE work_id = ?", [wid])
            self.conn.executemany("""
                INSERT INTO work_authors VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, author_rows)

        if topic_rows:
            work_ids = list({r[0] for r in topic_rows})
            for wid in work_ids:
                self.conn.execute("DELETE FROM work_topics WHERE work_id = ?", [wid])
            self.conn.executemany("""
                INSERT INTO work_topics VALUES (?, ?, ?, ?, ?, ?, ?)
            """, topic_rows)

        # Clear and insert funders
        all_work_ids = list({r[0] for r in rows})
        for wid in all_work_ids:
            self.conn.execute("DELETE FROM work_funders WHERE work_id = ?", [wid])
            self.conn.execute("DELETE FROM work_awards WHERE work_id = ?", [wid])

        if funder_rows:
            self.conn.executemany("""
                INSERT INTO work_funders VALUES (?, ?, ?, ?)
            """, funder_rows)

        if award_rows:
            self.conn.executemany("""
                INSERT INTO work_awards VALUES (?, ?, ?, ?, ?, ?, ?)
            """, award_rows)

    def get_citing_works_count(self, software_name: str) -> int:
        result = self.conn.execute(
            "SELECT COUNT(DISTINCT work_id) FROM citing_works WHERE source_software = ?",
            [software_name],
        ).fetchone()
        return result[0] if result else 0

    def has_full_download(self, software_name: str) -> bool:
        return self.get_citing_works_count(software_name) > 0

    def query_citing_works(self, sql: str, params: list | None = None) -> pd.DataFrame:
        """Run arbitrary SQL on the database."""
        if params:
            return self.conn.execute(sql, params).fetchdf()
        return self.conn.execute(sql).fetchdf()

    # --- Sources (Journals/Venues) ---

    def store_sources(self, sources: list[dict]):
        """Upsert source (journal/venue) metadata rows."""
        if not sources:
            return
        rows = []
        for s in sources:
            sid = s.get("id", "").replace("https://openalex.org/", "")
            summary = s.get("summary_stats") or {}
            rows.append((
                sid,
                s.get("display_name"),
                s.get("issn_l"),
                s.get("type"),
                s.get("is_oa"),
                summary.get("2yr_mean_citedness"),
                summary.get("h_index"),
                summary.get("i10_index"),
                s.get("works_count"),
                s.get("cited_by_count"),
                None,  # impact_factor — populated via JIF CSV import
                time.time(),
            ))
        self.conn.executemany("""
            INSERT OR REPLACE INTO sources
            (source_id, display_name, issn_l, type, is_oa,
             two_yr_mean_citedness, h_index, i10_index,
             works_count, cited_by_count, impact_factor, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)

    def get_source_ids_above_threshold(
        self, metric: str, min_value: float,
    ) -> list[str]:
        """Return source IDs where the given metric meets the threshold.

        Args:
            metric: Column name — 'two_yr_mean_citedness' or 'impact_factor'.
            min_value: Minimum value (inclusive).
        """
        if metric not in ("two_yr_mean_citedness", "impact_factor", "h_index"):
            raise ValueError(f"Invalid metric: {metric}")
        result = self.conn.execute(
            f"SELECT source_id FROM sources WHERE {metric} >= ? AND {metric} IS NOT NULL",
            [min_value],
        ).fetchall()
        return [r[0] for r in result]

    def has_jif_data(self) -> bool:
        """Check if any sources have JCR Impact Factor data imported."""
        result = self.conn.execute(
            "SELECT COUNT(*) FROM sources WHERE impact_factor IS NOT NULL"
        ).fetchone()
        return result[0] > 0 if result else False

    def has_source_data(self) -> bool:
        """Check if any source metadata exists."""
        result = self.conn.execute("SELECT COUNT(*) FROM sources").fetchone()
        return result[0] > 0 if result else False

    # --- Authors ---

    def store_authors(self, authors: list[dict]):
        """Upsert author metadata rows."""
        if not authors:
            return
        rows = []
        for a in authors:
            aid = a.get("id", "").replace("https://openalex.org/", "")
            summary = a.get("summary_stats") or {}
            rows.append((
                aid,
                a.get("display_name"),
                a.get("orcid"),
                a.get("works_count"),
                a.get("cited_by_count"),
                summary.get("2yr_mean_citedness"),
                summary.get("h_index"),
                summary.get("i10_index"),
                time.time(),
            ))
        self.conn.executemany("""
            INSERT OR REPLACE INTO authors
            (author_id, display_name, orcid, works_count, cited_by_count,
             two_yr_mean_citedness, h_index, i10_index, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)

    def get_author_ids_above_threshold(
        self, metric: str, min_value: float,
    ) -> list[str]:
        """Return author IDs where the given metric meets the threshold."""
        if metric not in ("h_index", "i10_index", "two_yr_mean_citedness"):
            raise ValueError(f"Invalid author metric: {metric}")
        result = self.conn.execute(
            f"SELECT author_id FROM authors WHERE {metric} >= ? AND {metric} IS NOT NULL",
            [min_value],
        ).fetchall()
        return [r[0] for r in result]

    def has_author_data(self) -> bool:
        """Check if any author metadata exists."""
        result = self.conn.execute("SELECT COUNT(*) FROM authors").fetchone()
        return result[0] > 0 if result else False

    def get_journal_metrics_from_aggregation(
        self, agg_data: list[dict],
    ) -> pd.DataFrame:
        """Enrich aggregation cache data with source metadata.

        Takes the raw aggregation list (from get_aggregation_data for
        primary_location.source.id) and joins it with the sources table
        to produce a metrics DataFrame — no full download required.

        Returns a DataFrame with columns: source_id, journal, citing_works,
            source_type, is_oa, two_yr_mean_citedness, h_index, impact_factor.
        """
        if not agg_data:
            return pd.DataFrame()

        # Build a temp table from the aggregation data
        rows = []
        for entry in agg_data:
            key = entry.get("key", "")
            if not key or key == "unknown":
                continue
            sid = key.replace("https://openalex.org/", "")
            rows.append((sid, entry.get("key_display_name", ""), entry.get("count", 0)))

        if not rows:
            return pd.DataFrame()

        self.conn.execute("CREATE TEMPORARY TABLE IF NOT EXISTS _tmp_agg (source_id VARCHAR, journal VARCHAR, citing_works INTEGER)")
        self.conn.execute("DELETE FROM _tmp_agg")
        self.conn.executemany("INSERT INTO _tmp_agg VALUES (?, ?, ?)", rows)

        result = self.conn.execute("""
            SELECT
                a.source_id,
                a.journal,
                a.citing_works,
                s.type AS source_type,
                s.is_oa,
                s.two_yr_mean_citedness,
                s.h_index,
                s.impact_factor
            FROM _tmp_agg a
            LEFT JOIN sources s ON a.source_id = s.source_id
            ORDER BY a.citing_works DESC
        """).fetchdf()

        self.conn.execute("DROP TABLE IF EXISTS _tmp_agg")
        return result

    def has_primary_source_data(self, software_name: str) -> bool:
        """Check if citing_works for this software have primary_source_id populated."""
        result = self.conn.execute(
            "SELECT COUNT(*) FROM citing_works "
            "WHERE source_software = ? AND primary_source_id IS NOT NULL",
            [software_name],
        ).fetchone()
        return result[0] > 0 if result else False

    def get_journal_distribution(
        self, software_name: str, time_filter: str = "",
    ) -> pd.DataFrame:
        """Journal citation counts from downloaded works, enriched with source metrics."""
        return self.conn.execute(f"""
            SELECT
                cw.primary_source_id AS source_id,
                cw.primary_source_name AS journal,
                COUNT(DISTINCT cw.work_id) AS citing_works,
                s.type AS source_type,
                s.is_oa,
                s.two_yr_mean_citedness,
                s.h_index,
                s.impact_factor
            FROM citing_works cw
            LEFT JOIN sources s ON cw.primary_source_id = s.source_id
            WHERE cw.source_software = ?
              AND cw.primary_source_id IS NOT NULL
              {_and(time_filter)}
            GROUP BY cw.primary_source_id, cw.primary_source_name,
                     s.type, s.is_oa, s.two_yr_mean_citedness, s.h_index, s.impact_factor
            ORDER BY citing_works DESC
        """, [software_name]).fetchdf()

    def get_journal_trends(
        self, software_name: str, time_filter: str = "",
    ) -> pd.DataFrame:
        """Journal distribution by publication year."""
        return self.conn.execute(f"""
            SELECT
                cw.publication_year AS year,
                cw.primary_source_name AS journal,
                COUNT(DISTINCT cw.work_id) AS citing_works
            FROM citing_works cw
            WHERE cw.source_software = ?
              AND cw.primary_source_id IS NOT NULL
              AND cw.publication_year IS NOT NULL
              {_and(time_filter)}
            GROUP BY cw.publication_year, cw.primary_source_name
            ORDER BY cw.publication_year, citing_works DESC
        """, [software_name]).fetchdf()

    def import_jif_csv(self, path: str) -> int:
        """Import JCR Impact Factor values from a CSV file.

        Expected CSV columns: 'issn' (or 'journal_name') + 'impact_factor'.
        Matches against sources.issn_l or sources.display_name.

        Returns:
            Number of sources updated.
        """
        updated = 0
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            # Normalize column names
            if reader.fieldnames is None:
                return 0
            cols = {c.strip().lower(): c for c in reader.fieldnames}

            issn_col = cols.get("issn") or cols.get("issn_l")
            name_col = cols.get("journal_name") or cols.get("journal") or cols.get("name")
            jif_col = cols.get("impact_factor") or cols.get("jif") or cols.get("journal_impact_factor")

            if not jif_col:
                raise ValueError("CSV must contain an 'impact_factor' (or 'jif') column")

            for row in reader:
                try:
                    jif_value = float(row[jif_col])
                except (ValueError, TypeError, KeyError):
                    continue

                matched = False
                # Try ISSN match first
                if issn_col and row.get(issn_col):
                    issn = row[issn_col].strip()
                    result = self.conn.execute(
                        "UPDATE sources SET impact_factor = ? WHERE issn_l = ?",
                        [jif_value, issn],
                    )
                    if result.rowcount and result.rowcount > 0:
                        matched = True
                        updated += result.rowcount

                # Fall back to name match
                if not matched and name_col and row.get(name_col):
                    name = row[name_col].strip()
                    result = self.conn.execute(
                        "UPDATE sources SET impact_factor = ? "
                        "WHERE LOWER(display_name) = LOWER(?)",
                        [jif_value, name],
                    )
                    if result.rowcount and result.rowcount > 0:
                        updated += result.rowcount

        return updated

    # --- Funding Queries ---

    def get_funder_distribution(self, software_name: str, time_filter: str = "") -> pd.DataFrame:
        """Funder citation counts from downloaded works."""
        where = f"WHERE {time_filter}" if time_filter else ""
        return self.conn.execute(f"""
            SELECT
                wf.funder_id,
                wf.funder_name,
                COUNT(DISTINCT wf.work_id) AS citing_works
            FROM work_funders wf
            JOIN citing_works cw ON wf.work_id = cw.work_id AND cw.source_software = ?
            {where}
            GROUP BY wf.funder_id, wf.funder_name
            ORDER BY citing_works DESC
        """, [software_name]).fetchdf()

    def get_funding_coverage(self, software_name: str, time_filter: str = "") -> dict:
        """Return % of works with funder/award data."""
        total = self.conn.execute(
            f"SELECT COUNT(DISTINCT work_id) FROM citing_works cw "
            f"WHERE source_software = ? {_and(time_filter)}",
            [software_name],
        ).fetchone()[0]
        if total == 0:
            return {"total_works": 0, "with_funders": 0, "with_awards": 0,
                    "pct_funders": 0.0, "pct_awards": 0.0}

        with_funders = self.conn.execute(f"""
            SELECT COUNT(DISTINCT cw.work_id)
            FROM citing_works cw
            WHERE cw.source_software = ?
              AND EXISTS (SELECT 1 FROM work_funders wf WHERE wf.work_id = cw.work_id)
              {_and(time_filter)}
        """, [software_name]).fetchone()[0]

        with_awards = self.conn.execute(f"""
            SELECT COUNT(DISTINCT cw.work_id)
            FROM citing_works cw
            WHERE cw.source_software = ?
              AND EXISTS (SELECT 1 FROM work_awards wa WHERE wa.work_id = cw.work_id)
              {_and(time_filter)}
        """, [software_name]).fetchone()[0]

        return {
            "total_works": total,
            "with_funders": with_funders,
            "with_awards": with_awards,
            "pct_funders": round(with_funders / total * 100, 1),
            "pct_awards": round(with_awards / total * 100, 1),
        }

    def get_awards_for_software(
        self,
        software_name: str,
        funder_id: str | None = None,
        funder_names: list[str] | None = None,
        time_filter: str = "",
    ) -> pd.DataFrame:
        """Award details table, optionally filtered by funder.

        Filtering uses *funder_names* (matching ``wa.funder_name``) because
        the OpenAlex awards API does not return a funder ID — the
        ``funder_id`` column in ``work_awards`` is always NULL.  The old
        ``funder_id`` parameter is kept for backward compatibility but
        ``funder_names`` is preferred.
        """
        base_sql = f"""
            SELECT
                wa.funder_award_id AS grant_number,
                wa.funder_name AS funder,
                wa.funder_id,
                wa.award_doi,
                COUNT(DISTINCT wa.work_id) AS citing_works
            FROM work_awards wa
            JOIN citing_works cw ON wa.work_id = cw.work_id AND cw.source_software = ?
        """
        params: list = [software_name]
        where_parts: list[str] = []
        if funder_names:
            placeholders = ", ".join(["?"] * len(funder_names))
            where_parts.append(f"wa.funder_name IN ({placeholders})")
            params.extend(funder_names)
        elif funder_id:
            where_parts.append("wa.funder_id = ?")
            params.append(funder_id)
        if time_filter:
            where_parts.append(time_filter)
        if where_parts:
            base_sql += " WHERE " + " AND ".join(where_parts)
        base_sql += """
            GROUP BY wa.funder_award_id, wa.funder_name, wa.funder_id, wa.award_doi
            ORDER BY citing_works DESC
        """
        return self.conn.execute(base_sql, params).fetchdf()

    def get_funding_by_year(self, software_name: str, time_filter: str = "") -> pd.DataFrame:
        """Funder distribution by publication year."""
        return self.conn.execute(f"""
            SELECT
                cw.publication_year AS year,
                wf.funder_name AS funder,
                COUNT(DISTINCT cw.work_id) AS citing_works
            FROM citing_works cw
            JOIN work_funders wf ON cw.work_id = wf.work_id
            WHERE cw.source_software = ?
              AND cw.publication_year IS NOT NULL
              {_and(time_filter)}
            GROUP BY cw.publication_year, wf.funder_name
            ORDER BY cw.publication_year, citing_works DESC
        """, [software_name]).fetchdf()

    # --- Cache Status ---

    def cache_status(self) -> pd.DataFrame:
        return self.conn.execute("""
            SELECT
                software_name,
                field,
                ROUND((? - timestamp) / 3600, 1) AS age_hours,
                ttl_hours,
                CASE WHEN (? - timestamp) / 3600 > ttl_hours THEN 'expired' ELSE 'valid' END AS status
            FROM aggregation_cache
            ORDER BY software_name, field
        """, [time.time(), time.time()]).fetchdf()

    def download_status(self) -> pd.DataFrame:
        return self.conn.execute("""
            SELECT
                source_software AS software_name,
                COUNT(DISTINCT work_id) AS downloaded_works,
                MIN(publication_year) AS earliest_year,
                MAX(publication_year) AS latest_year
            FROM citing_works
            GROUP BY source_software
            ORDER BY software_name
        """).fetchdf()

    def clear_cache(self, software_name: str | None = None):
        if software_name:
            self.conn.execute(
                "DELETE FROM aggregation_cache WHERE software_name = ?",
                [software_name],
            )
        else:
            self.conn.execute("DELETE FROM aggregation_cache")

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
