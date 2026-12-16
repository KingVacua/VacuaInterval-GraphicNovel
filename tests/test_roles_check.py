"""Tests for scripts/roles_check.py, the roles.json permission check."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "roles_check.py"


def sample_roles():
    return {
        "roles": {
            "founder": {"title": "Vacua (Owner)", "perms": ["*"]},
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
            "Alex": {"role": "writer"},
            "Dana": {"role": "penciller"},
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
    def run_check(root, actor, *files):
        return subprocess.run(
            [sys.executable, str(CHECK), "--actor", actor, *files],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_allowed_change_passes(self):
        root = self.make_repo()
        result = self.run_check(
            root, "Alex", "script/issue-01/script.md", "story-bible/arc-01.md"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("role check passed", result.stdout)

    def test_founder_can_change_rest_of_repo(self):
        root = self.make_repo()
        result = self.run_check(root, "KingVacua", "scripts/roles_check.py", "README.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_change_outside_area_fails_and_names_person(self):
        root = self.make_repo()
        result = self.run_check(
            root, "Alex", "panels/issue-01/issue-01_p01_inks.png"
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("may not change", result.stdout)
        self.assertIn("Alex", result.stdout)
        self.assertIn("panels/", result.stdout)
        self.assertIn("Dana (penciller)", result.stdout)
        self.assertIn("KingVacua (founder)", result.stdout)

    def test_files_from_file(self):
        root = self.make_repo()
        listing = root / "changed.txt"
        listing.write_text("lettering/issue-01/letters.md\n", encoding="utf-8")
        result = subprocess.run(
            [
                sys.executable,
                str(CHECK),
                "--actor",
                "Alex",
                "--files-from",
                "changed.txt",
            ],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("lettering/", result.stdout)

    def test_bad_files_from_path_refused(self):
        root = self.make_repo()
        for bad in ("../outside.txt", "sub/list.txt", "/etc/passwd", "-bad.txt", "a\\b.txt"):
            result = subprocess.run(
                [
                    sys.executable,
                    str(CHECK),
                    "--actor",
                    "KingVacua",
                    f"--files-from={bad}",
                ],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("invalid path", result.stdout, bad)

    def test_bad_changed_file_refused(self):
        root = self.make_repo()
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

    def test_bad_root_refused(self):
        root = self.make_repo()
        for bad in ("..", "../outside", "sub/dir", "-x"):
            result = subprocess.run(
                [
                    sys.executable,
                    str(CHECK),
                    "--actor",
                    "KingVacua",
                    f"--root={bad}",
                ],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("invalid path", result.stdout, bad)

    def test_unknown_actor_fails(self):
        root = self.make_repo()
        result = self.run_check(root, "Nobody", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Nobody", result.stdout)
        self.assertIn("not listed", result.stdout)

    def test_missing_role_fails(self):
        roles = sample_roles()
        del roles["roles"]["letterer"]
        root = self.make_repo(roles=roles)
        result = self.run_check(root, "KingVacua", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing role 'letterer'", result.stdout)

    def test_missing_area_fails(self):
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
        root = self.make_repo(roles=roles)
        result = self.run_check(root, "KingVacua", "script/issue-01/script.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Sam", result.stdout)
        self.assertIn("missing role 'editor'", result.stdout)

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


if __name__ == "__main__":
    unittest.main()
