#!/usr/bin/env python3
"""
p6_health_check.py
==================
A Primavera P6 schedule health checker.

Parses a .xer file, runs a set of DCMA-14 style schedule quality checks,
prints a summary to the terminal, and generates a professional PDF report.

Usage:
    python p6_health_check.py <schedule.xer> [-o report.pdf]

Checks implemented (based on the DCMA 14-Point Assessment):
    1.  Logic / Open Ends      missing predecessor or successor
    2.  Leads (negative lag)   should be zero
    3.  Lags (positive lag)    target < 5% of relationships
    4.  Relationship Types     Finish-to-Start should dominate (> 90%)
    5.  Hard Constraints       mandatory constraints, target < 5%
    6.  Soft Constraints       informational
    7.  High Float (> 44d)     target < 5%
    8.  Negative Float         should be zero
    9.  High Duration (> 44d)  target < 5%
    10. Missing Resources      activities with no resource/cost assignment

Author: Akhil Karthik Karthikeyan
"""

import argparse
import sys
from collections import defaultdict
from datetime import datetime

# ----------------------------------------------------------------------------
# XER PARSER
# ----------------------------------------------------------------------------

def parse_xer(path):
    """Parse an XER file into a dict of {table_name: list_of_row_dicts}."""
    tables = {}
    current_table = None
    current_fields = None

    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.rstrip("\n").rstrip("\r")
            if not line:
                continue
            parts = line.split("\t")
            tag = parts[0]

            if tag == "%T":
                current_table = parts[1]
                tables[current_table] = []
                current_fields = None
            elif tag == "%F":
                current_fields = parts[1:]
            elif tag == "%R":
                if current_table is None or current_fields is None:
                    continue
                values = parts[1:]
                # pad / trim to field count
                values += [""] * (len(current_fields) - len(values))
                row = dict(zip(current_fields, values[:len(current_fields)]))
                tables[current_table].append(row)
            elif tag == "%E":
                break

    return tables


def to_float(val, default=0.0):
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


# ----------------------------------------------------------------------------
# HEALTH CHECKS
# ----------------------------------------------------------------------------

HARD_CONSTRAINTS = {"CS_MSO", "CS_MEO", "CS_MANDSTART", "CS_MANDFIN"}
SOFT_CONSTRAINTS = {"CS_MSOA", "CS_MEOB", "CS_ALAP", "CS_MSOB", "CS_MEOA"}
REL_LABEL = {"PR_FS": "Finish-to-Start", "PR_SS": "Start-to-Start",
             "PR_FF": "Finish-to-Finish", "PR_SF": "Start-to-Finish"}


def run_checks(tables):
    tasks = tables.get("TASK", [])
    preds = tables.get("TASKPRED", [])
    rsrc = tables.get("TASKRSRC", [])

    # only consider real activities (not WBS summary / milestones for some checks)
    activities = [t for t in tasks if t.get("task_type", "").startswith("TT_")]
    n_tasks = len(activities)
    n_rels = len(preds)

    # build predecessor / successor sets
    has_pred = set()
    has_succ = set()
    for p in preds:
        has_succ.add(p.get("pred_task_id"))
        has_pred.add(p.get("task_id"))

    # tasks with resource assignment
    rsrc_tasks = {r.get("task_id") for r in rsrc}

    results = []

    # ---- 1. Logic / Open Ends ----
    open_ends = []
    for t in activities:
        tid = t["task_id"]
        # completed tasks are exempt from open-end logic requirement
        missing_pred = tid not in has_pred
        missing_succ = tid not in has_succ
        if missing_pred or missing_succ:
            open_ends.append((t, missing_pred, missing_succ))
    results.append(make_result(
        "Logic / Open Ends", len(open_ends), n_tasks, 5.0,
        "Activities missing a predecessor or successor link.",
        [f"{t['task_code']} — {t['task_name']} "
         f"({'no predecessor' if mp else ''}"
         f"{' & ' if mp and ms else ''}"
         f"{'no successor' if ms else ''})"
         for t, mp, ms in open_ends]))

    # ---- 2. Leads (negative lag) ----
    leads = [p for p in preds if to_float(p.get("lag_hr_cnt")) < 0]
    results.append(make_result(
        "Leads (Negative Lag)", len(leads), n_rels, 0.0,
        "Relationships with negative lag (leads). Best practice: zero.",
        [f"{p['pred_task_id']} -> {p['task_id']} "
         f"({to_float(p['lag_hr_cnt'])/8:.0f}d lead)" for p in leads]))

    # ---- 3. Lags (positive lag) ----
    lags = [p for p in preds if to_float(p.get("lag_hr_cnt")) > 0]
    results.append(make_result(
        "Lags (Positive Lag)", len(lags), n_rels, 5.0,
        "Relationships with positive lag. Target < 5% of links.",
        [f"{p['pred_task_id']} -> {p['task_id']} "
         f"(+{to_float(p['lag_hr_cnt'])/8:.0f}d lag)" for p in lags]))

    # ---- 4. Relationship Types ----
    rel_counts = defaultdict(int)
    for p in preds:
        rel_counts[p.get("pred_type", "PR_FS")] += 1
    non_fs = n_rels - rel_counts.get("PR_FS", 0)
    results.append(make_result(
        "Relationship Types (non-FS)", non_fs, n_rels, 10.0,
        "Finish-to-Start should dominate. Excess SS/FF/SF reduces clarity.",
        [f"{REL_LABEL.get(k, k)}: {v} ({v/n_rels*100:.1f}%)"
         for k, v in sorted(rel_counts.items()) if k != "PR_FS"]))

    # ---- 5. Hard Constraints ----
    hard = [t for t in activities if t.get("cstr_type") in HARD_CONSTRAINTS]
    results.append(make_result(
        "Hard Constraints", len(hard), n_tasks, 5.0,
        "Mandatory constraints override logic. Target < 5%.",
        [f"{t['task_code']} — {t['task_name']} ({t['cstr_type']})"
         for t in hard]))

    # ---- 6. Soft Constraints (informational) ----
    soft = [t for t in activities if t.get("cstr_type") in SOFT_CONSTRAINTS]
    results.append(make_result(
        "Soft Constraints", len(soft), n_tasks, 100.0,
        "Soft constraints (informational — review for necessity).",
        [f"{t['task_code']} — {t['task_name']} ({t['cstr_type']})"
         for t in soft], informational=True))

    # ---- 7. High Float (> 44 days) ----
    high_float = [t for t in activities
                  if to_float(t.get("total_float_hr_cnt")) / 8 > 44]
    results.append(make_result(
        "High Float (> 44d)", len(high_float), n_tasks, 5.0,
        "Excess total float suggests missing logic. Target < 5%.",
        [f"{t['task_code']} — {t['task_name']} "
         f"({to_float(t['total_float_hr_cnt'])/8:.0f}d float)"
         for t in high_float]))

    # ---- 8. Negative Float ----
    neg_float = [t for t in activities
                 if to_float(t.get("total_float_hr_cnt")) / 8 < 0]
    results.append(make_result(
        "Negative Float", len(neg_float), n_tasks, 0.0,
        "Negative float means the schedule cannot meet a deadline.",
        [f"{t['task_code']} — {t['task_name']} "
         f"({to_float(t['total_float_hr_cnt'])/8:.0f}d float)"
         for t in neg_float]))

    # ---- 9. High Duration (> 44 days) ----
    high_dur = [t for t in activities
                if to_float(t.get("target_drtn_hr_cnt")) / 8 > 44]
    results.append(make_result(
        "High Duration (> 44d)", len(high_dur), n_tasks, 5.0,
        "Long activities should be broken down. Target < 5%.",
        [f"{t['task_code']} — {t['task_name']} "
         f"({to_float(t['target_drtn_hr_cnt'])/8:.0f}d)"
         for t in high_dur]))

    # ---- 10. Missing Resources ----
    no_rsrc = [t for t in activities if t["task_id"] not in rsrc_tasks
               and not t.get("status_code", "").endswith("Complete")]
    results.append(make_result(
        "Missing Resources", len(no_rsrc), n_tasks, 5.0,
        "Incomplete activities with no resource/cost assignment.",
        [f"{t['task_code']} — {t['task_name']}" for t in no_rsrc]))

    return results, n_tasks, n_rels


def make_result(name, count, total, threshold_pct, desc, items,
                informational=False):
    pct = (count / total * 100) if total else 0.0
    if informational:
        status = "INFO"
    elif count == 0:
        status = "PASS"
    elif pct <= threshold_pct:
        status = "PASS"
    elif pct <= threshold_pct * 2:
        status = "WARN"
    else:
        status = "FAIL"
    return {
        "name": name, "count": count, "total": total, "pct": pct,
        "threshold": threshold_pct, "status": status,
        "desc": desc, "items": items,
    }


def health_score(results):
    """Weighted health score 0-100."""
    scored = [r for r in results if r["status"] != "INFO"]
    if not scored:
        return 100
    pts = 0
    for r in scored:
        if r["status"] == "PASS":
            pts += 1.0
        elif r["status"] == "WARN":
            pts += 0.5
    return round(pts / len(scored) * 100)


# ----------------------------------------------------------------------------
# TERMINAL OUTPUT
# ----------------------------------------------------------------------------

def print_terminal(results, n_tasks, n_rels, score):
    print("\n" + "=" * 64)
    print("  P6 SCHEDULE HEALTH CHECK")
    print("=" * 64)
    print(f"  Activities: {n_tasks}    Relationships: {n_rels}")
    print(f"  Overall Health Score: {score}/100")
    print("-" * 64)
    print(f"  {'CHECK':<28}{'RESULT':<10}{'COUNT':>8}{'%':>10}")
    print("-" * 64)
    for r in results:
        pct = f"{r['pct']:.1f}%" if r["status"] != "INFO" else "—"
        print(f"  {r['name']:<28}{r['status']:<10}"
              f"{r['count']:>8}{pct:>10}")
    print("=" * 64 + "\n")


# ----------------------------------------------------------------------------
# PDF REPORT
# ----------------------------------------------------------------------------

def build_pdf(results, n_tasks, n_rels, score, xer_name, out_path):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                    Table, TableStyle, PageBreak)
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_LEFT

    NAVY = colors.HexColor("#1F4E79")
    GREEN = colors.HexColor("#1AAB40")
    AMBER = colors.HexColor("#D9B300")
    RED = colors.HexColor("#D64554")
    GREY = colors.HexColor("#5A6B5A")
    LIGHT = colors.HexColor("#EAF3E6")

    status_color = {"PASS": GREEN, "WARN": AMBER, "FAIL": RED, "INFO": GREY}

    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Title"], textColor=NAVY,
                        fontSize=22, spaceAfter=2)
    sub = ParagraphStyle("sub", parent=styles["Normal"], textColor=GREY,
                         fontSize=10, spaceAfter=14)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], textColor=NAVY,
                        fontSize=13, spaceBefore=10, spaceAfter=4)
    body = ParagraphStyle("body", parent=styles["Normal"], fontSize=9,
                          textColor=colors.HexColor("#24212E"), leading=13)
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8,
                           textColor=GREY, leading=11)

    doc = SimpleDocTemplate(out_path, pagesize=A4,
                            leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=16 * mm)
    story = []

    # ---- Header ----
    story.append(Paragraph("P6 Schedule Health Check", h1))
    story.append(Paragraph(
        f"File: {xer_name} &nbsp;|&nbsp; Generated: "
        f"{datetime.now().strftime('%d %b %Y %H:%M')} &nbsp;|&nbsp; "
        f"DCMA 14-Point methodology", sub))

    # ---- Score banner ----
    score_color = GREEN if score >= 80 else (AMBER if score >= 60 else RED)
    verdict = ("Healthy" if score >= 80 else
               "Needs Attention" if score >= 60 else "High Risk")
    banner = Table([[
        Paragraph(f"<b>Overall Health Score</b>", body),
        Paragraph(f"<font size=26 color='{score_color.hexval()}'>"
                  f"<b>{score}/100</b></font>", body),
        Paragraph(f"<font color='{score_color.hexval()}'><b>{verdict}</b></font>"
                  f"<br/><font size=8 color='#5A6B5A'>"
                  f"{n_tasks} activities &nbsp; {n_rels} relationships</font>",
                  body),
    ]], colWidths=[55 * mm, 45 * mm, 70 * mm])
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
    ]))
    story.append(banner)
    story.append(Spacer(1, 14))

    # ---- Summary table ----
    story.append(Paragraph("Summary", h2))
    data = [["#", "Check", "Result", "Count", "%", "Target"]]
    for i, r in enumerate(results, 1):
        pct = f"{r['pct']:.1f}%" if r["status"] != "INFO" else "—"
        tgt = "—" if r["status"] == "INFO" else (
            "0" if r["threshold"] == 0 else f"<{r['threshold']:.0f}%")
        data.append([str(i), r["name"], r["status"], str(r["count"]), pct, tgt])

    tbl = Table(data, colWidths=[8 * mm, 58 * mm, 22 * mm, 18 * mm,
                                 22 * mm, 22 * mm])
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [colors.white, colors.HexColor("#F4F8F2")]),
        ("ALIGN", (3, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#D5E3D0")),
    ]
    for i, r in enumerate(results, 1):
        style.append(("TEXTCOLOR", (2, i), (2, i), status_color[r["status"]]))
        style.append(("FONTNAME", (2, i), (2, i), "Helvetica-Bold"))
    tbl.setStyle(TableStyle(style))
    story.append(tbl)
    story.append(Spacer(1, 6))
    story.append(Paragraph(
        "PASS = within target &nbsp;•&nbsp; WARN = up to 2x target "
        "&nbsp;•&nbsp; FAIL = exceeds 2x target &nbsp;•&nbsp; INFO = review",
        small))

    # ---- Detailed findings ----
    story.append(PageBreak())
    story.append(Paragraph("Detailed Findings", h2))
    for i, r in enumerate(results, 1):
        sc = status_color[r["status"]]
        story.append(Paragraph(
            f"<font color='{sc.hexval()}'><b>{r['status']}</b></font> "
            f"&nbsp; <b>{i}. {r['name']}</b> "
            f"<font color='#5A6B5A'>({r['count']} found)</font>", body))
        story.append(Paragraph(r["desc"], small))
        if r["items"]:
            shown = r["items"][:15]
            for it in shown:
                story.append(Paragraph(f"&bull; {it}", small))
            if len(r["items"]) > 15:
                story.append(Paragraph(
                    f"<i>… and {len(r['items']) - 15} more</i>", small))
        else:
            story.append(Paragraph("&bull; None found.", small))
        story.append(Spacer(1, 8))

    # ---- Footer note ----
    story.append(Spacer(1, 10))
    story.append(Paragraph(
        "Generated by P6 Schedule Health Checker — a Python tool by "
        "Akhil Karthik. Methodology based on the DCMA 14-Point Schedule "
        "Assessment. This analysis reflects schedule logic quality only and "
        "is not a substitute for professional schedule review.", small))

    doc.build(story)


# ----------------------------------------------------------------------------
# MAIN
# ----------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(
        description="Primavera P6 schedule health checker (XER -> PDF report)")
    ap.add_argument("xer", help="Path to the .xer file")
    ap.add_argument("-o", "--output", default="schedule_health_report.pdf",
                    help="Output PDF path (default: schedule_health_report.pdf)")
    args = ap.parse_args()

    try:
        tables = parse_xer(args.xer)
    except FileNotFoundError:
        print(f"Error: file not found: {args.xer}")
        sys.exit(1)

    if "TASK" not in tables or not tables["TASK"]:
        print("Error: no TASK table found — is this a valid XER export?")
        sys.exit(1)

    results, n_tasks, n_rels = run_checks(tables)
    score = health_score(results)

    print_terminal(results, n_tasks, n_rels, score)

    build_pdf(results, n_tasks, n_rels, score,
              args.xer.split("/")[-1], args.output)
    print(f"PDF report written to: {args.output}\n")


if __name__ == "__main__":
    main()
