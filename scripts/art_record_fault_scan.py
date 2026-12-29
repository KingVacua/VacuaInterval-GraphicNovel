#!/usr/bin/env python3
"""Scan drawn panel records for brief facts that the record never asserts.

Usage:
  python scripts/art_record_fault_scan.py
  python scripts/art_record_fault_scan.py --write
  python scripts/art_record_fault_scan.py --check
  python scripts/art_record_fault_scan.py --help

For each drawn panel (a pass record in docs/art-review/issue-NN.json), this
reads the landed sidecar record, the pose record in poses/issue-NN.json and
the scene brief in scenes/issue-NN.json. It checks seven fault types:

  hair            brief names hair
  light           brief names a time of day (night, dusk, dawn, and so on)
  blood           brief names blood
  lid_pattern     brief names a well lid
  arm_hand_pose   brief names an arm or hand pose
  strap           brief names a strap or padding
  age             brief states an age

A panel is flagged when the brief claims a fault type and no checkable record
field asserts the matching fact. Each type reads a fixed field:

  hair            fault_checks.hair, or proportions_notes / anatomy_notes /
                  camera_notes with a hair colour
  light           fault_checks.light, or camera_notes with the time of day
  blood           fault_checks.blood, or anatomy_notes / camera_notes with the
                  blood amount (pool, puddle, spread)
  lid_pattern     fault_checks.lid_pattern, or proportions_notes /
                  anatomy_notes / camera_notes naming the horn shape
  arm_hand_pose   fault_checks.arm_hand_pose, or non-empty hands in the pose
                  record figures list
  strap           fault_checks.strap, or proportions_notes / anatomy_notes /
                  camera_notes with a padded strap or cuff
  age             fault_checks.age, or proportions_notes / anatomy_notes with
                  the stated age

The default run and --write write docs/art-review/art-fault-scan.json and
docs/art-review/art-fault-scan.md through scripts/safe_write.py. --check
exits 1 only when a record itself claims a fault fact (a fault checkable
field is present) and that field does not assert the matching brief fact.
It never fails on picture content. A record or file it cannot parse is
reported, not failed.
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

REVIEW_DIR = Path("docs/art-review")
SCENE_DIR = Path("scenes")
POSE_DIR = Path("poses")
JSON_REL = Path("docs/art-review/art-fault-scan.json")
MD_REL = Path("docs/art-review/art-fault-scan.md")
ISSUE_FILE_RE = re.compile(r"^issue-([0-9]+)\.json$")
FAULT_TYPES = (
    "hair",
    "light",
    "blood",
    "lid_pattern",
    "arm_hand_pose",
    "strap",
    "age",
)
CHECKABLE_FIELDS = {
    "hair": "fault_checks.hair or hair colour in proportions_notes, anatomy_notes or camera_notes",
    "light": "fault_checks.light or record text that agrees with the scene brief vibes.light",
    "blood": "fault_checks.blood or blood amount in anatomy_notes or camera_notes",
    "lid_pattern": "fault_checks.lid_pattern or horn shape in proportions_notes, anatomy_notes or camera_notes, checked field by field",
    "arm_hand_pose": "fault_checks.arm_hand_pose or pose record figures[].hands matching the brief and anatomy hand pose",
    "strap": "fault_checks.strap or padded strap in proportions_notes, anatomy_notes or camera_notes",
    "age": "fault_checks.age or stated age in proportions_notes or anatomy_notes (age claimed in the brief or record prose)",
}

HAIR_WORD_RE = re.compile(r"\bhair\b", re.I)
HAIR_COLOUR_RE = re.compile(
    r"\b(dark|black|grey|gray|white|silver|blonde|brown|auburn|red)\b"
    r"(?:\s+\w+){0,3}\s+hair\b"
    r"|\bhair\b(?:\s+\w+){0,3}\s+"
    r"\b(dark|black|grey|gray|white|silver|blonde|brown|auburn|red)\b",
    re.I,
)
LIGHT_WORD_RE = re.compile(
    r"\b(deep night|night|dusk|dawn|twilight|evening|morning|midday|daylight)\b",
    re.I,
)
BLOOD_WORD_RE = re.compile(r"\bblood(?:y)?\b", re.I)
BLOOD_AMOUNT_RE = re.compile(
    r"\b(pool|pools|puddling|puddle|puddles|spread|spreads|spreading)\b",
    re.I,
)
LID_WORD_RE = re.compile(r"\b(lid|lidded)\b|\biron well\b|\bwell lid\b", re.I)
HORN_RE = re.compile(r"\bhorn(?:-shaped)?\b", re.I)
LIGHT_SOURCE_DEFS = (
    ("streetlamp", r"street\s*lamp|streetlamp|street\s*light"),
    ("flashlight", r"flashlight"),
    ("bulb", r"\bbulbs?\b"),
    ("candle", r"\bcandles?\b"),
    ("moon", r"moonlight|\bmoon\b"),
    ("window", r"(?:cold|gray|grey|moon|lighted)\s+window|window\s+(?:glow|light)"),
    ("lamp", r"\blamps?\b"),
    ("jar_ruby", r"jars?\s+of[^.;]{0,30}light|ruby\s+(?:point|glow|light|gleam)"),
)
LIGHT_TIME_RE = re.compile(
    r"\b(dawn|dusk|night|morning|evening|twilight|daylight|midday|"
    r"sunset|sunrise|midnight)\b",
    re.I,
)
LIGHT_COMPAT = {
    "lamp": {"lamp"},
    "streetlamp": {"streetlamp", "lamp"},
    "flashlight": {"flashlight"},
    "bulb": {"bulb"},
    "candle": {"candle"},
    "window": {"window", "moon"},
    "moon": {"moon", "window"},
    "jar_ruby": {"jar_ruby"},
    "practical": {
        "lamp", "streetlamp", "flashlight", "bulb", "candle",
        "window", "moon", "jar_ruby",
    },
}
LIGHT_RECORD_FIELDS = (
    "camera_notes",
    "anatomy_notes",
    "proportions_notes",
    "staging",
    "action",
    "location",
    "script_shot",
)
LID_PATTERN_CLAIM_RE = re.compile(
    r"\biron[-\s]?lidded\s+well\b|\biron\s+well\s+lid\b|\bwell\s+lid\b",
    re.I,
)
LID_PATTERN_WORD_RE = re.compile(r"\b(horn(?:-shaped)?|barred)\b", re.I)
LID_CONTRADICTION_RE = re.compile(
    r"\b(?:radial\s+bars?|straight\s+bars?|iron\s+bars?|bars?\s+instead)\b",
    re.I,
)
LID_RECORD_FIELDS = ("proportions_notes", "anatomy_notes", "camera_notes")
HAND_WORD_RE = re.compile(
    r"\b(fist|fists|palm|palms|fingers?|forearm|arms?|hands?|grip|grips|"
    r"gripping|wrist|wrists|knuckles?)\b",
    re.I,
)
STRAP_WORD_RE = re.compile(r"\b(strap|straps|padded)\b", re.I)
PADDED_STRAP_RE = re.compile(
    r"padded\b[^.\n]{0,25}\b(strap|straps|cuff|cuffs)\b"
    r"|\b(strap|straps|cuff|cuffs)\b[^.\n]{0,25}\bpadded\b",
    re.I,
)
AGE_CLAIM_RE = re.compile(
    r"\b(?:twenties|thirties|forties|fifties|sixties|seventies|eighties)\b"
    r"|\b\d{1,2}[- ]years?[- ]old\b"
    r"|\baged \d{1,2}\b"
    r"|\b\d0s\b",
    re.I,
)
AGE_ASSERT_RE = re.compile(
    r"\b(?:twenties|thirties|forties|fifties|sixties|seventies|eighties)\b"
    r"|\b\d{1,2}[- ]years?[- ]old\b"
    r"|\b(?:reads?|is|aged?|about|around|near)\s+"
    r"(?:about\s+|around\s+)?\d{1,2}\b"
    r"|\b\d0s\b",
    re.I,
)
DECADE_DIGITS = {
    "twenties": "20",
    "thirties": "30",
    "forties": "40",
    "fifties": "50",
    "sixties": "60",
    "seventies": "70",
    "eighties": "80",
}
HAND_SENTENCE_RE = re.compile(
    r"\b(hands?|palms?|fists?|fingers?|forearms?|wrists?|grips?|gripping|"
    r"knuckles?)\b",
    re.I,
)
PALM_ORIENT_RE = re.compile(
    r"\bpalms?\s+(up|down|out|open|flat|spread)\b", re.I
)
OPEN_HAND_RE = re.compile(
    r"\b(?:open\s+hands?|hands?\s+open|open\s+palms?|palms?\s+open)\b", re.I
)
FIST_RE = re.compile(r"\b(?:fists?|clench(?:ed|es|ing)?)\b", re.I)
CLOSED_HAND_RE = re.compile(
    r"\b(?:hands?|fingers?)\s+clos(?:e|ed|ing)\b", re.I
)
GRIP_RE = re.compile(r"\bgrip(?:s|ping|ped)?\b", re.I)
FLAT_RE = re.compile(r"\bflat\b", re.I)
SPREAD_RE = re.compile(r"\bspread(?:s|ing)?\b", re.I)
HAND_DESC_PATTERNS = {
    "palm up": r"\bpalms?[-\s]+up\b",
    "palm down": r"\bpalms?[-\s]+down\b",
    "palm out": r"\bpalms?[-\s]+out\b",
    "palm open": r"\bpalms?[-\s]+open\b|\bopen\s+palms?\b",
    "palm flat": r"\bpalms?[-\s]+flat\b",
    "palm spread": r"\bpalms?[-\s]+spread\b",
    "open": r"\bopen\b",
    "fist": r"\bfists?\b|\bclench",
    "closed": r"\bclos(?:e|ed)\b|\bfists?\b|\bclench",
    "grip": r"\bgrip",
    "flat": r"\bflat\b",
    "spread": r"\bspread\b|\bsplay",
}


class ScanError(Exception):
    """One plain refusal line for an unreadable or unwritable input."""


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


def parse_args(argv):
    if not argv:
        return "write"
    if argv in (["-h"], ["--help"]):
        return "help"
    if argv in (["--write"], ["--update"]):
        return "write"
    if argv == ["--check"]:
        return "check"
    raise ScanError(f"unexpected argument '{panel_spec.short_arg(argv[0])}'")


def read_json_text(root, rel, errors):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        errors.append(f"{shown}: path is a symlink; refusing to read outside the repo")
        return None
    path = root / rel
    if not path.exists():
        errors.append(f"{shown}: is missing")
        return None
    if not path.is_file():
        errors.append(f"{shown}: not a regular file")
        return None
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        errors.append(error)
        return None
    try:
        return json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        errors.append(f"{shown}: invalid JSON: {exc}")
        return None


def brief_text(brief):
    parts = [clean(brief.get("essentials"))]
    essences = brief.get("essences")
    if isinstance(essences, dict):
        for key in ("body_signal", "sensory"):
            parts.append(clean(essences.get(key)))
    vibes = brief.get("vibes")
    if isinstance(vibes, dict):
        for key in ("light", "weather", "texture"):
            parts.append(clean(vibes.get(key)))
        palette = vibes.get("palette")
        if isinstance(palette, list):
            parts.extend(clean(item) for item in palette)
    depths = brief.get("depths")
    if isinstance(depths, dict):
        for key in ("foreground", "middle_ground", "background"):
            parts.append(clean(depths.get(key)))
    parts.append(clean(brief.get("continuity_carry")))
    return " ".join(part for part in parts if part)


def body_text(brief):
    parts = [clean(brief.get("essentials"))]
    essences = brief.get("essences")
    if isinstance(essences, dict):
        parts.append(clean(essences.get("body_signal")))
    return " ".join(part for part in parts if part)


def hair_asserts(text):
    """Return the hair colour phrases a text asserts, skipping negated ones."""
    found = []
    lowered = text.lower()
    for match in HAIR_COLOUR_RE.finditer(text):
        colour = (match.group(1) or match.group(2) or "").lower()
        before = lowered[max(0, match.start() - 14):match.start()]
        if re.search(r"\b(?:never|not|no|without)\s+$", before):
            continue
        found.append(colour)
    return found


def light_asserts(text, words):
    lowered = text.lower()
    missing = []
    for word in words:
        key = "night" if word in ("night", "deep night") else word
        if not re.search(rf"\b{re.escape(key)}\b", lowered):
            missing.append(key)
    return missing


def age_asserts(text, expected):
    lowered = text.lower()
    if not AGE_ASSERT_RE.search(lowered):
        return False
    for item in expected:
        if item in DECADE_DIGITS:
            digits = DECADE_DIGITS[item]
            if not re.search(
                rf"\b(?:{item}|{digits}s)\b", lowered
            ):
                return False
        else:
            if not re.search(rf"\b{re.escape(item)}\b", lowered):
                return False
    return True


def expected_ages(age_matches):
    expected = []
    for raw in age_matches:
        item = raw.lower()
        match = re.search(r"\d{1,2}", item)
        if item in DECADE_DIGITS:
            expected.append(item)
        elif item in ("20s", "30s", "40s", "50s", "60s", "70s", "80s"):
            expected.append(DECADE_DIGITS.get(item, item))
        elif match:
            expected.append(match.group(0))
    return expected


def age_claim_from_record(record):
    parts = [
        clean(record.get(key))
        for key in ("camera_notes", "proportions_notes", "anatomy_notes")
        if isinstance(record.get(key), str)
    ]
    text = " ".join(parts)
    matches = AGE_CLAIM_RE.findall(text)
    if not matches:
        return None
    return {
        "detail": "record prose: " + ", ".join(matches),
        "expected": expected_ages(matches),
    }


def hand_descriptors(text):
    """Return the hand pose details a text states (palm up, fist, open)."""
    found = set()
    for sentence in re.split(r"[.;]", text or ""):
        if not HAND_SENTENCE_RE.search(sentence):
            continue
        lowered = sentence.lower()

        def add(descriptor, start):
            before = lowered[max(0, start - 14):start]
            if re.search(r"\b(?:no|not|never|without)\s+$", before):
                return
            found.add(descriptor)

        for match in PALM_ORIENT_RE.finditer(lowered):
            add("palm " + match.group(1), match.start())
        for regex, descriptor in (
            (OPEN_HAND_RE, "open"),
            (FIST_RE, "fist"),
            (CLOSED_HAND_RE, "closed"),
            (GRIP_RE, "grip"),
            (FLAT_RE, "flat"),
            (SPREAD_RE, "spread"),
        ):
            match = regex.search(lowered)
            if match:
                add(descriptor, match.start())
    return found


def hand_text_asserts(text, descriptors):
    for descriptor in sorted(descriptors):
        pattern = HAND_DESC_PATTERNS.get(descriptor)
        if pattern and not re.search(pattern, text, re.I):
            return False
    return True


def light_sources(text):
    lowered = clean(text).lower()
    found = set()
    for name, pattern in LIGHT_SOURCE_DEFS:
        if re.search(pattern, lowered):
            found.add(name)
    if re.search(r"\bpractical source\b", lowered):
        found.add("practical")
    return found


def light_times(text):
    return {match.group(1).lower() for match in LIGHT_TIME_RE.finditer(text or "")}


def stated_light_claim(brief):
    """Return the one stated light field of the scene brief, vibes.light."""
    vibes = brief.get("vibes") if isinstance(brief, dict) else None
    light = clean(vibes.get("light")) if isinstance(vibes, dict) else ""
    if not light:
        return None
    return {
        "detail": light,
        "sources": sorted(light_sources(light)),
        "times": sorted(light_times(light)),
    }


def light_allowed(claim):
    allowed = set()
    for source in claim.get("sources") or []:
        allowed |= LIGHT_COMPAT.get(source, {source})
    return allowed


def light_disagrees(text, claim, require_assert=False):
    """True when a text states a light that conflicts with the stated light."""
    sources = light_sources(text)
    times = light_times(text)
    stated_sources = set(claim.get("sources") or [])
    stated_times = set(claim.get("times") or [])
    allowed = light_allowed(claim)
    if stated_sources:
        if sources:
            if not (sources & allowed):
                return True
            if require_assert and (sources - allowed):
                return True
        elif require_assert:
            return True
    elif require_assert and stated_times and not times:
        return True
    if stated_times:
        if times:
            if not (times & stated_times):
                return True
            if require_assert and (stated_times - times):
                return True
        elif require_assert:
            return True
    return False


def stated_lid_claim(brief):
    """Return the one stated iron well lid pattern of the scene brief."""
    text = brief_text(brief)
    if not LID_PATTERN_CLAIM_RE.search(text):
        return None
    words = sorted(
        {match.group(1).lower() for match in LID_PATTERN_WORD_RE.finditer(text)}
    )
    if not words:
        return None
    return {
        "detail": "iron well lid pattern (" + ", ".join(words) + ")",
        "pattern": "horn",
    }


def lid_record_asserts(record, claim):
    """Compare each record field against the one stated lid pattern."""
    asserted = False
    for key in LID_RECORD_FIELDS:
        value = record.get(key)
        if not isinstance(value, str) or not clean(value):
            continue
        text = clean(value)
        if LID_CONTRADICTION_RE.search(text) and not HORN_RE.search(text):
            return False
        if HORN_RE.search(text) and re.search(
            r"\b(lid|well|relief|pattern|motif)\b", text, re.I
        ):
            asserted = True
    return asserted


def claims_from_brief(brief):
    """Return {fault_type: detail} for each fault fact the brief claims."""
    text = brief_text(brief)
    body = body_text(brief)
    claims = {}
    if HAIR_WORD_RE.search(text):
        colours = sorted(set(hair_asserts(text)))
        claims["hair"] = {"detail": "hair", "colours": colours}
    light_claim = stated_light_claim(brief)
    if light_claim:
        claims["light"] = light_claim
    if BLOOD_WORD_RE.search(text):
        claims["blood"] = {"detail": "blood", "amount": "pool, puddle or spread"}
    lid_claim = stated_lid_claim(brief)
    if lid_claim:
        claims["lid_pattern"] = lid_claim
    hand_match = HAND_WORD_RE.search(body)
    if hand_match:
        claims["arm_hand_pose"] = {
            "detail": hand_match.group(1).lower(),
            "text": body,
        }
    strap_match = STRAP_WORD_RE.search(text)
    if strap_match:
        claims["strap"] = {"detail": strap_match.group(1).lower()}
    age_matches = AGE_CLAIM_RE.findall(text)
    if age_matches:
        claims["age"] = {
            "detail": ", ".join(age_matches),
            "expected": expected_ages(age_matches),
        }
    return claims


def record_text(record, keys):
    return " ".join(
        clean(record.get(key))
        for key in keys
        if isinstance(record.get(key), str)
    )


def record_claim_fields(record):
    """Return {fault_type: value} for checkable claim fields in the record."""
    found = {}
    checks = record.get("fault_checks")
    if isinstance(checks, dict):
        for key, value in checks.items():
            found[key] = value
    elif checks is not None:
        found["__fault_checks__"] = checks
    for key in FAULT_TYPES:
        if key in record:
            found.setdefault(key, record.get(key))
    return found


def field_asserts(fault_type, value, claim):
    """True when one explicit checkable field asserts the claimed fact."""
    if not isinstance(value, str) or not clean(value):
        return False
    text = clean(value)
    if fault_type == "hair":
        colours = hair_asserts(text)
        if not colours:
            return False
        expected = claim.get("colours") or []
        if expected and not any(colour in expected for colour in colours):
            return False
        return True
    if fault_type == "light":
        return not light_disagrees(text, claim, require_assert=True)
    if fault_type == "blood":
        return bool(BLOOD_AMOUNT_RE.search(text))
    if fault_type == "lid_pattern":
        return bool(HORN_RE.search(text))
    if fault_type == "arm_hand_pose":
        return bool(text)
    if fault_type == "strap":
        return bool(PADDED_STRAP_RE.search(text))
    if fault_type == "age":
        return age_asserts(text, claim.get("expected") or [])
    return False


def record_asserts(fault_type, record, pose, claim):
    """Return True when the record or pose record asserts the claimed fact."""
    fields = record_claim_fields(record)
    value = fields.get(fault_type)
    if value is not None:
        return field_asserts(fault_type, value, claim)
    if fault_type == "hair":
        text = record_text(
            record, ("proportions_notes", "anatomy_notes", "camera_notes")
        )
        colours = hair_asserts(text)
        expected = claim.get("colours") or []
        if not colours:
            return False
        if expected and not any(colour in expected for colour in colours):
            return False
        return True
    if fault_type == "light":
        text = record_text(record, LIGHT_RECORD_FIELDS)
        return not light_disagrees(text, claim, require_assert=False)
    if fault_type == "blood":
        text = record_text(record, ("anatomy_notes", "camera_notes"))
        return bool(BLOOD_AMOUNT_RE.search(text))
    if fault_type == "lid_pattern":
        return lid_record_asserts(record, claim)
    if fault_type == "arm_hand_pose":
        figures = pose.get("figures") if isinstance(pose, dict) else None
        if not isinstance(figures, list):
            return False
        hand_texts = []
        for figure in figures:
            if not isinstance(figure, dict):
                continue
            hands = figure.get("hands")
            if not isinstance(hands, dict):
                continue
            for value in hands.values():
                if clean(value):
                    hand_texts.append(clean(value))
        if not hand_texts:
            return False
        pose_text = " ".join(hand_texts)
        descriptors = hand_descriptors(claim.get("text", ""))
        descriptors |= hand_descriptors(clean(record.get("anatomy_notes")))
        return hand_text_asserts(pose_text, descriptors)
    if fault_type == "strap":
        text = record_text(
            record, ("proportions_notes", "anatomy_notes", "camera_notes")
        )
        return bool(PADDED_STRAP_RE.search(text))
    if fault_type == "age":
        text = record_text(record, ("proportions_notes", "anatomy_notes"))
        return age_asserts(text, claim.get("expected") or [])
    return False


def fault_record_field(record, fault_type, claim):
    """Return the record field that should state the brief fact."""
    if isinstance(record, dict):
        checks = record.get("fault_checks")
        if isinstance(checks, dict) and fault_type in checks:
            return f"fault_checks.{fault_type}"
    if fault_type == "light":
        if isinstance(record, dict):
            for key in LIGHT_RECORD_FIELDS:
                value = record.get(key)
                if (
                    isinstance(value, str)
                    and clean(value)
                    and light_disagrees(value, claim, require_assert=False)
                ):
                    return key
        return "camera_notes"
    if fault_type == "arm_hand_pose":
        return "poses figures[].hands"
    return {
        "hair": "proportions_notes",
        "blood": "anatomy_notes",
        "lid_pattern": "camera_notes",
        "strap": "proportions_notes",
        "age": "proportions_notes",
    }.get(fault_type, "record")


def record_fault_issues(record, pose, brief):
    """Return the scan issues for one record against its scene brief.

    This is the single rule check used by both the report scan and the
    panel intake gate.
    """
    claims = claims_from_brief(brief)
    if "age" not in claims:
        age_claim = age_claim_from_record(record)
        if age_claim:
            claims["age"] = age_claim
    issues = []
    for fault_type in FAULT_TYPES:
        claim = claims.get(fault_type)
        if claim is None:
            continue
        if record_asserts(fault_type, record, pose, claim):
            continue
        issues.append(
            {
                "fault": fault_type,
                "brief_claim": claim["detail"],
                "missing": CHECKABLE_FIELDS[fault_type],
                "field": fault_record_field(record, fault_type, claim),
            }
        )
    return issues


def load_issue_records(root, issue, unparsed):
    rel = REVIEW_DIR / f"{issue}.json"
    errors = []
    data = read_json_text(root, rel, errors)
    if data is None:
        unparsed.append({"issue": issue, "panel": None, "reason": errors[0]})
        return None
    if not isinstance(data, dict):
        unparsed.append(
            {
                "issue": issue,
                "panel": None,
                "reason": f"{rel.as_posix()}: top level must be an object",
            }
        )
        return None
    records = data.get("records")
    if not isinstance(records, list):
        unparsed.append(
            {
                "issue": issue,
                "panel": None,
                "reason": f"{rel.as_posix()}: records list is missing or invalid",
            }
        )
        return None
    by_panel = {}
    for record in records:
        if not isinstance(record, dict):
            unparsed.append(
                {
                    "issue": issue,
                    "panel": None,
                    "reason": f"{rel.as_posix()}: record is not an object",
                }
            )
            continue
        panel_id = record.get("panel")
        if not isinstance(panel_id, str) or not panel_id.strip():
            unparsed.append(
                {
                    "issue": issue,
                    "panel": None,
                    "reason": f"{rel.as_posix()}: record has no panel id",
                }
            )
            continue
        panel_id = panel_id.strip()
        if panel_id in by_panel:
            unparsed.append(
                {
                    "issue": issue,
                    "panel": panel_id,
                    "reason": f"{rel.as_posix()}: panel {panel_id} repeats",
                }
            )
            continue
        by_panel[panel_id] = record
    return by_panel


def load_side_map(root, issue, folder, key, label, unparsed):
    rel = folder / f"{issue}.json"
    errors = []
    data = read_json_text(root, rel, errors)
    if data is None:
        unparsed.append({"issue": issue, "panel": None, "reason": errors[0]})
        return None
    records = data.get(key) if isinstance(data, dict) else None
    if not isinstance(records, list):
        unparsed.append(
            {
                "issue": issue,
                "panel": None,
                "reason": f"{rel.as_posix()}: {label} list is missing or invalid",
            }
        )
        return None
    by_panel = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        panel_id = record.get("panel")
        if isinstance(panel_id, str) and panel_id.strip():
            by_panel[panel_id.strip()] = record
    return by_panel


def issue_names(root):
    folder = root / REVIEW_DIR
    if not folder.is_dir() or panel_spec.is_unreadable_dir(folder):
        return []
    try:
        names = sorted(folder.iterdir(), key=lambda path: path.name)
    except OSError:
        return []
    issues = []
    for path in names:
        match = ISSUE_FILE_RE.match(path.name)
        if match and not path.is_symlink() and path.is_file():
            issues.append(f"issue-{int(match.group(1)):02d}")
    return sorted(set(issues))


def build_report(root):
    issues = issue_names(root)
    issue_rows = []
    flagged = []
    unparsed = []
    totals = {fault_type: 0 for fault_type in FAULT_TYPES}
    for issue in issues:
        reviews = load_issue_records(root, issue, unparsed)
        briefs = load_side_map(
            root, issue, SCENE_DIR, "briefs", "scene brief", unparsed
        )
        poses = load_side_map(
            root, issue, POSE_DIR, "records", "pose record", unparsed
        )
        drawn = 0
        counts = {fault_type: 0 for fault_type in FAULT_TYPES}
        if reviews is not None:
            for panel_id in sorted(reviews):
                record = reviews[panel_id]
                if record.get("result") != "pass":
                    continue
                drawn += 1
                if briefs is None:
                    continue
                brief = briefs.get(panel_id)
                if not isinstance(brief, dict):
                    unparsed.append(
                        {
                            "issue": issue,
                            "panel": panel_id,
                            "reason": "no scene brief for this panel",
                        }
                    )
                    continue
                pose = poses.get(panel_id) if isinstance(poses, dict) else None
                for item in record_fault_issues(record, pose, brief):
                    fault_type = item["fault"]
                    counts[fault_type] += 1
                    totals[fault_type] += 1
                    flagged.append(
                        {
                            "issue": issue,
                            "panel": panel_id,
                            "fault": fault_type,
                            "brief_claim": item["brief_claim"],
                            "missing": item["missing"],
                        }
                    )
        issue_rows.append(
            {
                "issue": issue,
                "drawn": drawn,
                "flagged": sum(counts.values()),
                "counts": counts,
            }
        )
    data = {
        "generated_by": "scripts/art_record_fault_scan.py",
        "sources": {
            "reviews": "docs/art-review/issue-NN.json",
            "poses": "poses/issue-NN.json",
            "scenes": "scenes/issue-NN.json",
        },
        "fault_types": list(FAULT_TYPES),
        "checkable_fields": CHECKABLE_FIELDS,
        "issues": issue_rows,
        "totals": totals,
        "flagged": flagged,
        "unparsed": unparsed,
    }
    summary = render_summary(issue_rows, totals, unparsed)
    return data, render_json(data), render_markdown(data), summary


def render_summary(issue_rows, totals, unparsed):
    counts = " ".join(
        f"{fault_type} {totals[fault_type]}" for fault_type in FAULT_TYPES
    )
    rows = "; ".join(
        f"{row['issue']} drawn {row['drawn']} flagged {row['flagged']}"
        for row in issue_rows
    )
    line = f"Art fault scan: {rows or 'no issues'}; {counts}"
    if unparsed:
        line += f"; unparsed {len(unparsed)}"
    return line


def render_json(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def render_markdown(data):
    lines = [
        "# Art Fault Scan",
        "",
        "This file is generated by `python scripts/art_record_fault_scan.py`.",
        "Do not edit it by hand. It reads every drawn panel record, pose record",
        "and scene brief. A panel is flagged when the brief claims a fault fact",
        "and no checkable record field asserts it. The report lists the fault",
        "type and the missing field. It never changes art.",
        "",
        "## Summary",
        "",
        "| Issue | Drawn | Flagged | " + " | ".join(FAULT_TYPES) + " |",
        "| --- | --- | --- | " + " | ".join("---" for _ in FAULT_TYPES) + " |",
    ]
    for row in data["issues"]:
        counts = " | ".join(str(row["counts"][name]) for name in FAULT_TYPES)
        lines.append(
            f"| {row['issue']} | {row['drawn']} | {row['flagged']} | {counts} |"
        )
    lines.extend(
        [
            "",
            "## Totals",
            "",
        ]
    )
    for fault_type in FAULT_TYPES:
        lines.append(
            f"- {fault_type}: {data['totals'][fault_type]} "
            f"(field: {CHECKABLE_FIELDS[fault_type]})"
        )
    lines.extend(["", "## Flagged panels", ""])
    if not data["flagged"]:
        lines.append("No flags.")
    for item in data["flagged"]:
        lines.append(
            f"- {item['issue']} {item['panel']} - {item['fault']}: "
            f"missing {item['missing']} (brief claims: {item['brief_claim']})"
        )
    lines.extend(["", "## Unparsed records", ""])
    if not data["unparsed"]:
        lines.append("No unparsed records.")
    for item in data["unparsed"]:
        panel = f" {item['panel']}" if item.get("panel") else ""
        lines.append(f"- {item['issue']}{panel}: {item['reason']}")
    return "\n".join(lines).rstrip() + "\n"


def write_reports(root, json_text, md_text):
    for rel in (JSON_REL, MD_REL):
        if panel_spec.has_symlink_component(root, rel):
            raise ScanError(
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
        raise ScanError(
            f"cannot write {shown}: {safe_write.reason_of(exc)}"
        ) from None


def check_claims(root):
    """Return plain error lines for checkable claim fields that fail to assert."""
    problems = []
    unparsed = []
    issues = issue_names(root)
    for issue in issues:
        reviews = load_issue_records(root, issue, unparsed)
        if reviews is None:
            continue
        briefs = load_side_map(
            root, issue, SCENE_DIR, "briefs", "scene brief", unparsed
        )
        for panel_id in sorted(reviews):
            record = reviews[panel_id]
            if record.get("result") != "pass":
                continue
            claim_fields = record_claim_fields(record)
            if not claim_fields:
                continue
            brief = briefs.get(panel_id) if isinstance(briefs, dict) else None
            claims = (
                claims_from_brief(brief) if isinstance(brief, dict) else {}
            )
            for fault_type, value in sorted(claim_fields.items()):
                if fault_type == "__fault_checks__":
                    problems.append(
                        f"{issue} {panel_id}: fault_checks must be an object, "
                        f"not {type(value).__name__}"
                    )
                    continue
                if fault_type not in FAULT_TYPES:
                    problems.append(
                        f"{issue} {panel_id}: fault field {fault_type!r} "
                        "is not a known fault type"
                    )
                    continue
                claim = claims.get(fault_type) or {
                    "detail": "",
                    "colours": [],
                    "words": [],
                    "expected": [],
                }
                if not field_asserts(fault_type, value, claim):
                    problems.append(
                        f"{issue} {panel_id}: {fault_type} field does not "
                        f"assert the claimed fact ({CHECKABLE_FIELDS[fault_type]})"
                    )
    return problems, unparsed


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        action = parse_args(argv)
        if action == "help":
            print("Usage: python scripts/art_record_fault_scan.py")
            print("       python scripts/art_record_fault_scan.py --write")
            print("       python scripts/art_record_fault_scan.py --check")
            return 0
        root = Path.cwd()
        if action == "check":
            problems, unparsed = check_claims(root)
            for item in unparsed:
                panel = f" {item['panel']}" if item.get("panel") else ""
                print(
                    f"Reported (not failed): {item['issue']}{panel}: "
                    f"{plain_text(item['reason'])}"
                )
            if problems:
                for line in problems:
                    print(f"Error: {plain_text(line)}")
                return 1
            print(
                f"OK: art record fault scan check passed "
                f"({len(unparsed)} unparsed record(s) reported)"
            )
            return 0
        data, json_text, md_text, summary = build_report(root)
        write_reports(root, json_text, md_text)
        print(summary)
        return 0
    except ScanError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
