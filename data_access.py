"""Bridge layer for time-range and impact-aware data access.

All pages import from here instead of using Database directly.
Decision logic:
  - No filter active        -> read existing cache (zero API cost)
  - publication_year field   -> filter cached data client-side (zero API cost)
  - Other fields + filter    -> check cache for (software, field, date_range);
                                on miss, make one filtered API call and cache it
  - Impact filter active     -> get qualifying source IDs, pass to group_by()
"""

import logging

import streamlit as st

from chart_utils import TimeRange, ImpactFilter, AuthorFilter
from database import Database
from openalex_client import OpenAlexClient, make_cache_key

logger = logging.getLogger(__name__)

MAX_IMPACT_SOURCE_IDS = 200  # URL length safety limit for API calls


# ---- Singletons (one per Streamlit session) ----

@st.cache_resource
def get_db() -> Database:
    """Return a shared Database instance (cached per session)."""
    return Database()


@st.cache_resource
def get_client() -> OpenAlexClient:
    """Return a shared OpenAlexClient instance (lazy, cached per session)."""
    return OpenAlexClient()


# ---- Impact filter helpers ----

def get_impact_source_ids(impact_filter: ImpactFilter) -> list[str] | None:
    """Query the sources table for IDs meeting the impact threshold.

    Returns None if the filter is disabled or the list exceeds the URL
    length safety limit (caller should warn the user).
    """
    if not impact_filter or not impact_filter.enabled:
        return None
    db = get_db()
    ids = db.get_source_ids_above_threshold(
        impact_filter.metric, impact_filter.min_value,
    )
    if not ids:
        logger.warning(
            f"No sources found with {impact_filter.metric} >= {impact_filter.min_value}"
        )
        return []  # empty list → will result in zero results
    if len(ids) > MAX_IMPACT_SOURCE_IDS:
        logger.warning(
            f"Impact filter matched {len(ids)} sources (limit {MAX_IMPACT_SOURCE_IDS}). "
            "Raise the threshold or use full download path."
        )
        return None
    return ids


# ---- Author filter helpers ----

def get_author_filter_ids(author_filter: AuthorFilter) -> list[str] | None:
    """Query the authors table for IDs meeting the metric threshold.

    Returns None if the filter is disabled.
    """
    if not author_filter or not author_filter.enabled:
        return None
    db = get_db()
    ids = db.get_author_ids_above_threshold(
        author_filter.metric, author_filter.min_value,
    )
    if not ids:
        logger.warning(
            f"No authors found with {author_filter.metric} >= {author_filter.min_value}"
        )
        return []  # empty list → will result in zero results
    return ids


# ---- Core aggregation accessor ----

def get_aggregation_data(
    software_name: str,
    field: str,
    time_range: TimeRange | None = None,
    impact_filter: ImpactFilter | None = None,
    author_filter: AuthorFilter | None = None,
) -> list[dict] | None:
    """Fetch aggregation data, optionally filtered by time range, impact, and/or author metrics.

    Decision tree:
      1. No filter (time_range is None or disabled, no impact) -> existing cache
      2. Field is 'publication_year' and filter covers full years (no impact) ->
         client-side filtering of cached data (free)
      2b. Source grouping with impact filter -> client-side
      2c. Author grouping with author filter -> client-side
      3. Otherwise -> look up a filtered cache entry; on miss,
         make one filtered group_by API call and cache the result
    """
    db = get_db()

    # Resolve author filter to author IDs (client-side only)
    author_ids = None
    has_author_filter = False
    if author_filter and author_filter.enabled:
        author_ids = get_author_filter_ids(author_filter)
        has_author_filter = author_ids is not None

    # --- Case 2c: author grouping with author filter -> client-side ---
    if field == "authorships.author.id" and has_author_filter and author_ids is not None:
        qualifying = {aid.replace("https://openalex.org/", "") for aid in author_ids}
        base_data = get_aggregation_data(
            software_name, field, time_range,
            impact_filter=impact_filter, author_filter=None,
        )
        if base_data is None:
            return None
        return [
            g for g in base_data
            if g.get("key", "").replace("https://openalex.org/", "") in qualifying
        ]

    # Resolve impact filter to source IDs
    source_ids = None
    if impact_filter and impact_filter.enabled:
        source_ids = get_impact_source_ids(impact_filter)
        if source_ids is None and impact_filter.enabled:
            # Too many source IDs — can't use aggregation path
            st.warning(
                f"Impact filter matched too many journals (>{MAX_IMPACT_SOURCE_IDS}). "
                "Please raise the threshold."
            )
            return None

    has_impact = source_ids is not None and len(source_ids) >= 0 and impact_filter and impact_filter.enabled
    has_time = time_range is not None and time_range.enabled

    # --- Case 1: no filters at all ---
    if not has_time and not has_impact:
        return db.get_all_aggregations(software_name, field)

    # --- Case 2: publication_year with year-only precision, no impact -> client-side ---
    if field == "publication_year" and has_time and time_range.year_only and not has_impact:
        data = db.get_all_aggregations(software_name, field)
        if data is None:
            return None
        return [
            g for g in data
            if g.get("key")
            and time_range.start_year <= int(g["key"]) <= time_range.end_year
        ]

    # --- Case 2b: source grouping with impact filter -> client-side ---
    # When grouping by source ID and filtering by impact, the group keys
    # ARE the source IDs, so we can filter the base data client-side
    # instead of passing a long list of IDs to the API.
    if field == "primary_location.source.id" and has_impact and source_ids is not None:
        qualifying = {sid.replace("https://openalex.org/", "") for sid in source_ids}
        # Get base data without impact (may still have time filter)
        base_data = get_aggregation_data(software_name, field, time_range, impact_filter=None)
        if base_data is None:
            return None
        return [
            g for g in base_data
            if g.get("key", "").replace("https://openalex.org/", "") in qualifying
        ]

    # --- Case 3: filtered aggregation via API ---
    work_ids = db.get_work_ids_for_software(software_name)
    if not work_ids:
        return None

    from_date = time_range.from_date if has_time else None
    to_date = time_range.to_date if has_time else None

    cache_key = make_cache_key(
        work_ids, field,
        from_date=from_date, to_date=to_date,
        source_ids=source_ids if has_impact else None,
    )

    # Check cache first
    cached = db.get_cached_aggregation(cache_key)
    if cached is not None:
        return cached

    # Cache miss -> make one filtered API call
    try:
        client = get_client()
        results = client.group_by(
            work_ids, field,
            from_date=from_date, to_date=to_date,
            source_ids=source_ids if has_impact else None,
        )
        db.cache_aggregation(cache_key, software_name, field, results)
        return results
    except Exception as e:
        logger.error(
            f"Filtered group_by failed for {software_name}/{field}: {e}"
        )
        return None


# ---- SQL helper for full-download pages ----

def get_filtered_citing_works_sql(
    software_name: str,
    time_range: TimeRange | None = None,
    impact_filter: ImpactFilter | None = None,
) -> str:
    """Return a SQL WHERE fragment for filtering citing_works by time range
    and/or journal impact.

    Always includes the source_software condition.
    Returns a complete WHERE clause (starting with 'WHERE').
    When impact_filter is enabled, the caller must JOIN sources as 's':
        JOIN sources s ON cw.primary_source_id = s.source_id
    """
    clauses = [f"cw.source_software = '{_escape(software_name)}'"]

    if time_range and time_range.enabled:
        if time_range.year_only:
            clauses.append(f"cw.publication_year >= {time_range.start_year}")
            clauses.append(f"cw.publication_year <= {time_range.end_year}")
        else:
            from_d = time_range.from_date
            to_d = time_range.to_date
            clauses.append(
                f"(cw.publication_date >= '{from_d}' OR "
                f"(cw.publication_date IS NULL AND cw.publication_year >= {time_range.start_year}))"
            )
            clauses.append(
                f"(cw.publication_date <= '{to_d}' OR "
                f"(cw.publication_date IS NULL AND cw.publication_year <= {time_range.end_year}))"
            )

    if impact_filter and impact_filter.enabled:
        metric = impact_filter.metric
        if metric in ("two_yr_mean_citedness", "impact_factor", "h_index"):
            clauses.append(f"s.{metric} >= {impact_filter.min_value}")

    return "WHERE " + " AND ".join(clauses)


def _escape(s: str) -> str:
    """Minimal SQL escaping for single-quoted string literals."""
    return s.replace("'", "''")
