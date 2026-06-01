# P6 Schedule Health Checker

A command-line tool that analyses **Primavera P6 schedules** for quality and logic
defects, based on the **DCMA 14-Point Schedule Assessment** methodology. It parses a
native `.xer` export, runs ten schedule-health checks, prints a summary to the
terminal, and generates a professional PDF report.

Built to bridge **project controls** and **data engineering** — the kind of tooling a
modern planning team should have but rarely does.

---

## Why this exists

Schedule quality reviews are usually done manually or with expensive add-ins. This tool
automates the core checks every planner should run before issuing a baseline or a
monthly update: open-ended logic, leads/lags, hard constraints, negative float, and
more. It turns a 30-minute manual audit into a two-second command.

---

## Checks performed

| # | Check | What it flags | Target |
|---|-------|---------------|--------|
| 1 | Logic / Open Ends | Activities missing a predecessor or successor | < 5% |
| 2 | Leads (Negative Lag) | Relationships with negative lag | 0 |
| 3 | Lags (Positive Lag) | Relationships with positive lag | < 5% |
| 4 | Relationship Types | Excess non Finish-to-Start links | < 10% |
| 5 | Hard Constraints | Mandatory constraints overriding logic | < 5% |
| 6 | Soft Constraints | Soft constraints (informational) | review |
| 7 | High Float (> 44d) | Excess total float (missing logic) | < 5% |
| 8 | Negative Float | Schedule cannot meet a deadline | 0 |
| 9 | High Duration (> 44d) | Activities that should be broken down | < 5% |
| 10 | Missing Resources | Incomplete activities with no resource/cost | < 5% |

Each check returns **PASS / WARN / FAIL**, and the tool computes a weighted
**health score out of 100**.

---

## Installation

```bash
pip install reportlab
```

(Python 3.8+ required. `reportlab` is the only third-party dependency.)

---

## Usage

```bash
# 1. (optional) generate a sample schedule for testing
python generate_sample_xer.py sample_schedule.xer

# 2. run the health check
python p6_health_check.py sample_schedule.xer -o report.pdf
```

Output:
- A summary table printed to the terminal
- A multi-page PDF report (`report.pdf`) with score, summary, and detailed findings

To run on a **real** schedule, just export it from P6 as an `.xer` file and point the
tool at it:

```bash
python p6_health_check.py "Project Baseline Rev3.xer" -o baseline_health.pdf
```

---

## How it works

1. **Parser** — reads the tab-delimited XER format (`%T` tables, `%F` fields,
   `%R` rows) into structured Python dictionaries. No external P6 libraries needed.
2. **Checks** — each rule operates on the `TASK`, `TASKPRED`, and `TASKRSRC` tables.
3. **Scoring** — PASS = 1.0, WARN = 0.5, FAIL = 0, averaged across all scored checks.
4. **Report** — `reportlab` renders a clean A4 PDF with a score banner, summary
   table, and itemised findings.

---

## Files

| File | Purpose |
|------|---------|
| `p6_health_check.py` | Main CLI tool (parser + checks + PDF report) |
| `generate_sample_xer.py` | Creates a sample XER with intentional defects |
| `sample_schedule.xer` | Example schedule for testing |
| `schedule_health_report.pdf` | Example output report |

---

## Roadmap

- Critical Path Length Index (CPLI) and Baseline Execution Index (BEI)
- Baseline vs current comparison
- Excel export of flagged activities
- Optional Streamlit web front-end

---

*Built by Akhil Karthik Karthikeyan — Planning Engineer & Data Analyst.
Methodology based on the DCMA 14-Point Schedule Assessment.*
