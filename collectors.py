"""Aggregation-first data collection + full citation download."""

import logging

from tqdm import tqdm

from config import ALL_SOFTWARE, AGGREGATION_FIELDS, Software, SOFTWARE_BY_NAME
from database import Database
from openalex_client import OpenAlexClient, make_cache_key

logger = logging.getLogger(__name__)


def resolve_openalex_ids(client: OpenAlexClient, software_list: list[Software] | None = None):
    """Resolve any missing OpenAlex IDs from DOIs."""
    software_list = software_list or ALL_SOFTWARE
    for sw in software_list:
        for paper in sw.papers:
            if paper.openalex_id is None and paper.doi:
                logger.info(f"Resolving DOI {paper.doi} for {sw.name}...")
                resolved = client.resolve_doi(paper.doi)
                if resolved:
                    paper.openalex_id = resolved
                    logger.info(f"  -> {resolved}")
                else:
                    logger.warning(f"  -> Could not resolve DOI {paper.doi}")


def get_work_ids(software: Software) -> list[str]:
    """Get all resolved OpenAlex work IDs for a software package."""
    return [p.openalex_id for p in software.papers if p.openalex_id]


def register_software_papers(client: OpenAlexClient, db: Database,
                             software_list: list[Software] | None = None):
    """Register all software papers in the database with current citation counts."""
    software_list = software_list or ALL_SOFTWARE
    for sw in software_list:
        for paper in sw.papers:
            if not paper.openalex_id:
                continue
            try:
                work = client.get_work(paper.openalex_id)
                total_citations = work.get("cited_by_count", 0)
            except Exception as e:
                logger.warning(f"Could not fetch {paper.openalex_id}: {e}")
                total_citations = 0

            db.upsert_software_paper(
                software_name=sw.name,
                group=sw.group,
                doi=paper.doi,
                openalex_id=paper.openalex_id,
                year=paper.year,
                short_title=paper.short_title,
                total_citations=total_citations,
            )


def fetch_dedup_totals(client: OpenAlexClient, db: Database,
                       software_names: list[str] | None = None):
    """Fetch deduplicated citation counts using the combined cites: filter.

    When a software has multiple papers, OpenAlex's cites:W1|W2 filter
    already deduplicates — a work citing both W1 and W2 is counted once.
    """
    if software_names is None:
        software_names = db.get_all_software_names()

    for name in software_names:
        work_ids = db.get_work_ids_for_software(name)
        if not work_ids:
            continue
        try:
            ids_filter = "|".join(work_ids)
            params = {"filter": f"cites:{ids_filter}"}
            data = client._request("https://api.openalex.org/works", params)
            dedup_count = data.get("meta", {}).get("count", 0)
            db.set_dedup_total(name, dedup_count)
            logger.info(f"{name}: deduplicated total = {dedup_count:,}")
        except Exception as e:
            logger.warning(f"Could not fetch dedup total for {name}: {e}")


def collect_aggregations_for_software(
    client: OpenAlexClient,
    db: Database,
    software_name: str,
    work_ids: list[str],
    fields: list[str] | None = None,
    force_refresh: bool = False,
):
    """Collect group_by aggregation data for a single software using given work IDs."""
    fields = fields or AGGREGATION_FIELDS

    for field in fields:
        cache_key = make_cache_key(work_ids, field)

        if not force_refresh:
            cached = db.get_cached_aggregation(cache_key)
            if cached is not None:
                continue

        try:
            results = client.group_by(work_ids, field)
            db.cache_aggregation(cache_key, software_name, field, results)
        except Exception as e:
            logger.error(f"Failed group_by {field} for {software_name}: {e}")


def collect_aggregations(
    client: OpenAlexClient,
    db: Database,
    software_list: list[Software] | None = None,
    fields: list[str] | None = None,
    force_refresh: bool = False,
):
    """Collect group_by aggregation data for all software packages.

    This is the fast path: ~7 API calls per software package.
    """
    software_list = software_list or ALL_SOFTWARE
    fields = fields or AGGREGATION_FIELDS

    total_ops = len(software_list) * len(fields)
    with tqdm(total=total_ops, desc="Collecting aggregations") as pbar:
        for sw in software_list:
            # Use DB work IDs (includes user-added papers), fall back to config
            work_ids = db.get_work_ids_for_software(sw.name)
            if not work_ids:
                work_ids = get_work_ids(sw)
            if not work_ids:
                logger.warning(f"No resolved work IDs for {sw.name}, skipping")
                pbar.update(len(fields))
                continue

            for field in fields:
                pbar.set_postfix(software=sw.name, field=field.split(".")[-1])
                cache_key = make_cache_key(work_ids, field)

                if not force_refresh:
                    cached = db.get_cached_aggregation(cache_key)
                    if cached is not None:
                        pbar.update(1)
                        continue

                try:
                    results = client.group_by(work_ids, field)
                    db.cache_aggregation(cache_key, sw.name, field, results)
                except Exception as e:
                    logger.error(f"Failed group_by {field} for {sw.name}: {e}")

                pbar.update(1)

    logger.info(f"Aggregation collection complete. API credits used: {client.credits_used}")


def download_full_citations(
    client: OpenAlexClient,
    db: Database,
    software_name: str,
    max_results: int | None = None,
):
    """Download all citing works for a software package (full data).

    This is the slow path for deep dives — can be thousands of works.
    Uses DB work IDs (includes user-added papers).
    """
    work_ids = db.get_work_ids_for_software(software_name)
    if not work_ids:
        sw = SOFTWARE_BY_NAME.get(software_name)
        if sw:
            work_ids = get_work_ids(sw)
    if not work_ids:
        raise ValueError(f"No resolved work IDs for {software_name}")

    select_fields = (
        "id,doi,display_name,publication_year,publication_date,cited_by_count,"
        "authorships,primary_topic,topics,open_access,type,"
        "funders,awards,primary_location"
    )

    pbar = tqdm(desc=f"Downloading {software_name} citations", unit=" works")

    def progress(fetched, total):
        pbar.total = total
        pbar.n = fetched
        pbar.refresh()

    works = client.get_all_citing_works(
        work_ids,
        select=select_fields,
        max_results=max_results,
        progress_callback=progress,
    )
    pbar.close()

    logger.info(f"Downloaded {len(works)} citing works for {software_name}")

    # Store in DuckDB in batches
    batch_size = 500
    for i in tqdm(range(0, len(works), batch_size),
                  desc="Storing in database", unit=" batches"):
        batch = works[i:i + batch_size]
        db.store_citing_works(software_name, batch)

    logger.info(f"Stored {len(works)} works for {software_name} in database")
    return len(works)


def fetch_source_metadata(
    client: OpenAlexClient,
    db: Database,
    software_names: list[str] | None = None,
):
    """Fetch metadata for journals/venues found in aggregation cache.

    Reads the primary_location.source.id aggregation for each software,
    collects unique source IDs, batch-fetches from the /sources API,
    and stores the results in the sources table.
    """
    if software_names is None:
        software_names = db.get_all_software_names()

    all_source_ids: set[str] = set()
    for name in software_names:
        data = db.get_all_aggregations(name, "primary_location.source.id")
        if data:
            for g in data:
                key = g.get("key")
                if key and key != "unknown":
                    # Keys come as full URLs or bare IDs
                    sid = key.replace("https://openalex.org/", "")
                    all_source_ids.add(sid)

    if not all_source_ids:
        logger.info("No source IDs found in aggregation cache; skipping source metadata fetch")
        return

    logger.info(f"Fetching metadata for {len(all_source_ids)} unique sources...")

    source_list = list(all_source_ids)
    sources = client.get_sources(
        source_list,
        select="id,display_name,issn_l,type,is_oa,summary_stats,works_count,cited_by_count",
    )

    if sources:
        db.store_sources(sources)
        logger.info(f"Stored metadata for {len(sources)} sources")
    else:
        logger.warning("No source metadata returned from API")


def fetch_author_metadata(
    client: OpenAlexClient,
    db: Database,
    software_names: list[str] | None = None,
):
    """Fetch metadata for authors found in aggregation cache.

    Reads the authorships.author.id aggregation for each software,
    collects unique author IDs, batch-fetches from the /authors API,
    and stores the results in the authors table.
    """
    if software_names is None:
        software_names = db.get_all_software_names()

    all_author_ids: set[str] = set()
    for name in software_names:
        data = db.get_all_aggregations(name, "authorships.author.id")
        if data:
            for g in data:
                key = g.get("key")
                if key and key != "unknown":
                    aid = key.replace("https://openalex.org/", "")
                    all_author_ids.add(aid)

    if not all_author_ids:
        logger.info("No author IDs found in aggregation cache; skipping author metadata fetch")
        return

    logger.info(f"Fetching metadata for {len(all_author_ids)} unique authors...")

    author_list = list(all_author_ids)
    authors = client.get_authors(
        author_list,
        select="id,display_name,orcid,works_count,cited_by_count,summary_stats",
    )

    if authors:
        db.store_authors(authors)
        logger.info(f"Stored metadata for {len(authors)} authors")
    else:
        logger.warning("No author metadata returned from API")


def refresh_all(
    software_names: list[str] | None = None,
    force: bool = False,
):
    """High-level refresh: resolve IDs, register papers, collect aggregations."""
    with OpenAlexClient() as client, Database() as db:
        if software_names:
            sw_list = [SOFTWARE_BY_NAME[n] for n in software_names if n in SOFTWARE_BY_NAME]
        else:
            sw_list = ALL_SOFTWARE

        print(f"Refreshing data for {len(sw_list)} software packages...")

        # Step 1: Resolve any missing OpenAlex IDs
        resolve_openalex_ids(client, sw_list)

        # Step 2: Register papers with individual citation counts
        print("Registering software papers...")
        register_software_papers(client, db, sw_list)

        # Step 3: Fetch deduplicated totals
        print("Fetching deduplicated citation counts...")
        fetch_dedup_totals(client, db, [sw.name for sw in sw_list])

        # Step 4: Collect aggregation data
        print("Collecting aggregation data...")
        collect_aggregations(client, db, sw_list, force_refresh=force)

        # Step 5: Fetch source (journal/venue) metadata
        print("Fetching source metadata...")
        fetch_source_metadata(client, db, [sw.name for sw in sw_list])

        # Step 6: Fetch author metadata
        print("Fetching author metadata...")
        fetch_author_metadata(client, db, [sw.name for sw in sw_list])

        print(f"Done! API credits used this session: {client.credits_used}")


def refresh_software_from_db(
    software_name: str,
    force: bool = True,
):
    """Refresh a single software using papers from the database (not config.py).

    Used after adding/removing papers via the management page.
    """
    with OpenAlexClient() as client, Database() as db:
        work_ids = db.get_work_ids_for_software(software_name)
        if not work_ids:
            print(f"No papers found for {software_name}")
            return

        # Clear old cache so new paper set gets fresh aggregations
        db.clear_cache(software_name)

        # Fetch deduplicated total
        fetch_dedup_totals(client, db, [software_name])

        # Collect aggregations with the current paper set
        collect_aggregations_for_software(
            client, db, software_name, work_ids, force_refresh=force,
        )

        print(f"Refreshed {software_name} with {len(work_ids)} papers")
