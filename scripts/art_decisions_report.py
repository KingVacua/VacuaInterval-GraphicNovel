#!/usr/bin/env python3
"""Report which art decision rows are answered and the work left per issue.

Usage:
  python scripts/art_decisions_report.py
  python scripts/art_decisions_report.py --check
  python scripts/art_decisions_report.py --help

This reads docs/art-review/art-repair-queue.json and the answers file
docs/art-review/art-decisions-answers.json. Each answer names an issue, a
fault, a choice ("correct_record" or "redraw"), and an optional panels list.
With no panels list, one answer covers every row for that issue and fault.
A row with no matching answer stays open.

The default run prints the answered rows, the open rows, and the count of
each choice per issue. --check fails when the answers file names an issue,
panel or fault that is not in the queue, uses another choice, or answers
the same row more than once. This script only reads; it never applies an
answer to art or records.
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402

QUEUE_REL = Path("docs/art-review/art-repair-queue.json")
ANSWERS_REL = Path("docs/art-review/art-decisions-answers.json")
CHOICES = ("correct_record", "redraw")


class AnswerError(Exception):
    """One plain refusal line for an unreadable or invalid answers file."""


def clean(value):
    return " ".join(str(value if value is not None else "").split()).strip()


def plain_text(value):
    chars = []
    for char in str(value):
        code = ord(char)
        if code < 32 or code == 127 or 0x80 <= code <= 0x9F:
            chars.append(" ")
        else:
            chars.append(char)
    return " ".join("".join(chars).split())


def read_json(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise AnswerError(
            f"cannot read {shown}: path is a symlink; refusing to read "
            "outside the repo"
        )
    path = root / rel
    if not path.exists():
        raise AnswerError(f"cannot read {shown}: file is missing")
    if not path.is_file():
        raise AnswerError(f"cannot read {shown}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise AnswerError(f"cannot read {shown}: {error}")
    try:
        return json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        raise AnswerError(f"cannot read {shown}: invalid JSON: {exc}") from None


def load_queue(root):
    data = read_json(root, QUEUE_REL)
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        raise AnswerError(
            f"cannot read {QUEUE_REL.as_posix()}: groups list is missing"
        )
    rows = []
    for group in data["groups"]:
        if not isinstance(group, dict):
            continue
        for row in group.get("rows", []):
            if not isinstance(row, dict):
                continue
            issue = clean(row.get("issue"))
            panel = clean(row.get("panel"))
            fault = clean(row.get("fault"))
            if issue and panel and fault:
                rows.append(
                    {"issue": issue, "panel": panel, "fault": fault}
                )
    rows.sort(
        key=lambda row: (row["issue"], row["panel"], row["fault"])
    )
    return rows


def load_answers(root):
    data = read_json(root, ANSWERS_REL)
    if not isinstance(data, dict):
        raise AnswerError(
            f"cannot read {ANSWERS_REL.as_posix()}: top level must be an object"
        )
    answers = data.get("answers")
    if not isinstance(answers, list):
        raise AnswerError(
            f"cannot read {ANSWERS_REL.as_posix()}: answers list is missing"
        )
    return answers


def resolve_answers(rows, answers):
    """Return {row_key: choice} after checking every answer against the queue."""
    queued = set()
    queues_by_issue = {}
    panels_by_group = {}
    for row in rows:
        key = (row["issue"], row["panel"], row["fault"])
        queued.add(key)
        group = (row["issue"], row["fault"])
        panels_by_group.setdefault(group, set()).add(row["panel"])
        queues_by_issue.setdefault(row["issue"], set()).add(row["fault"])
    covered = {}
    for index, entry in enumerate(answers):
        label = f"answers[{index}]"
        if not isinstance(entry, dict):
            raise AnswerError(f"{label} must be an object")
        issue = clean(entry.get("issue"))
        if not issue:
            raise AnswerError(f"{label} needs an issue")
        if issue not in queues_by_issue:
            raise AnswerError(
                f"{label} issue '{issue}' is not in the queue"
            )
        fault = clean(entry.get("fault"))
        if not fault:
            raise AnswerError(f"{label} needs a fault")
        if fault not in queues_by_issue[issue]:
            raise AnswerError(
                f"{label} fault '{fault}' is not in the queue for {issue}"
            )
        choice = clean(entry.get("choice"))
        if choice not in CHOICES:
            raise AnswerError(
                f"{label} choice must be correct_record or redraw, "
                f"got '{choice}'"
            )
        key_group = (issue, fault)
        allowed_panels = panels_by_group[key_group]
        panels = entry.get("panels")
        if panels is None:
            wanted = sorted(allowed_panels)
        else:
            if not isinstance(panels, list) or not panels:
                raise AnswerError(
                    f"{label} panels must be a non-empty list when present"
                )
            wanted = []
            for raw_panel in panels:
                panel = clean(raw_panel)
                if not isinstance(raw_panel, str) or not panel:
                    raise AnswerError(f"{label} has an empty panel id")
                if panel not in allowed_panels:
                    raise AnswerError(
                        f"{label} panel '{panel}' is not in the queue for "
                        f"{issue} {fault}"
                    )
                if panel not in wanted:
                    wanted.append(panel)
        for panel in wanted:
            key = (issue, panel, fault)
            if key not in queued:
                raise AnswerError(
                    f"{label} panel '{panel}' is not in the queue for "
                    f"{issue} {fault}"
                )
            if key in covered:
                raise AnswerError(
                    f"{label} answers {issue} {panel} {fault} more than once"
                )
            covered[key] = choice
    return covered


def build_summary(rows, covered):
    answered = []
    open_rows = []
    for row in rows:
        key = (row["issue"], row["panel"], row["fault"])
        if key in covered:
            answered.append({**row, "choice": covered[key]})
        else:
            open_rows.append(row)
    issues = sorted({row["issue"] for row in rows})
    work = {}
    for issue in issues:
        issue_rows = [row for row in rows if row["issue"] == issue]
        counts = {choice: 0 for choice in CHOICES}
        open_count = 0
        for row in issue_rows:
            key = (row["issue"], row["panel"], row["fault"])
            choice = covered.get(key)
            if choice is None:
                open_count += 1
            else:
                counts[choice] += 1
        work[issue] = {
            "total": len(issue_rows),
            "correct_record": counts["correct_record"],
            "redraw": counts["redraw"],
            "open": open_count,
        }
    return answered, open_rows, work


def render_report(rows, covered):
    answered, open_rows, work = build_summary(rows, covered)
    lines = [
        f"Art decisions: {len(rows)} rows, {len(answered)} answered, "
        f"{len(open_rows)} open",
        "",
        "Answered rows:",
    ]
    if answered:
        for row in answered:
            lines.append(
                f"  {row['issue']} {row['panel']} {row['fault']}: "
                f"{row['choice']}"
            )
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append("Open rows:")
    if open_rows:
        for row in open_rows:
            lines.append(f"  {row['issue']} {row['panel']} {row['fault']}")
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append("Work per issue:")
    if work:
        for issue in sorted(work):
            counts = work[issue]
            lines.append(
                f"  {issue}: {counts['total']} rows, "
                f"{counts['correct_record']} correct_record, "
                f"{counts['redraw']} redraw, {counts['open']} open"
            )
    else:
        lines.append("  (none)")
    return "\n".join(lines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv in (["-h"], ["--help"]):
            print("Usage: python scripts/art_decisions_report.py")
            print("       python scripts/art_decisions_report.py --check")
            return 0
        if any(arg not in ("--check",) for arg in argv):
            bad = next(arg for arg in argv if arg != "--check")
            print(f"Error: unknown argument {bad!r}")
            return 1
        root = Path.cwd()
        rows = load_queue(root)
        answers = load_answers(root)
        covered = resolve_answers(rows, answers)
        if "--check" in argv:
            open_count = len(rows) - len(covered)
            print(
                "OK: art decisions answers are valid: "
                f"{len(covered)} answered, {open_count} open"
            )
            return 0
        print(render_report(rows, covered))
        return 0
    except AnswerError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
