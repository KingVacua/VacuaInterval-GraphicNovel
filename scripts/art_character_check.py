#!/usr/bin/env python3
"""Compare each named character in a panel record against their canon sheet.

Usage:
  python scripts/art_character_check.py
  python scripts/art_character_check.py --write
  python scripts/art_character_check.py --check
  python scripts/art_character_check.py --help

The one source of truth is the character sheet in canon/CHR-NNN.md. The
cast entries in docs/SERIES-BIBLE.md supply names that have no full sheet.
For each character named in a panel record in issue-01, issue-02 or issue-03,
this reads the age, hair, build and fixed marks the record states or implies
and compares them with the sheet. A real disagreement is flagged. A panel
that states nothing about a field is reported as unstated, not as a fault.

The default run and --write write docs/art-review/art-character-check.json
and docs/art-review/art-character-check.md through scripts/safe_write.py.
--check exits 1 when those files are stale against the records and sheets.
This tool only reads. It never edits art, records or canon.
"""
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import panel_spec  # noqa: E402
import safe_write  # noqa: E402

CANON_DIR = Path("canon")
SERIES_BIBLE_REL = Path("docs/SERIES-BIBLE.md")
REVIEW_DIR = Path("docs/art-review")
JSON_REL = Path("docs/art-review/art-character-check.json")
MD_REL = Path("docs/art-review/art-character-check.md")
ISSUES = ("issue-01", "issue-02", "issue-03")
FIELDS = ("age", "hair", "build", "marks")
SHEET_FILE_RE = re.compile(r"^CHR-[0-9]+\.md$")
SKIP_RECORD_KEYS = {
    "panel",
    "page",
    "shot",
    "angle",
    "lens",
    "proportions",
    "reviewer",
    "date",
    "result",
    "image_sha256",
    "image_file",
    "redraw",
    "rule",
    "beat",
}
TENS_WORDS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
}
ONES_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
}
DECADE_RE = re.compile(
    r"\b(twenties|thirties|forties|fifties|sixties|seventies|eighties)\b",
    re.I,
)
DECADE_DIGIT_RE = re.compile(r"\b([2-8])0s\b", re.I)
OLD_YEAR_RE = re.compile(r"\b(\d{1,2})[- ]years?[- ]old\b", re.I)
NUMBER_EXPR = r"(?:\d{1,2}|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty)(?:[-\s](?:one|two|three|four|five|six|seven|eight|nine))?)"
READ_AGE_RE = re.compile(
    rf"\b(?:reads?|looks?|appears?)\s+(?:about\s+|around\s+|near\s+|like\s+|as\s+)?(?:a\s+|an\s+)?({NUMBER_EXPR})\b",
    re.I,
)
FACE_AGE_RE = re.compile(
    rf"\b(?:face|faces|hand|hands)\b(?:\s+\w+){{0,2}}\s+(?:near|about|around|reads?|looks?|at)\s+({NUMBER_EXPR})\b",
    re.I,
)
IS_AGE_RE = re.compile(r"\b(?:is|was|aged?)\s+(\d{1,2})\b", re.I)
COMPARE_AGE_RE = re.compile(
    rf"\b(older|younger)\s+than\s+({NUMBER_EXPR})\b", re.I
)
QUAL_AGE_RE = re.compile(
    r"\b(?:reads?|looks?|appears?)\s+(?:a bit\s+|much\s+|so\s+)?(older|younger|young|old|elderly)\b(?!\s+than\b)",
    re.I,
)
QUAL_DESC_RE = re.compile(
    r"\b(older|younger|young|old|elderly)\s+(?:woman|man|face|faces|frame|features|look)\b",
    re.I,
)
YOUNG_LEAN_RE = re.compile(r"\byoung\s+lean\b", re.I)
HAIR_ADJ = (
    r"(?:short|long|dark|black|brown|grey|gray|white|silver|blonde|"
    r"auburn|red|ginger|wet|dry|curly|straight|matted|plastered|"
    r"[a-z]+(?:-[a-z]+)+)"
)
HAIR_PHRASE_RE = re.compile(
    rf"\b(?:{HAIR_ADJ}\s+){{1,3}}hair\b", re.I
)
HAIR_STATE_RE = re.compile(
    r"\bhair\s+(?:is\s+)?(?:bound|tied|pulled back|in a bun|in a braid|"
    r"in a ponytail|loose|down|unbound|wet|plastered|short|long)\b",
    re.I,
)
SHAVED_RE = re.compile(
    r"\b(?:shaved head|shaved scalp|bald head|bald|buzz cut)\b", re.I
)
BUILD_WORD_RE = re.compile(
    r"\b(lean|muscular|athletic|slim|thin|skinny|gaunt|heavy|fat|stout|"
    r"bulky|frail|wiry)\s+(?:[a-z-]+\s+){0,2}"
    r"(?:build|frame|body|shoulders?|arms?|physique|figure|man|woman|"
    r"torso|legs?)\b",
    re.I,
)
MARK_PATTERNS = (
    (r"piercings? in (?:both )?ears", "piercings in both ears"),
    (r"tattoos? on (?:both )?forearms", "tattoos on both forearms"),
    (r"fleur-de-lis on the left upper arm", "fleur-de-lis on left upper arm"),
    (
        r"gold warmth under the left forearm tattoo",
        "gold warmth under left forearm tattoo",
    ),
    (r"thin gold ring", "thin gold ring"),
    (r"amber eyes", "amber eyes"),
    (r"striped fur", "striped fur"),
)
GENERIC_MARK_PATTERNS = (
    (r"scar on the left cheek", "scar on left cheek"),
    (r"scar on the right cheek", "scar on right cheek"),
)


class CharacterError(Exception):
    """One plain refusal line for an unreadable input."""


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


def read_text(root, rel, label):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise CharacterError(
            f"cannot read {shown}: path is a symlink; refusing to read "
            "outside the repo"
        )
    path = root / rel
    if not path.exists():
        raise CharacterError(f"cannot read {shown}: file is missing")
    if not path.is_file():
        raise CharacterError(f"cannot read {shown}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise CharacterError(f"cannot read {shown}: {error}")
    return text


def read_json(root, rel):
    text = read_text(root, rel, "JSON")
    try:
        return json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        raise CharacterError(
            f"cannot read {rel.as_posix()}: invalid JSON: {exc}"
        ) from None


def parse_number_expr(expr):
    text = clean(expr).lower()
    if re.fullmatch(r"\d{1,2}", text):
        return int(text)
    parts = re.split(r"[-\s]+", text)
    if len(parts) == 1 and parts[0] in TENS_WORDS:
        return TENS_WORDS[parts[0]]
    if len(parts) == 2 and parts[0] in TENS_WORDS and parts[1] in ONES_WORDS:
        return TENS_WORDS[parts[0]] + ONES_WORDS[parts[1]]
    return None


def age_from_sheet(text):
    role = bullet(text, "Role in the story")
    silhouette = bullet(text, "Silhouette and palette")
    origin = bullet(text, "Origin")
    combined = f"{role}\n{silhouette}\n{origin}"
    looks = re.search(r"\blooks(?:\s+and\s+moves)?\s+as\s+(\d{1,2})\b", text, re.I)
    actual = re.search(r"\b(\d{1,2})\s+years?\s+old\b", text, re.I)
    if looks:
        visual = int(looks.group(1))
        if actual:
            display = f"looks {visual} (actually {actual.group(1)})"
        else:
            display = f"looks {visual}"
        return {
            "display": display,
            "kind": "exact",
            "min": visual,
            "max": visual,
        }
    decade = re.search(r"\b(\d0)s\b", combined, re.I)
    if decade:
        start = int(decade.group(1))
        return {
            "display": f"{decade.group(1)}s",
            "kind": "range",
            "min": start,
            "max": start + 9,
        }
    word_decade = DECADE_RE.search(combined)
    if word_decade:
        word = word_decade.group(1).lower()
        start = TENS_WORDS[word[:-3]] if word.endswith("ies") else None
        if start is None:
            singular = {
                "twenties": 20,
                "thirties": 30,
                "forties": 40,
                "fifties": 50,
                "sixties": 60,
                "seventies": 70,
                "eighties": 80,
            }
            start = singular[word]
        return {
            "display": word,
            "kind": "range",
            "min": start,
            "max": start + 9,
        }
    old_year = OLD_YEAR_RE.search(combined)
    if old_year:
        value = int(old_year.group(1))
        return {
            "display": str(value),
            "kind": "exact",
            "min": value,
            "max": value,
        }
    for match in (
        re.search(r"\b(\d{1,2})-year-old\b", combined, re.I),
        re.search(r",\s*(\d{1,2})\b", role),
        re.match(r"\s*(\d{1,2})\b", silhouette),
    ):
        if match:
            value = int(match.group(1))
            return {
                "display": str(value),
                "kind": "exact",
                "min": value,
                "max": value,
            }
    return None


def hair_from_sheet(text):
    silhouette = bullet(text, "Silhouette and palette")
    must_never = bullet(text, "Must never")
    combined = f"{silhouette}\n{must_never}"
    if re.search(r"\bshaved head\b", combined, re.I):
        return {
            "display": "shaved head",
            "kind": "shaved",
            "value": "shaved",
        }
    if re.search(r"\bhair is bound\b", combined, re.I):
        return {
            "display": "hair bound",
            "kind": "style",
            "value": "bound",
        }
    match = re.search(r"\b([a-z]+)\s+hair\b", silhouette, re.I)
    if match and match.group(1).lower() not in ("her", "his", "the", "a"):
        colour = match.group(1).lower()
        return {
            "display": f"{colour} hair",
            "kind": "color",
            "value": colour,
        }
    return None


def build_from_sheet(text):
    silhouette = bullet(text, "Silhouette and palette")
    for word in ("lean and muscular", "lean", "muscular", "athletic", "slim"):
        if re.search(rf"\b{re.escape(word)}\b", silhouette, re.I):
            return {"display": word}
    if re.search(r"\btiger cub\b", silhouette, re.I):
        return {"display": "tiger cub"}
    return None


def marks_from_sheet(text):
    found = []
    combined = "\n".join(
        bullet(text, label)
        for label in (
            "Silhouette and palette",
            "Signature props / costume",
            "Must never",
        )
    )
    for pattern, display in MARK_PATTERNS + GENERIC_MARK_PATTERNS:
        if re.search(rf"\b{pattern}\b", combined, re.I | re.S):
            if display not in found:
                found.append(display)
    return found


def bullet(text, label):
    match = re.search(
        rf"(?m)^- {re.escape(label)}:\s*(.+)$", text
    )
    return match.group(1).strip() if match else ""


def parse_sheet(text, source):
    heading = re.search(r"(?m)^#\s+(.+?)\s*$", text)
    if not heading:
        return None
    title = clean(heading.group(1))
    short = title.split()[0]
    age = age_from_sheet(text)
    hair = hair_from_sheet(text)
    build = build_from_sheet(text)
    marks = marks_from_sheet(text)
    fields = {}
    if age:
        fields["age"] = age
    if hair:
        fields["hair"] = hair
    if build:
        fields["build"] = build
    if marks:
        fields["marks"] = marks
    return {
        "character": title,
        "name": short,
        "sheet": source,
        "fields": fields,
        "sheet_values": {
            "age": age["display"] if age else "",
            "hair": hair["display"] if hair else "",
            "build": build["display"] if build else "",
            "marks": "; ".join(marks),
        },
    }


def load_characters(root):
    characters = []
    seen = set()
    folder = root / CANON_DIR
    if panel_spec.has_symlink_component(root, CANON_DIR):
        raise CharacterError("cannot read canon/: path is a symlink")
    if not folder.is_dir():
        raise CharacterError("cannot read canon/: folder is missing")
    try:
        paths = sorted(folder.iterdir(), key=lambda path: path.name)
    except OSError as exc:
        raise CharacterError(
            f"cannot read canon/: {exc.strerror or exc}"
        ) from None
    for path in paths:
        if not SHEET_FILE_RE.match(path.name):
            continue
        rel = CANON_DIR / path.name
        text = read_text(root, rel, "character sheet")
        parsed = parse_sheet(text, rel.as_posix())
        if parsed is None:
            raise CharacterError(
                f"cannot read {rel.as_posix()}: no name heading"
            )
        if parsed["name"].lower() in seen:
            continue
        seen.add(parsed["name"].lower())
        characters.append(parsed)
    bible_rel = SERIES_BIBLE_REL
    if (root / bible_rel).is_file() and not panel_spec.has_symlink_component(
        root, bible_rel
    ):
        text = read_text(root, bible_rel, "series bible")
        cast = re.search(r"(?ms)^## The cast\s*$(.*?)(?=^## |\Z)", text)
        if cast:
            for match in re.finditer(
                r"(?m)^###\s+([A-Za-z][A-Za-z .-]*?)(?:\s+\([^)]*\))?\s*$",
                cast.group(1),
            ):
                title = clean(match.group(1))
                if not title or title.lower() == "the count":
                    continue
                short = title.split()[0]
                if short.lower() in seen:
                    continue
                seen.add(short.lower())
                characters.append(
                    {
                        "character": title,
                        "name": short,
                        "sheet": bible_rel.as_posix(),
                        "fields": {},
                        "sheet_values": {
                            field: "" for field in FIELDS
                        },
                    }
                )
    return characters


def record_prose(record):
    parts = []
    for key in sorted(record):
        if key in SKIP_RECORD_KEYS:
            continue
        value = record.get(key)
        if isinstance(value, str):
            text = clean(value)
            if text:
                parts.append(text)
        elif key == "fault_checks" and isinstance(value, dict):
            for sub in sorted(value):
                sub_value = value.get(sub)
                if isinstance(sub_value, str) and clean(sub_value):
                    parts.append(clean(sub_value))
    return parts


def name_pattern(characters):
    names = sorted(
        {item["name"] for item in characters if item["name"]},
        key=len,
        reverse=True,
    )
    return re.compile(
        r"\b(?:" + "|".join(re.escape(name) for name in names) + r")\b",
        re.I,
    )


def names_in(text, characters):
    found = []
    for item in characters:
        if re.search(rf"\b{re.escape(item['name'])}\b", text, re.I):
            found.append(item)
    return found


def negative_before(text, start, span=10):
    prefix = text[max(0, start - span):start]
    return bool(
        re.search(r"\b(?:not|never|no|isn't|doesn't|cannot|can't)\s*$", prefix, re.I)
    )


def age_claims(text):
    claims = []

    def add(value, kind, start, extra=None):
        if negative_before(text, start):
            return
        claim = {"text": clean(value), "kind": kind}
        if extra:
            claim.update(extra)
        if not any(
            old["text"].lower() == claim["text"].lower()
            and old["kind"] == claim["kind"]
            for old in claims
        ):
            claims.append(claim)

    for match in OLD_YEAR_RE.finditer(text):
        add(
            match.group(0),
            "exact",
            match.start(),
            {"value": int(match.group(1))},
        )
    for match in DECADE_DIGIT_RE.finditer(text):
        start = int(match.group(1)) * 10
        add(
            match.group(0),
            "range",
            match.start(),
            {"min": start, "max": start + 9},
        )
    for match in DECADE_RE.finditer(text):
        word = match.group(1).lower()
        singular = {
            "twenties": 20,
            "thirties": 30,
            "forties": 40,
            "fifties": 50,
            "sixties": 60,
            "seventies": 70,
            "eighties": 80,
        }
        start = singular[word]
        prefix = re.search(r"\bin\s+(?:her|his|their)\s+$", text[:match.start()], re.I)
        shown = ("in her " if prefix and "her" in prefix.group(0).lower() else "in his " if prefix else "") + word
        add(
            shown if prefix else word,
            "range",
            match.start(),
            {"min": start, "max": start + 9},
        )
    for match in READ_AGE_RE.finditer(text):
        number = parse_number_expr(match.group(1))
        if number is not None and 5 <= number <= 99:
            add(match.group(0), "exact", match.start(), {"value": number})
    for match in FACE_AGE_RE.finditer(text):
        number = parse_number_expr(match.group(1))
        if number is not None and 5 <= number <= 99:
            add(match.group(0), "exact", match.start(), {"value": number})
    for match in IS_AGE_RE.finditer(text):
        number = int(match.group(1))
        tail = text[match.end():match.end() + 12]
        if 15 <= number <= 99 and not re.match(
            r"\s*(?:mm|pixels?|inches|o'clock|minutes|hours)", tail, re.I
        ):
            add(match.group(0), "exact", match.start(), {"value": number})
    for match in COMPARE_AGE_RE.finditer(text):
        base = parse_number_expr(match.group(2))
        if base is not None:
            add(
                match.group(0),
                "compare",
                match.start(),
                {"comparator": match.group(1).lower(), "base": base},
            )
    for pattern in (QUAL_AGE_RE, QUAL_DESC_RE, YOUNG_LEAN_RE):
        for match in pattern.finditer(text):
            if pattern is YOUNG_LEAN_RE:
                word = "young"
                value = match.group(0)
            else:
                word = match.group(1).lower()
                value = match.group(0)
            if word in ("younger", "older") and pattern is QUAL_DESC_RE:
                continue
            add(value, "qual", match.start(), {"qual": word})
    return claims


def hair_claims(text):
    claims = []
    for match in SHAVED_RE.finditer(text):
        claims.append({"text": clean(match.group(0)), "style": "shaved"})
    for match in HAIR_PHRASE_RE.finditer(text):
        phrase = match.group(0)
        lowered = phrase.lower()
        style = None
        if any(word in lowered for word in ("bound", "tied", "pulled back", "bun", "braid", "ponytail")):
            style = "bound"
        if any(word in lowered for word in ("loose", "down", "unbound")):
            style = "loose"
        color = None
        for candidate in (
            "grey-blonde", "auburn", "blonde", "ginger", "silver", "dark",
            "black", "brown", "grey", "gray", "white", "red",
        ):
            if re.search(rf"\b{re.escape(candidate)}\b", lowered):
                color = "grey" if candidate == "gray" else candidate
                if candidate == "grey-blonde":
                    color = "grey-blonde"
                break
        claims.append({"text": clean(phrase), "style": style, "color": color})
    for match in HAIR_STATE_RE.finditer(text):
        phrase = match.group(0)
        lowered = phrase.lower()
        style = None
        if any(word in lowered for word in ("bound", "tied", "pulled back", "bun", "braid", "ponytail")):
            style = "bound"
        if any(word in lowered for word in ("loose", "down", "unbound")):
            style = "loose"
        color = None
        for candidate in (
            "grey-blonde", "auburn", "blonde", "ginger", "silver", "dark",
            "black", "brown", "grey", "gray", "white", "red",
        ):
            if re.search(rf"\b{re.escape(candidate)}\b", lowered):
                color = "grey" if candidate == "gray" else candidate
                if candidate == "grey-blonde":
                    color = "grey-blonde"
                break
        claims.append({"text": clean(phrase), "style": style, "color": color})
    unique = []
    seen = set()
    for claim in claims:
        key = (
            claim["text"].lower(),
            claim.get("style"),
            claim.get("color"),
        )
        if key not in seen:
            seen.add(key)
            unique.append(claim)
    return unique


def build_claims(text):
    claims = []
    for match in BUILD_WORD_RE.finditer(text):
        if negative_before(text, match.start()):
            continue
        claims.append({"text": clean(match.group(0)), "word": match.group(1).lower()})
    return claims


def mark_claims(text, sheet_marks):
    claims = []
    joined = " ".join(sheet_marks).lower()
    if "piercing" in joined:
        if re.search(r"\bno (?:piercings?|ear rings?|earrings?)\b", text, re.I):
            claims.append({"text": "no piercings", "match": False})
        elif re.search(
            r"\b(?:piercings?|ear rings?|earrings?)\b", text, re.I
        ):
            claims.append({"text": "piercings", "match": True})
    if "tattoo" in joined:
        if re.search(r"\bno tattoos?\b", text, re.I):
            claims.append({"text": "no tattoos", "match": False})
        elif re.search(r"\b(?:tattoo(?:s|ed)?)\b", text, re.I):
            claims.append({"text": "tattoos", "match": True})
    if "fleur-de-lis" in joined:
        for match in re.finditer(r"\bfleur[- ]de[- ]lis\b", text, re.I):
            near = text[max(0, match.start() - 25):match.end() + 25]
            if re.search(r"\bright\b", near, re.I) and not re.search(
                r"\bleft\b", near, re.I
            ):
                claims.append({"text": clean(near), "match": False})
            else:
                claims.append({"text": "fleur-de-lis", "match": True})
    if "gold warmth" in joined:
        if re.search(
            r"\b(?:gold warmth|held ember)\b|"
            r"\bmark\b[^.;]{0,30}\b(?:forearm|tattoo|left|cold|pale)\b",
            text,
            re.I,
        ):
            if re.search(r"\bmark\b[^.;]{0,20}\bright\b", text, re.I):
                claims.append({"text": "mark on right arm", "match": False})
            else:
                claims.append({"text": "gold mark", "match": True})
    if "ring" in joined:
        if re.search(
            r"\b(?:no ring|bare fingers|without (?:her |his |the )?ring)\b",
            text,
            re.I,
        ):
            claims.append({"text": "no ring", "match": False})
        elif re.search(
            r"\b(?:thin gold ring|gold ring|ringed fingers?|ring on|"
            r"ring catching)\b",
            text,
            re.I,
        ):
            claims.append({"text": "thin gold ring", "match": True})
    if "amber eyes" in joined:
        for match in re.finditer(r"\b([a-z]+)\s+eyes\b", text, re.I):
            colour = match.group(1).lower()
            if colour in ("amber",):
                claims.append({"text": "amber eyes", "match": True})
            elif colour in (
                "blue", "green", "brown", "grey", "gray", "gold", "red",
                "black", "dark",
            ):
                claims.append({"text": clean(match.group(0)), "match": False})
    if "striped fur" in joined:
        if re.search(r"\b(?:no stripes|plain fur|solid fur)\b", text, re.I):
            claims.append({"text": "no stripes", "match": False})
        elif re.search(r"\b(?:striped fur|stripes?)\b", text, re.I):
            claims.append({"text": "striped fur", "match": True})
    if "scar" in joined:
        for match in re.finditer(r"\b(?:scar|scars)\b", text, re.I):
            near = text[max(0, match.start() - 25):match.end() + 25]
            sheet_side = "left" if "left" in joined else "right" if "right" in joined else ""
            claim_side = "left" if re.search(r"\bleft\b", near, re.I) else "right" if re.search(r"\bright\b", near, re.I) else ""
            if re.search(r"\bno scars?\b", near, re.I):
                claims.append({"text": "no scar", "match": False})
            elif sheet_side and claim_side and sheet_side != claim_side:
                claims.append({"text": clean(near), "match": False})
            else:
                claims.append({"text": "scar", "match": True})
    unique = []
    seen = set()
    for claim in claims:
        key = (claim["text"].lower(), claim["match"])
        if key not in seen:
            seen.add(key)
            unique.append(claim)
    return unique


def extract_claims(parts, characters):
    """Return {short_name: {field: [claims]}} for one panel record."""
    found = {}
    present = []
    all_text = " ".join(parts)
    for item in characters:
        if re.search(rf"\b{re.escape(item['name'])}\b", all_text, re.I):
            present.append(item)
            found[item["name"]] = {field: [] for field in FIELDS}
    if not present:
        return found
    for part in parts:
        clauses = re.split(r"(?<=[.;])\s+|\n+", part)
        last_single = None
        for clause in clauses:
            named = names_in(clause, characters)
            targets = []
            if len(named) == 1:
                targets = [(named[0]["name"], clause)]
                last_single = named[0]["name"]
            elif len(named) > 1:
                last_single = None
                positions = []
                for item in named:
                    match = re.search(
                        rf"\b{re.escape(item['name'])}\b", clause, re.I
                    )
                    if match:
                        positions.append((match.start(), item["name"]))
                positions.sort()
                for index, (start, short_name) in enumerate(positions):
                    end = (
                        positions[index + 1][0]
                        if index + 1 < len(positions)
                        else len(clause)
                    )
                    targets.append((short_name, clause[start:end]))
            elif re.search(r"\b(?:she|he|her|his|him)\b", clause, re.I) and last_single:
                targets = [(last_single, clause)]
            elif len(present) == 1:
                targets = [(present[0]["name"], clause)]
            for short_name, segment in targets:
                if short_name not in found:
                    continue
                bucket = found[short_name]
                bucket["age"].extend(age_claims(segment))
                bucket["hair"].extend(hair_claims(segment))
                bucket["build"].extend(build_claims(segment))
                item = next(
                    entry for entry in characters if entry["name"] == short_name
                )
                sheet_marks = item["fields"].get("marks") or []
                bucket["marks"].extend(mark_claims(segment, sheet_marks))
    for short_name in found:
        for field in FIELDS:
            unique = []
            seen = set()
            for claim in found[short_name][field]:
                key = json.dumps(claim, sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    unique.append(claim)
            found[short_name][field] = unique
    return found


def age_matches(claim, sheet_age):
    kind = claim["kind"]
    low = sheet_age["min"]
    high = sheet_age["max"]
    tolerance = 2
    if kind == "exact":
        value = claim["value"]
        return low - tolerance <= value <= high + tolerance
    if kind == "range":
        return not (
            claim["max"] < low - tolerance or claim["min"] > high + tolerance
        )
    if kind == "compare":
        base = claim["base"]
        if claim["comparator"] == "older":
            return high > base
        return low < base
    if kind == "qual":
        word = claim["qual"]
        if word in ("older", "old", "elderly", "younger"):
            return False
        if word == "young":
            return high <= 36
    return True


def hair_matches(claim, sheet_hair):
    kind = sheet_hair["kind"]
    if kind == "shaved":
        return claim.get("style") == "shaved" or (
            "shaved" in claim["text"].lower() or "bald" in claim["text"].lower()
        )
    if kind == "color":
        colour = claim.get("color")
        if colour is None:
            return None
        expected = sheet_hair["value"]
        if expected in ("grey", "gray"):
            return colour in ("grey", "gray")
        if expected == "grey-blonde":
            return colour in ("grey-blonde", "grey", "blonde")
        return colour == expected
    if kind == "style":
        style = claim.get("style")
        if style is None:
            return None
        return style == sheet_hair["value"]
    return None


def build_matches(claim, sheet_build):
    word = claim["word"]
    sheet_word = sheet_build["display"].lower()
    if "lean" in sheet_word or "muscular" in sheet_word:
        return word in ("lean", "muscular", "athletic", "slim", "wiry")
    if "tiger cub" in sheet_word:
        return True
    return word in sheet_word


def mark_matches(claim, sheet_marks):
    return bool(claim.get("match"))


def evaluate_claims(field, claims, character):
    sheet_field = character["fields"].get(field)
    if not sheet_field:
        return "unstated", "", "unstated"
    if not claims:
        sheet_value = character["sheet_values"].get(field, "")
        return "unstated", sheet_value, "unstated"
    mismatches = []
    matches = []
    unknowns = []
    for claim in claims:
        if field == "age":
            result = age_matches(claim, sheet_field)
        elif field == "hair":
            result = hair_matches(claim, sheet_field)
        elif field == "build":
            result = build_matches(claim, sheet_field)
        else:
            result = mark_matches(claim, sheet_field)
        if result is False:
            mismatches.append(claim["text"])
        elif result is True:
            matches.append(claim["text"])
        else:
            unknowns.append(claim["text"])
    sheet_value = character["sheet_values"].get(field, "")
    if mismatches:
        panel_value = "; ".join(
            sorted({text for text in mismatches if text})
        )
        return "mismatch", sheet_value, panel_value
    if matches:
        panel_value = "; ".join(
            sorted({text for text in matches if text})
        )
        return "match", sheet_value, panel_value
    panel_value = "; ".join(
        sorted({text for text in unknowns if text})
    ) or "unstated"
    return "unstated", sheet_value, panel_value


def load_issue_records(root):
    by_issue = {}
    for issue in ISSUES:
        rel = REVIEW_DIR / f"{issue}.json"
        if not (root / rel).exists():
            by_issue[issue] = []
            continue
        data = read_json(root, rel)
        if not isinstance(data, dict):
            raise CharacterError(
                f"cannot read {rel.as_posix()}: top level must be an object"
            )
        records = data.get("records")
        if not isinstance(records, list):
            raise CharacterError(
                f"cannot read {rel.as_posix()}: records list is missing or invalid"
            )
        rows = []
        for record in records:
            if not isinstance(record, dict):
                continue
            panel = clean(record.get("panel"))
            if not panel:
                continue
            rows.append((panel, record))
        rows.sort(key=lambda item: item[0])
        by_issue[issue] = rows
    return by_issue


def build_report(root):
    characters = load_characters(root)
    by_issue = load_issue_records(root)
    char_outputs = []
    flagged_flat = []
    totals = {"characters": len(characters), "rows": 0, "flagged": 0, "unstated": 0, "matched": 0}
    for character in characters:
        rows = []
        for issue in ISSUES:
            for panel, record in by_issue[issue]:
                parts = record_prose(record)
                text = " ".join(parts)
                if not re.search(
                    rf"\b{re.escape(character['name'])}\b", text, re.I
                ):
                    continue
                extracted = extract_claims(parts, characters)
                bucket = extracted.get(character["name"])
                if bucket is None:
                    continue
                for field in FIELDS:
                    if not character["fields"].get(field):
                        continue
                    status, sheet_value, panel_value = evaluate_claims(
                        field, bucket.get(field) or [], character
                    )
                    row = {
                        "issue": issue,
                        "panel": panel,
                        "field": field,
                        "sheet_value": sheet_value,
                        "panel_value": panel_value,
                        "status": status,
                    }
                    rows.append(row)
                    totals["rows"] += 1
                    if status == "mismatch":
                        totals["flagged"] += 1
                        flat = {
                            "character": character["character"],
                            **row,
                        }
                        flagged_flat.append(flat)
                    elif status == "unstated":
                        totals["unstated"] += 1
                    else:
                        totals["matched"] += 1
        rows.sort(
            key=lambda row: (
                0 if row["status"] == "mismatch" else 1 if row["status"] == "unstated" else 2,
                row["issue"],
                row["panel"],
                FIELDS.index(row["field"]),
            )
        )
        counts = {
            "flagged": sum(1 for row in rows if row["status"] == "mismatch"),
            "unstated": sum(1 for row in rows if row["status"] == "unstated"),
            "matched": sum(1 for row in rows if row["status"] == "match"),
        }
        char_outputs.append(
            {
                "character": character["character"],
                "name": character["name"],
                "sheet": character["sheet"],
                "sheet_values": character["sheet_values"],
                "counts": counts,
                "rows": rows,
            }
        )
    data = {
        "generated_by": "scripts/art_character_check.py",
        "sources": {
            "sheets": "canon/CHR-NNN.md",
            "cast": SERIES_BIBLE_REL.as_posix(),
            "records": "docs/art-review/issue-NN.json",
        },
        "issues": list(ISSUES),
        "fields": list(FIELDS),
        "characters": char_outputs,
        "totals": totals,
        "flagged": flagged_flat,
    }
    return (
        data,
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        render_markdown(data),
    )


def md_cell(value):
    return clean(value).replace("|", "\\|") or "-"


def render_markdown(data):
    totals = data["totals"]
    lines = [
        "# Art Character Check",
        "",
        "This file is generated by `python scripts/art_character_check.py`.",
        "Do not edit it by hand. It compares each named character in the",
        "panel records for issue-01, issue-02 and issue-03 against the",
        "one character sheet in `canon/CHR-NNN.md` (or the cast entry in",
        "`docs/SERIES-BIBLE.md` when a character has no full sheet).",
        "",
        f"Totals: {totals['flagged']} flagged, {totals['unstated']} unstated, "
        f"{totals['matched']} matched ({totals['rows']} rows for "
        f"{totals['characters']} characters).",
        "",
    ]
    for character in data["characters"]:
        counts = character["counts"]
        lines.append(f"## {character['character']}")
        lines.append("")
        lines.append(f"Sheet: `{character['sheet']}`")
        values = character["sheet_values"]
        if any(values.values()):
            lines.append(
                "Sheet values: "
                + "; ".join(
                    f"{field} {values[field]}"
                    for field in FIELDS
                    if values[field]
                )
                + "."
            )
        else:
            lines.append("Sheet values: the sheet states no age, hair, build or fixed marks.")
        lines.append(
            f"Counts: {counts['flagged']} flagged, {counts['unstated']} unstated, "
            f"{counts['matched']} matched."
        )
        lines.append("")
        sections = (
            ("Flagged", "mismatch"),
            ("Unstated", "unstated"),
            ("Matched", "match"),
        )
        for title, status in sections:
            rows = [row for row in character["rows"] if row["status"] == status]
            if status == "match":
                lines.append(f"### Matched ({len(rows)})")
                lines.append("")
                continue
            lines.append(f"### {title} ({len(rows)})")
            lines.append("")
            if not rows:
                lines.append("None.")
                lines.append("")
                continue
            lines.append("| Issue | Panel | Field | Sheet value | Panel value |")
            lines.append("| --- | --- | --- | --- | --- |")
            for row in rows:
                lines.append(
                    "| {issue} | {panel} | {field} | {sheet} | {panel_value} |".format(
                        issue=md_cell(row["issue"]),
                        panel=md_cell(row["panel"]),
                        field=md_cell(row["field"]),
                        sheet=md_cell(row["sheet_value"]),
                        panel_value=md_cell(row["panel_value"]),
                    )
                )
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_report(root, json_text, md_text):
    for rel in (JSON_REL, MD_REL):
        if panel_spec.has_symlink_component(root, rel):
            raise CharacterError(
                f"cannot write {rel.as_posix()}: path is a symlink; "
                "refusing to write through it"
            )
    try:
        safe_write.write_text_many(
            root,
            [(JSON_REL, json_text), (MD_REL, md_text)],
            mode=0o644,
            preserve_mode=False,
            create_parents=True,
        )
    except OSError as exc:
        shown = getattr(exc, "shown", None) or JSON_REL.as_posix()
        raise CharacterError(
            f"cannot write {shown}: {safe_write.reason_of(exc)}"
        ) from None


def read_text_or_none(root, rel):
    if panel_spec.has_symlink_component(root, rel):
        return None
    path = root / rel
    if not path.is_file():
        return None
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        return None
    return text


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv in (["-h"], ["--help"]):
            print("Usage: python scripts/art_character_check.py")
            print("       python scripts/art_character_check.py --write")
            print("       python scripts/art_character_check.py --check")
            return 0
        if any(arg not in ("--write", "--check") for arg in argv):
            bad = next(
                arg for arg in argv if arg not in ("--write", "--check")
            )
            print(f"Error: unknown argument {bad!r}")
            return 1
        if "--write" in argv and "--check" in argv:
            print("Error: choose either --write or --check, not both")
            return 1
        root = Path.cwd()
        data, json_text, md_text = build_report(root)
        if "--check" in argv:
            if (
                read_text_or_none(root, JSON_REL) != json_text
                or read_text_or_none(root, MD_REL) != md_text
            ):
                print(
                    "Error: art character check report is stale against the "
                    "records and sheets; run python "
                    "scripts/art_character_check.py --write"
                )
                return 1
            print(
                f"OK: art character check is current: "
                f"{data['totals']['flagged']} flagged, "
                f"{data['totals']['unstated']} unstated"
            )
            return 0
        write_report(root, json_text, md_text)
        print(
            f"Art character check: {data['totals']['flagged']} flagged, "
            f"{data['totals']['unstated']} unstated, "
            f"{data['totals']['matched']} matched"
        )
        return 0
    except CharacterError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
