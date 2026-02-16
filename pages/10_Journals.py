"""Journals & Venues — publication venue analysis, impact metrics, trends."""

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from config import ALL_SOFTWARE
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

st.set_page_config(page_title="Journals & Venues", page_icon="Journals", layout="wide")
st.title("Journals & Venues")
st.caption(
    "Explore where citing works are published — journals, conferences, and other venues."
)


db = get_db()

# --- Sidebar controls ---
available = [sw.name for sw in ALL_SOFTWARE]
time_range = time_range_controls(key_prefix="journals")
impact = impact_filter_controls(key_prefix="journals")
ch = chart_height_control(default=600)
cat_palette, seq_palette = color_palette_controls()
ax = axis_range_controls(key_prefix="journals", x_label="Citations", y_label="Journal")

mode = st.radio("Mode", ["Single Software", "Comparison"], horizontal=True)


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
        ["Journal Distribution", "Journal Metrics", "Journal Trends"]
    )

    # ----- Tab 1: Journal Distribution (aggregation — fast) -----
    with tab1:
        agg_data = get_aggregation_data(
            selected, "primary_location.source.id", time_range, impact,
        )
        if time_range.enabled:
            st.caption(f"Time filter: {time_range.label}")
        if impact.enabled:
            st.caption(f"Impact filter: {impact.label}")
        if not agg_data:
            st.warning(
                f"No journal data for **{selected}**. "
                "Run `python cli.py refresh` to collect it."
            )
        else:
            df_agg = pd.DataFrame(agg_data)
            df_agg = df_agg[df_agg["key"].notna() & (df_agg["key"] != "unknown")].copy()
            if df_agg.empty:
                st.info("No journal/venue data found for this software.")
            else:
                df_agg = df_agg.rename(
                    columns={"key_display_name": "Journal", "count": "Citations"}
                )
                df_agg = df_agg.sort_values("Citations", ascending=False).head(30)

                st.subheader(f"Top 30 Journals — {selected}")

                fig = px.bar(
                    df_agg,
                    x="Citations",
                    y="Journal",
                    orientation="h",
                    color="Journal",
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
                        df_agg[["Journal", "Citations"]],
                        use_container_width=True,
                        hide_index=True,
                    )

    # ----- Tab 2: Journal Metrics (uses aggregation data + sources table) -----
    with tab2:
        if not db.has_source_data():
            st.info(
                "Source metadata not yet collected. Run `python cli.py refresh` "
                "to fetch journal metrics (h-index, citedness, etc.)."
            )
        else:
            if time_range.enabled:
                st.caption(f"Time filter: {time_range.label}")
            if impact.enabled:
                st.caption(f"Impact filter: {impact.label}")

            # Use aggregation data (same as Tab 1) enriched with source metrics
            _agg = agg_data  # reuse from Tab 1
            if not _agg:
                _agg = get_aggregation_data(
                    selected, "primary_location.source.id", time_range, impact,
                )
            journal_metrics = db.get_journal_metrics_from_aggregation(_agg) if _agg else pd.DataFrame()

            if journal_metrics.empty:
                st.info("No journal metrics data available.")
            else:
                # Scatter plot: citations vs impact
                scatter_df = journal_metrics[
                    journal_metrics["two_yr_mean_citedness"].notna()
                ].copy()

                if not scatter_df.empty:
                    st.subheader(f"Journal Impact vs Citations — {selected}")

                    y_metric = "two_yr_mean_citedness"
                    y_label = "2yr Mean Citedness"
                    if db.has_jif_data() and "impact_factor" in scatter_df.columns:
                        jif_df = scatter_df[scatter_df["impact_factor"].notna()]
                        if not jif_df.empty:
                            metric_choice = st.radio(
                                "Y-axis metric",
                                ["2yr Mean Citedness", "JCR Impact Factor"],
                                horizontal=True,
                                key="scatter_metric",
                            )
                            if metric_choice == "JCR Impact Factor":
                                y_metric = "impact_factor"
                                y_label = "JCR Impact Factor"
                                scatter_df = jif_df

                    fig_scatter = px.scatter(
                        scatter_df,
                        x="citing_works",
                        y=y_metric,
                        size="citing_works",
                        hover_name="journal",
                        color="source_type",
                        labels={
                            "citing_works": "Citing Works",
                            y_metric: y_label,
                            "source_type": "Type",
                        },
                        size_max=40,
                    )
                    fig_scatter.update_layout(height=ch)
                    st.plotly_chart(fig_scatter, use_container_width=True)
                else:
                    st.info("No impact metric data available for the journals citing this software.")

                # Full metrics table
                st.subheader("Journal Metrics Table")
                display_cols = ["journal", "citing_works", "source_type", "is_oa",
                                "two_yr_mean_citedness", "h_index"]
                if db.has_jif_data():
                    display_cols.append("impact_factor")
                display_df = journal_metrics[
                    [c for c in display_cols if c in journal_metrics.columns]
                ].copy()
                display_df.columns = [
                    c.replace("_", " ").title() for c in display_df.columns
                ]
                st.dataframe(
                    display_df,
                    use_container_width=True,
                    hide_index=True,
                    height=500,
                )

    # ----- Tab 3: Journal Trends (full download required) -----
    with tab3:
        if not db.has_full_download(selected):
            st.info(
                f"Full citation download required for journal trends. Run:\n\n"
                f"```\npython cli.py download --software {selected}\n```"
            )
        elif not db.has_primary_source_data(selected):
            st.info(
                f"Journal source data not yet populated for **{selected}**. "
                f"Re-download to collect journal metadata:\n\n"
                f"```\npython cli.py download --software {selected}\n```"
            )
        else:
            if time_range.enabled:
                st.caption(f"Time filter: {time_range.label}")
            trends = db.get_journal_trends(selected, time_filter=_time_filter)
            if trends.empty:
                st.info("No journal trend data available.")
            else:
                top_n = st.slider(
                    "Number of top journals to show",
                    min_value=3,
                    max_value=15,
                    value=7,
                    key="journal_trends_top_n",
                )

                journal_totals = (
                    trends.groupby("journal")["citing_works"]
                    .sum()
                    .sort_values(ascending=False)
                )
                top_journals = journal_totals.head(top_n).index.tolist()

                trends_plot = trends.copy()
                trends_plot["journal_group"] = trends_plot["journal"].where(
                    trends_plot["journal"].isin(top_journals), "Other"
                )
                trends_agg = (
                    trends_plot.groupby(["year", "journal_group"])["citing_works"]
                    .sum()
                    .reset_index()
                )
                trends_agg = trends_agg.rename(
                    columns={
                        "year": "Year",
                        "journal_group": "Journal",
                        "citing_works": "Citing Works",
                    }
                )

                st.subheader(f"Journal Trends Over Time — {selected}")

                fig = px.area(
                    trends_agg,
                    x="Year",
                    y="Citing Works",
                    color="Journal",
                    color_discrete_sequence=CATEGORICAL_PALETTES.get(cat_palette)
                    or px.colors.qualitative.Plotly,
                )
                fig.update_layout(height=ch)
                apply_axis_ranges(fig, ax)
                st.plotly_chart(fig, use_container_width=True)

                with st.expander("Raw Data"):
                    pivot = trends_agg.pivot_table(
                        index="Year",
                        columns="Journal",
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
        st.caption(f"Time filter: {time_range.label}")
    if impact.enabled:
        st.caption(f"Impact filter: {impact.label}")

    loaded = {}
    for name in selected_compare:
        data = get_aggregation_data(
            name, "primary_location.source.id", time_range, impact,
        )
        if data:
            df_sw = pd.DataFrame(data)
            df_sw = df_sw[df_sw["key"].notna() & (df_sw["key"] != "unknown")].copy()
            if not df_sw.empty:
                df_sw = df_sw.rename(
                    columns={"key_display_name": "Journal", "count": name}
                )
                df_sw = df_sw[["Journal", name]]
                loaded[name] = df_sw

    missing = set(selected_compare) - set(loaded.keys())
    if missing:
        st.warning(
            f"Missing journal data for {', '.join(missing)}. "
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
            merged = pd.merge(merged, df_sw, on="Journal", how="outer")
    merged = merged.fillna(0)
    merged["Total"] = sum(merged[n] for n in sw_names)
    merged = merged.sort_values("Total", ascending=False).head(20)

    st.subheader(f"Top 20 Journals — {' vs '.join(sw_names)}")

    cmap = get_color_map(sw_names, cat_palette)
    fig = go.Figure()
    for name in sw_names:
        fig.add_trace(
            go.Bar(
                y=merged["Journal"],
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
        display_cols = ["Journal"] + sw_names + ["Total"]
        st.dataframe(
            merged[display_cols],
            use_container_width=True,
            hide_index=True,
        )
