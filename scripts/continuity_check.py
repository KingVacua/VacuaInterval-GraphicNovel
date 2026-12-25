#!/usr/bin/env python3
"""Report name spelling clashes and missing roles across issue scripts.

Usage:
  python scripts/continuity_check.py
  python scripts/continuity_check.py --help

The check reads every script/issue-NN/script.md, builds one table of named
people, places and things from the script text, and reports:

  Error: <name> also appears as <other name> in <file>:<line>. Pick one spelling.
  Warning: <name> has no role in <file>. Other issues give it <role>.

A role can be given with a Role: line, an inline "Name (role)" note, a
Character/Place/Thing line, or Dialogue (Name): (speaker). Canon reference
names are left to the canon check. The check writes no files, changes no
script and makes no network calls.
"""
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402

NAME_TOKEN_RE = re.compile(r"[^\W\d_][\w'’\-]*", re.UNICODE)
ROLE_FIELD_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:Role|Roles)\s*:\s*(.*)$", re.IGNORECASE
)
ENTITY_FIELD_RE = re.compile(
    r"^\s*[-*]\s*"
    r"(Character|Characters|Person|People|Place|Places|Thing|Things|"
    r"Entity|Entities)\s*:\s*(.*)$",
    re.IGNORECASE,
)
DIALOGUE_RE = re.compile(
    r"^\s*[-*]\s*Dialogue\s*\(([^()]*)\)\s*:\s*(.*)$", re.IGNORECASE
)
FIELD_RE = re.compile(r"^\s*[-*]\s*([^:]+):\s*(.*)$")
CANON_RE = re.compile(r"^Canon references\b[^:]*:\s*(.*)$", re.IGNORECASE)
SKIP_TOP_RE = re.compile(
    r"^(Status|Page count|Game tie-in)\b", re.IGNORECASE
)
CHECKLIST_RE = re.compile(r"^[-*]\s*\[[ xX]\]")
FIGURES_RE = re.compile(r"^[-*]\s*\[[ xX]\]\s*Figures\s*:\s*(.*)$", re.I)
INLINE_ROLE_RE = re.compile(
    r"(?<![A-Za-z0-9_'’\-])"
    r"([A-Z][\w'’\-]*(?:\s+[A-Z][\w'’\-]*){0,2})"
    r"\s*\(([^()\n]{1,40})\)"
)

STOPWORDS = frozenset(
    """
    a an the and or but if then than so as at by for from in into on onto of
    off out over to up with within without this that these those it its he
    she they we you i his her their our your my me him them us is are was
    were be been being am has have had do does did not no yes none all some
    any one two three four five six seven eight nine ten first second third
    next last new old same other another each every both few many much more
    most less least only just also too very can could may might must shall
    should will would page pages panel panels issue issues script scripts
    summary scene act shot shots framing wide close medium full half width
    height shape action caption dialogue sfx art notes note status canon
    references reference game tie class ability level character characters
    timeline fact facts logged changelog check checks continuity role roles
    name names place places person people thing things test fixture fixtures
    placeholder fake text story not true false ok error warning chr camera
    angle left right top bottom center middle background foreground date time
    day night morning evening house
    """.split()
)

HARD_PLACEHOLDERS = frozenset(
    {"character", "characters", "name", "names", "none", "n/a", "na", "..."}
)
ROLE_PAREN_IGNORE = frozenset(
    {
        "continued",
        "cont'd",
        "cont",
        "beat",
        "pause",
        "v.o.",
        "vo",
        "o.s.",
        "os",
        "off panel",
        "off-screen",
        "off screen",
    }
)
ENTITY_DEFAULT_ROLE = {
    "character": "character",
    "characters": "character",
    "person": "person",
    "people": "person",
    "place": "place",
    "places": "place",
    "thing": "thing",
    "things": "thing",
    "entity": "entity",
    "entities": "entity",
}
MAX_NAME_CHARS = 80
MAX_ROLE_CHARS = 40


def short_arg(raw):
    text = "".join(
        char if 32 <= ord(char) < 127 else "?" for char in str(raw)
    )
    if len(text) > 80:
        text = text[:80] + "..."
    return text


def plain_text(value):
    chars = []
    for char in str(value):
        code = ord(char)
        if (
            code < 32
            or code == 127
            or 0x80 <= code <= 0x9F
            or 0xD800 <= code <= 0xDFFF
        ):
            chars.append(" ")
        else:
            chars.append(char)
    return " ".join("".join(chars).split())


def normalize_spaces(value):
    return plain_text(value).strip()


def norm_key(value):
    return re.sub(r"[^a-z0-9]", "", normalize_spaces(value).casefold())


def clean_name(value):
    text = normalize_spaces(value).strip("`'\".,;:")
    text = re.sub(r"['’]s$", "", text)
    return text


def valid_name(value):
    text = clean_name(value)
    if not text or len(text) > MAX_NAME_CHARS:
        return False
    if text.casefold() in HARD_PLACEHOLDERS:
        return False
    if not any(char.isalpha() for char in text):
        return False
    if not re.fullmatch(r"[\w'’\- ]+", text, re.UNICODE):
        return False
    return True


def clean_role(value):
    text = normalize_spaces(value).strip("`'\".,;:")
    if not text or len(text) > MAX_ROLE_CHARS:
        return ""
    if not re.fullmatch(r"[\w'’/&\- ]+", text, re.UNICODE):
        return ""
    return text


def one_edit_apart(first, second):
    """True when two lowercase keys differ by one edit or a swap."""
    if first == second:
        return True
    len_a, len_b = len(first), len(second)
    if abs(len_a - len_b) > 1:
        return False
    if len_a == len_b:
        diffs = [i for i in range(len_a) if first[i] != second[i]]
        if len(diffs) == 1:
            return True
        if len(diffs) == 2 and diffs[1] == diffs[0] + 1:
            i, j = diffs
            return first[i] == second[j] and first[j] == second[i]
        return False
    if len_a > len_b:
        first, second = second, first
        len_a, len_b = len_b, len_a
    i = j = 0
    skipped = False
    while i < len_a and j < len_b:
        if first[i] == second[j]:
            i += 1
            j += 1
        else:
            if skipped:
                return False
            skipped = True
            j += 1
    return True


def extract_canon_keys(value):
    keys = set()
    for raw in re.split(r"[,;\s]+", value.strip()):
        token = raw.strip("`'\".,;:")
        if not token or token.casefold() in {"none", "n/a", "na"}:
            continue
        key = norm_key(token)
        if key:
            keys.add(key)
    return keys


def is_canon_exempt(key, canon_keys):
    if not key:
        return False
    for canon_key in canon_keys:
        if key == canon_key:
            return True
        if (
            min(len(key), len(canon_key)) >= 4
            and one_edit_apart(key, canon_key)
        ):
            return True
    return False


def parse_role_assignments(value):
    """Return (name, role) pairs from a Role: field value."""
    text = normalize_spaces(value)
    if not text:
        return []
    parts = [part.strip() for part in re.split(r"\s*;\s*", text) if part.strip()]
    if len(parts) == 1 and "," in text:
        comma_parts = [part.strip() for part in text.split(",") if part.strip()]
        if len(comma_parts) > 1 and all(
            any(mark in part for mark in ("=", "->", "=>", "(", ":"))
            for part in comma_parts
        ):
            parts = comma_parts
    pairs = []
    for part in parts:
        name = role = ""
        for marker in ("->", "=>", "="):
            if marker in part:
                left, right = part.split(marker, 1)
                name, role = left.strip(), right.strip()
                break
        if not name and "(" in part and part.endswith(")"):
            match = re.match(r"^(.*?)\(([^()]*)\)\s*$", part)
            if match:
                name, role = match.group(1).strip(), match.group(2).strip()
        if not name and ":" in part:
            left, right = part.split(":", 1)
            name, role = left.strip(), right.strip()
        if not name and " " in part:
            match = re.match(r"^(.+?)\s+(\S+)\s*$", part)
            if match:
                name, role = match.group(1).strip(), match.group(2).strip()
        name = clean_name(name)
        role = clean_role(role)
        if name and role and valid_name(name):
            pairs.append((name, role))
    return pairs


def parse_entity_entries(key, value):
    """Return (name, role) pairs from a Character/Place/Thing field."""
    default_role = ENTITY_DEFAULT_ROLE.get(key.casefold(), "entity")
    text = normalize_spaces(value)
    if not text:
        return []
    pairs = []
    for raw in re.split(r"\s*[;,]\s*", text):
        part = raw.strip()
        if not part:
            continue
        name = role = ""
        if "(" in part and part.endswith(")"):
            match = re.match(r"^(.*?)\(([^()]*)\)\s*$", part)
            if match:
                name, role = match.group(1).strip(), match.group(2).strip()
        elif "=" in part:
            left, right = part.split("=", 1)
            name, role = left.strip(), right.strip()
        elif ":" in part:
            left, right = part.split(":", 1)
            name, role = left.strip(), right.strip()
        else:
            name = part
        name = clean_name(name)
        role = clean_role(role) or default_role
        if name and valid_name(name):
            pairs.append((name, role))
    return pairs


def parse_issue(rel, text):
    names = []
    lower_tokens = []
    canon_keys = set()
    seen_names = set()
    cast_keys = set()
    for raw in text.splitlines():
        stripped = raw.strip()
        figures_match = FIGURES_RE.match(stripped)
        if figures_match:
            for part in re.split(r"\s*[,;]\s*", figures_match.group(1)):
                for word in NAME_TOKEN_RE.findall(part):
                    key = norm_key(word)
                    if key and word.casefold() not in STOPWORDS:
                        cast_keys.add(key)
            continue
        role_match = ROLE_FIELD_RE.match(raw)
        if role_match:
            for name, _role in parse_role_assignments(role_match.group(1)):
                cast_keys.add(norm_key(name))
            continue
        entity_match = ENTITY_FIELD_RE.match(raw)
        if entity_match:
            for name, _role in parse_entity_entries(
                entity_match.group(1), entity_match.group(2)
            ):
                cast_keys.add(norm_key(name))
            continue
        for match in INLINE_ROLE_RE.finditer(raw):
            name = clean_name(match.group(1))
            if valid_name(name):
                cast_keys.add(norm_key(name))

    def add_name(spelling, line_no, pos=0, role=None):
        spelling = clean_name(spelling)
        if not valid_name(spelling):
            return
        key = spelling.casefold()
        role_text = clean_role(role) if role else None
        location = (line_no, spelling)
        if location in seen_names and role_text is None:
            return
        seen_names.add(location)
        names.append((spelling, line_no, pos, role_text or None))

    def scan_text(value, line_no, start_pos=0):
        tokens = []
        for match in NAME_TOKEN_RE.finditer(value):
            word = match.group(0).strip("'’\\-")
            if not word:
                continue
            tokens.append((word, start_pos + match.start(), start_pos + match.end()))
        run = []
        previous_end = None
        at_sentence_start = True
        sentence_has_lower = False

        def flush_run():
            if not run:
                return
            spelling = " ".join(item[0] for item in run)
            add_name(spelling, line_no, run[0][1])
            run.clear()

        for word, pos, end in tokens:
            fold = word.casefold()
            gap = ""
            if previous_end is not None:
                gap = value[previous_end - start_pos : pos - start_pos]
            if any(mark in gap for mark in ".!?") and sentence_has_lower:
                flush_run()
                at_sentence_start = True
                sentence_has_lower = False
            qualifies = (
                len(word) >= 2
                and word[0].isupper()
                and fold not in STOPWORDS
                and any(char.isalpha() for char in word)
            )
            if not qualifies:
                flush_run()
                at_sentence_start = False
                if any(char.islower() for char in word):
                    sentence_has_lower = True
                previous_end = end
                if (
                    word[0].islower()
                    and len(word) >= 3
                    and fold not in STOPWORDS
                    and any(char.isalpha() for char in word)
                ):
                    lower_tokens.append((word, line_no, pos))
                continue
            if at_sentence_start and fold not in cast_keys:
                flush_run()
                at_sentence_start = False
                if any(char.islower() for char in word):
                    sentence_has_lower = True
                previous_end = end
                continue
            if gap.strip() and not any(mark in gap for mark in ".!?"):
                flush_run()
            run.append((word, pos))
            at_sentence_start = False
            if any(char.islower() for char in word):
                sentence_has_lower = True
            previous_end = end
        flush_run()

    def scan_inline_roles(value, line_no):
        for match in INLINE_ROLE_RE.finditer(value):
            name = clean_name(match.group(1))
            role = clean_role(match.group(2))
            if not role or role.casefold() in ROLE_PAREN_IGNORE:
                continue
            first = name.split(" ", 1)[0]
            if first.casefold() in STOPWORDS:
                continue
            if not valid_name(name):
                continue
            add_name(name, line_no, match.start(), role)

    for line_no, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            continue
        if CHECKLIST_RE.match(stripped):
            continue
        canon_match = CANON_RE.match(stripped)
        if canon_match:
            canon_keys.update(extract_canon_keys(canon_match.group(1)))
            continue
        if SKIP_TOP_RE.match(stripped):
            continue
        role_match = ROLE_FIELD_RE.match(raw)
        if role_match:
            for name, role in parse_role_assignments(role_match.group(1)):
                add_name(name, line_no, len(raw) - len(role_match.group(1)), role)
            continue
        entity_match = ENTITY_FIELD_RE.match(raw)
        if entity_match:
            key = entity_match.group(1)
            for name, role in parse_entity_entries(key, entity_match.group(2)):
                add_name(name, line_no, len(raw) - len(entity_match.group(2)), role)
            continue
        dialogue_match = DIALOGUE_RE.match(raw)
        if dialogue_match:
            speaker = clean_name(dialogue_match.group(1))
            if speaker.isupper():
                speaker = speaker.title()
            if valid_name(speaker):
                add_name(speaker, line_no, len(raw) - len(dialogue_match.group(2)), "speaker")
            value = dialogue_match.group(2)
            scan_inline_roles(value, line_no)
            scan_text(value, line_no, len(raw) - len(value))
            continue
        field_match = FIELD_RE.match(raw)
        if field_match:
            key = field_match.group(1).strip().casefold()
            value = field_match.group(2)
            if key == "sfx" or key.startswith("sfx "):
                continue
            if key == "shot / framing":
                # Quoted all-caps readable text (for example a ledger entry)
                # is typography, not a spelling of a name.
                value = re.sub(
                    r"\b[A-Z]{2,}\b",
                    lambda match: " " * len(match.group(0)),
                    value,
                )
            scan_inline_roles(value, line_no)
            scan_text(value, line_no, len(raw) - len(value))
            continue
        scan_inline_roles(stripped, line_no)
        scan_text(stripped, line_no, 0)

    return {
        "rel": rel,
        "names": names,
        "lower": lower_tokens,
        "canon_keys": canon_keys,
        "cast_keys": cast_keys,
    }


def issue_sort_key(path):
    match = re.match(r"^issue-(\d+)$", path.name)
    if match:
        return (0, int(match.group(1)), path.name)
    return (1, 0, path.name)


def read_issues(root):
    issues = []
    errors = []
    script_dir = Path("script")
    if panel_spec.has_symlink_component(root, script_dir):
        return [], [
            "script: path is a symlink; refusing to read outside the repo"
        ]
    if not script_dir.exists():
        return [], []
    if not script_dir.is_dir():
        return [], ["script: not a folder"]
    if panel_spec.is_unreadable_dir(script_dir):
        return [], ["script: cannot read folder: permission denied"]
    try:
        children = sorted(script_dir.iterdir(), key=issue_sort_key)
    except OSError as exc:
        return [], [f"script: cannot read folder: {exc.strerror or exc}"]
    for child in children:
        if child.name.startswith("."):
            continue
        if child.is_symlink() or panel_spec.has_symlink_component(root, child):
            errors.append(
                f"{child.as_posix()}: path is a symlink; "
                "refusing to read outside the repo"
            )
            continue
        if not child.is_dir():
            continue
        script = child / "script.md"
        if not script.exists() and not script.is_symlink():
            continue
        rel = script.as_posix()
        text, error = panel_spec.safe_read_text(root, script)
        if error:
            errors.append(error)
            continue
        issues.append((rel, text))
    return issues, errors


def analyze(issues):
    parsed = [parse_issue(rel, text) for rel, text in issues]
    occurrences = {}
    roles = {}
    canon_keys = set()
    for parsed_issue in parsed:
        canon_keys.update(parsed_issue["canon_keys"])

    def add_occurrence(spelling, issue_index, line_no, pos=0, role=None):
        spelling = clean_name(spelling)
        if not valid_name(spelling):
            return
        key = norm_key(spelling)
        if not key:
            return
        records = occurrences.setdefault(spelling, {})
        location = (issue_index, line_no)
        if location not in records:
            records[location] = pos
        if role:
            clean = clean_role(role)
            if clean:
                roles.setdefault(key, {})
                if issue_index not in roles[key]:
                    roles[key][issue_index] = (clean, spelling)

    for issue_index, parsed_issue in enumerate(parsed):
        for spelling, line_no, pos, role in parsed_issue["names"]:
            add_occurrence(spelling, issue_index, line_no, pos, role)
    known_keys = {norm_key(spelling) for spelling in occurrences}
    known_issues = {}
    for issue_index, parsed_issue in enumerate(parsed):
        for spelling, _line_no, _pos, _role in parsed_issue["names"]:
            key = norm_key(spelling)
            if key:
                known_issues.setdefault(key, set()).add(issue_index)
    for issue_index, parsed_issue in enumerate(parsed):
        cast_keys = parsed_issue["cast_keys"]
        for token, line_no, pos in parsed_issue["lower"]:
            key = norm_key(token)
            if key not in known_keys:
                continue
            if key in cast_keys or known_issues.get(key, set()) - {issue_index}:
                add_occurrence(token, issue_index, line_no, pos)

    issue_rels = [rel for rel, _ in issues]
    first_occurrence = {}
    for spelling, records in occurrences.items():
        first_occurrence[spelling] = min(
            (issue_index, line_no)
            for issue_index, line_no in records
        )
    spellings = sorted(
        occurrences,
        key=lambda spelling: (
            first_occurrence[spelling][0],
            first_occurrence[spelling][1],
            spelling,
        ),
    )
    canon_exempt = {
        spelling: is_canon_exempt(norm_key(spelling), canon_keys)
        for spelling in spellings
    }

    errors = []
    for index, first_name in enumerate(spellings):
        if canon_exempt[first_name]:
            continue
        first_key = norm_key(first_name)
        for second_name in spellings[index + 1:]:
            if canon_exempt[second_name]:
                continue
            second_key = norm_key(second_name)
            if not first_key or not second_key:
                continue
            if first_name == second_name:
                continue
            duplicate = False
            if first_key == second_key:
                duplicate = True
            elif (
                min(len(first_key), len(second_key)) >= 4
                and one_edit_apart(first_key, second_key)
            ):
                duplicate = True
            if not duplicate:
                continue
            issue_index, line_no = first_occurrence[second_name]
            rel = issue_rels[issue_index]
            errors.append(
                f"Error: {first_name} also appears as {second_name} "
                f"in {rel}:{line_no}. Pick one spelling."
            )

    name_issues = {}
    for spelling in spellings:
        key = norm_key(spelling)
        if not key:
            continue
        for issue_index, _line in occurrences[spelling]:
            name_issues.setdefault(key, {}).setdefault(issue_index, spelling)

    warnings = []
    for key in sorted(
        name_issues,
        key=lambda item: (min(name_issues[item]), item),
    ):
        if is_canon_exempt(key, canon_keys):
            continue
        role_by_issue = roles.get(key, {})
        if not role_by_issue:
            continue
        for issue_index in sorted(name_issues[key]):
            if issue_index in role_by_issue:
                continue
            others = [
                role_by_issue[other][0]
                for other in sorted(role_by_issue)
                if other != issue_index
            ]
            if not others:
                continue
            display_name = name_issues[key][issue_index]
            rel = issue_rels[issue_index]
            warnings.append(
                f"Warning: {display_name} has no role in {rel}. "
                f"Other issues give it {others[0]}."
            )

    return (
        sorted(errors, key=lambda line: (line.split(" in ", 1)[-1], line)),
        warnings,
        len(spellings),
    )


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/continuity_check.py")
        return 0
    if argv:
        print(f"Error: unexpected argument '{short_arg(argv[0])}'")
        return 1
    root = Path(".")
    issues, errors = read_issues(root)
    if errors:
        for error in errors:
            print(f"Error: {error}")
        return 1
    duplicate_lines, warning_lines, name_count = analyze(issues)
    for line in duplicate_lines:
        print(line)
    for line in warning_lines:
        print(line)
    if duplicate_lines or warning_lines:
        return 1 if duplicate_lines else 0
    print(f"ok ({name_count} names checked, 0 duplicates, 0 role gaps)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
