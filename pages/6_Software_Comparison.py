"""Software Comparison — head-to-head, radar charts, market share."""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px

from config import ALL_SOFTWARE, MD_ENGINES, VIZ_TOOLS, SOFTWARE_BY_NAME, earliest_pub_year
from data_access import get_db, get_aggregation_data
from chart_utils import chart_height_control, color_palette_controls, get_color_map, axis_range_controls, apply_axis_ranges, time_range_controls, impact_filter_controls

st.set_page_config(page_title="Software Comparison", page_icon="⚖️", layout="wide")
st.title("Software Comparison")


db = get_db()
time_range = time_range_controls(key_prefix="compare")
impact = impact_filter_controls(key_prefix="compare")
ch = chart_height_control()
cat_palette, seq_palette = color_palette_controls()
ax = axis_range_controls(key_prefix="compare", x_label="X axis", y_label="Y axis")

# --- Group Selector ---
group = st.radio(
    "Comparison Group",
    ["MD Engines", "Visualization Tools", "Custom"],
    horizontal=True,
)

if group == "MD Engines":
    compare_list = MD_ENGINES
elif group == "Visualization Tools":
    compare_list = VIZ_TOOLS
else:
    all_names = [sw.name for sw in ALL_SOFTWARE]
    selected_names = st.multiselect("Select Software", all_names, default=all_names[:4])
    compare_list = [SOFTWARE_BY_NAME[n] for n in selected_names if n in SOFTWARE_BY_NAME]

if not compare_list:
    st.info("Select at least one software package.")
    st.stop()

compare_names = [sw.name for sw in compare_list]

# --- Citation Summary ---
st.subheader("Citation Summary")

summary = db.get_software_summary()
summary = summary[summary["software_name"].isin(compare_names)]
if summary.empty:
    st.warning("No data found. Run `python cli.py refresh` first.")
    st.stop()

if time_range.enabled:
    st.caption(f"Filtered: {time_range.label}")
if impact.enabled:
    st.caption(f"Impact filter: {impact.label}")

cmap = get_color_map(compare_names, cat_palette)
fig_bar = px.bar(
    summary, x="software_name", y="total_citations",
    color="software_name",
    color_discrete_map=cmap,
    labels={"software_name": "Software", "total_citations": "Total Citations"},
)
fig_bar.update_layout(showlegend=False, height=ch)
apply_axis_ranges(fig_bar, ax)
st.plotly_chart(fig_bar, use_container_width=True)

# --- Radar Chart ---
st.subheader("Multi-Dimensional Comparison")

dimensions = {}
for sw in compare_list:
    dims = {}

    # Total citations
    row = summary[summary["software_name"] == sw.name]
    dims["Citations"] = int(row["total_citations"].iloc[0]) if not row.empty else 0

    # Country count
    country_data = get_aggregation_data(sw.name, "authorships.institutions.country_code", time_range, impact)
    dims["Countries"] = len([g for g in (country_data or []) if g["key"] and g["key"] != "unknown"])

    # Institution count
    inst_data = get_aggregation_data(sw.name, "authorships.institutions.id", time_range, impact)
    dims["Institutions"] = len([g for g in (inst_data or []) if g["key"] and g["key"] != "unknown"])

    # Topic count
    topic_data = get_aggregation_data(sw.name, "primary_topic.id", time_range, impact)
    dims["Topics"] = len([g for g in (topic_data or []) if g["key"] and g["key"] != "unknown"])

    # Author count
    author_data = get_aggregation_data(sw.name, "authorships.author.id", time_range, impact)
    dims["Authors"] = len([g for g in (author_data or []) if g["key"] and g["key"] != "unknown"])

    # Journal count
    journal_data = get_aggregation_data(sw.name, "primary_location.source.id", time_range, impact)
    dims["Journals"] = len([g for g in (journal_data or []) if g["key"] and g["key"] != "unknown"])

    dimensions[sw.name] = dims

if dimensions:
    categories = list(next(iter(dimensions.values())).keys())

    fig_radar = go.Figure()
    for sw in compare_list:
        if sw.name in dimensions:
            vals = dimensions[sw.name]
            # Normalize to 0-100 scale for radar
            max_vals = {cat: max(dimensions[n].get(cat, 0) for n in dimensions) for cat in categories}
            normalized = [
                (vals.get(cat, 0) / max_vals[cat] * 100) if max_vals[cat] > 0 else 0
                for cat in categories
            ]
            # Close the polygon
            fig_radar.add_trace(go.Scatterpolar(
                r=normalized + [normalized[0]],
                theta=categories + [categories[0]],
                name=sw.name,
                line=dict(color=cmap[sw.name]),
                fill="toself",
                opacity=0.3,
                hovertemplate=(
                    f"{sw.name}<br>"
                    "%{theta}: %{customdata}<extra></extra>"
                ),
                customdata=[vals.get(cat, 0) for cat in categories] + [vals.get(categories[0], 0)],
            ))

    fig_radar.update_layout(
        polar=dict(radialaxis=dict(visible=True, range=[0, 100])),
        height=ch,
    )
    st.plotly_chart(fig_radar, use_container_width=True)

    # Raw dimension table
    dim_df = pd.DataFrame(dimensions).T
    dim_df.index.name = "Software"
    st.dataframe(dim_df, use_container_width=True)

# --- Market Share Over Time ---
st.subheader("Citation Share Over Time")

timeline_data = {}
for sw in compare_list:
    data = get_aggregation_data(sw.name, "publication_year", time_range, impact)
    if data:
        min_year = earliest_pub_year(sw.name)
        timeline_data[sw.name] = {int(g["key"]): g["count"] for g in data if g["key"] and int(g["key"]) >= min_year}

if timeline_data:
    all_years = set()
    for years in timeline_data.values():
        all_years.update(years.keys())
    year_range = sorted(all_years)

    share_df = pd.DataFrame({"Year": year_range})
    for name, years in timeline_data.items():
        share_df[name] = share_df["Year"].map(lambda y, yrs=years: yrs.get(y, 0))

    # Calculate percentages
    row_totals = share_df[compare_names].sum(axis=1)
    for name in compare_names:
        if name in share_df.columns:
            share_df[f"{name}_pct"] = (share_df[name] / row_totals.replace(0, 1)) * 100

    fig_area = go.Figure()
    for sw in compare_list:
        if sw.name in timeline_data:
            pct_col = f"{sw.name}_pct"
            if pct_col in share_df.columns:
                fig_area.add_trace(go.Scatter(
                    x=share_df["Year"],
                    y=share_df[pct_col],
                    name=sw.name,
                    stackgroup="one",
                    line=dict(color=cmap.get(sw.name, sw.color)),
                    hovertemplate=f"{sw.name}<br>Year: %{{x}}<br>Share: %{{y:.1f}}%<extra></extra>",
                ))

    fig_area.update_layout(
        yaxis_title="Citation Share (%)",
        xaxis_title="Year",
        height=ch,
        hovermode="x unified",
    )
    apply_axis_ranges(fig_area, ax)
    st.plotly_chart(fig_area, use_container_width=True)

    # Growth rate comparison table
    st.subheader("Recent Growth Rates")
    growth_data = []
    for sw in compare_list:
        if sw.name in timeline_data:
            years = timeline_data[sw.name]
            sorted_years = sorted(years.keys())
            if len(sorted_years) >= 2:
                last = sorted_years[-1]
                prev = sorted_years[-2]
                current = years.get(last, 0)
                previous = years.get(prev, 0)
                growth = ((current - previous) / previous * 100) if previous > 0 else 0
                growth_data.append({
                    "Software": sw.name,
                    f"Citations ({prev})": previous,
                    f"Citations ({last})": current,
                    "YoY Growth (%)": round(growth, 1),
                })

    if growth_data:
        growth_df = pd.DataFrame(growth_data)
        st.dataframe(growth_df, use_container_width=True, hide_index=True)
else:
    st.warning("No timeline data available. Run `python cli.py refresh` first.")
