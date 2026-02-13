"""Geographic — country/continent distribution maps."""

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from config import ALL_SOFTWARE, SOFTWARE_BY_NAME
from data_access import get_db, get_aggregation_data
from chart_utils import chart_height_control, color_palette_controls, get_software_color, get_color_map, axis_range_controls, apply_axis_ranges, time_range_controls, impact_filter_controls

st.set_page_config(page_title="Geographic", page_icon="🌍", layout="wide")
st.title("Geographic Distribution")


db = get_db()

available = [sw.name for sw in ALL_SOFTWARE]
time_range = time_range_controls(key_prefix="geo")
impact = impact_filter_controls(key_prefix="geo")
ch = chart_height_control()
cat_palette, seq_palette = color_palette_controls()
ax = axis_range_controls(key_prefix="geo", x_label="Citations", y_label="Country")
mode = st.radio("Mode", ["Single Software", "Comparison"], horizontal=True)

# Continent mapping for country codes
CONTINENT_MAP = {
    "US": "North America", "CA": "North America", "MX": "North America",
    "BR": "South America", "AR": "South America", "CL": "South America",
    "CO": "South America", "PE": "South America", "VE": "South America",
    "GB": "Europe", "DE": "Europe", "FR": "Europe", "IT": "Europe",
    "ES": "Europe", "NL": "Europe", "SE": "Europe", "CH": "Europe",
    "AT": "Europe", "BE": "Europe", "DK": "Europe", "FI": "Europe",
    "NO": "Europe", "PL": "Europe", "PT": "Europe", "CZ": "Europe",
    "IE": "Europe", "GR": "Europe", "HU": "Europe", "RO": "Europe",
    "RU": "Europe", "UA": "Europe", "TR": "Europe",
    "CN": "Asia", "JP": "Asia", "KR": "Asia", "IN": "Asia",
    "TW": "Asia", "SG": "Asia", "IL": "Asia", "SA": "Asia",
    "IR": "Asia", "TH": "Asia", "MY": "Asia", "PK": "Asia",
    "ID": "Asia", "PH": "Asia", "VN": "Asia", "HK": "Asia",
    "AU": "Oceania", "NZ": "Oceania",
    "ZA": "Africa", "EG": "Africa", "NG": "Africa", "KE": "Africa",
    "MA": "Africa", "TN": "Africa", "ET": "Africa", "GH": "Africa",
}


def load_country_data(software_name: str, tr=None, imp=None) -> pd.DataFrame | None:
    data = get_aggregation_data(software_name, "authorships.institutions.country_code", tr, imp)
    if not data:
        return None
    df = pd.DataFrame(data)
    df = df[df["key"].notna() & (df["key"] != "unknown")].copy()
    df = df.rename(columns={"key": "Country Code", "key_display_name": "Country", "count": "Citations"})
    df["Continent"] = df["Country Code"].map(CONTINENT_MAP).fillna("Other")
    return df


if mode == "Single Software":
    selected = st.selectbox("Software", available)
    df = load_country_data(selected, time_range, impact)
    if time_range.enabled:
        st.caption(f"Filtered: {time_range.label}")
    if impact.enabled:
        st.caption(f"Impact filter: {impact.label}")

    if df is None:
        st.warning(f"No geographic data for {selected}. Run `python cli.py refresh` first.")
        st.stop()

    # Choropleth map
    st.subheader(f"Citation Map — {selected}")
    fig = px.choropleth(
        df, locations="Country",
        locationmode="country names",
        color="Citations",
        hover_name="Country",
        color_continuous_scale=seq_palette,
        title=f"Citations by Country — {selected}",
    )
    fig.update_layout(height=ch, geo=dict(showframe=False, showcoastlines=True))
    st.plotly_chart(fig, use_container_width=True)

    # Top countries bar chart
    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Top 20 Countries")
        top20 = df.sort_values("Citations", ascending=False).head(20)
        fig2 = px.bar(
            top20, x="Citations", y="Country", orientation="h",
            color_discrete_sequence=[get_software_color(selected, 0, cat_palette)],
        )
        fig2.update_layout(height=ch, yaxis=dict(autorange="reversed"))
        apply_axis_ranges(fig2, ax)
        st.plotly_chart(fig2, use_container_width=True)

    with col2:
        st.subheader("By Continent")
        continent_df = df.groupby("Continent")["Citations"].sum().reset_index()
        continent_df = continent_df.sort_values("Citations", ascending=False)
        fig3 = px.pie(continent_df, values="Citations", names="Continent")
        fig3.update_layout(height=ch)
        st.plotly_chart(fig3, use_container_width=True)

else:
    compare_scales = [seq_palette, "Oranges", "Greens", "Purples"]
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
        df_sw = load_country_data(name, time_range, impact)
        if df_sw is not None:
            loaded[name] = df_sw

    missing = set(selected_compare) - set(loaded.keys())
    if missing:
        st.warning(f"Missing geographic data for {', '.join(missing)}. Run `python cli.py refresh` first.")
    if len(loaded) < 2:
        st.stop()

    st.subheader(f"Geographic Comparison — {' vs '.join(loaded.keys())}")

    # Side-by-side maps in a grid
    cols = st.columns(min(len(loaded), 2))
    for i, (name, df_sw) in enumerate(loaded.items()):
        with cols[i % 2]:
            fig_map = px.choropleth(
                df_sw, locations="Country", locationmode="country names",
                color="Citations", hover_name="Country",
                color_continuous_scale=compare_scales[i % len(compare_scales)],
                title=name,
            )
            fig_map.update_layout(height=ch, geo=dict(showframe=False))
            st.plotly_chart(fig_map, use_container_width=True)

    # Top countries comparison bar chart
    merged = None
    for name, df_sw in loaded.items():
        subset = df_sw[["Country Code", "Country", "Citations"]].rename(columns={"Citations": name})
        if merged is None:
            merged = subset
        else:
            merged = pd.merge(merged, subset, on=["Country Code", "Country"], how="outer")
    merged = merged.fillna(0)

    sw_names = list(loaded.keys())
    merged["Total"] = sum(merged[n] for n in sw_names)
    top_merged = merged.sort_values("Total", ascending=False).head(20)

    cmap = get_color_map(sw_names, cat_palette)
    fig3 = go.Figure()
    for name in sw_names:
        fig3.add_trace(go.Bar(
            y=top_merged["Country"], x=top_merged[name], name=name,
            orientation="h", marker_color=cmap[name],
        ))
    fig3.update_layout(
        barmode="group", height=ch,
        yaxis=dict(autorange="reversed"), xaxis_title="Citations",
    )
    apply_axis_ranges(fig3, ax)
    st.plotly_chart(fig3, use_container_width=True)
