"""Citation Timeline — year-by-year trends, growth rates, cumulative curves."""

import streamlit as st
import pandas as pd
import plotly.graph_objects as go

from config import ALL_SOFTWARE, MD_ENGINES, VIZ_TOOLS, SOFTWARE_BY_NAME, earliest_pub_year
from data_access import get_db, get_aggregation_data
from chart_utils import chart_height_control, color_palette_controls, get_software_color, axis_range_controls, apply_axis_ranges, time_range_controls, impact_filter_controls

st.set_page_config(page_title="Citation Timeline", page_icon="📈", layout="wide")
st.title("Citation Timeline")


db = get_db()

# --- Software Selector ---
st.sidebar.header("Select Software")
group = st.sidebar.radio("Group", ["All", "MD Engines", "Visualization Tools"])
if group == "MD Engines":
    group_sw = MD_ENGINES
elif group == "Visualization Tools":
    group_sw = VIZ_TOOLS
else:
    group_sw = ALL_SOFTWARE

available = [sw.name for sw in group_sw]
selected = st.sidebar.multiselect("Software", available, default=available)
time_range = time_range_controls(key_prefix="timeline")
impact = impact_filter_controls(key_prefix="timeline")
ch = chart_height_control()
cat_palette, seq_palette = color_palette_controls()
ax = axis_range_controls(key_prefix="timeline", x_label="Year", y_label="Value")

# --- Load Data ---
timeline_data = {}
for name in selected:
    sw = SOFTWARE_BY_NAME[name]
    data = get_aggregation_data(name, "publication_year", time_range, impact)
    if data:
        min_year = earliest_pub_year(name)
        years = {int(g["key"]): g["count"] for g in data if g["key"] and int(g["key"]) >= min_year}
        timeline_data[name] = years

if not timeline_data:
    st.warning("No timeline data available. Run `python cli.py refresh` first.")
    st.stop()

if time_range.enabled:
    st.caption(f"Filtered: {time_range.label}")
if impact.enabled:
    st.caption(f"Impact filter: {impact.label}")

# Build DataFrame
all_years = set()
for years in timeline_data.values():
    all_years.update(years.keys())
year_range = range(min(all_years), max(all_years) + 1)

df = pd.DataFrame({"Year": list(year_range)})
for name, years in timeline_data.items():
    df[name] = df["Year"].map(lambda y, yrs=years: yrs.get(y, 0))
df = df.sort_values("Year")

# --- Chart Type ---
chart_type = st.radio(
    "View",
    ["Absolute", "Normalized (% of peak)", "Cumulative", "Growth Rate (YoY %)"],
    horizontal=True,
)

fig = go.Figure()

for idx, name in enumerate(selected):
    if name not in timeline_data:
        continue
    sw = SOFTWARE_BY_NAME[name]
    values = df[name].values
    years = df["Year"].values

    if chart_type == "Absolute":
        y = values
        yaxis_title = "Citations per Year"
    elif chart_type == "Normalized (% of peak)":
        peak = max(values) if max(values) > 0 else 1
        y = (values / peak) * 100
        yaxis_title = "% of Peak Citations"
    elif chart_type == "Cumulative":
        y = values.cumsum()
        yaxis_title = "Cumulative Citations"
    else:  # Growth Rate
        y = []
        for i in range(len(values)):
            if i == 0 or values[i - 1] == 0:
                y.append(0)
            else:
                y.append(((values[i] - values[i - 1]) / values[i - 1]) * 100)
        yaxis_title = "Year-over-Year Growth (%)"

    fig.add_trace(go.Scatter(
        x=years,
        y=y,
        name=name,
        line=dict(color=get_software_color(name, idx, cat_palette)),
        hovertemplate=f"{name}<br>Year: %{{x}}<br>Value: %{{y:,.0f}}<extra></extra>",
    ))

fig.update_layout(
    xaxis_title="Year",
    yaxis_title=yaxis_title,
    hovermode="x unified",
    height=ch,
    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
)
apply_axis_ranges(fig, ax)

st.plotly_chart(fig, use_container_width=True)

# --- Data Table ---
with st.expander("Raw Data"):
    st.dataframe(df.set_index("Year"), use_container_width=True)
