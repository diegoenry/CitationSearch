"""Manage Papers — add/remove tracked papers per software."""

import streamlit as st
import pandas as pd

from config import ALL_SOFTWARE, SOFTWARE_BY_NAME
from data_access import get_db
from openalex_client import OpenAlexClient
from collectors import refresh_software_from_db

st.set_page_config(page_title="Manage Papers", page_icon="Edit", layout="wide")
st.title("Manage Tracked Papers")
st.caption(
    "Add or remove papers for each software package. "
    "When a software has multiple papers, citations are **deduplicated** — "
    "a work citing two GROMACS papers counts as one citation."
)


db = get_db()

# --- Initialize DB from config.py if empty ---
papers_df = db.get_software_papers()
if papers_df.empty:
    st.info("Database is empty. Seeding from config.py defaults...")
    for sw in ALL_SOFTWARE:
        for p in sw.papers:
            if p.openalex_id:
                db.upsert_software_paper(
                    sw.name, sw.group, p.doi, p.openalex_id, p.year, p.short_title,
                )
    papers_df = db.get_software_papers()
    st.rerun()

# --- Current papers per software ---
st.subheader("Current Tracked Papers")

software_names = sorted(papers_df["software_name"].unique())
selected_sw = st.selectbox("Software", software_names)

sw_papers = db.get_software_papers(selected_sw)
if not sw_papers.empty:
    display = sw_papers[["openalex_id", "doi", "paper_year", "short_title", "total_citations"]].copy()
    display.columns = ["OpenAlex ID", "DOI", "Year", "Title", "Individual Citations"]
    st.dataframe(display, use_container_width=True, hide_index=True)

    dedup = db.get_dedup_total(selected_sw)
    individual_sum = sw_papers["total_citations"].sum()
    if dedup is not None:
        st.markdown(
            f"**Individual citation sum:** {individual_sum:,} | "
            f"**Deduplicated total:** {dedup:,}"
        )
        if len(sw_papers) > 1 and individual_sum > 0:
            overlap_pct = (1 - dedup / individual_sum) * 100
            st.markdown(f"**Overlap:** {overlap_pct:.1f}% of citations cite multiple papers")
    else:
        st.markdown(f"**Individual citation sum:** {individual_sum:,} (run Refresh to get deduplicated count)")
else:
    st.info(f"No papers tracked for {selected_sw}.")

# --- Remove a paper ---
st.subheader("Remove a Paper")

if not sw_papers.empty and len(sw_papers) > 0:
    remove_options = {
        f"{row['openalex_id']} — {row['short_title']} ({row['paper_year']})": row["openalex_id"]
        for _, row in sw_papers.iterrows()
    }
    to_remove = st.selectbox("Select paper to remove", ["(none)"] + list(remove_options.keys()))

    if to_remove != "(none)":
        if st.button(f"Remove paper from {selected_sw}", type="primary"):
            oa_id = remove_options[to_remove]
            db.delete_software_paper(selected_sw, oa_id)
            st.success(f"Removed {oa_id} from {selected_sw}. Aggregation cache cleared.")
            st.rerun()

# --- Add a paper by DOI ---
st.subheader("Add a Paper")

col_sw, col_group = st.columns(2)
add_sw_name = col_sw.text_input(
    "Software name",
    value=selected_sw,
    help="Use an existing name to add papers to it, or a new name to create a new software entry.",
)
add_group = col_group.selectbox(
    "Group",
    ["md_engine", "viz_tool"],
    index=0 if db.get_software_group(selected_sw) == "md_engine" else 1,
)

add_doi = st.text_input(
    "DOI (e.g. 10.1021/acs.jctc.5b00935)",
    help="Enter a DOI and click Resolve to look it up on OpenAlex.",
)

if add_doi and st.button("Resolve DOI & Add"):
    with st.spinner(f"Looking up DOI {add_doi} on OpenAlex..."):
        try:
            client = OpenAlexClient()
            work = client.get_work(add_doi)
            oa_id = work["id"].replace("https://openalex.org/", "")
            title = work.get("display_name", "Unknown")
            year = work.get("publication_year", 0)
            citations = work.get("cited_by_count", 0)
            client.close()

            # Check if already tracked
            existing = db.get_work_ids_for_software(add_sw_name)
            if oa_id in existing:
                st.warning(f"{oa_id} is already tracked for {add_sw_name}.")
            else:
                db.upsert_software_paper(
                    software_name=add_sw_name,
                    group=add_group,
                    doi=add_doi,
                    openalex_id=oa_id,
                    year=year,
                    short_title=title,
                    total_citations=citations,
                )
                db.clear_cache(add_sw_name)
                st.success(
                    f"Added: **{title}** ({year})\n\n"
                    f"OpenAlex ID: `{oa_id}` | Citations: {citations:,}\n\n"
                    f"Cache cleared for {add_sw_name}. Click **Refresh** below to update aggregations."
                )
                st.rerun()
        except Exception as e:
            st.error(f"Could not resolve DOI: {e}")

st.markdown("---")

# Add by OpenAlex ID directly
with st.expander("Add by OpenAlex ID"):
    add_oa_id = st.text_input("OpenAlex Work ID (e.g. W2150981663)")
    if add_oa_id and st.button("Look up & Add", key="add_oa"):
        with st.spinner(f"Looking up {add_oa_id}..."):
            try:
                client = OpenAlexClient()
                work = client.get_work(add_oa_id)
                oa_id = work["id"].replace("https://openalex.org/", "")
                title = work.get("display_name", "Unknown")
                year = work.get("publication_year", 0)
                doi = (work.get("doi") or "").replace("https://doi.org/", "") or None
                citations = work.get("cited_by_count", 0)
                client.close()

                existing = db.get_work_ids_for_software(add_sw_name)
                if oa_id in existing:
                    st.warning(f"{oa_id} is already tracked for {add_sw_name}.")
                else:
                    db.upsert_software_paper(
                        software_name=add_sw_name,
                        group=add_group,
                        doi=doi,
                        openalex_id=oa_id,
                        year=year,
                        short_title=title,
                        total_citations=citations,
                    )
                    db.clear_cache(add_sw_name)
                    st.success(f"Added: **{title}** ({year}) — `{oa_id}`")
                    st.rerun()
            except Exception as e:
                st.error(f"Could not look up: {e}")

# --- Refresh after changes ---
st.markdown("---")
st.subheader("Refresh After Changes")
st.markdown(
    "After adding or removing papers, click below to re-fetch deduplicated counts "
    "and update all aggregation data for the selected software."
)

if st.button(f"Refresh {selected_sw}", type="primary"):
    with st.spinner(f"Refreshing {selected_sw} with current paper set..."):
        try:
            refresh_software_from_db(selected_sw)
            st.success(f"Refreshed {selected_sw}!")
            st.rerun()
        except Exception as e:
            st.error(f"Refresh failed: {e}")
