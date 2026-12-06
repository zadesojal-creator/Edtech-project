from io import BytesIO
from typing import Any
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _header_style(styles):
    return ParagraphStyle(
        "SBTitle",
        parent=styles["Heading1"],
        fontSize=16,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=6,
    )


def _sub_style(styles):
    return ParagraphStyle(
        "SBSub",
        parent=styles["Heading2"],
        fontSize=12,
        textColor=colors.HexColor("#1e3a8a"),
        spaceBefore=10,
        spaceAfter=4,
    )


def render_consolidated_report_pdf(report: dict[str, Any]) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.fontSize = 9
    body.leading = 12

    student = report.get("student", {})
    summary = report.get("summary", {})
    profiles = report.get("profiles", [])
    recs = report.get("recommendations", [])

    elements = [
        Paragraph("SkillBridge AI – Consolidated Student Verification Report", _header_style(styles)),
        Paragraph(
            f"<b>Student:</b> {student.get('full_name', '')} ({student.get('email', '')}) | "
            f"<b>Roll No:</b> {student.get('student_roll_no') or 'N/A'} | "
            f"<b>Dept:</b> {student.get('department') or 'N/A'} | "
            f"<b>Generated:</b> {report.get('generated_at', '')[:19]} UTC",
            body,
        ),
    ]
    if student.get("is_synthetic_demo"):
        elements.append(
            Paragraph(
                "<b>NOTICE:</b> Synthetic demonstration profile dataset — for evaluation only.",
                body,
            )
        )

    elements.append(Spacer(1, 6))
    elements.append(Paragraph("Verification Summary", _sub_style(styles)))

    sum_table_data = [
        ["Total Submitted", "Supported", "Verified", "Partially Verified", "Needs Review", "Avg Coverage"],
        [
            str(summary.get("total_profiles_submitted", 0)),
            str(summary.get("supported_platforms_count", 0)),
            str(summary.get("verified_profiles", 0)),
            str(summary.get("partially_verified_profiles", 0)),
            str(summary.get("requiring_review", 0)),
            f"{summary.get('average_evidence_coverage', 0)}%",
        ],
    ]
    sum_table = Table(sum_table_data, colWidths=[28 * mm, 24 * mm, 22 * mm, 32 * mm, 28 * mm, 32 * mm])
    sum_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(sum_table)
    elements.append(Spacer(1, 6))
    elements.append(Paragraph(summary.get("note", ""), body))

    elements.append(Paragraph("Individual Platform Results", _sub_style(styles)))
    prof_rows = [["Platform", "Username", "Score", "Coverage", "Status", "Ownership", "Recruiter Showcase"]]
    for p in profiles:
        vis = p.get("visibility", {})
        prof_rows.append(
            [
                str(p.get("platform", "")).upper(),
                str(p.get("username") or "-"),
                f"{p['score']}/100" if p.get("score") is not None else "N/A",
                f"{p.get('evidence_coverage', 0)}%",
                str(p.get("status", "")),
                str(p.get("ownership_status", "")),
                str(vis.get("visibility_label", "RESTRICTED")),
            ]
        )
    prof_table = Table(prof_rows, colWidths=[22 * mm, 26 * mm, 20 * mm, 20 * mm, 34 * mm, 26 * mm, 28 * mm])
    prof_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(prof_table)

    if recs:
        elements.append(Paragraph("Recommendations for Missing Evidence", _sub_style(styles)))
        for idx, rec in enumerate(recs, start=1):
            elements.append(Paragraph(f"{idx}. {rec}", body))

    doc.build(elements)
    return buf.getvalue()


def render_individual_report_pdf(report: dict[str, Any]) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.fontSize = 9
    body.leading = 12

    elements = [
        Paragraph(
            f"SkillBridge AI – {str(report.get('platform', '')).upper()} Profile Verification Report",
            _header_style(styles),
        ),
        Paragraph(
            f"<b>URL:</b> {report.get('normalized_url', '')} | "
            f"<b>Username:</b> {report.get('username') or 'N/A'} | "
            f"<b>Status:</b> {report.get('final_status')} (Level {report.get('verification_level')})",
            body,
        ),
        Paragraph(
            f"<b>Score:</b> {report.get('verification_score') if report.get('verification_score') is not None else 'N/A'}/100 | "
            f"<b>Evidence Coverage:</b> {report.get('evidence_coverage', 0)}% | "
            f"<b>Ownership:</b> {report.get('ownership', {}).get('status')} | "
            f"<b>Rule Version:</b> v{report.get('rule_version', 1)}",
            body,
        ),
        Spacer(1, 6),
        Paragraph("Verification Explanation", _sub_style(styles)),
        Paragraph(str(report.get("verification_explanation") or ""), body),
        Paragraph("Collected Metrics", _sub_style(styles)),
    ]

    rows = [["Metric", "Value", "Normalized Score", "Source"]]
    for m in report.get("collected_metrics", []):
        rows.append(
            [
                str(m.get("metric_name", "")),
                f"{m.get('metric_value')} {m.get('metric_unit') or ''}".strip(),
                f"{m.get('normalized_score')}/100" if m.get("normalized_score") is not None else "N/A",
                str(m.get("evidence_source", "")),
            ]
        )
    for m in report.get("missing_metrics", []):
        rows.append(
            [
                str(m.get("metric_name", "")),
                "null (unavailable)",
                "Excluded from avg",
                str(m.get("evidence_source", "")),
            ]
        )

    if len(rows) > 1:
        tbl = Table(rows, colWidths=[48 * mm, 40 * mm, 36 * mm, 50 * mm])
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ("PADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.append(tbl)

    anomalies = report.get("suspicious_indicators", [])
    if anomalies:
        elements.append(Paragraph("Indicators Requiring Review", _sub_style(styles)))
        for a in anomalies:
            elements.append(Paragraph(f"- [{a.get('severity')}] {a.get('anomaly_code')}: {a.get('description')}", body))

    doc.build(elements)
    return buf.getvalue()
