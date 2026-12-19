"""Guard the shape of .github/workflows/ci.yml and canon-drift permissions.

Fails when:
- a check script runs more than once in one job, or in two jobs in one push;
- scripts/check_all.py runs beside named checks that it already covers;
- a step that fetches the network runs in the offline checks job;
- a check covered by scripts/check_all.py has no ci.yml step;
- canon-drift.yml has a workflow-level write scope or drops issues: write or
  contents: read from its job.

This test reads local files only and makes no network calls.
"""

import importlib.util
import os
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CI = REPO / ".github" / "workflows" / "ci.yml"
CANON_DRIFT = REPO / ".github" / "workflows" / "canon-drift.yml"
SCRIPT_RE = re.compile(r"scripts/[A-Za-z0-9_./-]+\.py")


def parse_jobs(text):
    """Read job names and steps from the simple ci.yml layout."""
    lines = text.splitlines()
    jobs = {}
    in_jobs = False
    job = None
    step = None
    in_steps = False
    i = 0
    while i < len(lines):
        raw = lines[i]
        indent = len(raw) - len(raw.lstrip(" "))
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if indent == 0:
            in_jobs = stripped == "jobs:"
            job = None
            step = None
            in_steps = False
            i += 1
            continue
        if not in_jobs:
            i += 1
            continue
        if indent == 2 and stripped.endswith(":"):
            job = stripped[:-1].strip()
            jobs[job] = []
            step = None
            in_steps = False
            i += 1
            continue
        if job is None:
            i += 1
            continue
        if indent == 4:
            if stripped == "steps:":
                in_steps = True
                step = None
            else:
                in_steps = False
                step = None
            i += 1
            continue
        if indent == 6 and stripped.startswith("-"):
            in_steps = True
            step = {"name": "", "run": "", "uses": ""}
            jobs[job].append(step)
            rest = stripped[1:].strip()
            if rest:
                key, sep, value = rest.partition(":")
                if sep:
                    key = key.strip()
                    if key in step:
                        step[key] = value.strip()
            i += 1
            continue
        if in_steps and step is not None and indent == 8:
            key, sep, value = stripped.partition(":")
            if sep:
                key = key.strip()
                value = value.strip()
                if key in ("name", "run", "uses"):
                    if value in ("|", "|-", ">", ">-", "|+", ">+"):
                        block = []
                        i += 1
                        while i < len(lines):
                            nxt = lines[i]
                            nindent = len(nxt) - len(nxt.lstrip(" "))
                            nstripped = nxt.strip()
                            if (
                                nstripped
                                and not nstripped.startswith("#")
                                and nindent <= 8
                            ):
                                break
                            if nindent >= 10:
                                block.append(nxt)
                            elif not nstripped:
                                block.append("")
                            i += 1
                        step[key] = "\n".join(block)
                        continue
                    step[key] = value
            i += 1
            continue
        i += 1
    return jobs


def _strip_yaml_comment(line):
    return line.split("#", 1)[0].rstrip()


def _permission_scopes(lines, header_index, header_indent):
    """Read one permissions mapping from a workflow file."""
    header = _strip_yaml_comment(lines[header_index]).strip()
    rest = header.split(":", 1)[1].strip()
    scopes = {}
    if rest:
        lower = rest.strip("\"'").lower()
        if rest.startswith("{") and rest.endswith("}"):
            for piece in rest[1:-1].split(","):
                if ":" in piece:
                    key, value = piece.split(":", 1)
                    scopes[key.strip().strip("\"'")] = value.strip().strip("\"'").lower()
        elif lower == "write-all":
            scopes["*"] = "write"
        elif lower not in ("read-all", "none", "null", "~"):
            scopes["*"] = lower
        return scopes
    index = header_index + 1
    while index < len(lines):
        cleaned = _strip_yaml_comment(lines[index])
        if not cleaned.strip():
            index += 1
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if indent <= header_indent:
            break
        if ":" in cleaned.strip():
            key, value = cleaned.strip().split(":", 1)
            scopes[key.strip().strip("\"'")] = value.strip().strip("\"'").lower()
        index += 1
    return scopes


def canon_drift_permission_errors(text):
    """Return workflow-level write scopes and bad canon-drift job scopes."""
    lines = text.replace("\r\n", "\n").split("\n")
    errors = []
    jobs_index = None
    for index, raw in enumerate(lines):
        cleaned = _strip_yaml_comment(raw)
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if indent == 0 and cleaned.strip() == "jobs:":
            jobs_index = index
            break
    if jobs_index is None:
        return ["canon-drift.yml has no jobs section"]

    for index in range(jobs_index):
        cleaned = _strip_yaml_comment(lines[index])
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if indent != 0 or not cleaned.strip().startswith("permissions:"):
            continue
        for scope, value in _permission_scopes(lines, index, 0).items():
            if value == "write":
                label = "write-all" if scope == "*" else scope
                errors.append(
                    f"workflow-level permissions grant write scope '{label}'"
                )

    job_start = None
    for index in range(jobs_index + 1, len(lines)):
        cleaned = _strip_yaml_comment(lines[index])
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if indent == 2 and cleaned.strip() == "canon-drift:":
            job_start = index
            break
    if job_start is None:
        return errors + ["canon-drift.yml has no canon-drift job"]

    job_end = len(lines)
    for index in range(job_start + 1, len(lines)):
        cleaned = _strip_yaml_comment(lines[index])
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if indent == 2 and cleaned.strip():
            job_end = index
            break

    job_scopes = {}
    seen_permissions = 0
    for index in range(job_start + 1, job_end):
        cleaned = _strip_yaml_comment(lines[index])
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if indent == 4 and cleaned.strip().startswith("permissions:"):
            seen_permissions += 1
            job_scopes = _permission_scopes(lines, index, 4)
    if seen_permissions != 1:
        errors.append("job 'canon-drift' must have one permissions block")
    if job_scopes.get("issues") != "write":
        errors.append("job 'canon-drift' must grant issues: write")
    if job_scopes.get("contents") != "read":
        errors.append("job 'canon-drift' must keep contents: read")
    return errors


def covered_scripts(repo=REPO):
    path = repo / "scripts" / "check_all.py"
    spec = importlib.util.spec_from_file_location(
        "ci_workflow_shape_check_all", str(path)
    )
    module = importlib.util.module_from_spec(spec)
    old = os.getcwd()
    try:
        os.chdir(repo)
        spec.loader.exec_module(module)
        checks = list(module.build_checks())
    finally:
        os.chdir(old)
    scripts = set()
    for _name, command in checks:
        for part in command:
            for token in SCRIPT_RE.findall(str(part)):
                if token != "scripts/check_all.py":
                    scripts.add(token)
    return scripts


def network_scripts(repo=REPO):
    """Return scripts whose source fetches or delegates the archive fetch."""
    found = set()
    for path in sorted((repo / "scripts").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if (
            "urlopen(" in text
            or "read_archive_bytes(" in text
            or "canon_sources_check" in text
        ):
            found.add(f"scripts/{path.name}")
    return found


def shape_errors(jobs, repo=REPO):
    errors = []
    covered = covered_scripts(repo)
    network = network_scripts(repo)
    script_jobs = {}
    test_jobs = set()

    for job_name in sorted(jobs):
        job_counts = {}
        test_count = 0
        covered_in_job = {}
        for step in jobs[job_name]:
            step_name = step.get("name") or step.get("uses") or "<unnamed>"
            run = step.get("run", "")
            in_run = SCRIPT_RE.findall(run)
            seen_here = set()
            for token in in_run:
                if token in seen_here:
                    errors.append(
                        f"job '{job_name}' runs {token} more than once "
                        f"in step '{step_name}'"
                    )
                seen_here.add(token)
                job_counts[token] = job_counts.get(token, 0) + 1
                if job_counts[token] == 2:
                    errors.append(
                        f"job '{job_name}' runs {token} more than once "
                        f"(step '{step_name}')"
                    )
                script_jobs.setdefault(token, set()).add(job_name)
                if token in network and job_name != "network":
                    if job_name == "checks":
                        errors.append(
                            f"step '{step_name}' in job 'checks' runs "
                            f"network script {token}; move it to the "
                            "network job"
                        )
                    else:
                        errors.append(
                            f"step '{step_name}' in job '{job_name}' runs "
                            f"network script {token}; move it to the "
                            "network job"
                        )
                if token in covered and token != "scripts/check_all.py":
                    covered_in_job[token] = step_name
            if "unittest" in run and "discover" in run:
                test_count += 1
                test_jobs.add(job_name)
                if test_count > 1:
                    errors.append(
                        f"job '{job_name}' runs the test suite more than once"
                    )
        if "scripts/check_all.py" in job_counts:
            for token in sorted(covered_in_job):
                errors.append(
                    f"scripts/check_all.py already runs {token}, so "
                    f"step '{covered_in_job[token]}' in job '{job_name}' "
                    "repeats a covered check"
                )
            if test_count:
                errors.append(
                    f"scripts/check_all.py already runs the test suite, so "
                    f"a test step in job '{job_name}' repeats a covered check"
                )

    for token in sorted(script_jobs):
        if len(script_jobs[token]) > 1:
            errors.append(
                f"{token} runs in more than one job per push: "
                + ", ".join(sorted(script_jobs[token]))
            )

    if "scripts/check_all.py" in script_jobs and test_jobs:
        errors.append(
            "scripts/check_all.py already runs the test suite, so its own "
            f"test step in job(s) {', '.join(sorted(test_jobs))} repeats "
            "a covered check"
        )

    all_tokens = set(script_jobs)
    for token in sorted(covered - all_tokens):
        errors.append(
            f"{token} is covered by scripts/check_all.py but no ci.yml step "
            "runs it"
        )
    if not test_jobs:
        errors.append(
            "ci.yml has no unittest discover step for the tests check"
        )
    return errors


class TestCiWorkflowShape(unittest.TestCase):
    def setUp(self):
        self.text = CI.read_text(encoding="utf-8")
        self.jobs = parse_jobs(self.text)

    def add_step_to_checks(self, text, step_text):
        anchor = "      - name: Upload preview artifact\n"
        self.assertIn(anchor, text)
        return text.replace(anchor, step_text + anchor, 1)

    def test_current_workflow_has_one_run_per_check_and_separates_network(self):
        self.assertEqual(shape_errors(self.jobs), [])
        self.assertEqual(
            set(self.jobs), {"checks", "network", "canon-live"}
        )
        checks = self.jobs["checks"]
        network = self.jobs["network"]
        check_names = [step.get("name") for step in checks]
        network_names = [step.get("name") for step in network]
        for wanted in (
            "Repo checks",
            "Issue script checks",
            "Lettering checks",
            "Panel art checks",
            "Preview build",
            "Reader build",
            "EPUB build",
            "Wiring check",
            "Book summary",
            "Issue status",
            "Role checks",
            "Backup roundtrip check",
            "Doc truth check",
            "Tests",
            "Build preview for artifact",
            "Upload preview artifact",
            "Upload reader artifact",
            "Upload EPUB artifact",
        ):
            self.assertIn(wanted, check_names)
        self.assertNotIn("Check all", check_names)
        self.assertNotIn("Canon reference checks", check_names)
        self.assertNotIn("Canon source checks", check_names)
        self.assertNotIn("Readiness report", check_names)
        for wanted in (
            "Canon reference checks",
            "Canon source checks",
            "Readiness report",
        ):
            self.assertIn(wanted, network_names)

        all_tokens = {
            token
            for job in self.jobs.values()
            for step in job
            for token in SCRIPT_RE.findall(step.get("run", ""))
        }
        self.assertIn("scripts/backup_roundtrip_check.py", all_tokens)
        self.assertIn("scripts/build_preview.py", all_tokens)
        self.assertIn("scripts/build_reader.py", all_tokens)
        self.assertIn("scripts/build_epub.py", all_tokens)
        for token in covered_scripts():
            self.assertIn(token, all_tokens)
        self.assertTrue(
            any(
                "unittest" in step.get("run", "")
                and "discover" in step.get("run", "")
                for step in checks
            )
        )
        artifact = next(
            step
            for step in checks
            if step.get("name") == "Build preview for artifact"
        )
        self.assertNotIn("build_preview.py", artifact.get("run", ""))
        self.assertIn("name: reader-${{ github.run_id }}-${{ github.run_attempt }}", self.text)
        self.assertIn("path: build/reader.html", self.text)
        self.assertIn("name: epub-${{ github.run_id }}-${{ github.run_attempt }}", self.text)
        self.assertIn("path: build/unacceptable.epub", self.text)

    def test_workflow_runs_on_every_push_and_pull_request(self):
        before_jobs = self.text.split("\njobs:\n", 1)[0]
        self.assertRegex(before_jobs, r"(?m)^  push:\s*$")
        self.assertRegex(before_jobs, r"(?m)^  pull_request:\s*$")
        self.assertNotIn("paths:", before_jobs)

    def test_network_scripts_are_detected(self):
        network = network_scripts()
        for name in (
            "scripts/canon_ref_check.py",
            "scripts/canon_sources_check.py",
            "scripts/readiness.py",
            "scripts/canon_drift_check.py",
        ):
            self.assertIn(name, network)

    def test_duplicate_check_script_in_one_job_fails(self):
        text = self.add_step_to_checks(
            self.text,
            "      - name: Repo checks copy\n"
            "        run: python scripts/ci_check.py\n",
        )
        errors = shape_errors(parse_jobs(text))
        self.assertTrue(
            any(
                "scripts/ci_check.py" in error and "more than once" in error
                for error in errors
            ),
            errors,
        )

    def test_check_all_beside_named_steps_fails(self):
        text = self.add_step_to_checks(
            self.text,
            "      - name: Check all\n"
            "        run: python scripts/check_all.py\n",
        )
        errors = shape_errors(parse_jobs(text))
        self.assertTrue(
            any(
                "scripts/check_all.py already runs scripts/ci_check.py"
                in error
                for error in errors
            ),
            errors,
        )
        self.assertTrue(
            any("repeats a covered check" in error for error in errors),
            errors,
        )

    def test_network_script_back_in_checks_fails(self):
        for script in (
            "scripts/canon_ref_check.py",
            "scripts/canon_sources_check.py",
            "scripts/readiness.py",
            "scripts/canon_drift_check.py",
        ):
            with self.subTest(script=script):
                text = self.add_step_to_checks(
                    self.text,
                    "      - name: Network step copy\n"
                    f"        run: python {script}\n",
                )
                errors = shape_errors(parse_jobs(text))
                self.assertTrue(
                    any(
                        "job 'checks' runs network script " + script
                        in error
                        for error in errors
                    ),
                    errors,
                )

    def test_canon_drift_keeps_issues_write_on_job(self):
        text = CANON_DRIFT.read_text(encoding="utf-8")
        self.assertEqual(canon_drift_permission_errors(text), [])

        back_at_top = text.replace(
            "permissions:\n  contents: read\n",
            "permissions:\n  contents: read\n  issues: write\n",
            1,
        )
        self.assertNotEqual(back_at_top, text)
        errors = canon_drift_permission_errors(back_at_top)
        self.assertTrue(
            any(
                "workflow-level permissions grant write scope 'issues'" in error
                for error in errors
            ),
            errors,
        )

        job_lost_it = text.replace(
            "    permissions:\n      contents: read\n      issues: write\n",
            "    permissions:\n      contents: read\n",
            1,
        )
        self.assertNotEqual(job_lost_it, text)
        errors = canon_drift_permission_errors(job_lost_it)
        self.assertIn("job 'canon-drift' must grant issues: write", errors)

        job_lost_block = text.replace(
            "    permissions:\n      contents: read\n      issues: write\n",
            "",
            1,
        )
        self.assertNotEqual(job_lost_block, text)
        errors = canon_drift_permission_errors(job_lost_block)
        self.assertIn("job 'canon-drift' must grant issues: write", errors)
        self.assertIn("job 'canon-drift' must keep contents: read", errors)

    def test_dropped_check_script_step_fails(self):
        text = self.text.replace(
            "      - name: Backup roundtrip check\n"
            "        run: python scripts/backup_roundtrip_check.py\n",
            "",
        )
        self.assertNotEqual(text, self.text)
        errors = shape_errors(parse_jobs(text))
        self.assertTrue(
            any(
                "scripts/backup_roundtrip_check.py" in error
                and "no ci.yml step runs it" in error
                for error in errors
            ),
            errors,
        )


if __name__ == "__main__":
    unittest.main()
