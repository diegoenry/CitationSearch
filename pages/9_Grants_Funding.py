"""Grants & Funding — funder distribution, grant details, funding trends."""

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from config import ALL_SOFTWARE, FUNDER_SHORT_NAMES
from data_access import get_db, get_aggregation_data
from chart_utils import (
    chart_height_control,
    color_palette_controls,
    get_color_map,
    axis_range_controls,
    apply_axis_ranges,
    CATEGORICAL_PALETTES,
    time_range_controls,
    impact_filter_controls,
)

st.set_page_config(page_title="Grants & Funding", page_icon="Grants", layout="wide")
st.title("Grants & Funding Analysis")
st.caption(
    "Explore which funding agencies and grants support research that cites these "
    "software packages. Data sourced from OpenAlex funder and award metadata."
)

st.info(
    "**Coverage note:** OpenAlex has ~11.5M grants indexed, but funding metadata "
    "is incomplete — fewer than 25% of Crossref articles include funder information. "
    "Treat these numbers as lower bounds."
)


db = get_db()

# --- Sidebar controls ---
available = [sw.name for sw in ALL_SOFTWARE]
time_range = time_range_controls(key_prefix="funding")
impact = impact_filter_controls(key_prefix="funding")
ch = chart_height_control()
cat_palette, seq_palette = color_palette_controls()
ax = axis_range_controls(key_prefix="funding", x_label="Citations", y_label="Funder")

mode = st.radio("Mode", ["Single Software", "Comparison"], horizontal=True)


def _short_name(funder_id: str | None, funder_name: str | None) -> str:
    """Return a short display name for a funder, falling back to the full name."""
    if funder_id:
        clean_id = funder_id.replace("https://openalex.org/", "")
        short = FUNDER_SHORT_NAMES.get(clean_id)
        if short:
            return short
    return funder_name or "Unknown"


# =========================================================================
# Single Software Mode
# =========================================================================
if mode == "Single Software":
    selected = st.selectbox("Software", available)

    # Build SQL time filter for download-path queries (Tabs 2 & 3)
    _tf_parts = []
    if time_range and time_range.enabled:
        if time_range.year_only:
            _tf_parts.append(f"cw.publication_year >= {time_range.start_year}")
            _tf_parts.append(f"cw.publication_year <= {time_range.end_year}")
        else:
            _tf_parts.append(
                f"(cw.publication_date >= '{time_range.from_date}' OR "
                f"(cw.publication_date IS NULL AND cw.publication_year >= {time_range.start_year}))"
            )
            _tf_parts.append(
                f"(cw.publication_date <= '{time_range.to_date}' OR "
                f"(cw.publication_date IS NULL AND cw.publication_year <= {time_range.end_year}))"
            )
    _time_filter = " AND ".join(_tf_parts) if _tf_parts else ""

    tab1, tab2, tab3 = st.tabs(
        ["Funder Distribution", "Grant Details", "Funding Trends"]
    )

    # ----- Tab 1: Funder Distribution (aggregation cache — fast) -----
    with tab1:
        agg_data = get_aggregation_data(selected, "funders.id", time_range, impact)
        if time_range.enabled:
            st.caption(f"Filtered: {time_range.label}")
        if impact.enabled:
            st.caption(f"Impact filter: {impact.label}")
        if not agg_data:
            st.warning(
                f"No funder aggregation data for **{selected}**. "
                "Run `python cli.py refresh` to collect it."
            )
        else:
            df_agg = pd.DataFrame(agg_data)
            df_agg = df_agg[df_agg["key"].notna() & (df_agg["key"] != "unknown")].copy()
            if df_agg.empty:
                st.info(
                    f"No funder data found for {selected} in the aggregation cache. "
                    "This may mean none of the citing works have funder metadata."
                )
            else:
                df_agg["Funder"] = df_agg.apply(
                    lambda r: _short_name(r.get("key"), r.get("key_display_name")),
                    axis=1,
                )
                df_agg = df_agg.rename(columns={"count": "Citations"})
                df_agg = df_agg.sort_values("Citations", ascending=False).head(20)

                st.subheader(f"Top 20 Funders — {selected}")

                fig = px.bar(
                    df_agg,
                    x="Citations",
                    y="Funder",
                    orientation="h",
                    color="Funder",
                    color_discrete_sequence=CATEGORICAL_PALETTES.get(cat_palette)
                    or px.colors.qualitative.Plotly,
                )
                fig.update_layout(
                    showlegend=False,
                    height=ch,
                    yaxis=dict(autorange="reversed"),
                )
                apply_axis_ranges(fig, ax)
                st.plotly_chart(fig, use_container_width=True)

                with st.expander("Raw Data"):
                    st.dataframe(
                        df_agg[["Funder", "Citations"]],
                        use_container_width=True,
                        hide_index=True,
                    )

    # ----- Tab 2: Grant Details (full download required) -----
    with tab2:
        if not db.has_full_download(selected):
            st.info(
                f"Full citation download required for grant details. Run:\n\n"
                f"```\npython cli.py download --software {selected}\n```"
            )
        else:
            if time_range.enabled:
                st.caption(f"Filtered: {time_range.label}")

            # Coverage KPIs
            coverage = db.get_funding_coverage(selected, time_filter=_time_filter)
            c1, c2, c3 = st.columns(3)
            c1.metric("Total Citing Works", f"{coverage['total_works']:,}")
            c2.metric(
                "With Funder Data",
                f"{coverage['with_funders']:,}",
                f"{coverage['pct_funders']}%",
            )
            c3.metric(
                "With Award/Grant Data",
                f"{coverage['with_awards']:,}",
                f"{coverage['pct_awards']}%",
            )

            st.markdown("---")

            # Funder distribution from downloaded data
            funder_dist = db.get_funder_distribution(selected, time_filter=_time_filter)
            if funder_dist.empty:
                st.info("No funder data found in the downloaded works.")
            else:
                funder_dist["short_name"] = funder_dist.apply(
                    lambda r: _short_name(r["funder_id"], r["funder_name"]),
                    axis=1,
                )

                col_chart, col_pie = st.columns([3, 2])
                with col_pie:
                    st.subheader("Funder Share")
                    top_pie = funder_dist.head(10).copy()
                    fig_pie = px.pie(
                        top_pie,
                        values="citing_works",
                        names="short_name",
                        color_discrete_sequence=CATEGORICAL_PALETTES.get(cat_palette)
                        or px.colors.qualitative.Plotly,
                    )
                    fig_pie.update_layout(height=400)
                    st.plotly_chart(fig_pie, use_container_width=True)

                with col_chart:
                    st.subheader("Awards / Grants Table")
                    # Funder filter
                    funder_options = funder_dist["short_name"].tolist()
                    selected_funders = st.multiselect(
                        "Filter by funder",
                        funder_options,
                        default=[],
                        key="grant_funder_filter",
                    )

                    # Map selected short names → actual funder_name
                    # values from work_funders so we can filter
                    # work_awards by funder_name (funder_id is always
                    # NULL in work_awards — the OpenAlex awards API
                    # does not return a funder ID).
                    funder_name_filter: list[str] | None = None
                    if selected_funders:
                        short_to_name = dict(
                            zip(funder_dist["short_name"], funder_dist["funder_name"])
                        )
                        funder_name_filter = [
                            short_to_name[n]
                            for n in selected_funders
                            if n in short_to_name
                        ]

                    awards_df = db.get_awards_for_software(
                        selected, funder_names=funder_name_filter,
                    )

                    if awards_df.empty:
                        st.info("No award/grant records found for this selection.")
                    else:
                        display_awards = awards_df[
                            ["grant_number", "funder", "citing_works"]
                        ].copy()
                        display_awards.columns = [
                            "Grant Number",
                            "Funder",
                            "Citing Works",
                        ]
                        st.dataframe(
                            display_awards,
                            use_container_width=True,
                            hide_index=True,
                            height=400,
                        )

    # ----- Tab 3: Funding Trends (full download required) -----
    with tab3:
        if not db.has_full_download(selected):
            st.info(
                f"Full citation download required for funding trends. Run:\n\n"
                f"```\npython cli.py download --software {selected}\n```"
            )
        else:
            if time_range.enabled:
                st.caption(f"Filtered: {time_range.label}")
            trends = db.get_funding_by_year(selected, time_filter=_time_filter)
            if trends.empty:
                st.info("No funding trend data available for this software.")
            else:
                # Slider to control top N funders
                top_n = st.slider(
                    "Number of top funders to show",
                    min_value=3,
                    max_value=15,
                    value=7,
                    key="trends_top_n",
                )

                # Determine top N funders by total
                funder_totals = (
                    trends.groupby("funder")["citing_works"]
                    .sum()
                    .sort_values(ascending=False)
                )
                top_funders = funder_totals.head(top_n).index.tolist()

                # Bucket remaining into "Other"
                trends_plot = trends.copy()
                trends_plot["funder_group"] = trends_plot["funder"].where(
                    trends_plot["funder"].isin(top_funders), "Other"
                )
                trends_agg = (
                    trends_plot.groupby(["year", "funder_group"])["citing_works"]
                    .sum()
                    .reset_index()
                )
                trends_agg = trends_agg.rename(
                    columns={
                        "year": "Year",
                        "funder_group": "Funder",
                        "citing_works": "Citing Works",
                    }
                )

                st.subheader(f"Funding Trends Over Time — {selected}")

                fig = px.area(
                    trends_agg,
                    x="Year",
                    y="Citing Works",
                    color="Funder",
                    color_discrete_sequence=CATEGORICAL_PALETTES.get(cat_palette)
                    or px.colors.qualitative.Plotly,
                )
                fig.update_layout(height=ch)
                apply_axis_ranges(fig, ax)
                st.plotly_chart(fig, use_container_width=True)

                with st.expander("Raw Data"):
                    pivot = trends_agg.pivot_table(
                        index="Year",
                        columns="Funder",
                        values="Citing Works",
                        fill_value=0,
                    )
                    st.dataframe(pivot, use_container_width=True)

# =========================================================================
# Comparison Mode
# =========================================================================
else:
    selected_compare = st.multiselect(
        "Select software to compare (up to 4)",
        available,
        default=available[: min(2, len(available))],
        max_selections=4,
    )

    if len(selected_compare) < 2:
        st.info("Select at least 2 software packages to compare.")
        st.stop()

    if time_range.enabled:
        st.caption(f"Filtered: {time_range.label}")
    if impact.enabled:
        st.caption(f"Impact filter: {impact.label}")
    loaded = {}
    for name in selected_compare:
        data = get_aggregation_data(name, "funders.id", time_range, impact)
        if data:
            df_sw = pd.DataFrame(data)
            df_sw = df_sw[df_sw["key"].notna() & (df_sw["key"] != "unknown")].copy()
            if not df_sw.empty:
                df_sw["Funder"] = df_sw.apply(
                    lambda r: _short_name(r.get("key"), r.get("key_display_name")),
                    axis=1,
                )
                df_sw = df_sw[["Funder", "count"]].rename(columns={"count": name})
                loaded[name] = df_sw

    missing = set(selected_compare) - set(loaded.keys())
    if missing:
        st.warning(
            f"Missing funder data for {', '.join(missing)}. "
            "Run `python cli.py refresh` first."
        )
    if len(loaded) < 2:
        st.stop()

    sw_names = list(loaded.keys())
    merged = None
    for name, df_sw in loaded.items():
        if merged is None:
            merged = df_sw
        else:
            merged = pd.merge(merged, df_sw, on="Funder", how="outer")
    merged = merged.fillna(0)
    merged["Total"] = sum(merged[n] for n in sw_names)
    merged = merged.sort_values("Total", ascending=False).head(20)

    st.subheader(f"Top 20 Funders — {' vs '.join(sw_names)}")

    cmap = get_color_map(sw_names, cat_palette)
    fig = go.Figure()
    for name in sw_names:
        fig.add_trace(
            go.Bar(
                y=merged["Funder"],
                x=merged[name],
                name=name,
                orientation="h",
                marker_color=cmap[name],
            )
        )
    fig.update_layout(
        barmode="group",
        height=ch,
        yaxis=dict(autorange="reversed"),
        xaxis_title="Citations",
    )
    apply_axis_ranges(fig, ax)
    st.plotly_chart(fig, use_container_width=True)

    with st.expander("Raw Data"):
        display_cols = ["Funder"] + sw_names + ["Total"]
        st.dataframe(
            merged[display_cols],
            use_container_width=True,
            hide_index=True,
        )
