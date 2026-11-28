"""Public-only: render every chart's evidence table up front.

The shared panel (``src.ui._chart_evidence_panel``) builds its table only after a server
round trip when the visitor opens it. The public results page loads all evidence with the
charts instead, so opening a table is instant. The researcher workspace keeps the shared
lazy panel because this replacement is installed only by the public app's process.
"""
import pandas as pd
import streamlit as st

from src import ui


@st.fragment
def _evidence_panel(fig, title, key, evidence_frame=None, evidence_note=None):
    with ui._icon_expander("View chart evidence", key=f"chart_evidence_{key}", icon=":material/table_view:"):
        frame = evidence_frame.copy() if evidence_frame is not None else ui.chart_table(fig)
        if evidence_frame is None and any(trace.type == "pie" for trace in fig.data):
            frame = frame.rename(columns={"Value": "Count"})
        if frame.empty:
            st.caption("No evidence rows are available for this chart.")
            return
        if evidence_note:
            st.caption(evidence_note)
        elif isinstance(fig.layout.meta, dict) and fig.layout.meta.get("fow_title_timeline"):
            frame = frame.rename(columns={"Series": "Job title"})
            st.caption("All months for the selected job titles. Playback changes the visible period on the graph.")
        else:
            st.caption("Exact values for the categories and filters shown in this chart. Percentage columns use the chart's denominator.")
        shares = {column: f"{column} (%)" for column in frame if "share" in column.casefold()}
        frame = frame.rename(columns=shares)
        text = [column for column in frame if not pd.api.types.is_numeric_dtype(frame[column])]
        frame = frame[text + [column for column in frame if column not in text]]
        st.caption(f"{len(frame):,} evidence rows · {title}")
        st.html('<p class="fow-chart-evidence-mobile-hint">Swipe the table sideways to see all columns.</p>')
        columns = {column: st.column_config.TextColumn(width="medium") for column in text}
        columns.update({column: st.column_config.NumberColumn(width="small") for column in frame if column not in text})
        columns.update({column: st.column_config.NumberColumn(format="%.1f%%", width="small") for column in shares.values()})
        ui.display(frame, key=f"chart_evidence_page_{key}", column_config=columns)
        st.download_button("Download evidence (CSV)", data=lambda: ui.export_csv(frame),
                           file_name=f"{ui.chart_filename(title)}-evidence.csv", mime="text/csv",
                           key=f"chart_evidence_csv_{key}", icon=":material/download:", on_click="ignore")


def install():
    ui._chart_evidence_panel = _evidence_panel
