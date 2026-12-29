#!/usr/bin/env python3
"""Land one drawn panel image and its pass records in one safe command.

Usage:
  python scripts/art_intake.py IMAGE --issue ISSUE --panel PANEL --sidecar JSON
  python scripts/art_intake.py --check
  python scripts/art_intake.py --help

The default run checks one image, its JSON sidecar facts, the panel box and
the old pass records before it writes anything. It writes the panel PNG to
panels/issue-NN/ through scripts/safe_write.py, adds or updates the pass
record for that panel in docs/art-review/issue-NN.json and poses/issue-NN.json,
rebuilds docs/art-review/draw-queue.json and .md, and prints the issue progress
line read back from the queue on disk.

--check refuses a drawn panel with a missing or unset record, a wrong-size
image, or a draw queue that is stale against disk. Landing a panel refuses a
record that scripts/art_record_fault_scan.py would flag against the scene
brief, using the same rule check as the scan. It never edits story text,
scene briefs, canon or panel descriptions.
"""
import datetime
import hashlib
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import art_check  # noqa: E402
import art_drift  # noqa: E402
import art_queue  # noqa: E402
import art_record_fault_scan  # noqa: E402
import art_review  # noqa: E402
import panel_spec  # noqa: E402
import safe_write  # noqa: E402

REVIEW_DIR = Path("docs/art-review")
POSE_DIR = Path("poses")
SCENE_DIR = Path("scenes")
SCRIPT_DIR_REL = Path("script")
QUEUE_JSON_REL = Path("docs/art-review/draw-queue.json")
QUEUE_MD_REL = Path("docs/art-review/draw-queue.md")
CINEMATIC_RULES_REL = Path("spec/cinematic_rules.json")
BODY_RULES_REL = Path("spec/body_rules.json")
LFS_POINTER_PREFIX = b"version https://git-lfs.github.com/spec/v1"

REQUIRED_SIDECAR = (
    "shot",
    "angle",
    "lens",
    "figures",
    "proportions_note",
    "anatomy_note",
    "camera_note",
    "reviewer",
    "date",
)
SIDECAR_ALIASES = {
    "proportions_note": ("proportions_notes", "proportions"),
    "anatomy_note": ("anatomy_notes", "anatomy"),
    "camera_note": ("camera_notes", "camera"),
}
REVIEW_FIELDS = (
    "shot",
    "angle",
    "lens",
    "proportions",
    "anatomy_notes",
    "camera_notes",
    "reviewer",
    "date",
)
POSE_FIELDS = ("action", "note", "reviewer", "date")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
ISSUE_RE = re.compile(r"^(?:issue-)?([0-9]+)$")
PANEL_RE = re.compile(r"^p?([0-9]+)$")


class IntakeError(Exception):
    """One plain intake refusal."""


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


def is_unset(value):
    text = clean(value).lower()
    return (
        not text
        or text == "unset"
        or text.startswith("unset:")
        or text.endswith("unset?")
    )


def parse_args(argv):
    if not argv:
        raise IntakeError(
            "give an image, --issue, --panel and --sidecar, or --check"
        )
    if argv in (["-h"], ["--help"]):
        return {"action": "help"}
    if argv == ["--check"]:
        return {"action": "check"}
    if "--check" in argv:
        raise IntakeError("--check takes no other arguments")
    image = None
    values = {}
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg.startswith("--"):
            name, sep, inline = arg.partition("=")
            if name not in ("--issue", "--panel", "--sidecar"):
                raise IntakeError(
                    f"unexpected argument '{panel_spec.short_arg(arg)}'"
                )
            if name in values:
                raise IntakeError(f"{name} given more than once")
            if sep:
                value = inline
                index += 1
            else:
                if index + 1 >= len(argv):
                    raise IntakeError(f"{name} needs a value")
                value = argv[index + 1]
                index += 2
            if not value:
                raise IntakeError(f"{name} needs a value")
            values[name] = value
            continue
        if image is not None:
            raise IntakeError(
                f"unexpected argument '{panel_spec.short_arg(arg)}'"
            )
        image = arg
        index += 1
    missing = [
        name
        for name, flag in (
            ("image", None),
            ("--issue", "--issue"),
            ("--panel", "--panel"),
            ("--sidecar", "--sidecar"),
        )
        if (name == "image" and image is None)
        or (flag is not None and flag not in values)
    ]
    if missing:
        raise IntakeError("missing argument(s): " + ", ".join(missing))
    return {
        "action": "land",
        "image": image,
        "issue": values["--issue"],
        "panel": values["--panel"],
        "sidecar": values["--sidecar"],
    }


def normalize_issue(raw):
    text = clean(raw)
    match = ISSUE_RE.fullmatch(text)
    if not match:
        raise IntakeError(f"issue name must look like issue-02, got '{text}'")
    return f"issue-{int(match.group(1)):02d}"


def normalize_panel(raw):
    text = clean(raw).lower()
    match = PANEL_RE.fullmatch(text)
    if not match:
        raise IntakeError(f"panel id must look like p09, got '{clean(raw)}'")
    number = int(match.group(1))
    if number < 1:
        raise IntakeError("panel id must be 1 or more")
    return f"p{number:02d}"


def read_repo_json(root, rel):
    shown = rel.as_posix()
    if panel_spec.has_symlink_component(root, rel):
        raise IntakeError(
            f"{shown}: path is a symlink; refusing to read outside the repo"
        )
    path = root / rel
    if not path.exists():
        raise IntakeError(f"{shown}: is missing")
    if not path.is_file():
        raise IntakeError(f"{shown}: not a regular file")
    text, error = panel_spec.safe_read_text(root, rel)
    if error:
        raise IntakeError(error)
    try:
        return json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        raise IntakeError(f"{shown}: invalid JSON: {exc}") from None


def read_input_json(path, label):
    path = Path(path)
    if path.is_symlink():
        raise IntakeError(
            f"{label}: path is a symlink; refusing to read outside the repo"
        )
    if not path.exists():
        raise IntakeError(f"{label}: is not found")
    if not path.is_file():
        raise IntakeError(f"{label}: not a regular file")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise IntakeError(
            f"{label}: cannot read: {exc.strerror or 'cannot read'}"
        ) from None
    if len(data) > panel_spec.MAX_TEXT_BYTES:
        raise IntakeError(f"{label}: file is too large")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IntakeError(f"{label}: not valid UTF-8: {exc}") from None
    try:
        return json.loads(text, object_pairs_hook=panel_spec._json_no_duplicates)
    except ValueError as exc:
        raise IntakeError(f"{label}: invalid JSON: {exc}") from None


def sidecar_value(data, key):
    names = (key,) + SIDECAR_ALIASES.get(key, ())
    for name in names:
        if name in data:
            return data[name]
    return None


def validate_figures(figures, body_rules):
    if not isinstance(figures, list):
        raise IntakeError("sidecar field figures must be a list")
    postures = set()
    if isinstance(body_rules, dict):
        postures = {str(item) for item in body_rules.get("postures", [])}
    for index, figure in enumerate(figures):
        if not isinstance(figure, dict):
            raise IntakeError(
                f"sidecar field figures[{index}] must be an object"
            )
        for key in ("who", "posture", "support"):
            value = figure.get(key)
            if not isinstance(value, str) or not clean(value):
                raise IntakeError(
                    f"sidecar field figures[{index}].{key} is missing"
                )
        hands = figure.get("hands")
        if not isinstance(hands, dict) or not hands or not all(
            isinstance(value, str) and clean(value)
            for value in hands.values()
        ):
            raise IntakeError(
                f"sidecar field figures[{index}].hands is missing"
            )
        if "joints" in figure and not isinstance(figure["joints"], dict):
            raise IntakeError(
                f"sidecar field figures[{index}].joints must be an object"
            )
        if "contact" in figure and not isinstance(figure["contact"], list):
            raise IntakeError(
                f"sidecar field figures[{index}].contact must be a list"
            )
        posture = clean(figure["posture"])
        if postures and posture not in postures:
            raise IntakeError(
                f"sidecar field figures[{index}].posture '{posture}' is not "
                f"in {BODY_RULES_REL.as_posix()}"
            )
    return figures


def load_sidecar(path, root):
    data = read_input_json(path, "sidecar")
    if not isinstance(data, dict):
        raise IntakeError("sidecar: top level must be an object")
    missing = []
    for key in REQUIRED_SIDECAR:
        value = sidecar_value(data, key)
        if key == "figures":
            if not isinstance(value, list):
                missing.append(key)
        elif not isinstance(value, str) or not clean(value):
            missing.append(key)
    if missing:
        word = "field" if len(missing) == 1 else "fields"
        raise IntakeError(
            f"sidecar is missing required {word}: {', '.join(missing)}"
        )
    sidecar = {
        key: clean(sidecar_value(data, key)) for key in REQUIRED_SIDECAR
        if key != "figures"
    }
    date_text = sidecar["date"]
    if not DATE_RE.fullmatch(date_text):
        raise IntakeError("sidecar field date must be YYYY-MM-DD")
    try:
        datetime.date.fromisoformat(date_text)
    except ValueError:
        raise IntakeError("sidecar field date is not a real date") from None
    if sidecar["reviewer"].lower() in ("unset", "unreviewed"):
        raise IntakeError("sidecar field reviewer must name the reviewer")
    body_rules = None
    rules_path = root / BODY_RULES_REL
    if rules_path.is_file() and not panel_spec.has_symlink_component(
        root, BODY_RULES_REL
    ):
        body_rules = read_repo_json(root, BODY_RULES_REL)
    sidecar["figures"] = validate_figures(
        sidecar_value(data, "figures"), body_rules
    )
    rules_path = root / CINEMATIC_RULES_REL
    if rules_path.is_file() and not panel_spec.has_symlink_component(
        root, CINEMATIC_RULES_REL
    ):
        rules = read_repo_json(root, CINEMATIC_RULES_REL)
        if isinstance(rules, dict):
            for key, label in (
                ("shot", "shots"),
                ("angle", "angles"),
                ("lens", "lenses"),
            ):
                allowed = {str(item) for item in rules.get(label, [])}
                if allowed and sidecar[key] not in allowed:
                    raise IntakeError(
                        f"sidecar field {key} '{sidecar[key]}' is not in "
                        f"{CINEMATIC_RULES_REL.as_posix()}"
                    )
            lens_fits = rules.get("lens_fits_shot", {})
            if isinstance(lens_fits, dict):
                allowed_shots = lens_fits.get(sidecar["lens"])
                if isinstance(allowed_shots, list) and (
                    sidecar["shot"] not in allowed_shots
                ):
                    raise IntakeError(
                        f"sidecar lens '{sidecar['lens']}' does not fit shot "
                        f"'{sidecar['shot']}'"
                    )
    return sidecar


def read_image(path):
    path = Path(path)
    shown = path.as_posix()
    if path.is_symlink():
        raise IntakeError(
            f"image file {shown}: path is a symlink; refusing to read it"
        )
    if not path.exists():
        raise IntakeError(f"image file {shown} is not found")
    if not path.is_file():
        raise IntakeError(f"image file {shown}: not a regular file")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise IntakeError(
            f"image file {shown}: cannot read: {exc.strerror or 'cannot read'}"
        ) from None
    if not data:
        raise IntakeError(f"image file {shown}: file is empty")
    if len(data) > art_check.MAX_IMAGE_BYTES:
        raise IntakeError(f"image file {shown}: file is too large")
    if data.startswith(LFS_POINTER_PREFIX):
        raise IntakeError(
            f"image file {shown} is an LFS pointer file, not a PNG. "
            "Run git lfs pull."
        )
    size = art_check.png_size(data)
    if data[:8] != art_check.PNG_SIGNATURE or size is None:
        raise IntakeError(f"image file {shown} is not a valid PNG")
    return data, size


def script_entries(root, issue):
    script_rel = SCRIPT_DIR_REL / issue / "script.md"
    if panel_spec.has_symlink_component(root, script_rel):
        raise IntakeError(
            f"{script_rel.as_posix()}: path is a symlink; refusing to read "
            "outside the repo"
        )
    script_path = root / script_rel
    if not script_path.exists():
        raise IntakeError(f"{script_rel.as_posix()}: is not found")
    try:
        entries = art_review.script_panels(root, script_path)
    except art_review.ReviewError as exc:
        raise IntakeError(str(exc)) from None
    return {f"p{entry['index']:02d}": entry for entry in entries}


def load_record_file(root, rel, label):
    data = read_repo_json(root, rel)
    shown = rel.as_posix()
    if not isinstance(data, dict):
        raise IntakeError(f"{shown}: top level must be an object")
    records = data.get("records")
    if not isinstance(records, list):
        raise IntakeError(f"{shown}: records list is missing or invalid")
    by_panel = {}
    for record in records:
        if not isinstance(record, dict):
            raise IntakeError(f"{shown}: {label} must be an object")
        panel_id = record.get("panel")
        if not isinstance(panel_id, str) or not panel_id.strip():
            raise IntakeError(f"{shown}: {label} has no panel id")
        panel_id = panel_id.strip()
        if panel_id in by_panel:
            raise IntakeError(
                f"{label} {panel_id} repeats in {shown}"
            )
        by_panel[panel_id] = record
    return data, records, by_panel


def scene_brief(root, issue, panel_id):
    rel = SCENE_DIR / f"{issue}.json"
    if not (root / rel).exists():
        return None
    data = read_repo_json(root, rel)
    if not isinstance(data, dict):
        raise IntakeError(f"{rel.as_posix()}: top level must be an object")
    briefs = data.get("briefs")
    if not isinstance(briefs, list):
        raise IntakeError(f"{rel.as_posix()}: briefs list is missing or invalid")
    for brief in briefs:
        if isinstance(brief, dict) and brief.get("panel") == panel_id:
            return brief
    return None


def record_hash(record):
    if not isinstance(record, dict):
        return None
    value = clean(record.get("image_sha256")).lower()
    if HASH_RE.fullmatch(value):
        return value
    return None


def digest_bytes(data):
    return hashlib.sha256(data).hexdigest()


def existing_panel_hash(root, issue, index):
    panel_dir = root / "panels" / issue
    if not panel_dir.is_dir() or panel_spec.has_symlink_component(
        root, Path("panels") / issue
    ):
        return None
    try:
        children = sorted(panel_dir.iterdir(), key=lambda path: path.name)
    except OSError:
        return None
    for path in children:
        if path.is_symlink() or not path.is_file():
            continue
        match = art_check.PANEL_FILE_RE.match(path.name)
        if not match or f"issue-{match.group(1)}" != issue:
            continue
        if int(match.group(2)) != index:
            continue
        try:
            return digest_bytes(path.read_bytes())
        except OSError:
            continue
    return None


def refuse_replacement(
    root, issue, panel_id, index, new_hash, review_record, pose_record
):
    has_pass = (
        isinstance(review_record, dict)
        and review_record.get("result") == "pass"
    ) or (
        isinstance(pose_record, dict) and pose_record.get("result") == "pass"
    )
    if not has_pass:
        return
    old_hash = record_hash(review_record) or record_hash(pose_record)
    if old_hash is None:
        old_hash = existing_panel_hash(root, issue, index)
    if old_hash is None:
        raise IntakeError(
            f"{issue} {panel_id}: panel already has a pass record and no old "
            "image hash is recorded; refusing to replace it"
        )
    if old_hash != new_hash:
        raise IntakeError(
            f"{issue} {panel_id}: panel already has a pass record for a "
            f"different image (old sha256 {old_hash})"
        )


def update_review_record(
    existing, entry, issue, panel_id, sidecar, hash_hex, brief
):
    record = dict(existing) if isinstance(existing, dict) else {}
    record["panel"] = panel_id
    record["page"] = entry["page"]
    record["shot"] = sidecar["shot"]
    record["angle"] = sidecar["angle"]
    record["lens"] = sidecar["lens"]
    record["proportions"] = "pass"
    record["proportions_notes"] = sidecar["proportions_note"]
    record["anatomy_notes"] = sidecar["anatomy_note"]
    record["camera_notes"] = sidecar["camera_note"]
    record["reviewer"] = sidecar["reviewer"]
    record["date"] = sidecar["date"]
    record["result"] = "pass"
    record["image_sha256"] = hash_hex
    record.setdefault(
        "image_file", f"panels/{issue}/{issue}_p{entry['index']:02d}_inks.png"
    )
    declaration = None
    if isinstance(brief, dict):
        declaration = art_drift.parse_scene_declaration(
            brief.get("essentials", "")
        )
    if declaration is not None:
        record["action"] = declaration["action"]
        record["location"] = declaration["location"]
        record["feeling"] = declaration["feeling"].split(",", 1)[0].strip()
    return record


def update_pose_record(
    existing, entry, issue, panel_id, sidecar, hash_hex, brief
):
    record = dict(existing) if isinstance(existing, dict) else {}
    record["panel"] = panel_id
    record["figures"] = sidecar["figures"]
    record["reviewer"] = sidecar["reviewer"]
    record["date"] = sidecar["date"]
    record["result"] = "pass"
    record["image_sha256"] = hash_hex
    record.setdefault(
        "image_file", f"panels/{issue}/{issue}_p{entry['index']:02d}_inks.png"
    )
    declaration = None
    if isinstance(brief, dict):
        declaration = art_drift.parse_scene_declaration(
            brief.get("essentials", "")
        )
    existing_action = clean(record.get("action"))
    if declaration is not None:
        action_text = declaration["action"]
        if existing_action and action_text.lower().startswith(
            existing_action.lower()
        ):
            pose_action = existing_action
        else:
            pose_action = action_text.rstrip(".").strip()
        record["action"] = pose_action
        essences = (
            brief.get("essences") if isinstance(brief, dict) else None
        )
        emotion = ""
        body_signal = ""
        if isinstance(essences, dict):
            emotion = clean(essences.get("emotion"))
            body_signal = clean(essences.get("body_signal"))
        if not emotion:
            emotion = declaration["feeling"].split(",", 1)[0].strip()
        note = f"Action: {pose_action}."
        if emotion and body_signal:
            note += f" Feeling: {emotion}, shown in {body_signal}."
        elif emotion:
            note += f" Feeling: {emotion}."
        record["note"] = note
    elif not clean(record.get("note")):
        essentials = (
            clean(brief.get("essentials")) if isinstance(brief, dict) else ""
        )
        if not existing_action:
            existing_action = (
                essentials.split(".", 1)[0].strip().lower() or "panel action"
            )
            record["action"] = existing_action
        record["note"] = (
            f"Action: {existing_action or 'panel action'}. "
            f"Review: {sidecar['anatomy_note']}."
        )
    elif not existing_action:
        record["action"] = "panel action"
    return record


def encode_json(data):
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def stage_panel_files(root, items):
    """Stage all files first, then replace; restore old bytes on failure."""
    staged = []
    backups = {}
    replaced = []
    current_rel = items[0][0] if items else None
    try:
        for rel, content in items:
            current_rel = rel
            path = root / rel
            if path.exists() and not path.is_symlink() and path.is_file():
                try:
                    backups[path] = path.read_bytes()
                except OSError:
                    backups[path] = None
            else:
                backups.setdefault(path, None)
            if isinstance(content, bytes):
                item = safe_write.stage_bytes(
                    root,
                    rel,
                    content,
                    mode=0o644,
                    preserve_mode=False,
                    create_parents=True,
                    max_bytes=art_check.MAX_IMAGE_BYTES,
                )
            else:
                item = safe_write.stage_text(
                    root,
                    rel,
                    content,
                    mode=0o644,
                    preserve_mode=False,
                    create_parents=True,
                    max_bytes=panel_spec.MAX_TEXT_BYTES,
                )
            staged.append((item, path, rel))
        for index, (item, path, rel) in enumerate(staged):
            current_rel = rel
            item.commit()
            staged[index] = (None, path, rel)
            replaced.append((path, backups.get(path)))
    except OSError as exc:
        for path, old in reversed(replaced):
            try:
                if old is None:
                    if path.exists():
                        path.unlink()
                else:
                    path.write_bytes(old)
            except OSError:
                pass
        raised = IntakeError(
            f"cannot write {current_rel.as_posix()}: "
            f"{safe_write.reason_of(exc)}"
        )
        if isinstance(exc, safe_write.SafeWriteError):
            raised = IntakeError(f"cannot write {exc.shown}: {exc.reason}")
        raise raised from None
    finally:
        for item, _path, _rel in staged:
            if item is not None:
                item.discard()


def rebuild_queue(root):
    try:
        data, json_text, md_text, _summary, first_label = art_queue.build_queue(
            root
        )
        art_queue.write_reports(root, json_text, md_text, first_label)
    except art_queue.QueueError as exc:
        raise IntakeError(plain_text(str(exc))) from None
    return data


def progress_from_disk(root, issue):
    data = read_repo_json(root, QUEUE_JSON_REL)
    if isinstance(data, dict):
        rows = data.get("issues")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and row.get("issue") == issue:
                    return art_queue.progress_line(row)
    entries = script_entries(root, issue)
    try:
        present = art_review.present_panels(root, issue)
    except art_review.ReviewError as exc:
        raise IntakeError(str(exc)) from None
    drawn = len(present)
    missing = max(0, len(entries) - drawn)
    return (
        f"{issue} missing {missing} ready {missing} drawn {drawn} waiting 0"
    )


def land_panel(root, args):
    issue = normalize_issue(args["issue"])
    panel_id = normalize_panel(args["panel"])
    entries = script_entries(root, issue)
    entry = entries.get(panel_id)
    if entry is None:
        raise IntakeError(
            f"panel {panel_id} is not in "
            f"script/{issue}/script.md"
        )
    sidecar = load_sidecar(args["sidecar"], root)
    data, size = read_image(args["image"])
    width, height = size
    box_w, box_h = entry["width"], entry["height"]
    if width != box_w or height != box_h:
        raise IntakeError(
            f"image is {width} x {height} pixels; panel {panel_id} declared "
            f"box is {box_w} x {box_h} pixels"
        )
    review_rel = REVIEW_DIR / f"{issue}.json"
    pose_rel = POSE_DIR / f"{issue}.json"
    review_data, review_records, review_by_panel = load_record_file(
        root, review_rel, f"{issue} review record"
    )
    pose_data, pose_records, pose_by_panel = load_record_file(
        root, pose_rel, f"{issue} pose record"
    )
    new_hash = digest_bytes(data)
    refuse_replacement(
        root,
        issue,
        panel_id,
        entry["index"],
        new_hash,
        review_by_panel.get(panel_id),
        pose_by_panel.get(panel_id),
    )
    brief = scene_brief(root, issue, panel_id)
    review_record = update_review_record(
        review_by_panel.get(panel_id),
        entry,
        issue,
        panel_id,
        sidecar,
        new_hash,
        brief,
    )
    pose_record = update_pose_record(
        pose_by_panel.get(panel_id),
        entry,
        issue,
        panel_id,
        sidecar,
        new_hash,
        brief,
    )
    if isinstance(brief, dict):
        problems = art_record_fault_scan.record_fault_issues(
            review_record, pose_record, brief
        )
        if problems:
            first = problems[0]
            raise IntakeError(
                f"{issue} {panel_id}: record refused; the fault scan would "
                f"flag {first['fault']}: {first['field']} does not match the "
                "scene brief stated value "
                f"'{first['brief_claim']}'"
            )
    if panel_id in review_by_panel:
        review_records[
            review_records.index(review_by_panel[panel_id])
        ] = review_record
    else:
        review_records.append(review_record)
    if panel_id in pose_by_panel:
        pose_records[pose_records.index(pose_by_panel[panel_id])] = pose_record
    else:
        pose_records.append(pose_record)
    image_rel = Path("panels") / issue / f"{issue}_p{entry['index']:02d}_inks.png"
    items = [
        (image_rel, data),
        (review_rel, encode_json(review_data)),
        (pose_rel, encode_json(pose_data)),
    ]
    stage_panel_files(root, items)
    rebuild_queue(root)
    print(f"Wrote {image_rel.as_posix()}")
    print(f"Wrote {review_rel.as_posix()}")
    print(f"Wrote {pose_rel.as_posix()}")
    print(f"Wrote {art_queue.JSON_REL.as_posix()}")
    print(f"Wrote {art_queue.MD_REL.as_posix()}")
    print(progress_from_disk(root, issue))
    return 0


def record_problem_review(record, rel, issue, panel_id):
    shown = rel.as_posix()
    if record is None:
        return (
            f"{issue} {panel_id}: missing or unset review record in {shown} "
            f"(no record for panel {panel_id})"
        )
    if record.get("result") != "pass":
        return (
            f"{issue} {panel_id}: missing or unset review record in {shown} "
            f"(result is {record.get('result')!r}, not pass)"
        )
    bad = []
    for key in REVIEW_FIELDS:
        value = record.get(key)
        if not isinstance(value, str) or is_unset(value):
            bad.append(key)
    if bad:
        return (
            f"{issue} {panel_id}: missing or unset review record in {shown} "
            f"({', '.join(bad)})"
        )
    return None


def figure_problem(figure, index):
    if not isinstance(figure, dict):
        return f"figures[{index}] is not an object"
    for key in ("who", "posture", "support"):
        value = figure.get(key)
        if not isinstance(value, str) or is_unset(value):
            return f"figures[{index}].{key}"
    hands = figure.get("hands")
    if not isinstance(hands, dict) or not hands:
        return f"figures[{index}].hands"
    for key, value in hands.items():
        if not isinstance(value, str) or is_unset(value):
            return f"figures[{index}].hands.{key}"
    if "joints" in figure:
        joints = figure["joints"]
        if not isinstance(joints, dict):
            return f"figures[{index}].joints"
        for key, value in joints.items():
            if isinstance(value, str) and is_unset(value):
                return f"figures[{index}].joints.{key}"
    if "contact" in figure:
        contacts = figure["contact"]
        if not isinstance(contacts, list):
            return f"figures[{index}].contact"
        for item_index, value in enumerate(contacts):
            if not isinstance(value, str) or is_unset(value):
                return f"figures[{index}].contact[{item_index}]"
    return None


def record_problem_pose(record, rel, issue, panel_id):
    shown = rel.as_posix()
    if record is None:
        return (
            f"{issue} {panel_id}: missing or unset pose record in {shown} "
            f"(no record for panel {panel_id})"
        )
    if record.get("result") != "pass":
        return (
            f"{issue} {panel_id}: missing or unset pose record in {shown} "
            f"(result is {record.get('result')!r}, not pass)"
        )
    bad = []
    for key in POSE_FIELDS:
        value = record.get(key)
        if not isinstance(value, str) or is_unset(value):
            bad.append(key)
    figures = record.get("figures")
    if not isinstance(figures, list):
        bad.append("figures")
    else:
        for index, figure in enumerate(figures):
            problem = figure_problem(figure, index)
            if problem:
                bad.append(problem)
    if bad:
        return (
            f"{issue} {panel_id}: missing or unset pose record in {shown} "
            f"({', '.join(bad)})"
        )
    return None


def drawn_panels_by_issue(root):
    try:
        issues = art_review.discover_issues(root)
    except art_review.ReviewError as exc:
        raise IntakeError(str(exc)) from None
    result = []
    for issue, script_file in issues:
        try:
            entries = art_review.script_panels(root, script_file)
        except art_review.ReviewError as exc:
            raise IntakeError(str(exc)) from None
        by_id = {f"p{entry['index']:02d}": entry for entry in entries}
        panel_rel = Path("panels") / issue
        panel_dir = root / panel_rel
        if panel_spec.has_symlink_component(root, panel_rel):
            raise IntakeError(
                f"{panel_rel.as_posix()}: path is a symlink; refusing to read "
                "outside the repo"
            )
        if not panel_dir.exists():
            continue
        if not panel_dir.is_dir():
            raise IntakeError(f"{panel_rel.as_posix()}: not a folder")
        if panel_spec.is_unreadable_dir(panel_dir):
            raise IntakeError(
                f"{panel_rel.as_posix()}: cannot read folder: permission denied"
            )
        images, errors = art_check.collect_art_files(panel_dir, root)
        if errors:
            raise IntakeError(errors[0])
        files_by_panel = {}
        for path in images:
            match = art_check.PANEL_FILE_RE.match(path.name)
            if not match or f"issue-{match.group(1)}" != issue:
                continue
            panel_id = f"p{int(match.group(2)):02d}"
            files_by_panel.setdefault(panel_id, []).append(path)
        result.append((issue, by_id, files_by_panel))
    return result


def check_queue(root):
    try:
        data, json_text, md_text, _summary, _first_label = (
            art_queue.build_queue(root)
        )
    except art_queue.QueueError as exc:
        raise IntakeError(plain_text(str(exc))) from None
    for rel, expected in (
        (art_queue.JSON_REL, json_text),
        (art_queue.MD_REL, md_text),
    ):
        shown = rel.as_posix()
        if panel_spec.has_symlink_component(root, rel):
            raise IntakeError(
                f"{shown}: path is a symlink; refusing to read outside the repo"
            )
        path = root / rel
        if not path.exists():
            raise IntakeError(
                f"{shown} is missing; run python scripts/art_intake.py or "
                "python scripts/art_queue.py"
            )
        if not path.is_file():
            raise IntakeError(f"{shown}: not a regular file")
        text, error = panel_spec.safe_read_text(root, rel)
        if error:
            raise IntakeError(error)
        if text != expected:
            raise IntakeError(
                f"{shown} is stale against disk; run "
                "python scripts/art_intake.py or python scripts/art_queue.py"
            )
    return data


def check_all(root):
    drawn_total = 0
    records = {}
    for issue, by_id, files_by_panel in drawn_panels_by_issue(root):
        if not files_by_panel:
            continue
        review_rel = REVIEW_DIR / f"{issue}.json"
        pose_rel = POSE_DIR / f"{issue}.json"
        _review_data, _review_records, review_by_panel = load_record_file(
            root, review_rel, f"{issue} review record"
        )
        _pose_data, _pose_records, pose_by_panel = load_record_file(
            root, pose_rel, f"{issue} pose record"
        )
        records[issue] = (review_rel, review_by_panel, pose_rel, pose_by_panel)
        for panel_id in sorted(files_by_panel):
            drawn_total += 1
            entry = by_id.get(panel_id)
            for path in files_by_panel[panel_id]:
                if entry is None:
                    raise IntakeError(
                        f"{issue} {panel_id}: drawn image "
                        f"{path.relative_to(root).as_posix()} has no script panel"
                    )
                size, reason = art_check.inspect_image(root, path)
                if size is None:
                    raise IntakeError(
                        f"{issue} {panel_id}: drawn image "
                        f"{path.relative_to(root).as_posix()}: {reason}"
                    )
                width, height = size
                box_w, box_h = entry["width"], entry["height"]
                if width != box_w or height != box_h:
                    raise IntakeError(
                        f"{issue} {panel_id}: drawn image "
                        f"{path.relative_to(root).as_posix()} is {width} x "
                        f"{height} pixels, panel declared box is {box_w} x "
                        f"{box_h} pixels"
                    )
            review_rel, review_by_panel, pose_rel, pose_by_panel = records[
                issue
            ]
            problem = record_problem_review(
                review_by_panel.get(panel_id), review_rel, issue, panel_id
            )
            if problem:
                raise IntakeError(problem)
            problem = record_problem_pose(
                pose_by_panel.get(panel_id), pose_rel, issue, panel_id
            )
            if problem:
                raise IntakeError(problem)
    check_queue(root)
    print(
        f"OK: art intake check passed: {drawn_total} drawn panels, 0 problems"
    )
    return 0


def print_help():
    print(
        "Usage: python scripts/art_intake.py IMAGE --issue ISSUE --panel PANEL "
        "--sidecar JSON"
    )
    print("       python scripts/art_intake.py --check")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        args = parse_args(argv)
        if args["action"] == "help":
            print_help()
            return 0
        root = Path.cwd()
        if args["action"] == "check":
            return check_all(root)
        return land_panel(root, args)
    except IntakeError as exc:
        print(f"Error: {plain_text(exc)}")
        return 1
    except Exception as exc:
        print(f"Error: {plain_text(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
