# Panel Art Spec

This page tells the artist what size to make each panel image. It uses the same
page layout rules as `scripts/layout_sheet.py`, so the layout sheet and the art
check always agree.

## Sizes

The layout sheet sets a page width of 56rem, 1rem padding on each side, a
0.75rem gap between panels, a 16rem minimum panel column, 0.5rem panel padding,
a 1px panel border and a 4:3 art frame. The page fits at most three columns.
Panel art is made at 4 times the layout sheet pixel size. This keeps the 4:3
frame exact.

| Panels on the page | Image size |
| --- | --- |
| 1 panel | 3384 x 2538 pixels |
| 2 panels | 1632 x 1224 pixels |
| 3 or more panels | 1048 x 786 pixels |

When a page has 4 or more panels, the first three panels sit in one row and the
rest wrap to the next row. Each wrapped panel keeps the same size.

Every panel image must also be:

- a valid PNG or JPEG file (`.png`, `.jpg` or `.jpeg`);
- at least 1000 x 750 pixels;
- the exact size shown for its panel.

One stage image per panel is enough, and every stage image for a panel must
have that panel's size. When the script says `Status: final`, each panel also
needs a `colors` image.

## Print the spec for an issue

Run this from the repo root:

```text
python scripts/panel_spec.py 1
```

Use the issue number. With no number it prints the spec for every issue.
It reads and validates page, panel and spec fields, and it never prints story
text.

It prints one line per panel, for example:

```text
Panel art spec for issue-01
Every image must be a valid PNG or JPEG, at least 1000 x 750 pixels, and the size shown.
Page 1 Panel 1 (panel p01): 1632 x 1224 pixels
```

## Which panels have no art

Run this from the repo root:

```text
python scripts/art_review.py
```

It prints one block per issue. Each missing panel shows its page, panel id and
required pixel size, for example:

```text
Art review: missing panels
Issue 02 (issue-02)
  Page 1 Panel 1 (panel p01): needs 1048 x 786 pixels
  Missing panels: 1

Total missing panels: 1
```

A panel counts as having art when a matching stage file exists under
`panels/issue-NN/`. The report reads file names only, never writes a file and
never prints story text. A present panel reports `Missing panels: 0`.

The list is [docs/art-review/missing-panels.md](art-review/missing-panels.md).
Run `python scripts/art_review.py --write` to regenerate it from the scripts and
the art folder. Each panel row has issue, page, panel id, required size and
Status: `present` when an image exists and passes the size and format gate,
`bad size` or `bad format` when an image exists but fails the gate, and
`missing` when there is no image file. The list ends with the missing panel
count for each issue and the total. Do not edit it by hand.

Run `python scripts/art_review.py --check` to fail when the committed list is
out of date with the art folder. It runs in the `Panel art checks` step of
`.github/workflows/ci.yml` and in the `panel art` gate entry of
`scripts/check_all.py`.

## What the check says

A missing panel image is reported as not a pass, not a failure, when the script is a draft or the panel's art review record is still result `unset`. A missing image for a reviewed panel is an error.

`scripts/art_check.py` checks the name, format, size and minimum size of each
stage image, refuses duplicate stage images and symlinked inputs, and validates
the script panel fields. It runs in the `Panel art checks` step of
`.github/workflows/ci.yml` and in the `panel art` check of `scripts/check_all.py`.
A wrong size gives one line that names the panel and the size it needs:

```text
panels/issue-01/issue-01_p01_inks.png: issue-01 page 1 panel 1: image is 1600 x 1200 pixels, needs 1632 x 1224 pixels (panel p01)
```

A file that is not a valid PNG or JPEG says so:

```text
panels/issue-01/issue-01_p01_inks.png: issue-01 page 1 panel 1: image is not a valid PNG or JPEG
```

A file that is too small also names the minimum size:

```text
panels/issue-01/issue-01_p01_inks.png: issue-01 page 1 panel 1: image is 800 x 600 pixels, below minimum 1000 x 750 pixels
```
