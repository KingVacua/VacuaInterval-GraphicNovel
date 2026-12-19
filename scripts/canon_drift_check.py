#!/usr/bin/env python3
"""Watch pinned canon source files for upstream drift.

Reads the pinned source list and archive URLs from
scripts/canon_sources_check.py, hashes each pinned file, and compares the
hashes with docs/CANON-BASELINE.json.

Default run prints one plain state line per change and exits 0 on drift.
A missing upstream file prints Missing upstream and exits 1.
--update refreshes the baseline atomically and only when every pinned path
exists upstream. It is the only way the baseline is rewritten.
"""
import datetime
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from panel_spec import (  # noqa: E402
    has_symlink_component,
    is_unreadable_dir,
    is_within,
    safe_read_text,
)
import canon_sources_check as sources  # noqa: E402

BASELINE_REL = Path("docs/CANON-BASELINE.json")
BASELINE_SHOWN = BASELINE_REL.as_posix()
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
PATH_PART_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
METADATA_FIELDS = ("generated_at", "source_urls")
FETCH_TIMEOUT_SECONDS = 120
MAX_FETCH_TIMEOUT_SECONDS = 240
FETCH_TIMEOUT_ENV = "CANON_DRIFT_TIMEOUT"
ISSUE_TITLE = "Canon sources changed upstream"
ISSUE_MARKER = "Canon drift watch managed issue"
ISSUE_LAST_HANDLED_PREFIX = "Last handled: "
ISSUE_RECENT_SECONDS = 15 * 60
ISSUE_STATE_PREFIXES = (
    "Changed: ",
    "Added: ",
    "Removed: ",
    "Missing upstream: ",
)
MAX_ISSUE_PATH_CHARS = 500


class DriftError(Exception):
    """A bad input or baseline for the drift watch."""


def shown_source_url(url):
    if sources._has_control(str(url)):
        return "<url>"
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return "<url>"
    if parsed.scheme == "file":
        return "<local archive>"
    return sources.shown_url(url)


def split_baseline_key(key):
    if not isinstance(key, str) or len(key) > 500:
        return None
    for repo in sorted(sources.REPOS, key=len, reverse=True):
        prefix = repo + "/"
        if not key.startswith(prefix):
            continue
        rel = key[len(prefix):]
        if not rel or rel.startswith("/") or "\\" in rel:
            return None
        parts = rel.split("/")
        if any(
            not part
            or part in (".", "..")
            or not PATH_PART_RE.fullmatch(part)
            for part in parts
        ):
            return None
        return repo, rel
    return None


def parse_baseline_text(text):
    def no_duplicates(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                raise ValueError("duplicate key")
            data[key] = value
        return data

    try:
        data = json.loads(text, object_pairs_hook=no_duplicates)
    except ValueError as exc:
        raise DriftError(
            f"{BASELINE_SHOWN}: invalid JSON: {sources.one_line(exc)}"
        ) from None
    if not isinstance(data, dict):
        raise DriftError(
            f"{BASELINE_SHOWN}: invalid JSON: top level must be an object"
        )
    for field in METADATA_FIELDS:
        if field not in data:
            raise DriftError(
                f"{BASELINE_SHOWN}: missing field '{field}'"
            )
    generated = data["generated_at"]
    if not isinstance(generated, str):
        raise DriftError(
            f"{BASELINE_SHOWN}: invalid JSON: 'generated_at' must be text"
        )
    if not DATE_RE.fullmatch(generated):
        raise DriftError(
            f"{BASELINE_SHOWN}: invalid JSON: 'generated_at' must be "
            "a YYYY-MM-DD date"
        )
    try:
        datetime.date.fromisoformat(generated)
    except ValueError:
        raise DriftError(
            f"{BASELINE_SHOWN}: invalid JSON: 'generated_at' is not a "
            "real date"
        ) from None
    urls = data["source_urls"]
    if not isinstance(urls, dict):
        raise DriftError(
            f"{BASELINE_SHOWN}: invalid JSON: 'source_urls' must be an object"
        )
    for repo in sorted(sources.REPOS):
        if repo not in urls:
            raise DriftError(
                f"{BASELINE_SHOWN}: missing field 'source_urls.{repo}'"
            )
        value = urls[repo]
        if not isinstance(value, str):
            raise DriftError(
                f"{BASELINE_SHOWN}: invalid JSON: "
                f"'source_urls.{repo}' must be text"
            )
        if (
            not value
            or len(value) > 4096
            or sources._has_control(value)
        ):
            raise DriftError(
                f"{BASELINE_SHOWN}: invalid JSON: "
                f"'source_urls.{repo}' must be a plain URL"
            )
    for key in sorted(urls, key=str):
        if key not in sources.REPOS:
            raise DriftError(
                f"{BASELINE_SHOWN}: unknown field in 'source_urls'"
            )
    files = {}
    for key in sorted(data):
        if key in METADATA_FIELDS:
            continue
        if split_baseline_key(key) is None:
            raise DriftError(
                f"{BASELINE_SHOWN}: invalid path key"
            )
        value = data[key]
        if not isinstance(value, str):
            raise DriftError(
                f"{BASELINE_SHOWN}: invalid JSON: hash for "
                "a baseline entry must be text"
            )
        if not SHA256_RE.fullmatch(value):
            raise DriftError(
                f"{BASELINE_SHOWN}: invalid JSON: hash for "
                "a baseline entry must be 64 lowercase hex characters"
            )
        files[key] = value
    return generated, urls, files


def baseline_read_problem(root):
    if has_symlink_component(root, BASELINE_REL):
        return (
            f"{BASELINE_SHOWN}: path is a symlink; "
            "refusing to read outside the repo"
        )
    if not is_within(root, root / BASELINE_REL):
        return f"{BASELINE_SHOWN}: path is outside the repo"
    return None


def baseline_write_problem(root):
    if has_symlink_component(root, BASELINE_REL):
        return (
            f"{BASELINE_SHOWN}: path is a symlink; "
            "refusing to write outside the repo"
        )
    target = root / BASELINE_REL
    if not is_within(root, target):
        return f"{BASELINE_SHOWN}: path is outside the repo"
    docs = root / "docs"
    if not docs.exists():
        return "docs/: folder is missing"
    if not docs.is_dir():
        return "docs: not a folder"
    if is_unreadable_dir(docs):
        return "docs/: cannot read folder: permission denied"
    try:
        docs_mode = docs.stat().st_mode
    except OSError as exc:
        return (
            "docs/: cannot read folder: "
            f"{exc.strerror or 'cannot read'}"
        )
    if (docs_mode & 0o222) == 0:
        return "docs/: cannot write folder: permission denied"
    if os.path.lexists(target) and not target.is_file():
        return f"{BASELINE_SHOWN}: not a regular file"
    return None


def read_baseline(root, required):
    problem = baseline_read_problem(root)
    if problem:
        raise DriftError(problem)
    if not os.path.lexists(root / BASELINE_REL):
        if required:
            raise DriftError(f"{BASELINE_SHOWN}: is missing")
        return None
    text, error = safe_read_text(root, BASELINE_REL)
    if error:
        raise DriftError(error)
    return parse_baseline_text(text)


def pinned_keys():
    keys = []
    for repo in sorted(sources.REPOS):
        for path in sorted(sources.REPOS[repo]["paths"]):
            keys.append(f"{repo}/{path}")
    return sorted(keys)


def fetch_timeout_seconds():
    raw = os.environ.get(FETCH_TIMEOUT_ENV, "").strip()
    if not raw:
        return float(FETCH_TIMEOUT_SECONDS)
    try:
        value = float(raw)
    except ValueError:
        raise DriftError(
            f"{FETCH_TIMEOUT_ENV}: must be a positive number of seconds"
        ) from None
    if not (0 < value <= MAX_FETCH_TIMEOUT_SECONDS):
        raise DriftError(
            f"{FETCH_TIMEOUT_ENV}: must be a positive number of seconds"
        )
    return value


def collect_repo_hashes(fetch_timeout=None):
    if fetch_timeout is None:
        fetch_timeout = fetch_timeout_seconds()
    hashes = {}
    missing = []
    errors = []
    urls = {}
    for repo in sorted(sources.REPOS):
        config = sources.REPOS[repo]
        url = os.environ.get(config["url_env"], "").strip()
        if not url:
            url = config["default_url"]
        urls[repo] = url
        shown = shown_source_url(url)
        try:
            deadline = time.monotonic() + fetch_timeout
            archive_bytes = sources.read_archive_bytes(url, deadline=deadline)
            present = sources.archive_paths(repo, url, archive_bytes)
            wanted = set(config["paths"])
            entries = {}
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
                for info in sorted(
                    archive.infolist(), key=lambda item: item.filename
                ):
                    rel = sources.safe_entry_rel(info.filename)
                    if rel in wanted and not info.is_dir():
                        entries[rel] = info
                for path in sorted(wanted):
                    key = f"{repo}/{path}"
                    if path not in present:
                        missing.append(key)
                        continue
                    if present[path] == 0:
                        errors.append(
                            f"Error: repo source file is empty: "
                            f"{repo}: {path}"
                        )
                        continue
                    info = entries.get(path)
                    if info is None:
                        raise sources.ArchiveError(
                            "archive",
                            f"archive entry '{path}' is missing",
                        )
                    data = archive.read(info)
                    if len(data) != present[path]:
                        raise sources.ArchiveError(
                            "archive",
                            f"archive entry '{path}' has a bad size",
                        )
                    try:
                        data.decode("utf-8")
                    except UnicodeDecodeError:
                        errors.append(
                            f"Error: repo source file is not UTF-8: "
                            f"{repo}: {path}"
                        )
                        continue
                    hashes[key] = hashlib.sha256(data).hexdigest()
        except sources.ArchiveError as exc:
            reason = sources.one_line(exc.message)
            if exc.kind == "unreachable":
                errors.append(
                    f"Error: repo cannot be reached: {repo}: "
                    f"{shown}: {reason}"
                )
            else:
                errors.append(
                    f"Error: repo archive is not usable: {repo}: "
                    f"{shown}: {reason}"
                )
        except Exception as exc:
            errors.append(
                f"Error: repo archive is not usable: {repo}: "
                f"{shown}: invalid archive: {sources.one_line(exc)}"
            )
    return urls, hashes, missing, errors


def state_lines(baseline_files, current_hashes, pinned, missing):
    pinned_set = set(pinned)
    missing_set = set(missing)
    changed = []
    added = []
    removed = []
    for key in sorted(baseline_files):
        if key not in pinned_set:
            removed.append(key)
    for key in sorted(pinned_set):
        if key in missing_set or key not in current_hashes:
            continue
        if key in baseline_files:
            if baseline_files[key] != current_hashes[key]:
                changed.append(key)
        else:
            added.append(key)
    lines = []
    for key in changed:
        lines.append(f"Changed: {key}")
    for key in added:
        lines.append(f"Added: {key}")
    for key in removed:
        lines.append(f"Removed: {key}")
    for key in sorted(missing_set):
        lines.append(f"Missing upstream: {key}")
    return lines


def write_baseline_atomic(root, payload):
    problem = baseline_write_problem(root)
    if problem:
        raise DriftError(problem)
    docs = root / "docs"
    target = root / BASELINE_REL
    try:
        text = (
            json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True)
            + "\n"
        )
    except (TypeError, ValueError) as exc:
        raise DriftError(
            f"{BASELINE_SHOWN}: cannot encode baseline: "
            f"{sources.one_line(exc)}"
        ) from None
    mode = 0o644
    try:
        if os.path.lexists(target):
            mode = stat.S_IMODE(target.stat().st_mode)
    except OSError as exc:
        raise DriftError(
            f"{BASELINE_SHOWN}: cannot read: "
            f"{exc.strerror or 'cannot read'}"
        ) from None
    temp_path = None
    try:
        fd, temp_name = tempfile.mkstemp(
            prefix=".CANON-BASELINE.", suffix=".tmp", dir=str(docs)
        )
        temp_path = Path(temp_name)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_path, mode)
        os.replace(temp_path, target)
        temp_path = None
    except OSError as exc:
        raise DriftError(
            f"{BASELINE_SHOWN}: cannot write: "
            f"{exc.strerror or 'cannot write'}"
        ) from None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass


def issue_path_text(value, limit=MAX_ISSUE_PATH_CHARS):
    text = sources.one_line(str(value))
    text = re.sub(r"[^A-Za-z0-9._/-]", "_", text)
    if len(text) > limit:
        if limit <= 3:
            return "." * limit
        text = text[: limit - 3] + "..."
    return text


def issue_body(state_lines, handled_at=None):
    if handled_at is None:
        handled_at = datetime.datetime.now(
            datetime.timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
    formatted = []
    for line in state_lines:
        prefix = next(
            (item for item in ISSUE_STATE_PREFIXES if line.startswith(item)),
            None,
        )
        if prefix is None:
            formatted.append("    " + issue_path_text(line))
        else:
            formatted.append(
                "    " + prefix + issue_path_text(line[len(prefix):])
            )
    lines = [
        "Canon drift check found these changes against docs/CANON-BASELINE.json:",
        "",
        *formatted,
        "",
        "Review the canon change. To accept it, run:",
        "    python scripts/canon_drift_check.py --update",
        "and commit the new baseline.",
        "",
        ISSUE_MARKER,
        ISSUE_LAST_HANDLED_PREFIX + handled_at,
    ]
    return "\n".join(lines) + "\n"


def is_managed_issue(body):
    return any(
        line.strip() == ISSUE_MARKER for line in body.splitlines()
    )


def parse_handled_at(body):
    for line in body.splitlines():
        cleaned = line.strip()
        if not cleaned.startswith(ISSUE_LAST_HANDLED_PREFIX):
            continue
        value = cleaned[len(ISSUE_LAST_HANDLED_PREFIX):].strip()
        try:
            parsed = datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return None
        return parsed.replace(tzinfo=datetime.timezone.utc)
    return None


def classify_drift_output(text, code):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if code == 0 and lines == ["No canon drift"]:
        return "clean", []
    if any(line.startswith("Error:") for line in lines):
        return "error", []
    state_lines = [
        line for line in lines if line.startswith(ISSUE_STATE_PREFIXES)
    ]
    if code in (0, 1) and state_lines and len(state_lines) == len(lines):
        return "drift", state_lines
    return "error", []


def gh_run(args):
    try:
        return subprocess.run(
            ["gh", *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def list_open_issues():
    result = gh_run(
        [
            "issue",
            "list",
            "--state",
            "open",
            "--limit",
            "100",
            "--json",
            "number,title,body",
        ]
    )
    if result is None or result.returncode != 0:
        return None
    try:
        data = json.loads(result.stdout)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    issues = []
    for item in data:
        if not isinstance(item, dict):
            return None
        number = item.get("number")
        title = item.get("title")
        body = item.get("body")
        if (
            isinstance(number, bool)
            or not isinstance(number, int)
            or not isinstance(title, str)
            or not isinstance(body, str)
        ):
            return None
        issues.append({"number": number, "title": title, "body": body})
    return issues


def issue_write_action(args, body):
    try:
        with tempfile.TemporaryDirectory(
            prefix="canon-drift-issue-"
        ) as folder:
            path = Path(folder) / "body.md"
            path.write_text(body, encoding="utf-8")
            return gh_run([*args, "--body-file", str(path)])
    except OSError:
        return None


def create_managed_issue(body):
    result = issue_write_action(
        ["issue", "create", "--title", ISSUE_TITLE], body
    )
    if result is None or result.returncode != 0:
        return None
    match = re.search(r"/issues/(\d+)\s*$", result.stdout.strip())
    return int(match.group(1)) if match else 0


def edit_managed_issue(number, body):
    result = issue_write_action(["issue", "edit", str(number)], body)
    return result is not None and result.returncode == 0


def close_managed_issue(number):
    result = gh_run(
        [
            "issue",
            "close",
            str(number),
            "--comment",
            "Canon sources match docs/CANON-BASELINE.json again.",
        ]
    )
    return result is not None and result.returncode == 0


def issue_action_error(message):
    print(f"Error: {message}")
    print("Decision: left issue unchanged (issue action failed)")
    return 1


def issue_action_main(args):
    if len(args) != 2:
        print("Error: --issue-action needs a result file and an exit code")
        print("Decision: left issue unchanged (bad arguments)")
        return 1
    raw_file, raw_code = args
    allowed = (
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-"
    )
    if (
        not raw_file
        or len(raw_file) > 200
        or any(char not in allowed for char in raw_file)
    ):
        print("Error: --issue-action result file name is invalid")
        print("Decision: left issue unchanged (bad arguments)")
        return 1
    rel = Path(raw_file)
    if rel.is_absolute() or ".." in rel.parts:
        print("Error: --issue-action result file name is invalid")
        print("Decision: left issue unchanged (bad arguments)")
        return 1
    try:
        code = int(raw_code)
    except ValueError:
        code = -1
    if code not in (0, 1):
        print("Error: --issue-action exit code must be 0 or 1")
        print("Decision: left issue unchanged (bad arguments)")
        return 1
    text, error = safe_read_text(Path.cwd(), rel)
    if error:
        print("Error: cannot read canon drift result file")
        print("Decision: left issue unchanged (bad result file)")
        return 1
    kind, state_lines = classify_drift_output(text, code)
    if kind == "error":
        print("Decision: left issue unchanged (check failed)")
        return 1
    issues = list_open_issues()
    if issues is None:
        return issue_action_error("cannot read open issues")
    matching = sorted(
        (item for item in issues if item["title"] == ISSUE_TITLE),
        key=lambda item: item["number"],
    )
    managed = [
        item for item in matching if is_managed_issue(item["body"])
    ]
    unowned = [
        item for item in matching if not is_managed_issue(item["body"])
    ]
    now = datetime.datetime.now(datetime.timezone.utc)

    def status(issue):
        handled = parse_handled_at(issue["body"])
        if handled is None:
            return "unknown"
        if (now - handled).total_seconds() < ISSUE_RECENT_SECONDS:
            return "recent"
        return "old"

    if kind == "clean":
        if not managed:
            extra = ""
            if unowned:
                extra = f" (left {len(unowned)} unowned issue(s) open)"
            print(f"Decision: no managed issue to close{extra}")
            return 0
        closed = []
        skipped = []
        for item in managed:
            state = status(item)
            if state == "old":
                if not close_managed_issue(item["number"]):
                    return issue_action_error(
                        "cannot close canon drift issue"
                    )
                closed.append(item["number"])
            else:
                skipped.append((item["number"], state))
        if closed:
            label = "issue" if len(closed) == 1 else "issues"
            numbers = ", ".join(f"#{number}" for number in closed)
            if skipped:
                skipped_numbers = ", ".join(
                    f"#{number}" for number, _ in skipped
                )
                print(
                    f"Decision: closed managed {label} {numbers}; "
                    f"skipped {skipped_numbers}"
                )
            else:
                print(f"Decision: closed managed {label} {numbers}")
            return 0
        number, state = skipped[0]
        if state == "recent":
            print(
                f"Decision: skipped closing managed issue #{number} "
                "(handled recently)"
            )
        else:
            print(
                f"Decision: skipped closing managed issue #{number} "
                "(missing last handled time)"
            )
        return 0

    if managed:
        blocked = None
        for item in managed:
            state = status(item)
            if state in ("recent", "unknown"):
                blocked = (item["number"], state)
                break
        if blocked is not None:
            number, state = blocked
            if state == "recent":
                print(
                    f"Decision: skipped updating managed issue #{number} "
                    "(handled recently)"
                )
            else:
                print(
                    f"Decision: skipped updating managed issue #{number} "
                    "(missing last handled time)"
                )
            return code
        target = managed[0]
        if not edit_managed_issue(
            target["number"], issue_body(state_lines)
        ):
            return issue_action_error("cannot update canon drift issue")
        print(f"Decision: updated managed issue #{target['number']}")
        return code
    number = create_managed_issue(issue_body(state_lines))
    if number is None:
        return issue_action_error("cannot open canon drift issue")
    if number:
        print(f"Decision: opened managed issue #{number}")
    else:
        print("Decision: opened managed issue")
    return code


def main():
    argv = sys.argv[1:]
    for raw in argv:
        problem = sources.argument_problem(raw)
        if problem:
            print(f"Error: {problem}")
            return 1
    if argv[:1] == ["--issue-action"]:
        return issue_action_main(argv[1:])
    if argv in (["-h"], ["--help"]):
        print(
            "Usage: python scripts/canon_drift_check.py [--update]"
        )
        return 0
    update = False
    for arg in argv:
        if arg == "--update":
            if update:
                print("Error: --update is given more than once")
                return 1
            update = True
        else:
            print(
                f"Error: unexpected argument '{sources.shown_arg(arg)}'"
            )
            return 1
    root = Path.cwd()
    try:
        fetch_timeout = fetch_timeout_seconds()
        if update:
            problem = baseline_write_problem(root)
            if problem:
                raise DriftError(problem)
            existing = read_baseline(root, required=False)
        else:
            existing = read_baseline(root, required=True)
    except DriftError as exc:
        print(f"Error: {exc}")
        return 1
    urls, hashes, missing, errors = collect_repo_hashes(fetch_timeout)
    if errors:
        for line in sorted(set(errors)):
            print(line)
        for key in sorted(set(missing)):
            print(f"Missing upstream: {key}")
        return 1
    if update:
        if missing:
            for key in sorted(set(missing)):
                print(f"Missing upstream: {key}")
            return 1
        payload = {
            "generated_at": datetime.datetime.now(
                datetime.timezone.utc
            ).date().isoformat(),
            "source_urls": {
                repo: urls[repo] for repo in sorted(sources.REPOS)
            },
        }
        for key in sorted(hashes):
            payload[key] = hashes[key]
        try:
            write_baseline_atomic(root, payload)
        except DriftError as exc:
            print(f"Error: {exc}")
            return 1
        print(f"Updated: {BASELINE_SHOWN}")
        return 0
    lines = state_lines(
        existing[2], hashes, pinned_keys(), missing
    )
    if not lines:
        print("No canon drift")
        return 0
    for line in lines:
        print(line)
    if any(line.startswith("Missing upstream: ") for line in lines):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
