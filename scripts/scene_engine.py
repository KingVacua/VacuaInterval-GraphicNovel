#!/usr/bin/env python3
"""Scene engine: validate scene briefs and write the art-prompt file.

Reads every issue script, docs/art-review/issue-NN.json and
scenes/issue-NN.json, enforces the scene rules, writes
scenes/issue-NN-prompts.md through the shared safe writer, and prints
`ok (N panels, N briefs)` or one `Error:` line per problem.

Usage:
  python scripts/scene_engine.py [issue]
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

PAGE_RE = re.compile(r"^##\s+Page\s+([0-9]+)\s*$")
PANEL_RE = re.compile(r"^###\s+Panel\s+([0-9]+)\s*$")
FIELD_RE = re.compile(r"^-\s*([^:]+):(.*)$")
WORD_RE = re.compile(r"[A-Za-z]+")
STOPWORDS = {
    "the", "and", "for", "with", "from", "into", "onto", "over", "under",
    "that", "this", "they", "them", "their", "there", "here", "then",
    "than", "when", "what", "where", "which", "while", "will", "would",
    "could", "should", "have", "has", "had", "his", "her", "him", "she",
    "he", "it", "its", "are", "was", "were", "been", "being", "not",
    "but", "all", "one", "two", "three", "four", "five", "six", "seven",
    "eight", "nine", "ten", "some", "any", "each", "every", "both", "more",
    "most", "less", "least", "only", "just", "also", "very", "can", "may",
    "might", "must", "shall", "page", "panel", "issue", "shot", "action",
    "notes", "art", "caption", "dialogue", "framing", "none", "n/a",
}
HEAVY_ACTION_WORDS = {
    "run", "runs", "climb", "climbs", "turn", "turns", "lift", "lifts",
    "fast", "sudden", "fight", "strike", "push", "pull", "jump",
}


def clean(value):
    return " ".join(str(value or "").split())


def load_json(root, rel, errors):
    text, error = panel_spec.safe_read_text(root, Path(rel))
    if error:
        errors.append(error)
        return None
    try:
        return json.loads(text)
    except ValueError as exc:
        errors.append(f"{rel}: invalid JSON: {exc}")
        return None


def issue_folder(raw):
    text = clean(raw)
    if re.fullmatch(r"[0-9]+", text):
        return f"issue-{int(text):02d}"
    if re.fullmatch(r"issue-[0-9]+", text):
        return text
    return None


def issue_list(root, requested):
    script_dir = root / "script"
    if requested is not None:
        folder = issue_folder(requested)
        if folder is None:
            return [], "issue name must look like issue-01"
        if not (script_dir / folder / "script.md").is_file():
            return [], f"script/{folder}/script.md is not found"
        return [folder], None
    if not script_dir.is_dir():
        return [], None
    folders = []
    for child in sorted(script_dir.iterdir(), key=lambda p: p.name):
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            continue
        if (child / "script.md").is_file():
            folders.append(child.name)
    return folders, None


def parse_script_panels(text):
    panels = []
    page = None
    current = None
    for line in text.splitlines():
        page_match = PAGE_RE.match(line)
        if page_match:
            page = int(page_match.group(1))
            current = None
            continue
        panel_match = PANEL_RE.match(line)
        if panel_match and page is not None:
            current = {
                "id": f"p{len(panels) + 1:02d}",
                "page": page,
                "panel": int(panel_match.group(1)),
                "fields": {},
            }
            panels.append(current)
            continue
        if current is not None:
            match = FIELD_RE.match(line)
            if match:
                label = match.group(1).strip().lower()
                current["fields"].setdefault(label, []).append(
                    match.group(2).strip()
                )
    return panels


def frame_words(panel, brief):
    parts = []
    for values in panel["fields"].values():
        parts.extend(values)
    for key in ("essentials",):
        parts.append(str(brief.get(key, "")))
    essences = brief.get("essences", {})
    if isinstance(essences, dict):
        parts.extend(str(value) for value in essences.values())
    words = set()
    for part in parts:
        for word in WORD_RE.findall(str(part).lower()):
            if len(word) >= 3 and word not in STOPWORDS:
                words.add(word)
    return words


def concrete_noun(text):
    for word in WORD_RE.findall(str(text).lower()):
        if len(word) >= 3 and word not in STOPWORDS:
            return True
    return False


def text_ok(value):
    text = clean(value)
    return bool(text) and text.lower() not in {"none", "n/a", "na", "null"}


def validate_brief(panel, brief, previous, errors):
    panel_id = panel["id"]
    for key in ("essentials", "essences", "vibes", "depths", "continuity_carry"):
        if key not in brief:
            errors.append(f"Error: {panel_id}: missing {key}")
    if not text_ok(brief.get("essentials")):
        errors.append(f"Error: {panel_id}: essentials is empty")
    essences = brief.get("essences")
    if not isinstance(essences, dict):
        errors.append(f"Error: {panel_id}: essences must be an object")
        essences = {}
    for key in ("emotion", "body_signal", "sensory"):
        if not text_ok(essences.get(key)):
            errors.append(f"Error: {panel_id}: essences.{key} is empty")
    vibes = brief.get("vibes")
    if not isinstance(vibes, dict):
        errors.append(f"Error: {panel_id}: vibes must be an object")
        vibes = {}
    for key in ("light", "weather", "palette", "texture", "sound"):
        value = vibes.get(key)
        if key == "palette":
            if (
                not isinstance(value, list)
                or len(value) != 3
                or not all(text_ok(item) for item in value)
            ):
                errors.append(
                    f"Error: {panel_id}: vibes.palette must name three colours"
                )
        elif not text_ok(value):
            errors.append(f"Error: {panel_id}: vibes.{key} is empty")
    depths = brief.get("depths")
    if not isinstance(depths, dict):
        errors.append(f"Error: {panel_id}: depths must be an object")
        depths = {}
    words = frame_words(panel, brief)
    for key in ("foreground", "middle_ground", "background"):
        value = depths.get(key)
        if not text_ok(value):
            errors.append(f"Error: {panel_id}: depths.{key} is empty")
            continue
        if not concrete_noun(value):
            errors.append(
                f"Error: {panel_id}: depths.{key} has no concrete noun"
            )
            continue
        if not (set(WORD_RE.findall(clean(value).lower())) & words):
            errors.append(
                f"Error: {panel_id}: depths.{key} uses no word from the "
                "frame's own words"
            )
    if previous is not None and isinstance(depths, dict):
        prev = previous.get("depths", {})
        if isinstance(prev, dict) and all(
            clean(depths.get(key)) == clean(prev.get(key))
            for key in ("foreground", "middle_ground", "background")
        ):
            errors.append(
                f"Error: {panel_id}: depths repeat the panel before"
            )
    caption_text = " ".join(
        panel["fields"].get("caption", [])
        + panel["fields"].get("captions", [])
    ).lower()
    emotion = clean(essences.get("emotion")).lower()
    if emotion and emotion not in {"none", "n/a"}:
        if re.search(r"(?<![A-Za-z])" + re.escape(emotion) + r"(?![A-Za-z])", caption_text):
            errors.append(
                f"Error: {panel_id}: essence emotion {emotion!r} is already "
                "printed in the caption"
            )
    uniformity = brief.get("uniformity")
    if (
        isinstance(uniformity, bool)
        or not isinstance(uniformity, int)
        or not (0 <= uniformity <= 10)
    ):
        errors.append(
            f"Error: {panel_id}: uniformity must be a whole number 0 to 10"
        )
    if brief.get("uniformity_deviation") and not text_ok(
        brief.get("uniformity_reason")
    ):
        errors.append(
            f"Error: {panel_id}: uniformity deviation needs a reason"
        )
    state = brief.get("world_state")
    if not isinstance(state, dict):
        errors.append(f"Error: {panel_id}: world_state must be an object")
        state = {}
    for key in ("pain", "fatigue"):
        value = state.get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not (0 <= value <= 10)
        ):
            errors.append(
                f"Error: {panel_id}: world_state.{key} must be a whole number 0 to 10"
            )
    pain = state.get("pain") if isinstance(state.get("pain"), int) else 0
    fatigue = state.get("fatigue") if isinstance(state.get("fatigue"), int) else 0
    action = " ".join(panel["fields"].get("action", [])).lower()
    action_words = set(WORD_RE.findall(action))
    if (
        action_words & HEAVY_ACTION_WORDS
        and (pain >= 7 or fatigue >= 8)
        and not text_ok(brief.get("story_reason"))
    ):
        errors.append(
            f"Error: {panel_id}: intense action with pain {pain} fatigue "
            f"{fatigue} and no story reason"
        )
    if not text_ok(brief.get("continuity_carry")) and not brief.get("carry_event"):
        errors.append(
            f"Error: {panel_id}: continuity_carry is blank with no event"
        )


def prompt_text(issue, panels, briefs_by_panel, reviews_by_panel):
    lines = [
        f"# Scene prompts: {issue}",
        "",
        "One prompt per panel: essentials, essences, vibes, three depths and "
        "continuity carry. Shot, angle and lens come from "
        f"docs/art-review/{issue}.json.",
        "",
    ]
    for panel in panels:
        panel_id = panel["id"]
        brief = briefs_by_panel[panel_id]
        review = reviews_by_panel.get(panel_id, {})
        shot = clean(review.get("shot", "?"))
        angle = clean(review.get("angle", "?"))
        lens = clean(review.get("lens", "?"))
        essences = brief.get("essences", {})
        vibes = brief.get("vibes", {})
        depths = brief.get("depths", {})
        state = brief.get("world_state", {})
        palette = ", ".join(str(item) for item in vibes.get("palette", []))
        lines.extend(
            [
                f"## {panel_id} (Page {panel['page']} Panel {panel['panel']}) "
                f"- {shot} / {angle} / {lens}",
                "",
                f"- Essentials: {clean(brief.get('essentials'))}",
                "- Essences: "
                f"emotion: {clean(essences.get('emotion'))}; "
                f"body signal: {clean(essences.get('body_signal'))}; "
                f"sensory: {clean(essences.get('sensory'))}",
                "- Vibes: "
                f"light: {clean(vibes.get('light'))}; "
                f"weather: {clean(vibes.get('weather'))}; "
                f"palette: {palette}; "
                f"texture: {clean(vibes.get('texture'))}; "
                f"sound: {clean(vibes.get('sound'))}",
                "- Depths: "
                f"foreground: {clean(depths.get('foreground'))}; "
                f"middle ground: {clean(depths.get('middle_ground'))}; "
                f"background: {clean(depths.get('background'))}",
                f"- Continuity carry: {clean(brief.get('continuity_carry'))}",
                f"- Uniformity: {brief.get('uniformity')}",
                "- World state: "
                f"{clean(state.get('condition', 'Healthy'))}, "
                f"pain {state.get('pain', 0)}, fatigue {state.get('fatigue', 0)}",
                "",
            ]
        )
    return "\n".join(lines)


def check_issue(root, issue, errors):
    script_rel = Path("script") / issue / "script.md"
    text, error = panel_spec.safe_read_text(root, script_rel)
    if error:
        errors.append(error)
        return 0, 0
    panels = parse_script_panels(text)
    scenes_rel = Path("scenes") / f"{issue}.json"
    review_rel = Path("docs") / "art-review" / f"{issue}.json"
    scenes = load_json(root, scenes_rel, errors)
    reviews = load_json(root, review_rel, errors)
    if not isinstance(scenes, dict) or not isinstance(reviews, dict):
        return len(panels), 0
    brief_list = scenes.get("briefs")
    if not isinstance(brief_list, list):
        errors.append(f"{scenes_rel.as_posix()}: briefs must be a list")
        return len(panels), 0
    briefs_by_panel = {}
    for brief in brief_list:
        if not isinstance(brief, dict):
            errors.append(f"{scenes_rel.as_posix()}: brief must be an object")
            continue
        panel_id = brief.get("panel")
        if panel_id in briefs_by_panel:
            errors.append(f"Error: {panel_id}: duplicate scene brief")
            continue
        briefs_by_panel[panel_id] = brief
    reviews_by_panel = {}
    for record in reviews.get("records", []):
        if isinstance(record, dict):
            reviews_by_panel[record.get("panel")] = record
    panel_ids = [panel["id"] for panel in panels]
    for panel_id in panel_ids:
        if panel_id not in briefs_by_panel:
            errors.append(f"Error: {panel_id}: missing scene brief")
        if panel_id not in reviews_by_panel:
            errors.append(f"Error: {panel_id}: missing art-review record")
    for panel_id in briefs_by_panel:
        if panel_id not in panel_ids:
            errors.append(f"Error: {panel_id}: scene brief has no script panel")
    previous = None
    for panel in panels:
        panel_id = panel["id"]
        brief = briefs_by_panel.get(panel_id)
        if brief is None:
            previous = None
            continue
        validate_brief(panel, brief, previous, errors)
        previous = brief
    if not errors:
        output = prompt_text(issue, panels, briefs_by_panel, reviews_by_panel)
        out_rel = Path("scenes") / f"{issue}-prompts.md"
        target = root / out_rel
        try:
            current = target.read_text(encoding="utf-8") if target.is_file() else None
        except OSError:
            current = None
        if current != output:
            try:
                safe_write.write_text(root, out_rel, output)
            except OSError as exc:
                errors.append(
                    f"cannot write {out_rel.as_posix()}: "
                    f"{getattr(exc, 'reason', exc)}"
                )
    return len(panels), len(briefs_by_panel)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(".")
    if argv in (["-h"], ["--help"]):
        print("Usage: python scripts/scene_engine.py [issue]")
        return 0
    if len(argv) > 1 or any(arg.startswith("-") for arg in argv):
        print(f"Error: unexpected argument '{argv[0] if argv else ''}'")
        return 1
    requested = argv[0] if argv else None
    issues, error = issue_list(root, requested)
    if error:
        print(f"Error: {error}")
        return 1
    if not issues:
        print("ok (0 panels, 0 briefs)")
        return 0
    errors = []
    panels_total = 0
    briefs_total = 0
    for issue in issues:
        panels, briefs = check_issue(root, issue, errors)
        panels_total += panels
        briefs_total += briefs
    if errors:
        for line in errors:
            print(line if line.startswith("Error:") else f"Error: {line}")
        return 1
    print(f"ok ({panels_total} panels, {briefs_total} briefs)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
