"""Shared chart utilities for consistent sizing and color palettes."""

import calendar
from dataclasses import dataclass

import streamlit as st
import plotly.express as px

DEFAULT_CHART_HEIGHT = 500
MIN_CHART_HEIGHT = 300
MAX_CHART_HEIGHT = 1200
STEP = 50

# Categorical palettes (for per-software colors in lines/bars)
CATEGORICAL_PALETTES = {
    "Default (config.py)": None,  # use Software.color from config
    "Plotly": px.colors.qualitative.Plotly,
    "D3": px.colors.qualitative.D3,
    "Set1": px.colors.qualitative.Set1,
    "Set2": px.colors.qualitative.Set2,
    "Bold": px.colors.qualitative.Bold,
    "Vivid": px.colors.qualitative.Vivid,
    "Pastel": px.colors.qualitative.Pastel,
    "Dark2": px.colors.qualitative.Dark2,
    "Tab10": px.colors.qualitative.T10,
}

# Sequential palettes (for heatmaps, choropleths, treemaps)
SEQUENTIAL_PALETTES = [
    "Blues", "Greens", "Reds", "Purples", "Oranges",
    "Viridis", "Plasma", "Inferno", "Magma", "Cividis",
    "Turbo", "Hot", "YlGnBu", "YlOrRd", "RdBu",
    "Teal", "Sunset", "Sunsetdark",
]


def chart_height_control(default: int = DEFAULT_CHART_HEIGHT) -> int:
    """Add a chart height slider to the sidebar. Returns the selected height."""
    st.sidebar.markdown("---")
    st.sidebar.markdown("**Chart Settings**")
    h = st.sidebar.slider(
        "Chart height (px)",
        min_value=MIN_CHART_HEIGHT,
        max_value=MAX_CHART_HEIGHT,
        value=st.session_state.get("chart_height", default),
        step=STEP,
        key="chart_height",
    )
    return h


def color_palette_controls() -> tuple[str | None, str]:
    """Add categorical and sequential palette selectors to the sidebar.

    Returns:
        (categorical_palette_name, sequential_palette_name)
    """
    cat = st.sidebar.selectbox(
        "Categorical palette",
        list(CATEGORICAL_PALETTES.keys()),
        index=0,
        key="cat_palette",
    )
    seq = st.sidebar.selectbox(
        "Sequential palette",
        SEQUENTIAL_PALETTES,
        index=0,
        key="seq_palette",
    )
    return cat, seq


def get_software_color(sw_name: str, index: int, cat_palette_name: str) -> str:
    """Get the color for a software package based on the chosen palette.

    Args:
        sw_name: Software name (used to look up config default).
        index: Position index in the current software list.
        cat_palette_name: Name of the chosen categorical palette.
    """
    from config import SOFTWARE_BY_NAME

    palette = CATEGORICAL_PALETTES.get(cat_palette_name)
    if palette is None:
        # Use the default color from config.py
        sw = SOFTWARE_BY_NAME.get(sw_name)
        return sw.color if sw else "#333333"
    return palette[index % len(palette)]


def get_color_map(sw_names: list[str], cat_palette_name: str) -> dict[str, str]:
    """Build a {software_name: color} mapping for a list of software."""
    return {
        name: get_software_color(name, i, cat_palette_name)
        for i, name in enumerate(sw_names)
    }


def axis_range_controls(
    key_prefix: str = "main",
    x_label: str = "X axis",
    y_label: str = "Y axis",
) -> dict:
    """Add axis min/max controls to the sidebar inside an expander.

    Args:
        key_prefix: Unique prefix for widget keys (use a different value per page).
        x_label: Display label for the X axis.
        y_label: Display label for the Y axis.

    Returns:
        Dict with keys 'x_min', 'x_max', 'y_min', 'y_max'.
        Values are None when the user leaves a field empty (auto range).
    """
    with st.sidebar.expander("Axis Ranges"):
        col_l, col_r = st.columns(2)
        x_min = col_l.number_input(
            f"{x_label} min", value=None, step=1,
            key=f"{key_prefix}_xmin", format="%g",
        )
        x_max = col_r.number_input(
            f"{x_label} max", value=None, step=1,
            key=f"{key_prefix}_xmax", format="%g",
        )
        y_min = col_l.number_input(
            f"{y_label} min", value=None, step=1,
            key=f"{key_prefix}_ymin", format="%g",
        )
        y_max = col_r.number_input(
            f"{y_label} max", value=None, step=1,
            key=f"{key_prefix}_ymax", format="%g",
        )
    return {"x_min": x_min, "x_max": x_max, "y_min": y_min, "y_max": y_max}


def apply_axis_ranges(fig, ranges: dict):
    """Apply axis range overrides from axis_range_controls() to a Plotly figure.

    Only sets ranges where the user provided a value (non-None).
    """
    x_range = [ranges.get("x_min"), ranges.get("x_max")]
    y_range = [ranges.get("y_min"), ranges.get("y_max")]

    # Only apply if at least one bound is set
    if any(v is not None for v in x_range):
        fig.update_xaxes(range=x_range)
    if any(v is not None for v in y_range):
        fig.update_yaxes(range=y_range)


# =========================================================================
# Impact Factor Filtering
# =========================================================================

@dataclass
class ImpactFilter:
    """Represents an optional journal impact filter for citation queries."""

    enabled: bool = False
    metric: str = "two_yr_mean_citedness"  # or "impact_factor"
    min_value: float = 0.0

    @property
    def label(self) -> str:
        metric_labels = {
            "two_yr_mean_citedness": "OpenAlex 2yr Mean Citedness",
            "impact_factor": "JCR Impact Factor",
            "h_index": "H-Index",
        }
        name = metric_labels.get(self.metric, self.metric)
        return f"{name} >= {self.min_value:.1f}"


def impact_filter_controls(key_prefix: str = "if") -> ImpactFilter:
    """Add a journal impact filter expander to the sidebar.

    Args:
        key_prefix: Unique prefix for widget keys (one per page).

    Returns:
        An ImpactFilter instance reflecting the user's choices.
    """
    from database import Database

    with st.sidebar.expander("Journal Impact Filter"):
        enabled = st.checkbox(
            "Filter by journal impact",
            value=False,
            key=f"{key_prefix}_if_enabled",
        )
        if not enabled:
            return ImpactFilter(enabled=False)

        # Check if JIF data is available
        try:
            from data_access import get_db as _get_db
            has_jif = _get_db().has_jif_data()
        except Exception:
            has_jif = False

        metric_options = ["two_yr_mean_citedness", "h_index"]
        if has_jif:
            metric_options.append("impact_factor")

        metric_display = {
            "two_yr_mean_citedness": "OpenAlex 2yr Mean Citedness",
            "h_index": "H-Index",
            "impact_factor": "JCR Impact Factor",
        }

        metric = st.selectbox(
            "Metric",
            metric_options,
            format_func=lambda m: metric_display[m],
            key=f"{key_prefix}_if_metric",
        )

        min_value = st.number_input(
            "Minimum value",
            min_value=0.0,
            max_value=500.0,
            value=5.0,
            step=0.5,
            key=f"{key_prefix}_if_min",
        )

        filt = ImpactFilter(enabled=True, metric=metric, min_value=min_value)
        st.caption(f"Filter: **{filt.label}**")
        return filt


# =========================================================================
# Time-Range Filtering
# =========================================================================

MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass
class TimeRange:
    """Represents an optional time-range filter for citation queries."""

    enabled: bool = False
    start_year: int = 1990
    end_year: int = 2025
    start_month: int = 1   # 1-12
    end_month: int = 12    # 1-12

    @property
    def from_date(self) -> str | None:
        """OpenAlex-format start date (e.g. '2020-01-01'), or None if disabled."""
        if not self.enabled:
            return None
        return f"{self.start_year}-{self.start_month:02d}-01"

    @property
    def to_date(self) -> str | None:
        """OpenAlex-format end date (e.g. '2023-03-31'), or None if disabled."""
        if not self.enabled:
            return None
        last_day = calendar.monthrange(self.end_year, self.end_month)[1]
        return f"{self.end_year}-{self.end_month:02d}-{last_day:02d}"

    @property
    def label(self) -> str:
        """Human-readable label, e.g. 'Jan 2020 – Mar 2023'."""
        if not self.enabled:
            return "All time"
        start = f"{MONTH_NAMES[self.start_month - 1]} {self.start_year}"
        end = f"{MONTH_NAMES[self.end_month - 1]} {self.end_year}"
        return f"{start} – {end}"

    @property
    def year_only(self) -> bool:
        """True when the filter covers full years (Jan–Dec)."""
        return self.start_month == 1 and self.end_month == 12


def time_range_controls(
    key_prefix: str = "tr",
    allow_monthly: bool = True,
    min_year: int = 1990,
) -> TimeRange:
    """Add a time-range filter expander to the sidebar.

    Args:
        key_prefix: Unique prefix for widget keys (one per page).
        allow_monthly: Show month selectors for sub-year precision.
        min_year: Earliest year available on the slider.

    Returns:
        A TimeRange instance reflecting the user's choices.
    """
    import datetime

    max_year = datetime.date.today().year

    with st.sidebar.expander("Time Range Filter"):
        enabled = st.checkbox(
            "Filter by time range",
            value=False,
            key=f"{key_prefix}_tr_enabled",
        )
        if not enabled:
            return TimeRange(enabled=False, start_year=min_year, end_year=max_year)

        year_range = st.slider(
            "Year range",
            min_value=min_year,
            max_value=max_year,
            value=(min_year, max_year),
            key=f"{key_prefix}_tr_years",
        )

        start_month = 1
        end_month = 12
        if allow_monthly:
            col_l, col_r = st.columns(2)
            start_month = col_l.selectbox(
                "Start month",
                range(1, 13),
                format_func=lambda m: MONTH_NAMES[m - 1],
                index=0,
                key=f"{key_prefix}_tr_sm",
            )
            end_month = col_r.selectbox(
                "End month",
                range(1, 13),
                format_func=lambda m: MONTH_NAMES[m - 1],
                index=11,
                key=f"{key_prefix}_tr_em",
            )

        tr = TimeRange(
            enabled=True,
            start_year=year_range[0],
            end_year=year_range[1],
            start_month=start_month,
            end_month=end_month,
        )
        st.caption(f"Range: **{tr.label}**")
        return tr


# =========================================================================
# Author Filtering
# =========================================================================

@dataclass
class AuthorFilter:
    """Represents an optional author metric filter for the Authors page."""

    enabled: bool = False
    metric: str = "h_index"  # or "i10_index", "two_yr_mean_citedness"
    min_value: float = 0.0

    @property
    def label(self) -> str:
        metric_labels = {
            "h_index": "H-Index",
            "i10_index": "i10-Index",
            "two_yr_mean_citedness": "2yr Mean Citedness",
        }
        name = metric_labels.get(self.metric, self.metric)
        return f"{name} >= {self.min_value:.1f}"


def author_filter_controls(key_prefix: str = "af") -> AuthorFilter:
    """Add an author metric filter expander to the sidebar.

    Args:
        key_prefix: Unique prefix for widget keys.

    Returns:
        An AuthorFilter instance reflecting the user's choices.
    """
    with st.sidebar.expander("Author Filter"):
        enabled = st.checkbox(
            "Filter by author metrics",
            value=False,
            key=f"{key_prefix}_af_enabled",
        )
        if not enabled:
            return AuthorFilter(enabled=False)

        # Check if author data is available
        try:
            from data_access import get_db as _get_db
            has_authors = _get_db().has_author_data()
        except Exception:
            has_authors = False

        if not has_authors:
            st.warning("No author metadata. Run `python cli.py refresh` first.")
            return AuthorFilter(enabled=False)

        metric_options = ["h_index", "i10_index", "two_yr_mean_citedness"]
        metric_display = {
            "h_index": "H-Index",
            "i10_index": "i10-Index",
            "two_yr_mean_citedness": "2yr Mean Citedness",
        }

        metric = st.selectbox(
            "Metric",
            metric_options,
            format_func=lambda m: metric_display[m],
            key=f"{key_prefix}_af_metric",
        )

        min_value = st.number_input(
            "Minimum value",
            min_value=0.0,
            max_value=1000.0,
            value=10.0,
            step=1.0,
            key=f"{key_prefix}_af_min",
        )

        filt = AuthorFilter(enabled=True, metric=metric, min_value=min_value)
        st.caption(f"Filter: **{filt.label}**")
        return filt
