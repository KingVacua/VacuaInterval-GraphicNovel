from pathlib import Path


def patch_docs():
    path = Path("docs/FIRST-ISSUE.md")
    text = path.read_text(encoding="utf-8")
    assert "OK: all 13 checks passed" in text
    text = text.replace("OK: all 13 checks passed", "OK: all 14 checks passed", 1)
    addition = """## 9. Check one issue

Run:

```text
python scripts/issue_status.py --issue 1
```

It prints one plain line for each fact about issue 1: pages and panels found,
panels with script, panels with pencil, ink and color art, panels with
lettering, canon references and whether they match canon, and whether the
preview would build now. Then it prints exactly one `Next:` line with the one
next thing to do and the exact command or file path. Run it with no issue
number to list every issue:

```text
python scripts/issue_status.py
```

Add `--json` for machine-readable output. A missing or malformed issue folder
prints one plain refusal line and exits 1. It never writes a file.
"""
    if "## 9. Check one issue" not in text:
        text = text.rstrip("\n") + "\n\n" + addition
    path.write_text(text, encoding="utf-8")


BREAK_FN = '''        def issue_status():
            (self.repo / "script" / "issue-02").write_text(
                "not a folder\\n", encoding="utf-8"
            )
            return "script/issue-02 is not a folder", {}

'''
CASE_FN = '''        def issue_status():
            shutil.rmtree(self.repo / "script")
            return "script/: folder is missing", {}

'''


def patch_audit():
    path = Path("tests/test_check_audit.py")
    text = path.read_text(encoding="utf-8")
    needle = "        def doc_truth():"
    first = text.find(needle)
    assert first != -1
    text = text[:first] + BREAK_FN + text[first:]
    second = text.find(needle, first + len(BREAK_FN) + len(needle))
    assert second != -1
    text = text[:second] + CASE_FN + text[second:]
    old = '            "doc truth": doc_truth,'
    new = '            "issue status": issue_status,\n' + old
    assert text.count(old) == 2
    text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


patch_docs()
patch_audit()
