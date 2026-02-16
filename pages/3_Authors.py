"""Authors — top citing authors and overlap analysis."""

import streamlit as st
import pandas as pd
import plotly.express as px

from config import ALL_SOFTWARE, SOFTWARE_BY_NAME
from data_access import get_db, get_aggregation_data
from chart_utils import chart_height_control, color_palette_controls, get_software_color, axis_range_controls, apply_axis_ranges, CATEGORICAL_PALETTES, time_range_controls, impact_filter_controls, author_filter_controls

st.set_page_config(page_title="Authors", page_icon="👤", layout="wide")
st.title("Citing Authors")


db = get_db()

available = [sw.name for sw in ALL_SOFTWARE]
time_range = time_range_controls(key_prefix="authors")
impact = impact_filter_controls(key_prefix="authors")
author_filt = author_filter_controls(key_prefix="authors")
ch = chart_height_control(default=600)
cat_palette, seq_palette = color_palette_controls()
ax = axis_range_controls(key_prefix="authors", x_label="Citing Works", y_label="Author")
tab1, tab2 = st.tabs(["Top Authors", "Author Overlap"])

# --- Tab 1: Top Authors ---
with tab1:
    selected = st.selectbox("Software", available, key="author_sw")

    data = get_aggregation_data(selected, "authorships.author.id", time_range, impact, author_filter=author_filt)
    if time_range.enabled:
        st.caption(f"Filtered: {time_range.label}")
    if impact.enabled:
        st.caption(f"Impact filter: {impact.label}")
    if author_filt.enabled:
        st.caption(f"Author filter: {author_filt.label}")
    if not data:
        st.warning(f"No author data for {selected}. Run `python cli.py refresh` first.")
    else:
        df = pd.DataFrame(data)
        df = df[df["key"].notna() & (df["key"] != "unknown")].copy()
        df = df.sort_values("count", ascending=False).head(50)
        df = df.rename(columns={"key_display_name": "Author", "count": "Citing Works"})

        # Enrich with author metadata (h-index, etc.) from the authors table
        if db.has_author_data():
            df["_aid"] = df["key"].str.replace("https://openalex.org/", "", regex=False)
            aid_list = df["_aid"].tolist()
            if aid_list:
                placeholders = ", ".join(["?"] * len(aid_list))
                meta = db.conn.execute(
                    f"SELECT author_id, h_index, i10_index, works_count, cited_by_count "
                    f"FROM authors WHERE author_id IN ({placeholders})",
                    aid_list,
                ).fetchdf()
                if not meta.empty:
                    df = df.merge(meta, left_on="_aid", right_on="author_id", how="left")
                    df = df.rename(columns={
                        "h_index": "H-Index",
                        "i10_index": "i10-Index",
                        "works_count": "Total Works",
                        "cited_by_count": "Total Citations",
                    })
            df = df.drop(columns=["_aid", "author_id"], errors="ignore")

        st.subheader(f"Top 50 Citing Authors — {selected}")

        fig = px.bar(
            df.head(30), x="Citing Works", y="Author",
            orientation="h",
            color="Author",
            color_discrete_sequence=CATEGORICAL_PALETTES.get(cat_palette) or px.colors.qualitative.Plotly,
        )
        fig.update_layout(showlegend=False)
        fig.update_layout(height=ch, yaxis=dict(autorange="reversed"))
        apply_axis_ranges(fig, ax)
        st.plotly_chart(fig, use_container_width=True)

        table_cols = ["Author", "Citing Works"]
        for col in ["H-Index", "i10-Index", "Total Works", "Total Citations"]:
            if col in df.columns:
                table_cols.append(col)
        st.dataframe(
            df[table_cols].reset_index(drop=True),
            use_container_width=True,
            hide_index=True,
        )

# --- Tab 2: Author Overlap ---
with tab2:
    st.subheader("Author Overlap Analysis")
    st.markdown("Find authors who cite multiple software packages.")

    selected_compare = st.multiselect(
        "Select software to compare (up to 4)", available,
        default=available[:min(2, len(available))], max_selections=4,
        key="overlap_select",
    )

    if len(selected_compare) < 2:
        st.info("Select at least 2 software packages.")
    else:
        # Load author data for each selected software
        all_author_maps = {}  # name -> {author_id: display_name}
        all_count_maps = {}   # name -> {author_id: count}
        missing = []

        if time_range.enabled:
            st.caption(f"Filtered: {time_range.label}")
        if impact.enabled:
            st.caption(f"Impact filter: {impact.label}")
        if author_filt.enabled:
            st.caption(f"Author filter: {author_filt.label}")
        for name in selected_compare:
            data = get_aggregation_data(name, "authorships.author.id", time_range, impact, author_filter=author_filt)
            if not data:
                missing.append(name)
                continue
            all_author_maps[name] = {g["key"]: g["key_display_name"] for g in data if g["key"] and g["key"] != "unknown"}
            all_count_maps[name] = {g["key"]: g["count"] for g in data if g["key"]}

        if missing:
            st.warning(f"Missing author data for {', '.join(missing)}. Run `python cli.py refresh` first.")

        sw_names = list(all_author_maps.keys())
        if len(sw_names) < 2:
            st.stop()

        # Find authors appearing in 2+ selected software
        from collections import Counter
        author_presence = Counter()
        for name in sw_names:
            for aid in all_author_maps[name]:
                author_presence[aid] += 1

        overlap_ids = {aid for aid, cnt in author_presence.items() if cnt >= 2}

        if overlap_ids:
            overlap_data = []
            for aid in overlap_ids:
                # Get display name from first software that has it
                display_name = "Unknown"
                for name in sw_names:
                    if aid in all_author_maps[name]:
                        display_name = all_author_maps[name][aid]
                        break
                row = {"Author": display_name, "_aid": aid.replace("https://openalex.org/", "")}
                for name in sw_names:
                    row[f"{name} Citations"] = all_count_maps[name].get(aid, 0)
                overlap_data.append(row)

            overlap_df = pd.DataFrame(overlap_data)
            cite_cols = [f"{n} Citations" for n in sw_names]
            overlap_df["Total"] = overlap_df[cite_cols].sum(axis=1)
            overlap_df = overlap_df.sort_values("Total", ascending=False)

            # Enrich with author metadata
            if db.has_author_data():
                aid_list = overlap_df["_aid"].tolist()
                if aid_list:
                    placeholders = ", ".join(["?"] * len(aid_list))
                    meta = db.conn.execute(
                        f"SELECT author_id, h_index, i10_index "
                        f"FROM authors WHERE author_id IN ({placeholders})",
                        aid_list,
                    ).fetchdf()
                    if not meta.empty:
                        overlap_df = overlap_df.merge(meta, left_on="_aid", right_on="author_id", how="left")
                        overlap_df = overlap_df.rename(columns={"h_index": "H-Index", "i10_index": "i10-Index"})
                        overlap_df = overlap_df.drop(columns=["author_id"], errors="ignore")

            st.metric("Authors Citing 2+ Selected Packages", len(overlap_ids))

            # Per-software metrics
            metric_cols = st.columns(len(sw_names))
            for i, name in enumerate(sw_names):
                unique = len(all_author_maps[name]) - len({aid for aid in overlap_ids if aid in all_author_maps[name]})
                metric_cols[i].metric(f"Unique to {name}", unique)

            display_cols = ["Author"] + cite_cols
            for col in ["H-Index", "i10-Index"]:
                if col in overlap_df.columns:
                    display_cols.append(col)
            st.dataframe(
                overlap_df[display_cols].head(50),
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("No overlapping authors found in the aggregated data.")
