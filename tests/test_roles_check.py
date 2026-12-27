"""Tests for scripts/roles_check.py, the roles.json permission check."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_issue_support import run_python_script  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "roles_check.py"


def sample_roles():
    return {
        "roles": {
            "founder": {"title": "Vacua (Owner)", "perms": ["*"]},
            "editor": {"title": "Editor", "perms": ["*"]},
            "writer": {
                "title": "Writer",
                "perms": ["script.write", "outline.write", "repo.pr"],
            },
            "penciller": {"title": "Penciller", "perms": ["panels.write", "repo.pr"]},
            "inker": {"title": "Inker", "perms": ["panels.write", "repo.pr"]},
            "colorist": {"title": "Colorist", "perms": ["panels.write", "repo.pr"]},
            "letterer": {"title": "Letterer", "perms": ["lettering.write", "repo.pr"]},
            "guest": {"title": "Observer", "perms": ["repo.read"]},
        },
        "members": {
            "KingVacua": {"role": "founder"},
            "Ada": {"role": "editor"},
            "Alex": {"role": "writer"},
            "Dana": {"role": "penciller"},
            "Ian": {"role": "inker"},
            "Cara": {"role": "colorist"},
            "Lee": {"role": "letterer"},
            "Gus": {"role": "guest"},
            "Sam": {"role": "writer"},
        },
    }


class TestRolesCheck(unittest.TestCase):
    def make_repo(self, roles=None, raw_roles=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        path = root / "roles.json"
        if raw_roles is not None:
            path.write_text(raw_roles, encoding="utf-8")
        else:
            path.write_text(
                json.dumps(roles if roles is not None else sample_roles()),
                encoding="utf-8",
            )
        return root

    @staticmethod
    def run_check(root, actor, *files, env=None):
        run_env = os.environ.copy()
        for key in ("ACTOR", "GITHUB_ACTOR", "BASE_SHA"):
            run_env.pop(key, None)
        if env:
            run_env.update(env)
        run_env["PYTHONDONTWRITEBYTECODE"] = "1"
        return run_python_script(
            CHECK,
            root,
            args=("--actor", actor, *files),
            env=run_env,
        )

    def test_writer_script_change_passes(self):
        root = self.make_repo()
        result = self.run_check(root, "Alex", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("role check passed for Alex", result.stdout)

    def test_issue_scripts_alias_passes_writer(self):
        root = self.make_repo()
        result = self.run_check(root, "Alex", "issues/issue-01/script.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_writer_story_bible_change_passes(self):
        root = self.make_repo()
        result = self.run_check(root, "Alex", "story-bible/arc-01.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_wrong_role_on_script_fails_and_names_allowed(self):
        root = self.make_repo()
        result = self.run_check(root, "Dana", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 1)
        for needle in (
            "script/issue-01/script.md",
            "Dana",
            "penciller",
            "'script.write'",
            "writer",
            "editor",
            "Alex (writer)",
            "KingVacua (founder)",
        ):
            self.assertIn(needle, result.stdout, needle)

    def test_art_folders_allow_the_matching_stage(self):
        root = self.make_repo()
        cases = (
            ("Dana", "panels/issue-01/pencils/issue-01_p01_pencils.png"),
            ("Ian", "panels/issue-01/inks/issue-01_p02_inks.png"),
            ("Cara", "panels/issue-01/colors/issue-01_p03_colors.png"),
            ("Cara", "panels/issue-01/flats/issue-01_p03_flats.png"),
            ("Ian", "panels/issue-01/issue-01_p02_inks.png"),
        )
        for actor, path in cases:
            result = self.run_check(root, actor, path)
            self.assertEqual(result.returncode, 0, path + "\n" + result.stdout)

    def test_art_folder_rejects_other_stage_and_names_it(self):
        root = self.make_repo()
        result = self.run_check(
            root, "Dana", "panels/issue-01/inks/issue-01_p02_inks.png"
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("panels/issue-01/inks/issue-01_p02_inks.png", result.stdout)
        self.assertIn("Dana", result.stdout)
        self.assertIn("'panels.write'", result.stdout)
        self.assertIn("inker", result.stdout)
        self.assertIn("editor", result.stdout)
        self.assertIn("Ian (inker)", result.stdout)

    def test_art_folder_rejects_writer(self):
        root = self.make_repo()
        result = self.run_check(
            root, "Alex", "panels/issue-01/pencils/issue-01_p01_pencils.png"
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("penciller", result.stdout)
        self.assertIn("Dana (penciller)", result.stdout)

    def test_lettering_passes_letterer_and_fails_writer(self):
        root = self.make_repo()
        good = self.run_check(root, "Lee", "lettering/issue-01.md")
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        bad = self.run_check(root, "Alex", "lettering/issue-01.md")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("lettering/issue-01.md", bad.stdout)
        self.assertIn("Alex", bad.stdout)
        self.assertIn("'lettering.write'", bad.stdout)
        self.assertIn("letterer", bad.stdout)
        self.assertIn("Lee (letterer)", bad.stdout)

    def test_story_bible_rejects_letterer(self):
        root = self.make_repo()
        result = self.run_check(root, "Lee", "story-bible/arc-01.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("'outline.write'", result.stdout)
        self.assertIn("writer", result.stdout)

    def test_root_workflows_and_roles_are_editor_or_founder_only(self):
        root = self.make_repo()
        for path in ("roles.json", ".github/workflows/ci.yml", "README.md"):
            good = self.run_check(root, "Ada", path)
            self.assertEqual(good.returncode, 0, path + "\n" + good.stdout)
            owner = self.run_check(root, "KingVacua", path)
            self.assertEqual(owner.returncode, 0, path + "\n" + owner.stdout)
            bad = self.run_check(root, "Alex", path)
            self.assertEqual(bad.returncode, 1, path)
            self.assertIn(path, bad.stdout)
            self.assertIn("Alex", bad.stdout)
            self.assertIn("'*'", bad.stdout)
            self.assertIn("editor", bad.stdout)
            self.assertIn("founder", bad.stdout)
            self.assertIn("Ada (editor)", bad.stdout)
            self.assertIn("KingVacua (founder)", bad.stdout)

    def test_docs_and_tests_allow_any_listed_person(self):
        root = self.make_repo()
        for actor, path in (
            ("Gus", "docs/NOTES.md"),
            ("Gus", "tests/test_notes.py"),
            ("Alex", "docs/NOTES.md"),
            ("Dana", "tests/test_notes.py"),
        ):
            result = self.run_check(root, actor, path)
            self.assertEqual(result.returncode, 0, actor + " " + path + "\n" + result.stdout)

    def test_editor_passes_every_area(self):
        root = self.make_repo()
        paths = (
            "script/issue-01/script.md",
            "issues/issue-01/script.md",
            "story-bible/arc-01.md",
            "panels/issue-01/pencils/issue-01_p01_pencils.png",
            "panels/issue-01/inks/issue-01_p02_inks.png",
            "panels/issue-01/colors/issue-01_p03_colors.png",
            "panels/issue-01/flats/issue-01_p03_flats.png",
            "lettering/issue-01.md",
            "roles.json",
            ".github/workflows/ci.yml",
            "README.md",
            "docs/NOTES.md",
            "tests/test_notes.py",
            "scripts/some_tool.py",
        )
        for path in paths:
            result = self.run_check(root, "Ada", path)
            self.assertEqual(result.returncode, 0, path + "\n" + result.stdout)

    def test_unmapped_file_falls_back_to_editor_only(self):
        root = self.make_repo()
        path = "scripts/some_tool.py"
        good = self.run_check(root, "Ada", path)
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        bad = self.run_check(root, "Alex", path)
        self.assertEqual(bad.returncode, 1)
        for needle in (
            path,
            "Alex",
            "not in the area map",
            "fallback allows editor only",
            "editor",
            "Ada (editor)",
            "'*'",
        ):
            self.assertIn(needle, bad.stdout, needle)
        guest = self.run_check(root, "Gus", path)
        self.assertEqual(guest.returncode, 1)
        self.assertIn("editor only", guest.stdout)

    def test_unlisted_person_fails_by_name(self):
        root = self.make_repo()
        result = self.run_check(root, "Nobody", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 1)
        for needle in (
            "Nobody",
            "script/issue-01/script.md",
            "member 'Nobody' is not listed (missing role)",
            "unlisted person",
            "'script.write'",
            "writer",
            "editor",
            "Alex (writer)",
        ):
            self.assertIn(needle, result.stdout, needle)

    def test_editor_is_required_and_area_permission_is_required(self):
        roles = sample_roles()
        del roles["roles"]["editor"]
        root = self.make_repo(roles=roles)
        result = self.run_check(root, "KingVacua", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing role 'editor'", result.stdout)

        roles = sample_roles()
        roles["roles"]["letterer"]["perms"] = ["repo.pr"]
        root = self.make_repo(roles=roles)
        result = self.run_check(root, "KingVacua", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing area 'lettering/'", result.stdout)
        self.assertIn("lettering.write", result.stdout)

    def test_member_with_missing_role_fails(self):
        roles = sample_roles()
        roles["members"]["Sam"] = {"role": "editor"}
        del roles["roles"]["editor"]
        root = self.make_repo(roles=roles)
        result = self.run_check(root, "KingVacua", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Sam", result.stdout)
        self.assertIn("missing role 'editor'", result.stdout)

    def test_missing_sections_and_perms_fail_named(self):
        for mutate, expected in (
            (lambda roles: roles.pop("roles"), "missing 'roles'"),
            (lambda roles: roles.pop("members"), "missing 'members'"),
            (lambda roles: roles["roles"]["writer"].pop("perms"), "missing permission list 'perms'"),
        ):
            roles = sample_roles()
            mutate(roles)
            root = self.make_repo(roles=roles)
            result = self.run_check(root, "KingVacua", "script/issue-01/script.md")
            self.assertEqual(result.returncode, 1)
            self.assertIn(expected, result.stdout)

    def test_invalid_json_fails(self):
        root = self.make_repo(raw_roles="{")
        result = self.run_check(root, "KingVacua", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("roles.json: invalid JSON", result.stdout)

    def test_missing_roles_json_fails(self):
        root = self.make_repo()
        (root / "roles.json").unlink()
        result = self.run_check(root, "KingVacua", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("roles.json: missing", result.stdout)

    def test_files_from_file_and_env_actor(self):
        root = self.make_repo()
        listing = root / "changed.txt"
        listing.write_text("docs/NOTES.md\n", encoding="utf-8")
        result = subprocess.run(
            [
                sys.executable,
                str(CHECK),
                "--actor",
                "Gus",
                "--files-from",
                "changed.txt",
            ],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Gus", result.stdout)
        env_result = subprocess.run(
            [sys.executable, str(CHECK), "docs/NOTES.md"],
            cwd=root,
            env={**os.environ, "ACTOR": "Gus"},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(env_result.returncode, 0, env_result.stdout + env_result.stderr)

    def test_git_push_and_pull_request_changed_files(self):
        root = self.make_repo()
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True)
        subprocess.run(["git", "add", "roles.json"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=root, check=True)
        base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        (root / "lettering").mkdir()
        (root / "lettering" / "issue-01.md").write_text("# Lettering\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "lettering"], cwd=root, check=True)
        env = os.environ.copy()
        env["BASE_SHA"] = base
        result = subprocess.run(
            [sys.executable, str(CHECK), "--actor", "Lee"],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1 changed file", result.stdout)

    def test_bad_files_from_path_and_bad_changed_file_refused(self):
        root = self.make_repo()
        for bad in ("../outside.txt", "sub/list.txt", "/etc/passwd", "-bad.txt", "a\\b.txt"):
            result = subprocess.run(
                [sys.executable, str(CHECK), "--actor", "KingVacua", f"--files-from={bad}"],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("invalid path", result.stdout, bad)
        for bad in ("../outside", "/etc/passwd", "script/../x", "script\\x", "C:/x", "-bad"):
            result = subprocess.run(
                [sys.executable, str(CHECK), "--actor", "KingVacua", "--", bad],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("invalid changed file", result.stdout, bad)


if __name__ == "__main__":
    unittest.main()
