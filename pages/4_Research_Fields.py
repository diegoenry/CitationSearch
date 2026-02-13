"""Research Fields — topics, domains, subfields distribution."""

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from config import ALL_SOFTWARE, MD_ENGINES, VIZ_TOOLS, SOFTWARE_BY_NAME
from data_access import get_db, get_aggregation_data
from chart_utils import chart_height_control, color_palette_controls, get_software_color, get_color_map, axis_range_controls, apply_axis_ranges, CATEGORICAL_PALETTES, time_range_controls, impact_filter_controls

st.set_page_config(page_title="Research Fields", page_icon="🔬", layout="wide")
st.title("Research Fields & Topics")


db = get_db()

available = [sw.name for sw in ALL_SOFTWARE]
time_range = time_range_controls(key_prefix="fields")
impact = impact_filter_controls(key_prefix="fields")
ch = chart_height_control()
cat_palette, seq_palette = color_palette_controls()
ax = axis_range_controls(key_prefix="fields", x_label="Citations", y_label="Topic")
tab1, tab2 = st.tabs(["Single Software", "Field Comparison"])

# --- Tab 1: Single Software ---
with tab1:
    selected = st.selectbox("Software", available, key="field_sw")

    data = get_aggregation_data(selected, "primary_topic.id", time_range, impact)
    if time_range.enabled:
        st.caption(f"Filtered: {time_range.label}")
    if impact.enabled:
        st.caption(f"Impact filter: {impact.label}")
    if not data:
        st.warning(f"No topic data for {selected}. Run `python cli.py refresh` first.")
    else:
        df = pd.DataFrame(data)
        df = df[df["key"].notna() & (df["key"] != "unknown")].copy()
        df = df.sort_values("count", ascending=False)
        df = df.rename(columns={"key_display_name": "Topic", "count": "Citations"})

        # Top topics bar chart
        st.subheader(f"Top 20 Research Topics — {selected}")
        top20 = df.head(20)

        fig = px.bar(
            top20, x="Citations", y="Topic",
            orientation="h",
            color="Topic",
            color_discrete_sequence=CATEGORICAL_PALETTES.get(cat_palette) or px.colors.qualitative.Plotly,
        )
        fig.update_layout(showlegend=False)
        fig.update_layout(height=ch, yaxis=dict(autorange="reversed"))
        apply_axis_ranges(fig, ax)
        st.plotly_chart(fig, use_container_width=True)

        # Treemap of all topics
        st.subheader("Topic Distribution (Treemap)")
        treemap_df = df.head(50).copy()
        treemap_df["parent"] = "All Topics"
        treemap_df["label"] = treemap_df["Topic"] + "<br>" + treemap_df["Citations"].apply(lambda x: f"{x:,}")

        fig2 = px.treemap(
            treemap_df, path=["parent", "Topic"], values="Citations",
            color="Citations", color_continuous_scale=seq_palette,
            custom_data=["Citations"],
        )
        fig2.update_traces(
            textinfo="label+value",
            texttemplate="%{label}<br>%{value:,}",
            hovertemplate="%{label}<br>Citations: %{value:,}<extra></extra>",
        )
        fig2.update_layout(height=ch)
        st.plotly_chart(fig2, use_container_width=True)

        with st.expander("All Topics"):
            st.dataframe(df[["Topic", "Citations"]], use_container_width=True, hide_index=True)

# --- Tab 2: Field Comparison ---
with tab2:
    st.subheader("Topic Distribution Comparison")

    group = st.radio("Group", ["MD Engines", "Visualization Tools", "Custom"], key="field_group", horizontal=True)
    if group == "MD Engines":
        compare_sw = [sw.name for sw in MD_ENGINES]
    elif group == "Visualization Tools":
        compare_sw = [sw.name for sw in VIZ_TOOLS]
    else:
        compare_sw = st.multiselect("Select Software", available, default=available[:3])

    if not compare_sw:
        st.info("Select at least one software package.")
    else:
        if time_range.enabled:
            st.caption(f"Filtered: {time_range.label}")
        if impact.enabled:
            st.caption(f"Impact filter: {impact.label}")
        # Collect top topics across all selected
        all_topics = {}
        for name in compare_sw:
            data = get_aggregation_data(name, "primary_topic.id", time_range, impact)
            if data:
                for g in data:
                    if g["key"] and g["key"] != "unknown":
                        topic_name = g["key_display_name"]
                        if topic_name not in all_topics:
                            all_topics[topic_name] = {}
                        all_topics[topic_name][name] = g["count"]

        if all_topics:
            # Build comparison DataFrame
            comp_df = pd.DataFrame(all_topics).T.fillna(0)
            comp_df["Total"] = comp_df.sum(axis=1)
            comp_df = comp_df.sort_values("Total", ascending=False).head(15)
            comp_df = comp_df.drop(columns=["Total"])

            cmap = get_color_map(compare_sw, cat_palette)
            fig = go.Figure()
            for name in compare_sw:
                if name in comp_df.columns:
                    fig.add_trace(go.Bar(
                        y=comp_df.index, x=comp_df[name],
                        name=name, orientation="h",
                        marker_color=cmap[name],
                    ))

            fig.update_layout(
                barmode="group",
                height=ch,
                yaxis=dict(autorange="reversed"),
                xaxis_title="Citations",
            )
            apply_axis_ranges(fig, ax)
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.warning("No topic data available for selected software.")
