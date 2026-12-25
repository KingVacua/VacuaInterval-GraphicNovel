#!/usr/bin/env python3
"""Fixture data shared by scripts/book_rehearsal.py."""
from pathlib import Path


ISSUE = "issue-01"
CANON_ID = "CHR-901"
CANON_ENTRY_NAME = "fixture"
CANON_REF = CANON_ENTRY_NAME
BAD_CANON_REF = "CHR-999"
BASELINE_REL = Path("docs") / "CANON-BASELINE.json"
STEP_TIMEOUT = 180.0
FIXTURE_TITLE = "TEST FIXTURE ONLY - NOT STORY TEXT"
FIXTURE_SUMMARY = (
    "TEST FIXTURE ONLY. This is fake test text, not story text and not canon."
)
FIXTURE_CAPTION = "TEST FIXTURE ONLY fake caption."
FIXTURE_LINE_TWO = "TEST FIXTURE ONLY fake line two."
FIXTURE_LINE_THREE = "TEST FIXTURE ONLY fake line three."
MAX_LINE_CHARS = 300

STEP_CONTINUITY = "continuity check"
STEP_PAGE_PLAN = "page plan"
STEP_SCRIPT = "script check"
STEP_PANEL = "panel spec"
STEP_BUDGET = "dialogue budget"
STEP_LFS = "lfs check"
STEP_PRINT = "print check"
STEP_LETTERING = "lettering check"
STEP_DRIFT = "spec drift"
STEP_CANON = "canon reference check"
STEP_READY = "issue ready"
STEP_EPUB_ACCESS = "epub access"
STEP_PDF = "pdf"
STEP_HANDOFF = "handoff"
STEPS = (
    STEP_CONTINUITY,
    STEP_PAGE_PLAN,
    STEP_SCRIPT,
    STEP_PANEL,
    STEP_BUDGET,
    STEP_LFS,
    STEP_PRINT,
    STEP_LETTERING,
    STEP_DRIFT,
    STEP_CANON,
    STEP_READY,
    STEP_EPUB_ACCESS,
    STEP_PDF,
    STEP_HANDOFF,
)

# Break name -> {step that must catch it, wording substring, short description}.
BREAKS = {
    "page-plan": {
        "step": STEP_PAGE_PLAN,
        "needle": "page 1 is repeated.",
        "text": "page 1 is numbered twice in the fake script",
    },
    "script": {
        "step": STEP_SCRIPT,
        "needle": "issue-01 page 1 panel 2: panel is empty",
        "text": "Page 1 Panel 2 has no filled panel field",
    },
    "panel-spec": {
        "step": STEP_PANEL,
        "needle": (
            "Page 1 Panel 2: shape 'quarter width' is not in "
            "spec/panel_rules.json"
        ),
        "text": "Page 1 Panel 2 has a shape that is not in the rules",
    },
    "page-proof": {
        "step": "page proof",
        "needle": (
            "Error: script/issue-01/script.md: Page 1 Panel 2 has no "
            "size: shape 'no size' is not in spec/panel_rules.json."
        ),
        "text": "Page 1 Panel 2 has no size in the page proof",
    },
    "proof-sheet": {
        "step": "proof sheet",
        "needle": (
            "Error: script/issue-01/script.md: Page 1 Panel 2 has no "
            "size: shape 'no size' is not in spec/panel_rules.json."
        ),
        "text": "Page 1 Panel 2 has no size in the proof sheet",
    },
    "body": {
        "step": "body check",
        "needle": (
            "Error: p01 Fixture Figure: knee_side_l at 30 outside "
            "0 to 0 degrees"
        ),
        "text": "a figure bends one knee sideways past the limit",
    },
    "cinematic": {
        "step": "cinematic check",
        "needle": "Error: p01: no review record",
        "text": "one panel review record is dropped",
    },
    "scene": {
        "step": "scene engine",
        "needle": "Error: p01: depths.foreground is empty",
        "text": "one scene brief has an empty layer",
    },
    "spreads": {
        "step": "spread check",
        "needle": (
            "Error: script/issue-01/script.md: issue-01 page count is 3; "
            "saddle-stitch needs a multiple of 4: need 1 filler page."
        ),
        "text": "Page 4 is removed so the page count is not a multiple of 4",
    },
    "dialogue-budget": {
        "step": STEP_BUDGET,
        "needle": "dialogue has 31 words, 1 over the 30-word budget",
        "text": "Page 1 Panel 2 dialogue is over the word budget",
    },
    "lfs": {
        "step": STEP_LFS,
        "needle": (
            "pages/issue-01/page-01.png is an LFS pointer, not a picture. "
            "Run git lfs pull."
        ),
        "text": "a page image is an unresolved Git LFS pointer",
    },
    "continuity": {
        "step": STEP_CONTINUITY,
        "needle": (
            "Error: TestAlpha also appears as Test-Alpha in "
            "script/issue-02/script.md:9. Pick one spelling."
        ),
        "text": "one name has two spellings and another has no role in issue 2",
    },
    "print-check": {
        "step": STEP_PRINT,
        "needle": "pixel size does not reach the required 300 pixels per inch",
        "text": "a page image is under the ppi floor",
    },
    "bleed": {
        "step": STEP_PRINT,
        "needle": "no bleed area",
        "text": "a page image has no bleed area",
    },
    "lettering": {
        "step": STEP_LETTERING,
        "needle": (
            "issue-01 page 1 panel 2: Balloons text needs 9 lines; "
            "the box holds 8 lines at 22 characters per line"
        ),
        "text": "a balloon needs one line more than the box holds",
    },
    "panel-id": {
        "step": STEP_LETTERING,
        "needle": (
            "issue-01 page 2 panel 9: extra lettering entry; "
            "panel does not exist in script"
        ),
        "text": "a lettering entry names a panel id not in the script",
    },
    "margin": {
        "step": STEP_LETTERING,
        "needle": "panel box lands inside the 2 rem safe margin",
        "text": "a panel box lands inside the safe margin",
    },
    "spec-drift": {
        "step": STEP_DRIFT,
        "needle": (
            "spec/panel_rules.json version 2 does not match "
            "spec/print_rules.json version 1"
        ),
        "text": "the two rule files disagree on a shared number",
    },
    "canon": {
        "step": STEP_CANON,
        "needle": (
            "canon reference 'CHR-999' does not exist in "
            "KingVacua/VacuaInterval-Canon"
        ),
        "text": "a canon name that no canon source holds",
    },
    "issue-ready": {
        "step": STEP_READY,
        "needle": (
            "page images: not ready: page count differs: "
            "3 page image(s); sheet issue-01 says 4 page(s)"
        ),
        "text": "a page image is missing so the ready report disagrees",
    },
    "missing-page": {
        "step": STEP_READY,
        "needle": (
            "pages: not ready: 3/4 page images: page count differs: "
            "3 found, 4 expected"
        ),
        "text": "a page image is missing so the pages count disagrees",
    },
    "unknown-canon-name": {
        "step": STEP_READY,
        "needle": (
            "canon: not ready: canon name 'fixture' is missing from "
            "docs/CANON-BASELINE.json"
        ),
        "text": "a canon name has no entry in the baseline",
    },
    "epub-access": {
        "step": STEP_EPUB_ACCESS,
        "needle": "OEBPS/images/panel-001.png has no alt text.",
        "text": "one image in the fake EPUB has its alt text removed",
    },
    "page-art": {
        "step": STEP_EPUB_ACCESS,
        "needle": "page 1 has no art in the EPUB.",
        "text": "one page in the fake EPUB has its art removed",
    },
    "pdf": {
        "step": STEP_PDF,
        "needle": (
            "Error: build/pdf/issue-01.pdf: page 4 is missing "
            "(PDF has 3 pages, expected 4)"
        ),
        "text": "one page is dropped from the built print PDF",
    },
    "handoff": {
        "step": STEP_HANDOFF,
        "needle": (
            "Error: build/handoff/issue-01: note names missing file: "
            "checklist.txt"
        ),
        "text": "checklist.txt is removed from the finished handoff folder",
    },
    "publish": {
        "step": "publish check",
        "needle": (
            "PUBLISH: issue-01 not ready: page images: not ready: "
            "pages/issue-01/page-01.png: no bleed area:"
        ),
        "text": (
            "a page image has no bleed, so issue ready stops the publish "
            "check before PDF build or pack"
        ),
    },
    "publish-symlink": {
        "step": "publish check",
        "needle": (
            "Error: cannot write build/publish/issue-01: build/publish: "
            "path is a symlink; refusing to write through it"
        ),
        "text": (
            "build/publish is a symlink, so the publish guard refuses it "
            "before any step runs"
        ),
    },
    "empty-repo": {
        "step": "empty state",
        "needle": "No pages yet.",
        "text": "the fake book has no pages and no script",
    },
}

BREAK_ALIASES = {
    "page-plan-check": "page-plan",
    "pageplan": "page-plan",
    "script-check": "script",
    "issue-script": "script",
    "panel": "panel-spec",
    "spec": "panel-spec",
    "panel-spec-check": "panel-spec",
    "budget": "dialogue-budget",
    "dialogue": "dialogue-budget",
    "print": "print-check",
    "ppi": "print-check",
    "no-bleed": "bleed",
    "print-check-bleed": "bleed",
    "lettering-check": "lettering",
    "extra-panel": "panel-id",
    "panel-not-in-script": "panel-id",
    "safe-margin": "margin",
    "spec-drift-check": "spec-drift",
    "drift": "spec-drift",
    "canon-references": "canon",
    "canon-reference-check": "canon",
    "canon-ref": "canon",
    "ready": "issue-ready",
    "issue-ready-check": "issue-ready",
    "missing-pages": "missing-page",
    "pages": "missing-page",
    "canon-baseline": "unknown-canon-name",
    "baseline": "unknown-canon-name",
    "unknown-canon": "unknown-canon-name",
    "body-check": "body",
    "pose": "body",
    "cinematic-check": "cinematic",
    "scene-engine": "scene",
    "spread": "spreads",
    "spread-check": "spreads",
    "pdf-check": "pdf",
    "print-pdf": "pdf",
    "print-handoff": "handoff",
    "handoff-check": "handoff",
    "publish-check": "publish",
    "publish-pack": "publish",
    "publish-link": "publish-symlink",
}

PAGE_ONE_FOUR = """## Page 1
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY wide fake shot.
- Action: TEST FIXTURE ONLY fake action one hands.
- Caption: {caption}
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

### Panel 2
- Shape: half width
- Shot / framing: TEST FIXTURE ONLY medium fake shot.
- Action: TEST FIXTURE ONLY fake action two.
- Caption:
- Dialogue (CHARACTER): {line_two}
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 2
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY wide fake shot.
- Action: TEST FIXTURE ONLY fake action three.
- Caption:
- Dialogue (CHARACTER): {line_three}
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 3
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY close fake shot.
- Action: TEST FIXTURE ONLY fake action four.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

## Page 4
### Panel 1
- Shape: full width
- Shot / framing: TEST FIXTURE ONLY wide fake shot.
- Action: TEST FIXTURE ONLY fake action five.
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes: TEST FIXTURE ONLY fake art note.

"""

EMPTY_PANEL_TWO = """### Panel 2
- Shape:
- Shot / framing:
- Action:
- Caption:
- Dialogue (CHARACTER):
- SFX:
- Art notes:

"""

CONTINUITY_SECOND_ISSUE = """# Issue 02: TEST FIXTURE ONLY - NOT STORY TEXT

Status: script
Page count: 0
Canon references (character and faction IDs): none
Game tie-in (class, ability, level), if any:

## Summary
TEST FIXTURE ONLY. Test-Alpha waits with TestPilot.

## Continuity checks
- [ ] Characters match Canon files
- [ ] Timeline matches Canon timeline
- [ ] New canon facts logged in CANON-CHANGELOG.md
"""

LETTERING_TEXT = """# Lettering: issue-01

## Page 1
### Panel 1
- Captions: {caption}

### Panel 2
- Balloons: {line_two}

## Page 2
### Panel 1
- Balloons: {line_three}
"""
