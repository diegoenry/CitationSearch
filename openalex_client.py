"""OpenAlex API client with rate limiting, caching, and group_by support."""

import hashlib
import json
import os
import time
from functools import lru_cache

import httpx
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "https://api.openalex.org"
DEFAULT_PER_PAGE = 200
MAX_RETRIES = 5
INITIAL_BACKOFF = 1.0


class OpenAlexClient:
    """Client for querying the OpenAlex API."""

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.getenv("OPENALEX_API_KEY")
        self._session = httpx.Client(timeout=30.0)
        self._last_request_time = 0.0
        self._min_interval = 0.012  # ~83 req/sec (under 100 limit)
        self._daily_credits_used = 0

    def _build_params(self, params: dict | None = None) -> dict:
        """Add authentication to request params."""
        p = dict(params) if params else {}
        if self.api_key:
            p["api_key"] = self.api_key
        else:
            p.setdefault("mailto", os.getenv("OPENALEX_EMAIL", "user@example.com"))
        return p

    def _rate_limit(self):
        """Enforce minimum interval between requests."""
        now = time.monotonic()
        elapsed = now - self._last_request_time
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._last_request_time = time.monotonic()

    def _request(self, url: str, params: dict | None = None) -> dict:
        """Make a rate-limited request with retries and exponential backoff."""
        params = self._build_params(params)
        backoff = INITIAL_BACKOFF

        for attempt in range(MAX_RETRIES):
            self._rate_limit()
            try:
                resp = self._session.get(url, params=params)

                # Track credit usage from response headers
                credits = resp.headers.get("x-api-credits-used")
                if credits:
                    self._daily_credits_used += int(credits)

                if resp.status_code == 200:
                    return resp.json()
                elif resp.status_code == 429 or resp.status_code >= 500:
                    time.sleep(backoff)
                    backoff *= 2
                    continue
                else:
                    resp.raise_for_status()
            except httpx.TimeoutException:
                if attempt < MAX_RETRIES - 1:
                    time.sleep(backoff)
                    backoff *= 2
                    continue
                raise

        raise RuntimeError(f"Failed after {MAX_RETRIES} retries: {url}")

    def get_work(self, work_id: str) -> dict:
        """Get a single work by OpenAlex ID or DOI.

        Args:
            work_id: OpenAlex ID (e.g., 'W2150981663') or DOI (e.g., '10.1002/jcc.20289')
        """
        if work_id.startswith("10."):
            url = f"{BASE_URL}/works/doi:{work_id}"
        elif work_id.startswith("W"):
            url = f"{BASE_URL}/works/{work_id}"
        else:
            url = f"{BASE_URL}/works/{work_id}"
        return self._request(url)

    def get_citing_works_count(self, work_id: str) -> int:
        """Get total citation count for a work."""
        work = self.get_work(work_id)
        return work.get("cited_by_count", 0)

    def group_by(
        self,
        work_ids: list[str],
        field: str,
        per_page: int = 200,
        from_date: str | None = None,
        to_date: str | None = None,
        source_ids: list[str] | None = None,
    ) -> list[dict]:
        """Get aggregated citation data using group_by.

        Args:
            work_ids: List of OpenAlex work IDs to query citations for.
            field: Field to aggregate by (e.g., 'publication_year').
            per_page: Max groups to return.
            from_date: Start date filter in 'YYYY-MM-DD' format (inclusive).
            to_date: End date filter in 'YYYY-MM-DD' format (inclusive).
            source_ids: Optional list of source IDs to restrict results to
                specific journals/venues (impact filter).

        Returns:
            List of {key, key_display_name, count} dicts.
        """
        # Build filter for citing works of these papers
        ids_filter = "|".join(work_ids)
        filter_parts = [f"cites:{ids_filter}"]
        if from_date:
            filter_parts.append(f"from_publication_date:{from_date}")
        if to_date:
            filter_parts.append(f"to_publication_date:{to_date}")
        if source_ids:
            source_filter = "|".join(source_ids)
            filter_parts.append(f"primary_location.source.id:{source_filter}")
        params = {
            "filter": ",".join(filter_parts),
            "group_by": field,
            "per_page": per_page,
        }
        url = f"{BASE_URL}/works"
        data = self._request(url, params)
        return data.get("group_by", [])

    def get_citing_works_page(
        self,
        work_ids: list[str],
        cursor: str = "*",
        per_page: int = DEFAULT_PER_PAGE,
        select: str | None = None,
    ) -> dict:
        """Get one page of citing works using cursor pagination.

        Returns:
            Dict with 'results', 'meta' (including 'next_cursor').
        """
        ids_filter = "|".join(work_ids)
        params = {
            "filter": f"cites:{ids_filter}",
            "per_page": per_page,
            "cursor": cursor,
        }
        if select:
            params["select"] = select
        url = f"{BASE_URL}/works"
        return self._request(url, params)

    def get_all_citing_works(
        self,
        work_ids: list[str],
        select: str | None = None,
        max_results: int | None = None,
        progress_callback=None,
    ) -> list[dict]:
        """Download all citing works using cursor pagination.

        Args:
            work_ids: OpenAlex work IDs.
            select: Comma-separated fields to return.
            max_results: Stop after this many results (None = all).
            progress_callback: Called with (fetched_count, total_count) per page.

        Returns:
            List of work dicts.
        """
        all_works = []
        cursor = "*"
        total = None

        while True:
            data = self.get_citing_works_page(
                work_ids, cursor=cursor, select=select
            )

            meta = data.get("meta", {})
            if total is None:
                total = meta.get("count", 0)

            results = data.get("results", [])
            if not results:
                break

            all_works.extend(results)

            if progress_callback:
                progress_callback(len(all_works), total)

            if max_results and len(all_works) >= max_results:
                all_works = all_works[:max_results]
                break

            cursor = meta.get("next_cursor")
            if not cursor:
                break

        return all_works

    def get_sources(
        self,
        source_ids: list[str],
        select: str | None = None,
    ) -> list[dict]:
        """Batch-fetch source (journal/venue) objects from the OpenAlex /sources API.

        Args:
            source_ids: List of OpenAlex source IDs (e.g., ['S1234', 'S5678']).
            select: Comma-separated fields to return.

        Returns:
            List of source dicts.
        """
        all_sources = []
        batch_size = 50  # OpenAlex filter OR limit
        for i in range(0, len(source_ids), batch_size):
            batch = source_ids[i:i + batch_size]
            ids_filter = "|".join(batch)
            params = {
                "filter": f"ids.openalex:{ids_filter}",
                "per_page": 200,
            }
            if select:
                params["select"] = select
            url = f"{BASE_URL}/sources"
            cursor = "*"
            while True:
                params["cursor"] = cursor
                data = self._request(url, params)
                results = data.get("results", [])
                if not results:
                    break
                all_sources.extend(results)
                cursor = data.get("meta", {}).get("next_cursor")
                if not cursor:
                    break
        return all_sources

    def get_authors(
        self,
        author_ids: list[str],
        select: str | None = None,
    ) -> list[dict]:
        """Batch-fetch author objects from the OpenAlex /authors API.

        Args:
            author_ids: List of OpenAlex author IDs (e.g., ['A1234', 'A5678']).
            select: Comma-separated fields to return.

        Returns:
            List of author dicts.
        """
        all_authors = []
        batch_size = 50  # OpenAlex filter OR limit
        for i in range(0, len(author_ids), batch_size):
            batch = author_ids[i:i + batch_size]
            ids_filter = "|".join(batch)
            params = {
                "filter": f"ids.openalex:{ids_filter}",
                "per_page": 200,
            }
            if select:
                params["select"] = select
            url = f"{BASE_URL}/authors"
            cursor = "*"
            while True:
                params["cursor"] = cursor
                data = self._request(url, params)
                results = data.get("results", [])
                if not results:
                    break
                all_authors.extend(results)
                cursor = data.get("meta", {}).get("next_cursor")
                if not cursor:
                    break
        return all_authors

    def resolve_doi(self, doi: str) -> str | None:
        """Resolve a DOI to an OpenAlex work ID.

        Returns:
            OpenAlex ID (e.g., 'W2150981663') or None if not found.
        """
        try:
            work = self.get_work(doi)
            return work.get("id", "").replace("https://openalex.org/", "")
        except Exception:
            return None

    @property
    def credits_used(self) -> int:
        return self._daily_credits_used

    def close(self):
        self._session.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def make_cache_key(
    work_ids: list[str],
    field: str,
    from_date: str | None = None,
    to_date: str | None = None,
    source_ids: list[str] | None = None,
) -> str:
    """Create a deterministic cache key for a group_by query.

    When no dates or source_ids are provided the hash is identical to the
    original (backward-compatible).
    """
    key_str = f"group_by:{','.join(sorted(work_ids))}:{field}"
    if from_date or to_date:
        key_str += f":{from_date or ''}:{to_date or ''}"
    if source_ids:
        key_str += f":sources={','.join(sorted(source_ids))}"
    return hashlib.sha256(key_str.encode()).hexdigest()
