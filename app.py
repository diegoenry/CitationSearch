"""Streamlit main page — Overview dashboard."""

import streamlit as st
import pandas as pd

from config import ALL_SOFTWARE, MD_ENGINES, VIZ_TOOLS, SOFTWARE_BY_NAME, earliest_pub_year
from data_access import get_db, get_aggregation_data
from collectors import refresh_all
from chart_utils import chart_height_control, color_palette_controls, get_software_color, axis_range_controls, apply_axis_ranges, time_range_controls, impact_filter_controls

st.set_page_config(
    page_title="R24 Citation Analysis",
    page_icon="📊",
    layout="wide",
)

st.title("R24 WebSearch v4: OpenAlex Citation Analysis")
st.caption("Comprehensive citation analysis for molecular dynamics and visualization software")


# --- Sidebar ---
st.sidebar.header("Settings")
group_filter = st.sidebar.radio(
    "Software Group",
    ["All", "MD Engines", "Visualization Tools"],
)

if group_filter == "MD Engines":
    selected_software = MD_ENGINES
elif group_filter == "Visualization Tools":
    selected_software = VIZ_TOOLS
else:
    selected_software = ALL_SOFTWARE

selected_names = [sw.name for sw in selected_software]

if st.sidebar.button("Refresh Data"):
    with st.spinner("Refreshing aggregation data from OpenAlex..."):
        try:
            refresh_all(software_names=selected_names)
            st.sidebar.success("Data refreshed!")
            st.rerun()
        except Exception as e:
            st.sidebar.error(f"Refresh failed: {e}")

time_range = time_range_controls(key_prefix="overview")
impact = impact_filter_controls(key_prefix="overview")
ch = chart_height_control()
cat_palette, seq_palette = color_palette_controls()
ax = axis_range_controls(key_prefix="overview", x_label="Year", y_label="Citations")

st.sidebar.markdown("---")
st.sidebar.markdown(
    "Data source: [OpenAlex](https://openalex.org/)  \n"
    "Dashboard: Streamlit + DuckDB + Plotly"
)


# --- Main Content ---
db = get_db()

# --- KPI Cards (using deduplicated totals) ---
summary = db.get_software_summary()
summary = summary[summary["software_name"].isin(selected_names)]

if summary.empty:
    st.warning(
        "No data found. Click **Refresh Data** in the sidebar or run:\n\n"
        "```bash\npython cli.py refresh\n```"
    )
    st.stop()

total_citations = summary["total_citations"].sum()
num_software = len(summary)
num_papers = summary["papers"].sum()

col1, col2, col3 = st.columns(3)
col1.metric("Total Citations (deduplicated)", f"{total_citations:,}")
col2.metric("Software Packages", num_software)
col3.metric("Foundational Papers", int(num_papers))

# --- Summary Table ---
st.subheader("Software Packages")

display_df = summary[["software_name", "software_group", "papers", "total_citations"]].copy()
display_df.columns = ["Software", "Group", "Papers", "Total Citations"]
display_df["Group"] = display_df["Group"].map({
    "md_engine": "MD Engine",
    "viz_tool": "Visualization",
})

st.dataframe(
    display_df,
    use_container_width=True,
    hide_index=True,
    column_config={
        "Total Citations": st.column_config.NumberColumn(format="%d"),
    },
)

# --- Quick Timeline Preview ---
st.subheader("Citation Timeline Preview")

# Try to load timeline data from cache
import plotly.graph_objects as go

fig = go.Figure()
has_data = False

if time_range.enabled:
    st.caption(f"Filtered: {time_range.label}")
if impact.enabled:
    st.caption(f"Impact filter: {impact.label}")

for idx, sw in enumerate(selected_software):
    timeline = get_aggregation_data(sw.name, "publication_year", time_range, impact)
    if timeline:
        min_year = earliest_pub_year(sw.name)
        years = sorted(
            [(int(g["key"]), g["count"]) for g in timeline if g["key"] and int(g["key"]) >= min_year],
            key=lambda x: x[0],
        )
        if years:
            fig.add_trace(go.Scatter(
                x=[y[0] for y in years],
                y=[y[1] for y in years],
                name=sw.name,
                line=dict(color=get_software_color(sw.name, idx, cat_palette)),
            ))
            has_data = True

if has_data:
    fig.update_layout(
        xaxis_title="Year",
        yaxis_title="Citations",
        hovermode="x unified",
        height=ch,
    )
    apply_axis_ranges(fig, ax)
    st.plotly_chart(fig, use_container_width=True)
else:
    st.info("No timeline data cached yet. Click **Refresh Data** to collect it.")

# --- Cache Status ---
with st.expander("Cache & Download Status"):
    cache_df = db.cache_status()
    if not cache_df.empty:
        st.markdown("**Aggregation Cache**")
        st.dataframe(cache_df, use_container_width=True, hide_index=True)
    else:
        st.info("No cached data yet.")

    dl_df = db.download_status()
    if not dl_df.empty:
        st.markdown("**Full Downloads**")
        st.dataframe(dl_df, use_container_width=True, hide_index=True)
