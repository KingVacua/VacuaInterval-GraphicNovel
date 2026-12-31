"""Audit every check in scripts/check_all.py on a throwaway copy.

For each check the audit applies one deliberate break and asserts that
check_all.py fails and names that check as the only failed check. It also
checks that each check fails loudly when its input is missing or invalid.
"""

import atexit
import concurrent.futures
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_issue_support import write_support  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
CHILD_ENV = "CHECK_AUDIT_CHILD"
E2E_CHILD_ENV = "FIRST_ISSUE_E2E_CHILD"

BOOK_PREFIX = "VacuaInterval-main"
CANON_PREFIX = "VacuaInterval-Canon-main"

BOOK_ARCHIVE_PATHS = (
    "canon/BRAIN.md",
    "canon/BOOK-VACUA-TRUSTED-INJECTIONS.md",
    "projects/BOOK-VACUA/WORKING-BIBLE.md",
    "projects/BOOK-VACUA/LIVING-WORLD-AND-DIVINITY-ADDENDUM.md",
    "projects/BOOK-VACUA/THREE-PRESENCES-ADDENDUM.md",
    "projects/BOOK-VACUA/FITTER-AND-CHARACTER-ECOSYSTEM-ADDENDUM-20261118.md",
    "projects/BOOK-VACUA/BLACK-ARMY-AND-VHAEROK-ADDENDUM-20261121.md",
    "projects/BOOK-VACUA/HELENA-ARC-RECOVERY-20261031.md",
    "projects/BOOK-VACUA/HILT-LORE-RECOVERY.md",
    "projects/BOOK-VACUA/NEPHRA-RECOVERY-20261031.md",
    "projects/BOOK-VACUA/RHORIC-DEVELOPMENT-AND-ESCAPE-20261031.md",
    "projects/BOOK-VACUA/WORLD-INTEGRATION-20261031.md",
    "projects/BOOK-VACUA/WORKING-BIBLE-HILT-CONFLICT.md",
    "contexts/BOOK-VACUA/INDEX.md",
)

CANON_ARCHIVE_PATHS = (
    "README.md",
    "BOUNDARIES.md",
    "characters/_TEMPLATE.md",
    "factions/README.md",
    "CANON-CHANGELOG.md",
    "roles.json",
)

CANON_ROLES = {
    "roles": {
        "founder": {"title": "Owner", "perms": ["*"]},
        "writer": {"title": "Writer", "perms": ["lore.propose"]},
        "game_designer": {"title": "Game Designer", "perms": ["repo.read"]},
        "artist": {"title": "Visual Artist", "perms": ["style.propose"]},
        "guest": {"title": "Observer", "perms": ["repo.read"]},
    },
    "members": {"FixtureOwner": {"role": "founder"}},
}

def make_png(width, height):
    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", crc)
        )

    raw = (b"\x00" + b"\x00" * width) * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0),
        )
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )

FAKE_SCRIPT = """# Issue 01: TEST FIXTURE ONLY - NOT STORY TEXT

Status: script
Page count: 4
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY. This is fake test text, not story text and not canon.

## Page 1
### Panel 1
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action one.
- Caption: TEST FIXTURE ONLY fake caption.
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action two.
- Caption:
- Dialogue (CHARACTER): TEST FIXTURE ONLY fake dialogue line.
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 2
### Panel 1
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action three.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action four.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 3
### Panel 1
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action five.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action six.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 4
### Panel 1
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action seven.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shot / framing: wide close medium - TEST FIXTURE ONLY fake shot.
- Action: TEST FIXTURE ONLY fake action eight.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

FAKE_LETTERING = """# Lettering: issue-01

## Page 1
### Panel 1
- Captions: TEST FIXTURE ONLY fake caption.

### Panel 2
- Balloons: TEST FIXTURE ONLY fake dialogue line.
"""

CLEAN_TEST = """import unittest


class TestClean(unittest.TestCase):
    def test_clean(self):
        pass
"""


def load_check_names():
    check_all = REPO / "scripts" / "check_all.py"
    spec = importlib.util.spec_from_file_location(
        "check_audit_check_all", str(check_all)
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    old = os.getcwd()
    try:
        os.chdir(REPO)
        checks = module.build_checks()
    finally:
        os.chdir(old)
    return checks


def write_zip(path, prefix, files):
    with zipfile.ZipFile(path, "w") as archive:
        for rel, content in files.items():
            archive.writestr(f"{prefix}/{rel}", content)


class CheckAudit(unittest.TestCase):
    _template_holder = None
    _template_lock = __import__("threading").Lock()

    @classmethod
    def _template_repo(cls):
        with cls._template_lock:
            if cls._template_holder is not None:
                return cls._template_holder / "repo"
            cls._template_holder = cls._build_template_repo()
            return cls._template_holder / "repo"

    @classmethod
    def _build_template_repo(cls):
        holder = Path(tempfile.mkdtemp(prefix="check-audit-template-"))
        atexit.register(shutil.rmtree, holder, ignore_errors=True)
        repo = holder / "repo"
        shutil.copytree(
            REPO,
            repo,
            ignore=shutil.ignore_patterns(
                ".git", "build", "__pycache__", "*.pyc"
            ),
        )
        for issue in ("issue-01", "issue-02", "issue-03"):
            for rel in (
                f"script/{issue}",
                f"panels/{issue}",
                f"lettering/{issue}.md",
                f"poses/{issue}.json",
                f"scenes/{issue}.json",
                f"scenes/{issue}-prompts.md",
                f"docs/art-review/{issue}.json",
            ):
                path = repo / rel
                if path.is_dir():
                    shutil.rmtree(path)
                elif path.exists():
                    path.unlink()
        shutil.rmtree(repo / "tests")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_check_audit.py").write_text(
            CLEAN_TEST, encoding="utf-8"
        )
        issue_dir = repo / "script" / "issue-01"
        issue_dir.mkdir()
        (issue_dir / "script.md").write_text(FAKE_SCRIPT, encoding="utf-8")
        panels = repo / "panels" / "issue-01"
        panels.mkdir(parents=True)
        png = make_png(1632, 1224)
        for index in range(1, 9):
            (panels / f"issue-01_p{index:02d}_inks.png").write_bytes(png)
        (repo / "lettering" / "issue-01.md").write_text(
            FAKE_LETTERING, encoding="utf-8"
        )
        write_support(repo, "issue-01", FAKE_SCRIPT)
        result = subprocess.run(
            [sys.executable, "scripts/art_review.py", "--write"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        result = subprocess.run(
            [sys.executable, "scripts/art_queue.py"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        result = subprocess.run(
            [sys.executable, "scripts/art_drift.py"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        result = subprocess.run(
            [sys.executable, "scripts/art_record_fault_scan.py", "--write"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        result = subprocess.run(
            [sys.executable, "scripts/art_repair_queue.py", "--write"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        result = subprocess.run(
            [sys.executable, "scripts/art_character_check.py", "--write"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        result = subprocess.run(
            [sys.executable, "scripts/art_answer_sheet.py", "--write"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        subprocess.run(
            ["git", "init", "-q"],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "add", "-A"],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        )
        return holder

    def setUp(self):
        if (
            os.environ.get(CHILD_ENV) == "1"
            or os.environ.get(E2E_CHILD_ENV) == "1"
        ):
            self.skipTest("nested audit run")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        shutil.copytree(self._template_repo(), self.repo)
        self.book_archive = self.base / "book.zip"
        self.canon_archive = self.base / "canon.zip"
        self.book_files = {
            path: "placeholder\n" for path in BOOK_ARCHIVE_PATHS
        }
        self.canon_files = {
            path: "placeholder\n" for path in CANON_ARCHIVE_PATHS
        }
        self.canon_files["characters/_TEMPLATE.md"] = (
            "# Character Name\n\nCanon ID: CHR-000\n"
        )
        self.canon_files["roles.json"] = json.dumps(CANON_ROLES)
        self.write_archives()
        self.run_git("add", "-A")

    def write_archives(self):
        write_zip(self.book_archive, BOOK_PREFIX, self.book_files)
        write_zip(self.canon_archive, CANON_PREFIX, self.canon_files)

    def make_fake_issue(self):
        issue_dir = self.repo / "script" / "issue-01"
        issue_dir.mkdir()
        (issue_dir / "script.md").write_text(FAKE_SCRIPT, encoding="utf-8")
        panels = self.repo / "panels" / "issue-01"
        panels.mkdir(parents=True)
        png = make_png(1632, 1224)
        for index in range(1, 9):
            (panels / f"issue-01_p{index:02d}_inks.png").write_bytes(png)
        (self.repo / "lettering" / "issue-01.md").write_text(
            FAKE_LETTERING, encoding="utf-8"
        )
        write_support(self.repo, "issue-01", FAKE_SCRIPT)
        result = subprocess.run(
            [sys.executable, "scripts/art_review.py", "--write"],
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        result = subprocess.run(
            [sys.executable, "scripts/art_drift.py"],
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)

    def run_git(self, *args):
        subprocess.run(
            ["git", *args],
            cwd=self.repo,
            check=True,
            capture_output=True,
            text=True,
        )

    def env(self, **extra):
        env = os.environ.copy()
        for key in ("ACTOR", "GITHUB_ACTOR", "BASE_SHA"):
            env.pop(key, None)
        env["CANON_ARCHIVE_URL"] = self.canon_archive.as_uri()
        env["VACUAINTERVAL_ARCHIVE_URL"] = self.book_archive.as_uri()
        env["CHECK_ALL_ACTOR"] = "KingVacua"
        env[CHILD_ENV] = "1"
        env.update(extra)
        return env

    def run_all(self, **env_extra):
        return subprocess.run(
            [sys.executable, "scripts/check_all.py"],
            cwd=self.repo,
            env=self.env(**env_extra),
            capture_output=True,
            text=True,
            check=False,
        )

    def run_check(self, name, **env_extra):
        checks = dict(load_check_names())
        return subprocess.run(
            checks[name],
            cwd=self.repo,
            env=self.env(**env_extra),
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def failed_names(stdout):
        for line in stdout.splitlines():
            match = re.match(
                r"^FAILED: \d+ check\(s\) failed: (.*)$", line.strip()
            )
            if match:
                return [name.strip() for name in match.group(1).split(",")]
        return None

    def script_path(self):
        return self.repo / "script" / "issue-01" / "script.md"

    def assert_fails_only_at(self, name, result, needle):
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, text)
        self.assertIn(f"FAIL {name} (exit 1)", result.stdout)
        self.assertEqual(self.failed_names(result.stdout), [name], text)
        self.assertIn(needle, text)

    def test_clean_fake_issue_passes_every_check(self):
        checks = load_check_names()
        names = [name for name, _ in checks]
        result = self.run_all()
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, text)
        for name in names:
            self.assertIn(f"PASS {name}", result.stdout)
        self.assertIn(f"OK: all {len(names)} checks passed", result.stdout)

    def test_each_check_fails_on_its_own_break(self):
        def repo_integrity():
            path = self.repo / "notes.md"
            path.write_text("<<<<<<< HEAD\n", encoding="utf-8")
            self.run_git("add", "-A")
            return "unresolved merge conflict markers", {}

        def wiring():
            (self.repo / "scripts" / "orphan_check.py").write_text(
                "print('OK')\n", encoding="utf-8"
            )
            return "not run by any workflow", {}

        def issue_scripts():
            path = self.script_path()
            path.write_text(
                path.read_text(encoding="utf-8").replace(
                    "## Continuity checks", "## Other"
                ),
                encoding="utf-8",
            )
            return "missing required section '## Continuity checks'", {}

        def canon_references():
            path = self.script_path()
            path.write_text(
                path.read_text(encoding="utf-8").replace(
                    "Canon references (character and faction IDs): none",
                    "Canon references (character and faction IDs): CHR-999",
                ),
                encoding="utf-8",
            )
            return "canon reference 'CHR-999' does not exist", {}

        def canon_sources():
            self.canon_files.pop("BOUNDARIES.md")
            self.write_archives()
            return "KingVacua/VacuaInterval-Canon: BOUNDARIES.md is missing", {}

        def lettering():
            path = self.repo / "lettering" / "issue-01.md"
            path.write_text(
                path.read_text(encoding="utf-8").replace(
                    "\n### Panel 2\n"
                    "- Balloons: TEST FIXTURE ONLY fake dialogue line.\n",
                    "",
                ),
                encoding="utf-8",
            )
            return "issue-01 page 1 panel 2: missing lettering entry", {}

        def panel_art():
            (
                self.repo
                / "panels"
                / "issue-01"
                / "issue-01_p02_inks.png"
            ).write_bytes(make_png(1600, 1200))
            return "needs 1632 x 1224 pixels", {}

        def roles():
            path = self.repo / "roles.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["members"]["FixtureLetterer"] = {"role": "letterer"}
            path.write_text(json.dumps(data), encoding="utf-8")
            (self.repo / "changed-files.txt").write_text(
                "script/issue-01/script.md\n", encoding="utf-8"
            )
            return "may not change it", {"CHECK_ALL_ACTOR": "FixtureLetterer"}

        def preview_build():
            target = self.repo / "build" / "issue-01.html"
            target.mkdir(parents=True)
            return "cannot write build/issue-01.html", {}

        def book_summary():
            path = self.script_path()
            path.write_text(
                path.read_text(encoding="utf-8").replace(
                    "Page count: 4", "Page count: 99"
                ),
                encoding="utf-8",
            )
            return "Page count line says 99", {}

        def readiness():
            self.canon_files["roles.json"] = "not valid json\n"
            self.write_archives()
            return "canon roles.json is not usable", {}

        def issue_status():
            (self.repo / "script" / "issue-02").write_text(
                "not a folder\n", encoding="utf-8"
            )
            return "script/issue-02 is not a folder", {}

        def backup_roundtrip():
            path = self.repo / "scripts" / "book_restore.py"
            text = path.read_text(encoding="utf-8")
            needle = "                    handle.write(chunk)\n"
            assert needle in text
            path.write_text(
                text.replace(
                    needle,
                    "                    handle.write("
                    "bytes([chunk[0] ^ 1]) + chunk[1:] if chunk else "
                    "chunk)\n",
                ),
                encoding="utf-8",
            )
            return "changed file", {}

        def doc_truth():
            path = self.repo / "docs" / "CROSS-CHECK.md"
            path.write_text(
                path.read_text(encoding="utf-8").replace(
                    "| repo integrity |", "| repo integrity stale |"
                ),
                encoding="utf-8",
            )
            return "repo integrity stale", {}

        def tests():
            (self.repo / "tests" / "test_fail.py").write_text(
                "import unittest\n\n"
                "class TestFail(unittest.TestCase):\n"
                "    def test_fail(self):\n"
                "        self.assertEqual(1, 2)\n",
                encoding="utf-8",
            )
            return "test_fail", {}

        breaks = {
            "repo integrity": repo_integrity,
            "wiring": wiring,
            "issue scripts": issue_scripts,
            "canon references": canon_references,
            "canon sources": canon_sources,
            "lettering": lettering,
            "panel art": panel_art,
            "roles": roles,
            "preview build": preview_build,
            "book summary": book_summary,
            "readiness": readiness,
            "issue status": issue_status,
            "backup roundtrip": backup_roundtrip,
            "doc truth": doc_truth,
            "tests": tests,
        }
        names = [name for name, _ in load_check_names()]
        self.assertEqual(sorted(breaks), sorted(names))
        single = getattr(self, "_single_break", None)
        if single is not None:
            needle, env_extra = breaks[single]()
            self._single_result = (self.run_all(**env_extra), needle)
            return

        def run_one(name):
            case = CheckAudit("test_each_check_fails_on_its_own_break")
            case.setUp()
            try:
                case._single_break = name
                case.test_each_check_fails_on_its_own_break()
                return name, case._single_result
            finally:
                case.doCleanups()

        try:
            available = len(os.sched_getaffinity(0))
        except AttributeError:
            available = os.cpu_count() or 2
        workers = min(len(names), max(2, available))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            results = dict(pool.map(run_one, names))
        for name in names:
            with self.subTest(check=name):
                result, needle = results[name]
                self.assert_fails_only_at(name, result, needle)

    def test_missing_input_fails_loudly(self):
        def repo_integrity():
            (self.repo / "roles.json").unlink()
            return "roles.json is missing", {}

        def wiring():
            (self.repo / ".github" / "workflows" / "ci.yml").unlink()
            return ".github/workflows/ci.yml is missing", {}

        def issue_scripts():
            shutil.rmtree(self.repo / "script")
            return "script/: folder is missing", {}

        def canon_references():
            shutil.rmtree(self.repo / "script")
            return "script/: folder is missing", {}

        def canon_sources():
            self.canon_files.pop("BOUNDARIES.md")
            self.write_archives()
            return "BOUNDARIES.md is missing", {}

        def lettering():
            (self.repo / "lettering" / "issue-01.md").unlink()
            return "missing lettering entry", {}

        def panel_art():
            (
                self.repo
                / "panels"
                / "issue-01"
                / "issue-01_p02_inks.png"
            ).unlink()
            return "missing panel image", {}

        def roles():
            (self.repo / "roles.json").unlink()
            return "roles.json: missing", {}

        def preview_build():
            shutil.rmtree(self.repo / "script")
            return "script/: folder is missing", {}

        def book_summary():
            shutil.rmtree(self.repo / "script")
            return "script/: folder is missing", {}

        def readiness():
            self.canon_files.pop("roles.json")
            self.write_archives()
            return "canon roles.json is not usable", {}

        def issue_status():
            shutil.rmtree(self.repo / "script")
            return "script/: folder is missing", {}

        def backup_roundtrip():
            (self.repo / "roles.json").unlink()
            return "roles.json is missing", {}

        def doc_truth():
            (self.repo / "docs" / "CROSS-CHECK.md").unlink()
            return "docs/CROSS-CHECK.md", {}

        def tests():
            shutil.rmtree(self.repo / "tests")
            return "tests", {}

        cases = {
            "repo integrity": repo_integrity,
            "wiring": wiring,
            "issue scripts": issue_scripts,
            "canon references": canon_references,
            "canon sources": canon_sources,
            "lettering": lettering,
            "panel art": panel_art,
            "roles": roles,
            "preview build": preview_build,
            "book summary": book_summary,
            "readiness": readiness,
            "issue status": issue_status,
            "backup roundtrip": backup_roundtrip,
            "doc truth": doc_truth,
            "tests": tests,
        }
        names = [name for name, _ in load_check_names()]
        self.assertEqual(sorted(cases), sorted(names))
        single = getattr(self, "_single_missing", None)
        if single is not None:
            needle, env_extra = cases[single]()
            self._single_missing_result = (
                self.run_check(single, **env_extra),
                needle,
            )
            return

        def run_one(name):
            case = CheckAudit("test_missing_input_fails_loudly")
            case.setUp()
            try:
                case._single_missing = name
                case.test_missing_input_fails_loudly()
                return name, case._single_missing_result
            finally:
                case.doCleanups()

        try:
            available = len(os.sched_getaffinity(0))
        except AttributeError:
            available = os.cpu_count() or 2
        workers = min(len(names), max(2, available))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            results = dict(pool.map(run_one, names))
        for name in names:
            with self.subTest(check=name):
                result, needle = results[name]
                text = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, text)
                self.assertIn(needle, text)

    def test_cross_check_table_matches_check_all(self):
        names = [name for name, _ in load_check_names()]
        doc = (REPO / "docs" / "CROSS-CHECK.md").read_text(encoding="utf-8")
        rows = []
        for line in doc.splitlines():
            stripped = line.strip()
            if not (stripped.startswith("|") and stripped.endswith("|")):
                continue
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if len(cells) < 2:
                continue
            first = cells[0].strip("`").strip()
            if first.lower() == "check":
                continue
            if all(cell and set(cell) <= set("-: ") for cell in cells):
                continue
            rows.append((first, cells[1]))
        self.assertEqual([row[0] for row in rows], names)
        for name, detail in rows:
            self.assertTrue(detail, f"row '{name}' needs a break description")


if __name__ == "__main__":
    unittest.main()
