"""Generate a source-linked, taluka-wise PMAY operational follow-up PDF.

The report uses the same application-level operational resolver as the dashboard.
It intentionally omits a grand-total row because status dimensions overlap and
source aggregate abstracts may not reconcile to the current unique-app register.
"""
from __future__ import annotations

from datetime import datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether,
)

from operational_drilldown import build_taluka_operational_data


def _count(value: object) -> str:
    try:
        return f"{int(value or 0):,}"
    except (TypeError, ValueError):
        return "0"


def build_taluka_operational_pdf(db_path: str | Path) -> bytes:
    """Build an A4 landscape PDF of taluka operational counts, without totals."""
    data = build_taluka_operational_data(db_path)
    summary = data.get("summary", pd.DataFrame()).copy()
    if summary.empty:
        summary = pd.DataFrame(columns=[
            "Taluka", "Verified Applications", "Taluka Mapping Pending", "Village Mapping Pending",
            "DPR Inclusion Pending", "Location Mapped", "Geo-tag Pending", "Payment Pending", "NOC Pending",
        ])

    columns = [
        ("Taluka", "Taluka"),
        ("Verified Applications", "Verified"),
        ("Taluka Mapping Pending", "Taluka\nPending"),
        ("Village Mapping Pending", "Village\nPending"),
        ("DPR Inclusion Pending", "DPR\nPending"),
        ("Location Mapped", "Location\nMapped"),
        ("Geo-tag Pending", "Geo-tag\nPending"),
        ("Payment Pending", "Payment\nPending"),
        ("NOC Pending", "NOC\nPending"),
    ]

    # Keep official talukas first and review buckets after them. No grand-total row.
    official_order = ["MOUDA", "HINGNA", "NAGPUR RURAL", "KAMPTEE", "SAONER", "KALMESHWAR", "UMRED", "KUHI", "PARSEONI"]
    sort_rank = {name: i for i, name in enumerate(official_order)}
    if not summary.empty:
        summary["_rank"] = summary["Taluka"].map(sort_rank).fillna(99)
        summary = summary.sort_values(["_rank", "Taluka"], kind="stable").drop(columns="_rank")

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "PMAYTitle", parent=styles["Title"], fontName="Helvetica-Bold",
        fontSize=17, leading=20, textColor=colors.HexColor("#102B46"),
        alignment=TA_LEFT, spaceAfter=3,
    )
    subtitle_style = ParagraphStyle(
        "PMAYSubtitle", parent=styles["Normal"], fontName="Helvetica",
        fontSize=8.2, leading=11, textColor=colors.HexColor("#526273"),
        spaceAfter=5,
    )
    note_style = ParagraphStyle(
        "PMAYNote", parent=styles["Normal"], fontName="Helvetica",
        fontSize=7.2, leading=9.4, textColor=colors.HexColor("#475569"),
        spaceAfter=2,
    )
    header_style = ParagraphStyle(
        "PMAYTableHeader", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=7.2, leading=8, textColor=colors.white, alignment=TA_CENTER,
    )
    taluka_style = ParagraphStyle(
        "PMAYTaluka", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=7.2, leading=8.2, textColor=colors.HexColor("#102B46"),
    )
    body_style = ParagraphStyle(
        "PMAYBody", parent=styles["Normal"], fontName="Helvetica",
        fontSize=7.3, leading=8.4, textColor=colors.HexColor("#1E293B"), alignment=TA_CENTER,
    )

    buff = BytesIO()
    doc = SimpleDocTemplate(
        buff, pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm,
        topMargin=10 * mm, bottomMargin=10 * mm,
        title="PMAY NMRDA Taluka Operational Follow-up Report",
        author="NMRDA Nagpur – PMAY 2.0 Dashboard",
        subject="Taluka-wise application mapping, Geo-tagging, payment and NOC pending status",
    )
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    verified_total = int(pd.to_numeric(summary.get("Verified Applications", pd.Series(dtype=int)), errors="coerce").fillna(0).sum())
    mapped_total = int(pd.to_numeric(summary.get("Location Mapped", pd.Series(dtype=int)), errors="coerce").fillna(0).sum())
    not_mapped = summary.loc[summary["Taluka"].eq("Not Mapped")] if "Taluka" in summary else pd.DataFrame()
    not_mapped_count = int(not_mapped["Verified Applications"].iloc[0]) if not_mapped.empty is False else 0
    review_rows = summary.loc[summary["Taluka"].astype(str).str.upper().eq("MULTIPLE / REVIEW")] if "Taluka" in summary else pd.DataFrame()
    location_conflicts = int(review_rows["Verified Applications"].iloc[0]) if not review_rows.empty else 0

    table_data = [[Paragraph(label.replace("\n", "<br/>"), header_style) for _key, label in columns]]
    for _, row in summary.iterrows():
        line = []
        for key, _label in columns:
            value = row.get(key, 0 if key != "Taluka" else "")
            if key == "Taluka":
                line.append(Paragraph(str(value), taluka_style))
            else:
                line.append(Paragraph(_count(value), body_style))
        table_data.append(line)

    widths = [86 * mm, 22 * mm, 24 * mm, 24 * mm, 22 * mm, 24 * mm, 24 * mm, 24 * mm, 22 * mm]
    table = Table(table_data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#174768")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 1), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor("#F59E0B")),
        ("GRID", (0, 1), (-1, -1), 0.35, colors.HexColor("#D7E1EA")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F7FA")]),
    ]))

    story = [
        Paragraph("PMAY 2.0 | NMRDA NAGPUR", subtitle_style),
        Paragraph("Taluka-wise Operational Follow-up Report", title_style),
        Paragraph(
            f"Generated: {now.strftime('%d-%m-%Y %I:%M %p IST')} &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Scope: currently Verified applications &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Unique Application Numbers: {verified_total:,} &nbsp;&nbsp;|&nbsp;&nbsp; "
            f"Location mapped (Taluka + Village): {mapped_total:,}",
            subtitle_style,
        ),
        table,
        Spacer(1, 5 * mm),
        Paragraph(
            "<b>Counting rules:</b> Each row is based on unique Application Numbers. Geo-tag Pending includes "
            "missing/invalid application coordinates and coordinate-review cases. Payment Pending counts an "
            "application once if at least one milestone-eligible installment is awaiting verification/payment or "
            "a CPSMS transfer process requires follow-up. NOC Pending is read from the individual NOC register. "
            "A beneficiary may appear in more than one pending column; columns must not be added to create a grand total.",
            note_style,
        ),
        Paragraph(
            "<b>Mapping quality:</b> Taluka/Village mapping is resolved by exact Application Number using the "
            "available manual mapping, application register, Gram Panchayat beneficiary register and beneficiary "
            "master sources. Unmapped records are not assigned to a taluka by inference. "
            f"Currently not mapped: {not_mapped_count:,}; conflicting location records marked for review: {location_conflicts:,}.",
            note_style,
        ),
        Paragraph(
            "<b>Source abstract:</b> The PDF abstract grand-total row is intentionally excluded. This report is "
            "generated from live local application-level tracking, not from aggregate abstract figures. Confirm "
            "original payment evidence/UTR before treating a process-completed payment as bank credited.",
            note_style,
        ),
    ]

    def add_footer(canvas, _doc):
        canvas.saveState()
        page_w, _page_h = landscape(A4)
        canvas.setStrokeColor(colors.HexColor("#D7E1EA"))
        canvas.setLineWidth(0.45)
        canvas.line(12 * mm, 8 * mm, page_w - 12 * mm, 8 * mm)
        canvas.setFont("Helvetica", 6.8)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(12 * mm, 5 * mm, "NMRDA • PMAY 2.0 • Internal operational monitoring report")
        canvas.drawRightString(page_w - 12 * mm, 5 * mm, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(story, onFirstPage=add_footer, onLaterPages=add_footer)
    return buff.getvalue()
