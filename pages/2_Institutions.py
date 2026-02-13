"""Institutions — top citing institutions, types, comparisons."""

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from config import ALL_SOFTWARE, SOFTWARE_BY_NAME
from data_access import get_db, get_aggregation_data
from chart_utils import chart_height_control, color_palette_controls, get_software_color, get_color_map, axis_range_controls, apply_axis_ranges, CATEGORICAL_PALETTES, time_range_controls, impact_filter_controls

st.set_page_config(page_title="Institutions", page_icon="🏛️", layout="wide")
st.title("Citing Institutions")


db = get_db()

# --- Software Selector ---
available = [sw.name for sw in ALL_SOFTWARE]
time_range = time_range_controls(key_prefix="inst")
impact = impact_filter_controls(key_prefix="inst")
ch = chart_height_control()
cat_palette, seq_palette = color_palette_controls()
ax = axis_range_controls(key_prefix="inst", x_label="Citations", y_label="Institution")
mode = st.radio("Mode", ["Single Software", "Comparison"], horizontal=True)

if mode == "Single Software":
    selected = st.selectbox("Software", available)

    data = get_aggregation_data(selected, "authorships.institutions.id", time_range, impact)
    if time_range.enabled:
        st.caption(f"Filtered: {time_range.label}")
    if impact.enabled:
        st.caption(f"Impact filter: {impact.label}")
    if not data:
        st.warning(f"No institution data for {selected}. Run `python cli.py refresh` first.")
        st.stop()

    # Top institutions bar chart
    df = pd.DataFrame(data)
    df = df[df["key"].notna() & (df["key"] != "unknown")].copy()
    df = df.sort_values("count", ascending=False).head(30)
    df = df.rename(columns={"key_display_name": "Institution", "count": "Citations"})

    st.subheader(f"Top 30 Citing Institutions — {selected}")

    fig = px.bar(
        df, x="Citations", y="Institution",
        orientation="h",
        color="Institution",
        color_discrete_sequence=CATEGORICAL_PALETTES.get(cat_palette) or px.colors.qualitative.Plotly,
    )
    fig.update_layout(showlegend=False)
    fig.update_layout(height=ch, yaxis=dict(autorange="reversed"))
    apply_axis_ranges(fig, ax)
    st.plotly_chart(fig, use_container_width=True)

    with st.expander("Raw Data"):
        st.dataframe(df[["Institution", "Citations"]], use_container_width=True, hide_index=True)

else:
    selected_compare = st.multiselect(
        "Select software to compare (up to 4)", available,
        default=available[:min(2, len(available))], max_selections=4,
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
        data = get_aggregation_data(name, "authorships.institutions.id", time_range, impact)
        if data:
            df_sw = pd.DataFrame(data).rename(columns={"key_display_name": "Institution", "count": name})
            df_sw = df_sw[df_sw["Institution"].notna()][["Institution", name]]
            loaded[name] = df_sw

    missing = set(selected_compare) - set(loaded.keys())
    if missing:
        st.warning(f"Missing institution data for {', '.join(missing)}. Run `python cli.py refresh` first.")
    if len(loaded) < 2:
        st.stop()

    sw_names = list(loaded.keys())
    merged = None
    for name, df_sw in loaded.items():
        if merged is None:
            merged = df_sw
        else:
            merged = pd.merge(merged, df_sw, on="Institution", how="outer")
    merged = merged.fillna(0)
    merged["Total"] = sum(merged[n] for n in sw_names)
    merged = merged.sort_values("Total", ascending=False).head(30)

    st.subheader(f"Top 30 Institutions — {' vs '.join(sw_names)}")

    cmap = get_color_map(sw_names, cat_palette)
    fig = go.Figure()
    for name in sw_names:
        fig.add_trace(go.Bar(
            y=merged["Institution"], x=merged[name], name=name,
            orientation="h", marker_color=cmap[name],
        ))
    fig.update_layout(
        barmode="group",
        height=ch,
        yaxis=dict(autorange="reversed"),
        xaxis_title="Citations",
    )
    apply_axis_ranges(fig, ax)
    st.plotly_chart(fig, use_container_width=True)
