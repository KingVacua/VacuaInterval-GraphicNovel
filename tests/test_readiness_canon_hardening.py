"""Adversarial hardening tests for readiness and canon checks.

Each test uses small local fixtures or file:// archives only. No network.
"""

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_issue_support import run_python_script  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
WIRING = SCRIPTS / "wiring_check.py"
READINESS = SCRIPTS / "readiness.py"
CANON_LIVE = SCRIPTS / "canon_live_check.py"
CANON_REF = SCRIPTS / "canon_ref_check.py"
CANON_SOURCES = SCRIPTS / "canon_sources_check.py"
ENV_KEYS = (
    "CANON_REPO_PATH",
    "CANON_CLONE",
    "CANON_PATH",
    "CANON_DIR",
    "CANON_LIVE_PATH",
    "CANON_ARCHIVE_URL",
    "VACUAINTERVAL_ARCHIVE_URL",
)

BOOK_PATHS = (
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
CANON_SOURCE_PATHS = (
    "README.md",
    "BOUNDARIES.md",
    "characters/_TEMPLATE.md",
    "factions/README.md",
    "CANON-CHANGELOG.md",
    "roles.json",
)
BOOK_ROLES = {
    "roles": {
        "founder": {"title": "Owner", "perms": ["*"]},
        "writer": {"title": "Writer", "perms": ["script.write"]},
        "penciller": {"title": "Penciller", "perms": ["panels.write"]},
        "inker": {"title": "Inker", "perms": ["panels.write"]},
        "colorist": {"title": "Colorist", "perms": ["panels.write"]},
        "letterer": {"title": "Letterer", "perms": ["lettering.write"]},
    },
    "members": {"Owner": {"role": "founder"}},
}
CANON_ROLES = {
    "roles": {
        "founder": {"title": "Owner", "perms": ["*"]},
        "writer": {"title": "Writer", "perms": ["lore.propose"]},
    },
    "members": {"Owner": {"role": "founder"}},
}
CANON_SCRIPT = """# Issue 01: Fixture

Status: script
Page count: 1
Canon references (character and faction IDs): {refs}
Game tie-in (class, ability, level), if any:

## Page 1
### Panel 1
- Shot / framing: Fixture shot.
- Action: Fixture action.
- Caption: Fixture caption.
- Dialogue (CHARACTER):
- SFX:
- Art notes: Fixture art note.
"""
CANON_SCRIPT_TWO = """# Issue 02: Fixture

Status: script
Page count: 1
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Page 1
### Panel 1
- Shot / framing: Fixture shot.
- Action: Fixture action.
"""
LETTERING = """# Lettering: issue-01

## Page 1
### Panel 1
- Captions: Fixture caption.
"""
LIVE_CHANGELOG = """# Canon Changelog

## 2026-12-16
- Change: Added characters/vacua.md (CHR-001) and factions/ashen.md.
- Approved by: KingVacua
"""
LIVE_CANON_FILES = {
    "CANON-CHANGELOG.md": LIVE_CHANGELOG,
    "characters/_TEMPLATE.md": "# Character Name\n\nCanon ID: CHR-000\n",
    "characters/vacua.md": "# Vacua\n\nStatus: approved\nCanon ID: CHR-001\n",
    "factions/README.md": "# Factions\n",
    "factions/ashen.md": "# Ashen\n\nName: Ashen\n",
}
LIVE_SCRIPT = """# Issue 01: Fixture

Status: script
Page count: 1
Canon references (character and faction IDs): {refs}
Game tie-in (class, ability, level), if any:

## Summary
Fixture summary.

## Page 1
### Panel 1
- Shot / framing: Fixture shot.
- Action: Fixture action.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""


def make_zip(prefix, mapping):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for rel, content in mapping.items():
            archive.writestr(f"{prefix}/{rel}", content)
    return data.getvalue()


def make_raw_zip(entries):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for item in entries:
            if len(item) == 2:
                name, content = item
                archive.writestr(name, content)
            else:
                _name, content, info = item
                archive.writestr(info, content)
    return data.getvalue()


def symlink_entry_info(name, target):
    info = zipfile.ZipInfo(name)
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    return info


def unreadable(path):
    path.chmod(0)
    return path


def already_oversized(path):
    path.write_bytes(b"x")
    with open(path, "r+b") as handle:
        handle.truncate(8 * 1024 * 1024 + 1)


class FixtureCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.outside = self.base / "outside"
        self.outside.mkdir()

    def run_script(self, script, cwd, args=(), env_extra=None, seed=None):
        env = os.environ.copy()
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        for key in ENV_KEYS:
            env.pop(key, None)
        if env_extra:
            env.update(env_extra)
        if seed is not None:
            env["PYTHONHASHSEED"] = str(seed)
            return subprocess.run(
                [sys.executable, str(script), *args],
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return run_python_script(script, cwd, args=args, env=env)

    def assert_plain_failure(self, result, names, label="output"):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        text = result.stdout + result.stderr
        self.assertNotIn("Traceback", text)
        for name in names:
            self.assertIn(name, result.stdout, label)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertTrue(lines, result.stdout)
        self.assertTrue(
            all(
                line.startswith(("Error:", "- ", "1 problem", "2 problem",
                                 "3 problem", "4 problem", "5 problem"))
                or "problem(s):" in line
                for line in lines
            ),
            result.stdout,
        )

    def new_dir(self, prefix):
        return Path(tempfile.mkdtemp(dir=self.base, prefix=prefix + "-"))

    def make_wiring_repo(self):
        root = self.new_dir("wiring")
        workflows = root / ".github" / "workflows"
        workflows.mkdir(parents=True)
        (root / "scripts").mkdir()
        (root / "tests").mkdir()
        (workflows / "ci.yml").write_text(
            "name: ci\n"
            "jobs:\n"
            "  checks:\n"
            "    steps:\n"
            "      - run: python scripts/check_a.py\n"
            "      - run: python -m unittest discover -s tests -v\n",
            encoding="utf-8",
        )
        (root / "scripts" / "check_a.py").write_text(
            "print('OK')\n", encoding="utf-8"
        )
        (root / "scripts" / "new_issue.py").write_text(
            "print('tool')\n", encoding="utf-8"
        )
        (root / "tests" / "test_ok.py").write_text(
            "# test\n", encoding="utf-8"
        )
        return root

    def make_readiness_book(self):
        root = self.new_dir("book")
        (root / "script" / "issue-01").mkdir(parents=True)
        (root / "panels" / "issue-01").mkdir(parents=True)
        (root / "lettering").mkdir(parents=True)
        (root / "roles.json").write_text(
            json.dumps(BOOK_ROLES), encoding="utf-8"
        )
        (root / "script" / "issue-01" / "script.md").write_text(
            CANON_SCRIPT.format(refs="CHR-001"), encoding="utf-8"
        )
        (root / "panels" / "issue-01" / "issue-01_p01_colors.png").write_bytes(
            b"fixture image bytes"
        )
        (root / "lettering" / "issue-01.md").write_text(
            LETTERING, encoding="utf-8"
        )
        return root

    def make_readiness_archive(self, extra=None, omit_roles=False, roles=None):
        mapping = {
            "characters/vacua.md": "# Vacua\n\nCanon ID: CHR-001\n",
            "factions/ashen.md": "# Ashen\n",
            "roles.json": json.dumps(CANON_ROLES if roles is None else roles),
        }
        if omit_roles:
            mapping.pop("roles.json")
        if extra:
            mapping.update(extra)
        return make_zip("VacuaInterval-Canon-main", mapping)

    def readiness_env(self, archive_path):
        path = Path(archive_path).absolute()
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() and not path.is_symlink():
            path.write_bytes(self.make_readiness_archive())
        return {"CANON_ARCHIVE_URL": path.as_uri()}

    def make_canon_ref_repo(self):
        root = self.new_dir("refbook")
        (root / "script" / "issue-01").mkdir(parents=True)
        (root / "script" / "issue-01" / "script.md").write_text(
            CANON_SCRIPT.format(refs="CHR-001"), encoding="utf-8"
        )
        archive = self.base / "ref-canon.zip"
        archive.write_bytes(
            make_zip(
                "VacuaInterval-Canon-main",
                {
                    "characters/vacua.md": "# Vacua\n\nCanon ID: CHR-001\n",
                    "factions/ashen.md": "# Ashen\n",
                    "roles.json": json.dumps(CANON_ROLES),
                },
            )
        )
        return root, archive

    def make_sources_zips(self):
        book = self.base / "book-source.zip"
        canon = self.base / "canon-source.zip"
        book.write_bytes(
            make_zip(
                "VacuaInterval-main",
                {path: "placeholder\n" for path in BOOK_PATHS},
            )
        )
        canon.write_bytes(
            make_zip(
                "VacuaInterval-Canon-main",
                {path: "placeholder\n" for path in CANON_SOURCE_PATHS},
            )
        )
        return book, canon

    def make_live_repo(self):
        canon = self.new_dir("live-canon")
        for rel, text in LIVE_CANON_FILES.items():
            path = canon / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        book = self.new_dir("live-book")
        issue = book / "script" / "issue-01"
        issue.mkdir(parents=True)
        (issue / "script.md").write_text(
            LIVE_SCRIPT.format(
                refs="characters/vacua.md (CHR-001), factions/ashen.md"
            ),
            encoding="utf-8",
        )
        return book, canon


class TestHardeningArgumentsAndDeterminism(FixtureCase):
    def test_bad_arguments_one_plain_error_line(self):
        cases = (
            (WIRING, ("--bogus",), "Usage:"),
            (READINESS, ("--bogus",), "Usage:"),
            (CANON_REF, ("--bogus",), "Usage:"),
            (CANON_SOURCES, ("--bogus",), "Usage:"),
            (CANON_LIVE, ("--bogus",), "Usage:"),
            (CANON_LIVE, ("--canon",), "Usage:"),
            (CANON_LIVE, ("--canon", "",), "Usage:"),
            (CANON_LIVE, ("a", "b"), "Usage:"),
            (CANON_LIVE, ("--help", "--bogus"), "Usage:"),
        )
        for script, args, unexpected in cases:
            with self.subTest(script=script.name, args=args):
                result = self.run_script(script, self.base, args=args)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertTrue(lines[0].startswith("Error:"), lines[0])
                self.assertNotIn(unexpected, result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_help_is_plain_and_ok(self):
        for script in (WIRING, READINESS, CANON_REF, CANON_SOURCES, CANON_LIVE):
            with self.subTest(script=script.name):
                result = self.run_script(script, self.base, args=("--help",))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("Usage", result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_all_checks_are_deterministic_across_hash_seeds(self):
        wiring_root = self.make_wiring_repo()
        readiness_book = self.make_readiness_book()
        ref_root, ref_archive = self.make_canon_ref_repo()
        book_zip, canon_zip = self.make_sources_zips()
        live_book, live_canon = self.make_live_repo()
        cases = (
            (WIRING, wiring_root, (), None),
            (
                READINESS,
                readiness_book,
                (),
                self.readiness_env(self.base / "ready.zip"),
            ),
            (CANON_REF, ref_root, (), {"CANON_ARCHIVE_URL": ref_archive.as_uri()}),
            (
                CANON_SOURCES,
                self.base,
                (),
                {
                    "VACUAINTERVAL_ARCHIVE_URL": book_zip.as_uri(),
                    "CANON_ARCHIVE_URL": canon_zip.as_uri(),
                },
            ),
            (CANON_LIVE, live_book, ("--canon", str(live_canon)), None),
        )
        for script, cwd, args, env in cases:
            with self.subTest(script=script.name):
                first = self.run_script(script, cwd, args, env, seed=0)
                second = self.run_script(script, cwd, args, env, seed=12345)
                self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
                self.assertEqual(first.stdout, second.stdout)

    def test_checks_do_not_modify_inputs_or_write_bytecode(self):
        wiring_root = self.make_wiring_repo()
        readiness_book = self.make_readiness_book()
        ref_root, ref_archive = self.make_canon_ref_repo()
        book_zip, canon_zip = self.make_sources_zips()
        live_book, live_canon = self.make_live_repo()
        ready_archive = self.base / "ready.zip"
        ready_archive.write_bytes(self.make_readiness_archive())
        cases = (
            (WIRING, wiring_root, (), None),
            (
                READINESS,
                readiness_book,
                (),
                {"CANON_ARCHIVE_URL": ready_archive.as_uri()},
            ),
            (CANON_REF, ref_root, (), {"CANON_ARCHIVE_URL": ref_archive.as_uri()}),
            (
                CANON_SOURCES,
                self.base,
                (),
                {
                    "VACUAINTERVAL_ARCHIVE_URL": book_zip.as_uri(),
                    "CANON_ARCHIVE_URL": canon_zip.as_uri(),
                },
            ),
            (CANON_LIVE, live_book, ("--canon", str(live_canon)), None),
        )
        roots = (
            wiring_root,
            readiness_book,
            ref_root,
            self.base,
            live_book,
            live_canon,
        )

        def snapshot():
            files = {}
            for root in roots:
                for path in sorted(root.rglob("*")):
                    rel = (root, path.relative_to(root).as_posix())
                    if path.is_symlink():
                        files[rel] = ("link", os.readlink(path))
                    elif path.is_dir():
                        files[rel] = ("dir", stat.S_IMODE(path.stat().st_mode))
                    elif path.is_file():
                        files[rel] = (
                            "file",
                            path.read_bytes(),
                            stat.S_IMODE(path.stat().st_mode),
                        )
            return files

        before = snapshot()
        for script, cwd, args, env in cases:
            with self.subTest(script=script.name):
                result = self.run_script(script, cwd, args, env)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(before, snapshot())
        for root in roots:
            self.assertFalse(any(root.rglob("__pycache__")), root)
            self.assertFalse((root / "build").exists(), root)


class TestWiringHardening(FixtureCase):
    def test_symlinked_and_broken_workflow_files_fail_and_other_errors_show(self):
        root = self.make_wiring_repo()
        target = self.outside / "evil.yml"
        target.write_text(
            "name: evil\n# scripts/check_a.py\n", encoding="utf-8"
        )
        (root / ".github" / "workflows" / "evil.yml").symlink_to(target)
        (root / ".github" / "workflows" / "blank.yml").write_bytes(b"")
        (root / ".github" / "workflows" / "bad.yml").write_bytes(b"\xff\xfe")
        (root / "scripts" / "extra_check.py").write_bytes(b"")
        result = self.run_script(WIRING, root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        for name in (
            ".github/workflows/evil.yml",
            ".github/workflows/blank.yml",
            ".github/workflows/bad.yml",
            "scripts/extra_check.py",
        ):
            self.assertIn(name, result.stdout)
        self.assertTrue(
            all(line.startswith("Error:") for line in result.stdout.splitlines()),
            result.stdout,
        )

    def test_unreadable_oversized_and_symlinked_scripts_and_tests_fail(self):
        root = self.make_wiring_repo()
        unreadable(root / ".github" / "workflows" / "ci.yml")
        (root / ".github" / "workflows" / "huge.yml").write_bytes(b"x")
        with open(root / ".github" / "workflows" / "huge.yml", "r+b") as handle:
            handle.truncate(8 * 1024 * 1024 + 1)
        (root / "scripts" / "blank_check.py").write_bytes(b"")
        (root / "scripts" / "link_check.py").symlink_to(
            self.outside / "missing.py"
        )
        (root / "tests" / "test_link.py").symlink_to(
            self.outside / "test_outside.py"
        )
        result = self.run_script(WIRING, root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        for name in (
            ".github/workflows/ci.yml",
            ".github/workflows/huge.yml",
            "scripts/blank_check.py",
            "scripts/link_check.py",
            "tests/test_link.py",
        ):
            self.assertIn(name, result.stdout)

    def test_symlinked_workflow_and_tests_folders_fail(self):
        root = self.make_wiring_repo()
        workflows = root / ".github" / "workflows"
        for path in workflows.iterdir():
            path.unlink()
        workflows.rmdir()
        outside_workflows = self.outside / "workflows"
        outside_workflows.mkdir()
        (outside_workflows / "ci.yml").write_text(
            "run: python -m unittest discover -s tests\n", encoding="utf-8"
        )
        workflows.symlink_to(outside_workflows)
        tests_dir = root / "tests"
        for path in tests_dir.iterdir():
            path.unlink()
        tests_dir.rmdir()
        outside_tests = self.outside / "tests"
        outside_tests.mkdir()
        (outside_tests / "test_outside.py").write_text(
            "pass\n", encoding="utf-8"
        )
        tests_dir.symlink_to(outside_tests)
        result = self.run_script(WIRING, root)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(".github/workflows", result.stdout)
        self.assertIn("tests", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)


class TestCanonRefHardening(FixtureCase):
    def run_ref(self, root, archive):
        return self.run_script(
            CANON_REF,
            root,
            env_extra={"CANON_ARCHIVE_URL": archive.as_uri()},
        )

    def test_broken_script_inputs_fail_and_name_the_file(self):
        mutations = (
            ("missing", lambda p: (p.parent / "notes.txt").write_text("x", encoding="utf-8") and p.unlink()),
            ("empty", lambda p: p.write_bytes(b"")),
            ("invalid utf8", lambda p: p.write_bytes(b"\xff\xfe")),
            ("wrong type", lambda p: (p.unlink(), p.mkdir())),
            ("symlink", lambda p: (p.unlink(), p.symlink_to(self.outside / "x"))),
            ("unreadable", lambda p: unreadable(p)),
            ("oversized", already_oversized),
            ("control", lambda p: p.write_text("# Issue 01\n\nStatus: script\n\x01bad\n")),
            ("long line", lambda p: p.write_text("# Issue 01\n\n" + "x" * 2100 + "\n")),
        )
        for label, mutate in mutations:
            with self.subTest(label=label):
                root, archive = self.make_canon_ref_repo()
                script = root / "script" / "issue-01" / "script.md"
                mutate(script)
                result = self.run_ref(root, archive)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("script/issue-01/script.md", result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_bad_script_fields_and_ids_fail(self):
        values = (
            "Canon references",
            "Canon references: null",
            "Canon references: [CHR-001]",
            "Canon references: CHR-01",
            "Canon references: café",
            "Canon references: \x01",
        )
        for value in values:
            with self.subTest(value=value):
                root, archive = self.make_canon_ref_repo()
                script = root / "script" / "issue-01" / "script.md"
                text = CANON_SCRIPT.format(refs="none")
                text = text.replace(
                    "Canon references (character and faction IDs): none", value
                )
                script.write_text(text, encoding="utf-8")
                result = self.run_ref(root, archive)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("script/issue-01/script.md", result.stdout)
        root, archive = self.make_canon_ref_repo()
        script = root / "script" / "issue-01" / "script.md"
        script.write_text(
            CANON_SCRIPT.format(refs="none")
            + "Canon references (character and faction IDs): none\n",
            encoding="utf-8",
        )
        result = self.run_ref(root, archive)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("duplicated", result.stdout)

    def test_broken_and_hostile_archives_fail_plainly(self):
        cases = {}
        cases["empty"] = b""
        cases["corrupt"] = b"not a zip"
        root, _archive = self.make_canon_ref_repo()
        archive_dir = self.base / "archives"
        archive_dir.mkdir()
        for label, data in cases.items():
            path = archive_dir / f"{label}.zip"
            path.write_bytes(data)
            with self.subTest(label=label):
                result = self.run_ref(root, path)
                self.assert_plain_failure(result, [path.as_uri()])
        missing = archive_dir / "missing.zip"
        result = self.run_ref(root, missing)
        self.assert_plain_failure(result, ["missing.zip"])
        unreadable_path = archive_dir / "unreadable.zip"
        unreadable_path.write_bytes(self.make_readiness_archive())
        unreadable(unreadable_path)
        result = self.run_ref(root, unreadable_path)
        self.assert_plain_failure(result, ["unreadable.zip"])
        link = archive_dir / "link.zip"
        link.symlink_to(self.base / "ready.zip")
        result = self.run_ref(root, link)
        self.assert_plain_failure(result, ["link.zip"])
        huge = archive_dir / "huge.zip"
        with open(huge, "wb") as handle:
            handle.truncate(64 * 1024 * 1024 + 1)
        result = self.run_ref(root, huge)
        self.assert_plain_failure(result, ["huge.zip"])

        hostile = (
            (
                "empty entry",
                [("VacuaInterval-Canon-main/characters/empty.md", b"")],
                "characters/empty.md",
            ),
            (
                "invalid utf8 entry",
                [("VacuaInterval-Canon-main/characters/bad.md", b"\xff\xfe")],
                "characters/bad.md",
            ),
            (
                "missing id",
                [("VacuaInterval-Canon-main/characters/noid.md", b"# No id\n")],
                "characters/noid.md",
            ),
            (
                "bad id",
                [("VacuaInterval-Canon-main/characters/bad.md", b"Canon ID: CHR-01\n")],
                "characters/bad.md",
            ),
            (
                "template id",
                [("VacuaInterval-Canon-main/characters/t.md", b"Canon ID: CHR-000\n")],
                "characters/t.md",
            ),
            (
                "duplicate id field",
                [
                    (
                        "VacuaInterval-Canon-main/characters/dup.md",
                        b"Canon ID: CHR-001\nCanon ID: CHR-001\n",
                    )
                ],
                "characters/dup.md",
            ),
            (
                "unicode id",
                [
                    (
                        "VacuaInterval-Canon-main/characters/uni.md",
                        "Canon ID: CHR-00é\n".encode("utf-8"),
                    )
                ],
                "characters/uni.md",
            ),
            (
                "long entry line",
                [
                    (
                        "VacuaInterval-Canon-main/characters/long.md",
                        ("Canon ID: CHR-001\n" + "x" * 2100 + "\n").encode(),
                    )
                ],
                "characters/long.md",
            ),
            (
                "oversized entry",
                [
                    (
                        "VacuaInterval-Canon-main/characters/huge.md",
                        b"x" * (8 * 1024 * 1024 + 1),
                    )
                ],
                "huge.md",
            ),
        )
        for label, entries, expected in hostile:
            with self.subTest(label=label):
                path = archive_dir / "hostile.zip"
                path.write_bytes(make_raw_zip(entries))
                result = self.run_ref(root, path)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(expected, result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)

        structural = (
            (
                "traversal",
                [("VacuaInterval-Canon-main/../evil.md", "x")],
                "invalid archive",
            ),
            (
                "symlink",
                [
                    (
                        "VacuaInterval-Canon-main/characters/link.md",
                        "x",
                        symlink_entry_info(
                            "VacuaInterval-Canon-main/characters/link.md",
                            "/etc/passwd",
                        ),
                    )
                ],
                "symlink",
            ),
            (
                "control name",
                [("VacuaInterval-Canon-main/characters/a\x01.md", "x")],
                "control characters",
            ),
            (
                "unicode name",
                [("VacuaInterval-Canon-main/characters/café.md", "x")],
                "unsupported characters",
            ),
        )
        for label, entries, expected in structural:
            with self.subTest(label=label):
                path = archive_dir / "structural.zip"
                path.write_bytes(make_raw_zip(entries))
                result = self.run_ref(root, path)
                self.assert_plain_failure(result, [path.as_uri()])
                self.assertIn(expected, result.stdout)

        dup_path = archive_dir / "duplicate.zip"
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            dup_path.write_bytes(
                make_raw_zip(
                    [
                        ("VacuaInterval-Canon-main/characters/v.md", "Canon ID: CHR-001\n"),
                        ("VacuaInterval-Canon-main/characters/v.md", "Canon ID: CHR-001\n"),
                    ]
                )
            )
        result = self.run_ref(root, dup_path)
        self.assert_plain_failure(result, [dup_path.as_uri()])
        self.assertIn("duplicate", result.stdout)

    def test_one_broken_issue_does_not_stop_other_issue_checks(self):
        root, archive = self.make_canon_ref_repo()
        (root / "script" / "issue-01" / "script.md").write_bytes(b"")
        second = root / "script" / "issue-02"
        second.mkdir()
        (second / "script.md").write_text(
            CANON_SCRIPT_TWO.format().replace(
                "Canon references (character and faction IDs): none",
                "Canon references (character and faction IDs): CHR-999",
            ),
            encoding="utf-8",
        )
        result = self.run_ref(root, archive)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("script/issue-01/script.md", result.stdout)
        self.assertIn("CHR-999", result.stdout)
        self.assertIn("script/issue-02/script.md", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)


class TestCanonSourcesHardening(FixtureCase):
    def run_sources(self, book_url, canon_url):
        return self.run_script(
            CANON_SOURCES,
            self.base,
            env_extra={
                "VACUAINTERVAL_ARCHIVE_URL": book_url,
                "CANON_ARCHIVE_URL": canon_url,
            },
        )

    def test_broken_archive_files_fail_one_plain_line_and_other_repo_checked(self):
        book_zip, canon_zip = self.make_sources_zips()
        cases = (
            ("empty", b""),
            ("corrupt", b"not a zip"),
        )
        for label, data in cases:
            with self.subTest(label=label):
                bad = self.base / f"{label}.zip"
                bad.write_bytes(data)
                result = self.run_sources(bad.as_uri(), canon_zip.as_uri())
                self.assert_plain_failure(result, [bad.as_uri()])
        missing = self.base / "missing-source.zip"
        result = self.run_sources(missing.as_uri(), canon_zip.as_uri())
        self.assert_plain_failure(result, ["missing-source.zip"])
        link = self.base / "link-source.zip"
        link.symlink_to(book_zip)
        result = self.run_sources(link.as_uri(), canon_zip.as_uri())
        self.assert_plain_failure(result, ["link-source.zip"])
        unreadable_path = self.base / "unreadable-source.zip"
        unreadable_path.write_bytes(book_zip.read_bytes())
        unreadable(unreadable_path)
        result = self.run_sources(unreadable_path.as_uri(), canon_zip.as_uri())
        self.assert_plain_failure(result, ["unreadable-source.zip"])
        huge = self.base / "huge-source.zip"
        with open(huge, "wb") as handle:
            handle.truncate(64 * 1024 * 1024 + 1)
        result = self.run_sources(huge.as_uri(), canon_zip.as_uri())
        self.assert_plain_failure(result, ["huge-source.zip"])

        bad = self.base / "corrupt-source.zip"
        bad.write_bytes(b"not a zip")
        partial_canon = self.base / "partial-canon.zip"
        partial_canon.write_bytes(
            make_zip(
                "VacuaInterval-Canon-main",
                {
                    path: "placeholder\n"
                    for path in CANON_SOURCE_PATHS
                    if path != "BOUNDARIES.md"
                },
            )
        )
        result = self.run_sources(bad.as_uri(), partial_canon.as_uri())
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("corrupt-source.zip", result.stdout)
        self.assertIn("BOUNDARIES.md is missing", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_zero_byte_required_source_fails_like_a_plain_error(self):
        book, canon = self.make_sources_zips()
        mapping = {path: "placeholder\n" for path in BOOK_PATHS}
        mapping["canon/BRAIN.md"] = ""
        empty_source = self.base / "empty-source.zip"
        empty_source.write_bytes(make_zip("VacuaInterval-main", mapping))
        result = self.run_sources(empty_source.as_uri(), canon.as_uri())
        self.assert_plain_failure(
            result, ["KingVacua/VacuaInterval", "canon/BRAIN.md", "is empty"]
        )
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertTrue(lines[0].startswith("Error:"), lines[0])

    def test_hostile_archive_entries_fail_plainly(self):
        _book, canon = self.make_sources_zips()
        entries = (
            "traversal",
            "symlink",
            "duplicate",
            "control",
            "unicode",
            "traversal-dir",
        )
        for label in entries:
            with self.subTest(label=label):
                bad = self.base / f"hostile-{label}.zip"
                if label == "traversal":
                    raw = make_raw_zip([("VacuaInterval-main/../evil.md", "x")])
                elif label == "traversal-dir":
                    raw = make_raw_zip([("VacuaInterval-main/../evil/", b"")])
                elif label == "symlink":
                    raw = make_raw_zip(
                        [
                            (
                                "VacuaInterval-main/canon/BRAIN.md",
                                "x",
                                symlink_entry_info(
                                    "VacuaInterval-main/canon/BRAIN.md",
                                    "/etc/passwd",
                                ),
                            )
                        ]
                    )
                elif label == "duplicate":
                    import warnings

                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        raw = make_raw_zip(
                            [
                                ("VacuaInterval-main/canon/BRAIN.md", "x"),
                                ("VacuaInterval-main/canon/BRAIN.md", "y"),
                            ]
                        )
                elif label == "control":
                    raw = make_raw_zip(
                        [("VacuaInterval-main/canon/bad\x01.md", "x")]
                    )
                else:
                    raw = make_raw_zip(
                        [("VacuaInterval-main/canon/café.md", "x")]
                    )
                bad.write_bytes(raw)
                result = self.run_sources(bad.as_uri(), canon.as_uri())
                self.assert_plain_failure(result, [bad.as_uri()])
                self.assertTrue(
                    result.stdout.startswith("Error:"), result.stdout
                )


class TestReadinessHardening(FixtureCase):
    def run_ready(self, book, archive_path):
        path = Path(archive_path).absolute()
        return self.run_script(
            READINESS,
            book,
            env_extra={"CANON_ARCHIVE_URL": path.as_uri()},
        )

    def test_bad_book_roles_json_fails_plainly(self):
        bad_values = (
            ("missing", None),
            ("empty", b""),
            ("invalid utf8", b"\xff\xfe"),
            ("invalid json", b"{not json"),
            ("duplicate key", b'{"roles": {}, "roles": {}}'),
            ("missing members", json.dumps({"roles": {}}).encode()),
            ("unknown top field", json.dumps({"roles": {}, "members": {}, "x": 1}).encode()),
            (
                "null title",
                json.dumps(
                    {
                        "roles": {"writer": {"title": None, "perms": ["a"]}},
                        "members": {},
                    }
                ).encode(),
            ),
            (
                "number title",
                json.dumps(
                    {
                        "roles": {"writer": {"title": 123, "perms": ["a"]}},
                        "members": {},
                    }
                ).encode(),
            ),
            (
                "numeric text title",
                json.dumps(
                    {
                        "roles": {"writer": {"title": "123", "perms": ["a"]}},
                        "members": {},
                    }
                ).encode(),
            ),
            (
                "unicode title",
                json.dumps(
                    {
                        "roles": {"writer": {"title": "Writé", "perms": ["a"]}},
                        "members": {},
                    }
                ).encode(),
            ),
            (
                "control role",
                json.dumps(
                    {
                        "roles": {"wri\x01ter": {"title": "Writer", "perms": ["a"]}},
                        "members": {},
                    }
                ).encode(),
            ),
            (
                "unknown role field",
                json.dumps(
                    {
                        "roles": {"writer": {"title": "Writer", "perms": ["a"], "x": 1}},
                        "members": {},
                    }
                ).encode(),
            ),
            (
                "wrong perms type",
                json.dumps(
                    {
                        "roles": {"writer": {"title": "Writer", "perms": "a"}},
                        "members": {},
                    }
                ).encode(),
            ),
            (
                "numeric text perm",
                json.dumps(
                    {
                        "roles": {"writer": {"title": "Writer", "perms": ["123"]}},
                        "members": {},
                    }
                ).encode(),
            ),
            (
                "unknown member role",
                json.dumps(
                    {
                        "roles": {"writer": {"title": "Writer", "perms": ["a"]}},
                        "members": {"Owner": {"role": "ghost"}},
                    }
                ).encode(),
            ),
            (
                "bad member name",
                json.dumps(
                    {
                        "roles": {"writer": {"title": "Writer", "perms": ["a"]}},
                        "members": {"Bad Name": {"role": "writer"}},
                    }
                ).encode(),
            ),
            (
                "long title",
                json.dumps(
                    {
                        "roles": {"writer": {"title": "W" * 101, "perms": ["a"]}},
                        "members": {},
                    }
                ).encode(),
            ),
        )
        for label, data in bad_values:
            with self.subTest(label=label):
                book = self.make_readiness_book()
                roles = book / "roles.json"
                if data is None:
                    roles.unlink()
                else:
                    roles.write_bytes(data)
                archive = self.base / "bad-roles.zip"
                archive.write_bytes(self.make_readiness_archive())
                result = self.run_ready(book, archive)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("roles.json", result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_symlinked_unreadable_oversized_and_missing_book_roles(self):
        for label in ("symlink", "unreadable", "oversized"):
            with self.subTest(label=label):
                book = self.make_readiness_book()
                roles = book / "roles.json"
                roles.unlink()
                if label == "symlink":
                    roles.symlink_to(self.outside / "roles.json")
                elif label == "unreadable":
                    roles.write_text(json.dumps(BOOK_ROLES), encoding="utf-8")
                    unreadable(roles)
                else:
                    with open(roles, "wb") as handle:
                        handle.truncate(8 * 1024 * 1024 + 1)
                archive = self.base / "ok.zip"
                archive.write_bytes(self.make_readiness_archive())
                result = self.run_ready(book, archive)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("roles.json", result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_broken_and_hostile_canon_archives_fail_plainly(self):
        book = self.make_readiness_book()
        cases = (
            ("missing", None),
            ("empty", b""),
            ("corrupt", b"not a zip"),
        )
        for label, data in cases:
            with self.subTest(label=label):
                path = self.base / f"archive-{label}.zip"
                if data is not None:
                    path.write_bytes(data)
                result = self.run_ready(book, path)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(path.name, result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
                self.assertTrue(
                    any(line.startswith("Error:") for line in result.stdout.splitlines()),
                    result.stdout,
                )
        path = self.base / "archive-symlink.zip"
        path.symlink_to(self.base / "archive-missing.zip")
        result = self.run_ready(book, path)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(path.name, result.stdout)
        path = self.base / "archive-unreadable.zip"
        path.write_bytes(self.make_readiness_archive())
        unreadable(path)
        result = self.run_ready(book, path)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(path.name, result.stdout)
        path = self.base / "archive-huge.zip"
        with open(path, "wb") as handle:
            handle.truncate(64 * 1024 * 1024 + 1)
        result = self.run_ready(book, path)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(path.name, result.stdout)

    def test_canon_roles_and_entry_faults_fail_and_name_the_entry(self):
        book = self.make_readiness_book()
        archive = self.base / "faults.zip"
        cases = (
            (
                "missing roles",
                make_zip(
                    "VacuaInterval-Canon-main",
                    {
                        "characters/vacua.md": "Canon ID: CHR-001\n",
                        "factions/ashen.md": "# Ashen\n",
                    },
                ),
                "roles.json",
            ),
            (
                "empty roles",
                self.make_readiness_archive(extra={"roles.json": ""}),
                "roles.json",
            ),
            (
                "invalid roles utf8",
                make_zip(
                    "VacuaInterval-Canon-main",
                    {"roles.json": b"\xff\xfe", "characters/vacua.md": "Canon ID: CHR-001\n"},
                ),
                "roles.json",
            ),
            (
                "bad roles field",
                self.make_readiness_archive(
                    roles={"roles": {"writer": {"title": None, "perms": ["x"]}}, "members": {}}
                ),
                "roles.json",
            ),
            (
                "duplicate roles field",
                make_zip(
                    "VacuaInterval-Canon-main",
                    {
                        "roles.json": '{"roles": {}, "roles": {}}',
                        "characters/vacua.md": "Canon ID: CHR-001\n",
                    },
                ),
                "duplicate",
            ),
            (
                "empty character",
                self.make_readiness_archive(extra={"characters/empty.md": ""}),
                "characters/empty.md",
            ),
            (
                "invalid utf8 character",
                self.make_readiness_archive(extra={"characters/bad.md": b"\xff\xfe"}),
                "characters/bad.md",
            ),
            (
                "missing character id",
                self.make_readiness_archive(extra={"characters/noid.md": "# No id\n"}),
                "characters/noid.md",
            ),
            (
                "bad character id",
                self.make_readiness_archive(
                    extra={"characters/bad.md": "Canon ID: CHR-01\n"}
                ),
                "characters/bad.md",
            ),
            (
                "template character id",
                self.make_readiness_archive(
                    extra={"characters/t.md": "Canon ID: CHR-000\n"}
                ),
                "characters/t.md",
            ),
            (
                "unicode character id",
                self.make_readiness_archive(
                    extra={"characters/u.md": "Canon ID: CHR-00é\n".encode()}
                ),
                "characters/u.md",
            ),
            (
                "long character line",
                self.make_readiness_archive(
                    extra={
                        "characters/long.md": "Canon ID: CHR-001\n" + "x" * 2100 + "\n"
                    }
                ),
                "characters/long.md",
            ),
            (
                "oversized character entry",
                make_raw_zip(
                    [
                        ("VacuaInterval-Canon-main/roles.json", json.dumps(CANON_ROLES)),
                        (
                            "VacuaInterval-Canon-main/characters/huge.md",
                            b"x" * (8 * 1024 * 1024 + 1),
                        ),
                    ]
                ),
                "huge.md",
            ),
            (
                "unsafe entry",
                make_raw_zip([("VacuaInterval-Canon-main/../evil.md", "x")]),
                "invalid archive",
            ),
            (
                "symlink entry",
                make_raw_zip(
                    [
                        (
                            "VacuaInterval-Canon-main/characters/link.md",
                            "x",
                            symlink_entry_info(
                                "VacuaInterval-Canon-main/characters/link.md",
                                "/etc/passwd",
                            ),
                        )
                    ]
                ),
                "symlink",
            ),
        )
        for label, data, expected in cases:
            with self.subTest(label=label):
                archive.write_bytes(data)
                result = self.run_ready(book, archive)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(expected, result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
                self.assertTrue(
                    any(line.startswith("Error:") for line in result.stdout.splitlines()),
                    result.stdout,
                )

    def test_broken_script_panels_and_lettering_fail_and_other_issue_checked(self):
        book = self.make_readiness_book()
        archive = self.base / "ready-faults.zip"
        archive.write_bytes(self.make_readiness_archive())
        second = book / "script" / "issue-02"
        second.mkdir()
        (second / "script.md").write_text(
            CANON_SCRIPT_TWO.format(), encoding="utf-8"
        )
        (book / "panels" / "issue-02").mkdir()
        (book / "panels" / "issue-02" / "issue-02_p01_colors.png").write_bytes(
            b"image"
        )
        (book / "lettering" / "issue-02.md").write_text(
            LETTERING.replace("issue-01", "issue-02"), encoding="utf-8"
        )
        (book / "script" / "issue-01" / "script.md").write_bytes(b"")
        (book / "panels" / "issue-01" / "issue-01_p01_colors.png").unlink()
        (book / "panels" / "issue-01" / "issue-01_p01_colors.png").write_bytes(
            b""
        )
        result = self.run_ready(book, archive)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("script/issue-01/script.md", result.stdout)
        self.assertIn("issue-01_p01_colors.png", result.stdout)
        self.assertIn("Issue issue-02", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_broken_roots_and_symlinked_folders_fail_and_name_them(self):
        book = self.make_readiness_book()
        archive = self.base / "ready-roots.zip"
        archive.write_bytes(self.make_readiness_archive())
        (book / "panels" / "issue-01" / "issue-01_p01_colors.png").unlink()
        (book / "panels" / "issue-01" / "issue-01_p01_colors.png").mkdir()
        result = self.run_ready(book, archive)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("issue-01_p01_colors.png", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

        book = self.make_readiness_book()
        (book / "panels" / "issue-01" / "issue-01_p01_colors.png").unlink()
        (book / "panels" / "issue-01" / "issue-01_p01_colors.png").symlink_to(
            self.outside / "art.png"
        )
        (book / "lettering" / "issue-01.md").unlink()
        (book / "lettering" / "issue-01.md").symlink_to(self.outside / "v.md")
        result = self.run_ready(book, archive)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("issue-01_p01_colors.png", result.stdout)
        self.assertIn("lettering/issue-01.md", result.stdout)

        book = self.make_readiness_book()
        (book / "script" / "issue-01" / "script.md").unlink()
        (book / "script" / "issue-01" / "script.md").symlink_to(
            self.outside / "script.md"
        )
        result = self.run_ready(book, archive)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("script/issue-01/script.md", result.stdout)

        book = self.make_readiness_book()
        for name in ("panels", "lettering"):
            folder = book / name
            for child in sorted(folder.rglob("*"), reverse=True):
                if child.is_file():
                    child.unlink()
                elif child.is_dir():
                    child.rmdir()
            folder.rmdir()
            outside = self.outside / f"{name}-outside"
            outside.mkdir()
            folder.symlink_to(outside)
        result = self.run_ready(book, archive)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("panels", result.stdout)
        self.assertIn("lettering", result.stdout)

    def test_bad_script_fields_and_refs_fail_without_skipping_other_issues(self):
        book = self.make_readiness_book()
        archive = self.base / "ready-script.zip"
        archive.write_bytes(self.make_readiness_archive())
        script = book / "script" / "issue-01" / "script.md"
        mutations = (
            "Status: null",
            "Status: 123",
            "Unknown field: value",
            "Canon references (character and faction IDs): null",
            "Canon references (character and faction IDs): CHR-01",
            "Canon references (character and faction IDs): café",
            "Canon references (character and faction IDs): characters/../x.md",
            "Canon references (character and faction IDs)",
        )
        for replacement in mutations:
            with self.subTest(replacement=replacement):
                text = CANON_SCRIPT.format(refs="none").replace(
                    "Canon references (character and faction IDs): none",
                    replacement,
                )
                if replacement.startswith("Status"):
                    text = text.replace("Status: script", replacement)
                if replacement.startswith("Unknown"):
                    text = text.replace(
                        "Game tie-in (class, ability, level), if any:",
                        "Game tie-in (class, ability, level), if any:\n" + replacement,
                    )
                script.write_text(text, encoding="utf-8")
                result = self.run_ready(book, archive)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("script/issue-01/script.md", result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
        script.write_text(
            CANON_SCRIPT.format(refs="none")
            + "Canon references (character and faction IDs): none\n",
            encoding="utf-8",
        )
        result = self.run_ready(book, archive)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("duplicated", result.stdout)
        script.write_text(
            CANON_SCRIPT.format(refs="none").replace(
                "Game tie-in (class, ability, level), if any:",
                "Game tie-in (class, ability, level), if any:\n\x01bad",
            ),
            encoding="utf-8",
        )
        result = self.run_ready(book, archive)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("script/issue-01/script.md", result.stdout)

    def test_unicode_story_prose_is_allowed_and_valid_book_passes(self):
        book = self.make_readiness_book()
        script = book / "script" / "issue-01" / "script.md"
        text = CANON_SCRIPT.format(refs="CHR-001").replace(
            "- Caption: Fixture caption.",
            "- Caption: Café — 世界 okay.",
        )
        script.write_text(text, encoding="utf-8")
        archive = self.base / "ready-unicode.zip"
        archive.write_bytes(self.make_readiness_archive())
        result = self.run_ready(book, archive)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Readiness report", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)


class TestCanonLiveHardening(FixtureCase):
    def run_live(self, book, canon, args=None):
        check_args = args if args is not None else ("--canon", str(canon))
        return self.run_script(CANON_LIVE, book, args=check_args)

    def test_broken_book_markdown_fails_and_other_file_checked(self):
        mutations = (
            ("symlink", lambda p: (p.unlink(), p.symlink_to(self.outside / "x.md"))),
            ("empty", lambda p: p.write_bytes(b"")),
            ("invalid utf8", lambda p: p.write_bytes(b"\xff\xfe")),
            ("unreadable", lambda p: unreadable(p)),
            ("wrong type", lambda p: p.mkdir()),
            ("oversized", already_oversized),
            ("control", lambda p: p.write_text("control \x01 here\n", encoding="utf-8")),
            ("long line", lambda p: p.write_text("x" * 2100 + "\n", encoding="utf-8")),
        )
        for label, mutate in mutations:
            with self.subTest(label=label):
                book, canon = self.make_live_repo()
                broken = book / "docs" / "broken.md"
                broken.parent.mkdir()
                if label != "wrong type":
                    broken.write_text("# Broken\n", encoding="utf-8")
                mutate(broken)
                other = book / "docs" / "other.md"
                other.write_text(
                    "Cites `characters/missing.md`.\n", encoding="utf-8"
                )
                result = self.run_live(book, canon)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("docs/broken.md", result.stdout)
                self.assertIn("docs/other.md", result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_bad_reference_fields_and_paths_fail(self):
        values = (
            "Canon references (character and faction IDs)",
            "Canon references: null",
            "Canon references: [CHR-001]",
            "Canon references: café",
            "Canon references: \x01",
            "Canon references: CHR-01",
            "Canon references: characters/../outside.md",
            "Canon references: bad@ref",
            "Canon references: " + "x" * 501,
        )
        for value in values:
            with self.subTest(value=value):
                book, canon = self.make_live_repo()
                script = book / "script" / "issue-01" / "script.md"
                text = LIVE_SCRIPT.format(refs="none").replace(
                    "Canon references (character and faction IDs): none", value
                )
                script.write_text(text, encoding="utf-8")
                result = self.run_live(book, canon)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("script/issue-01/script.md", result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
        book, canon = self.make_live_repo()
        script = book / "script" / "issue-01" / "script.md"
        script.write_text(
            LIVE_SCRIPT.format(refs="none")
            + "Canon references (character and faction IDs): none\n",
            encoding="utf-8",
        )
        result = self.run_live(book, canon)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("duplicated", result.stdout)

    def test_broken_canon_files_and_folders_fail(self):
        mutations = (
            ("symlink file", lambda canon: (canon / "characters" / "vacua.md").unlink() or (canon / "characters" / "vacua.md").symlink_to(self.outside / "vacua.md")),
            ("empty file", lambda canon: (canon / "characters" / "vacua.md").write_bytes(b"")),
            ("invalid utf8", lambda canon: (canon / "characters" / "vacua.md").write_bytes(b"\xff\xfe")),
            ("unreadable file", lambda canon: unreadable(canon / "characters" / "vacua.md")),
            ("wrong type entry", lambda canon: ((canon / "characters" / "vacua.md").unlink(), (canon / "characters" / "vacua.md").mkdir())),
            ("symlink folder", lambda canon: (shutil_rmtree(canon / "characters"), (canon / "characters").symlink_to(self.outside))),
            ("missing changelog", lambda canon: (canon / "CANON-CHANGELOG.md").unlink()),
            ("empty changelog", lambda canon: (canon / "CANON-CHANGELOG.md").write_bytes(b"")),
            ("changelog symlink", lambda canon: ((canon / "CANON-CHANGELOG.md").unlink(), (canon / "CANON-CHANGELOG.md").symlink_to(self.outside / "c.md"))),
            ("changelog control", lambda canon: (canon / "CANON-CHANGELOG.md").write_text("ok\n\x01bad\n", encoding="utf-8")),
        )
        for label, mutate in mutations:
            with self.subTest(label=label):
                book, canon = self.make_live_repo()
                mutate(canon)
                result = self.run_live(book, canon)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
                self.assertTrue(result.stdout.strip())
                self.assertTrue(
                    "problem(s):" in result.stdout or "Error:" in result.stdout,
                    result.stdout,
                )

    def test_bad_canon_ids_and_entry_text_fail(self):
        contents = (
            "# Vacua\n",
            "Canon ID: \n",
            "Canon ID: CHR-01\n",
            "Canon ID: CHR-000\n",
            "Canon ID: 123\n",
            "Canon ID: CHR-00é\n",
            "Canon ID: CHR-001\nCanon ID: CHR-001\n",
            "Canon ID: CHR-001\n" + "x" * 2100 + "\n",
            "Canon ID: CHR-001\x01\n",
        )
        for content in contents:
            with self.subTest(content=content[:40]):
                book, canon = self.make_live_repo()
                (canon / "characters" / "vacua.md").write_text(
                    content, encoding="utf-8"
                )
                result = self.run_live(book, canon)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("characters/vacua.md", result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
        book, canon = self.make_live_repo()
        (canon / "characters" / "copy.md").write_text(
            "Canon ID: CHR-001\n", encoding="utf-8"
        )
        result = self.run_live(book, canon)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("duplicated", result.stdout)

    def test_explicit_bad_canon_paths_fail_plainly(self):
        book, canon = self.make_live_repo()
        empty_dir = self.base / "empty-canon"
        empty_dir.mkdir()
        not_dir = self.base / "not-dir"
        not_dir.write_text("x", encoding="utf-8")
        link = self.base / "canon-link"
        link.symlink_to(canon)
        cases = (
            (not_dir, "not a directory"),
            (empty_dir, "does not contain"),
            (link, "symlink"),
        )
        for path, expected in cases:
            with self.subTest(path=path.name):
                result = self.run_live(book, path)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                lines = result.stdout.strip().splitlines()
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertTrue(lines[0].startswith("Error:"), lines[0])
                self.assertIn(expected, result.stdout)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
        unreadable(canon)
        result = self.run_live(book, canon)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("permission denied", result.stdout)
        canon.chmod(0o755)
        result = self.run_live(book, canon, args=("missing",))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("not available", result.stdout)


def shutil_rmtree(path):
    for child in sorted(Path(path).rglob("*"), reverse=True):
        if child.is_file() or child.is_symlink():
            child.unlink()
        elif child.is_dir():
            child.rmdir()
    Path(path).rmdir()


if __name__ == "__main__":
    unittest.main()
