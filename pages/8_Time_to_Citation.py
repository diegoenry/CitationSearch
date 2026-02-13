"""Time to Citation — how often each software gets cited, with a live countdown."""

import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px

from config import ALL_SOFTWARE, MD_ENGINES, VIZ_TOOLS, SOFTWARE_BY_NAME, earliest_pub_year
from data_access import get_db, get_aggregation_data
from chart_utils import (
    chart_height_control,
    color_palette_controls,
    get_software_color,
    get_color_map,
    axis_range_controls,
    apply_axis_ranges,
    time_range_controls,
    impact_filter_controls,
)

st.set_page_config(page_title="Time to Citation", page_icon="Timer", layout="wide")
st.title("Time to Citation")
st.caption(
    "How frequently is each software cited? "
    "Based on the most recent citation rates from OpenAlex."
)

HOURS_PER_YEAR = 8766  # 365.25 * 24


db = get_db()

# --- Sidebar ---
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
time_range = time_range_controls(key_prefix="ttc")
impact = impact_filter_controls(key_prefix="ttc")
ch = chart_height_control()
cat_palette, seq_palette = color_palette_controls()
ax = axis_range_controls(key_prefix="ttc", x_label="X axis", y_label="Time")

# --- Load timeline data ---
timeline_data = {}
for name in selected:
    data = get_aggregation_data(name, "publication_year", time_range, impact)
    if data:
        min_year = earliest_pub_year(name)
        years = {
            int(g["key"]): g["count"]
            for g in data
            if g["key"] and int(g["key"]) >= min_year
        }
        timeline_data[name] = years

if not timeline_data:
    st.warning("No timeline data available. Run `python cli.py refresh` first.")
    st.stop()

if time_range.enabled:
    st.caption(f"Filtered: {time_range.label}")
if impact.enabled:
    st.caption(f"Impact filter: {impact.label}")

# --- Determine reference year ---
all_years_set = set()
for years in timeline_data.values():
    all_years_set.update(years.keys())
max_year = max(all_years_set)

# The most recent complete year is likely max_year - 1 if we're mid-year,
# but we let the user choose.
year_options = sorted(all_years_set, reverse=True)
ref_year = st.sidebar.selectbox(
    "Reference year (for rate calculation)",
    year_options,
    index=min(1, len(year_options) - 1),  # default to second most recent
    help="Choose the year to base the citation rate on. "
    "The most recent year may be incomplete.",
)

# --- Calculate time-to-citation ---
rate_data = []
for name in selected:
    if name not in timeline_data:
        continue
    citations = timeline_data[name].get(ref_year, 0)
    if citations > 0:
        hours_per_citation = HOURS_PER_YEAR / citations
        minutes_per_citation = hours_per_citation * 60
        seconds_per_citation = minutes_per_citation * 60
    else:
        hours_per_citation = None
        minutes_per_citation = None
        seconds_per_citation = None

    rate_data.append({
        "Software": name,
        f"Citations ({ref_year})": citations,
        "Hours per Citation": hours_per_citation,
        "Minutes per Citation": minutes_per_citation,
        "Seconds per Citation": seconds_per_citation,
    })

rate_df = pd.DataFrame(rate_data)
rate_df = rate_df.sort_values("Hours per Citation", ascending=True, na_position="last")

# --- Aggregated (combined) rate ---
# Sum citations across all selected software for a combined rate
combined_citations = sum(
    timeline_data[name].get(ref_year, 0)
    for name in selected if name in timeline_data
)
if combined_citations > 0:
    combined_hours = HOURS_PER_YEAR / combined_citations
    combined_minutes = combined_hours * 60
    combined_seconds = combined_minutes * 60
else:
    combined_hours = None
    combined_minutes = None
    combined_seconds = None

# --- KPI Cards ---
st.subheader(f"Current Citation Rate ({ref_year})")

# Show combined rate first, then top individual software
top_sw = rate_df[rate_df["Hours per Citation"].notna()].head(3)
n_cols = 1 + len(top_sw)  # combined + top individuals
cols = st.columns(n_cols)

# Combined card
if combined_hours is not None:
    if combined_hours < 1:
        combined_display = f"{combined_minutes:.1f} min"
    elif combined_hours < 24:
        combined_display = f"{combined_hours:.1f} hours"
    else:
        combined_display = f"{combined_hours:.0f} hours"
    label = "Combined" if len(selected) > 3 else " + ".join(selected)
    cols[0].metric(
        f"All Selected ({len(selected)})" if len(selected) > 3 else label,
        combined_display,
        delta=f"{combined_citations:,} citations/year",
        delta_color="off",
    )

for i, (_, row) in enumerate(top_sw.iterrows()):
    hours = row["Hours per Citation"]
    if hours < 1:
        display_val = f"{row['Minutes per Citation']:.1f} min"
    elif hours < 24:
        display_val = f"{hours:.1f} hours"
    else:
        display_val = f"{hours:.0f} hours"
    cols[i + 1].metric(
        row["Software"],
        display_val,
        delta=f"{int(row[f'Citations ({ref_year})']):,} citations/year",
        delta_color="off",
    )


# --- Helper for formatting ---
def format_time(hours):
    """Format hours into a human-readable string."""
    if hours is None:
        return "N/A"
    if hours < 1:
        minutes = hours * 60
        if minutes < 1:
            return f"{minutes * 60:.0f} seconds"
        return f"{minutes:.1f} minutes"
    if hours < 24:
        return f"{hours:.1f} hours"
    days = hours / 24
    return f"{days:.1f} days"


# =============================================================================
# Bar Chart: Time to Citation
# =============================================================================
st.subheader("Time Between Citations")

chart_mode = st.radio(
    "Chart type", ["Bar Chart", "Line Chart (Historical)"], horizontal=True
)

if chart_mode == "Bar Chart":
    bar_df = rate_df[rate_df["Hours per Citation"].notna()].copy()

    # Append aggregated "Combined" row
    if combined_hours is not None and len(bar_df) > 1:
        combined_label = "Combined" if len(selected) > 3 else " + ".join(
            bar_df["Software"].tolist()
        )
        combined_row = pd.DataFrame([{
            "Software": combined_label,
            f"Citations ({ref_year})": combined_citations,
            "Hours per Citation": combined_hours,
            "Minutes per Citation": combined_minutes,
            "Seconds per Citation": combined_seconds,
        }])
        bar_df = pd.concat([bar_df, combined_row], ignore_index=True)

    unit = st.radio(
        "Time unit", ["Hours", "Minutes"], horizontal=True, key="bar_unit"
    )
    y_col = "Hours per Citation" if unit == "Hours" else "Minutes per Citation"

    cmap = get_color_map(
        [s for s in bar_df["Software"] if s in SOFTWARE_BY_NAME], cat_palette
    )
    # Give the combined bar a distinct dark gray color
    for s in bar_df["Software"]:
        if s not in cmap:
            cmap[s] = "#555555"

    fig_bar = px.bar(
        bar_df,
        x="Software",
        y=y_col,
        color="Software",
        color_discrete_map=cmap,
        text=bar_df[y_col].apply(
            lambda v: f"{v:.1f}" if v is not None else ""
        ),
    )
    fig_bar.update_traces(textposition="outside")

    # Reference line at 1 hour (or 60 minutes)
    ref_val = 1.0 if unit == "Hours" else 60.0
    fig_bar.add_hline(
        y=ref_val,
        line_dash="dash",
        line_color="red",
        line_width=1.5,
        annotation_text=f"1 hour/citation",
        annotation_position="top right",
        annotation_font_color="red",
    )

    fig_bar.update_layout(
        yaxis_title=f"{unit} per Citation",
        showlegend=False,
        height=ch,
    )
    apply_axis_ranges(fig_bar, ax)
    st.plotly_chart(fig_bar, use_container_width=True)

else:
    # --- Line Chart: Historical time-to-citation ---
    all_years = sorted(all_years_set)
    hist_rows = []
    for name in selected:
        if name not in timeline_data:
            continue
        for year in all_years:
            citations = timeline_data[name].get(year, 0)
            if citations > 0:
                hours = HOURS_PER_YEAR / citations
            else:
                hours = None
            hist_rows.append({
                "Year": year,
                "Software": name,
                "Hours per Citation": hours,
                "Minutes per Citation": hours * 60 if hours else None,
            })

    hist_df = pd.DataFrame(hist_rows)

    unit = st.radio(
        "Time unit", ["Hours", "Minutes"], horizontal=True, key="line_unit"
    )
    y_col = "Hours per Citation" if unit == "Hours" else "Minutes per Citation"

    fig_line = go.Figure()
    for idx, name in enumerate(selected):
        if name not in timeline_data:
            continue
        sw_df = hist_df[
            (hist_df["Software"] == name) & hist_df[y_col].notna()
        ]
        if sw_df.empty:
            continue
        fig_line.add_trace(go.Scatter(
            x=sw_df["Year"],
            y=sw_df[y_col],
            name=name,
            line=dict(color=get_software_color(name, idx, cat_palette)),
            hovertemplate=(
                f"{name}<br>"
                f"Year: %{{x}}<br>"
                f"{unit} per citation: %{{y:.1f}}<extra></extra>"
            ),
        ))

    # Add combined line if more than one software selected
    if len([n for n in selected if n in timeline_data]) > 1:
        combined_label = (
            " + ".join(n for n in selected if n in timeline_data)
            if len(selected) <= 3
            else f"Combined ({len(selected)})"
        )
        combined_x = []
        combined_y = []
        for year in all_years:
            total_cit = sum(
                timeline_data[name].get(year, 0)
                for name in selected if name in timeline_data
            )
            if total_cit > 0:
                hours = HOURS_PER_YEAR / total_cit
                combined_x.append(year)
                combined_y.append(hours if unit == "Hours" else hours * 60)

        if combined_x:
            fig_line.add_trace(go.Scatter(
                x=combined_x,
                y=combined_y,
                name=combined_label,
                line=dict(color="#ff4444", width=3, dash="dot"),
                hovertemplate=(
                    f"{combined_label}<br>"
                    f"Year: %{{x}}<br>"
                    f"{unit} per citation: %{{y:.1f}}<extra></extra>"
                ),
            ))

    # Reference line at 1 hour (or 60 minutes)
    ref_val = 1.0 if unit == "Hours" else 60.0
    fig_line.add_hline(
        y=ref_val,
        line_dash="dash",
        line_color="red",
        line_width=1.5,
        annotation_text="1 hour/citation",
        annotation_position="top right",
        annotation_font_color="red",
    )

    fig_line.update_layout(
        xaxis_title="Year",
        yaxis_title=f"{unit} per Citation",
        hovermode="x unified",
        height=ch,
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1,
        ),
    )
    apply_axis_ranges(fig_line, ax)
    st.plotly_chart(fig_line, use_container_width=True)

# --- Data Table ---
with st.expander("Rate Data"):
    display_rate = rate_df.copy()

    # Append combined row to table
    if combined_hours is not None and len(rate_df) > 1:
        combined_label = "COMBINED" if len(selected) > 3 else " + ".join(selected)
        combined_row = pd.DataFrame([{
            "Software": combined_label,
            f"Citations ({ref_year})": combined_citations,
            "Hours per Citation": combined_hours,
            "Minutes per Citation": combined_minutes,
            "Seconds per Citation": combined_seconds,
        }])
        display_rate = pd.concat([display_rate, combined_row], ignore_index=True)

    display_rate["Time Between Citations"] = display_rate["Hours per Citation"].apply(
        format_time
    )
    show_cols = [
        "Software",
        f"Citations ({ref_year})",
        "Time Between Citations",
        "Hours per Citation",
        "Minutes per Citation",
    ]
    st.dataframe(
        display_rate[show_cols],
        use_container_width=True,
        hide_index=True,
        column_config={
            "Hours per Citation": st.column_config.NumberColumn(format="%.2f"),
            "Minutes per Citation": st.column_config.NumberColumn(format="%.1f"),
        },
    )

# =============================================================================
# Live Countdown Clock
# =============================================================================
st.markdown("---")
st.subheader("Live Citation Countdown")
st.caption(
    "Based on the citation rate, a countdown to when the next citation is "
    "statistically expected. This is an average — actual citations arrive randomly."
)

countdown_options = [
    name for name in selected
    if name in timeline_data and timeline_data[name].get(ref_year, 0) > 0
]

if not countdown_options:
    st.info("No software with citations in the reference year to count down.")
    st.stop()

# Default to NAMD and VMD if available
default_countdown = [
    n for n in ["NAMD", "VMD"] if n in countdown_options
]
if not default_countdown:
    default_countdown = countdown_options[:2]

countdown_selected = st.multiselect(
    "Countdown for",
    countdown_options,
    default=default_countdown,
    key="countdown_sw",
)

if countdown_selected:
    # Build countdown data for JS
    countdown_items = []
    for name in countdown_selected:
        citations = timeline_data[name].get(ref_year, 0)
        seconds = HOURS_PER_YEAR * 3600 / citations if citations > 0 else 0
        color = get_software_color(
            name, countdown_options.index(name), cat_palette
        )
        countdown_items.append({
            "name": name,
            "seconds": seconds,
            "color": color,
        })

    # Add a combined countdown if more than one software selected
    if len(countdown_selected) > 1:
        combined_cit = sum(
            timeline_data[name].get(ref_year, 0)
            for name in countdown_selected
        )
        if combined_cit > 0:
            combined_secs = HOURS_PER_YEAR * 3600 / combined_cit
            combined_name = (
                " + ".join(countdown_selected)
                if len(countdown_selected) <= 3
                else f"Combined ({len(countdown_selected)})"
            )
            countdown_items.append({
                "name": combined_name,
                "seconds": combined_secs,
                "color": "#ff4444",
            })

    # Build the HTML/JS countdown component
    cards_html = ""
    for item in countdown_items:
        cards_html += f"""
        <div class="countdown-card" style="border-left: 5px solid {item['color']};">
            <div class="sw-name" style="color: {item['color']};">{item['name']}</div>
            <div class="timer" id="timer-{item['name'].replace(' ', '-')}">--:--:--</div>
            <div class="label">until next citation</div>
            <div class="rate" id="rate-{item['name'].replace(' ', '-')}"></div>
        </div>
        """

    js_items = ", ".join(
        f'{{name: "{item["name"]}", totalSeconds: {item["seconds"]:.3f}, '
        f'id: "timer-{item["name"].replace(" ", "-")}", '
        f'rateId: "rate-{item["name"].replace(" ", "-")}"}}'
        for item in countdown_items
    )

    html_code = f"""
    <style>
        @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;700&display=swap');

        .countdown-container {{
            display: flex;
            gap: 24px;
            justify-content: center;
            flex-wrap: wrap;
            padding: 20px 0;
            font-family: 'JetBrains Mono', monospace;
        }}
        .countdown-card {{
            background: #0e1117;
            border-radius: 12px;
            padding: 28px 36px;
            min-width: 260px;
            text-align: center;
            box-shadow: 0 4px 20px rgba(0,0,0,0.3);
        }}
        .sw-name {{
            font-size: 1.3em;
            font-weight: 700;
            margin-bottom: 12px;
            letter-spacing: 1px;
        }}
        .timer {{
            font-size: 2.8em;
            font-weight: 700;
            color: #fafafa;
            letter-spacing: 2px;
            margin-bottom: 8px;
            font-variant-numeric: tabular-nums;
        }}
        .label {{
            font-size: 0.85em;
            color: #888;
            margin-bottom: 10px;
        }}
        .rate {{
            font-size: 0.8em;
            color: #666;
        }}
        .flash {{
            animation: flash-animation 0.6s ease;
        }}
        @keyframes flash-animation {{
            0% {{ background: rgba(255,255,255,0.15); }}
            100% {{ background: transparent; }}
        }}

        /* Light theme support */
        @media (prefers-color-scheme: light) {{
            .countdown-card {{
                background: #f8f9fa;
                box-shadow: 0 4px 20px rgba(0,0,0,0.08);
            }}
            .timer {{
                color: #1a1a1a;
            }}
        }}
    </style>

    <div class="countdown-container">
        {cards_html}
    </div>

    <script>
        const items = [{js_items}];

        // Initialize each countdown with a random starting point
        items.forEach(item => {{
            item.remaining = Math.random() * item.totalSeconds;
        }});

        function formatTime(seconds) {{
            if (seconds >= 86400) {{
                const d = Math.floor(seconds / 86400);
                const h = Math.floor((seconds % 86400) / 3600);
                const m = Math.floor((seconds % 3600) / 60);
                const s = Math.floor(seconds % 60);
                return d + "d " + String(h).padStart(2, '0') + ":"
                     + String(m).padStart(2, '0') + ":"
                     + String(s).padStart(2, '0');
            }}
            const h = Math.floor(seconds / 3600);
            const m = Math.floor((seconds % 3600) / 60);
            const s = Math.floor(seconds % 60);
            const ms = Math.floor((seconds % 1) * 100);
            if (h > 0) {{
                return String(h).padStart(2, '0') + ":"
                     + String(m).padStart(2, '0') + ":"
                     + String(s).padStart(2, '0');
            }}
            return String(m).padStart(2, '0') + ":"
                 + String(s).padStart(2, '0') + "."
                 + String(ms).padStart(2, '0');
        }}

        function formatRate(totalSeconds) {{
            if (totalSeconds < 60) {{
                return "~1 citation every " + totalSeconds.toFixed(0) + " seconds";
            }} else if (totalSeconds < 3600) {{
                return "~1 citation every " + (totalSeconds / 60).toFixed(1) + " minutes";
            }} else if (totalSeconds < 86400) {{
                return "~1 citation every " + (totalSeconds / 3600).toFixed(1) + " hours";
            }} else {{
                return "~1 citation every " + (totalSeconds / 86400).toFixed(1) + " days";
            }}
        }}

        // Set rate labels
        items.forEach(item => {{
            document.getElementById(item.rateId).textContent = formatRate(item.totalSeconds);
        }});

        // Update every 50ms for smooth countdown
        const interval = 50;
        setInterval(() => {{
            items.forEach(item => {{
                item.remaining -= interval / 1000;
                if (item.remaining <= 0) {{
                    // "Citation received!" flash effect
                    item.remaining = item.totalSeconds;
                    const card = document.getElementById(item.id).closest('.countdown-card');
                    card.classList.remove('flash');
                    void card.offsetWidth;  // reflow
                    card.classList.add('flash');
                }}
                document.getElementById(item.id).textContent = formatTime(item.remaining);
            }});
        }}, interval);
    </script>
    """

    # Calculate component height based on number of items
    n_items = len(countdown_items)
    # Single row: ~220px, wraps to multiple rows for many items
    component_height = 220 if n_items <= 3 else 440

    components.html(html_code, height=component_height)

    st.caption(
        f"Rate based on {ref_year} citation data. The countdown starts at a random "
        "point in the interval and resets when it reaches zero (flash effect). "
        "Actual citations arrive stochastically, not at uniform intervals."
    )
