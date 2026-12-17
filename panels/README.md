# Panels

One folder per issue (issue-01/...), with subfolders pencils/, inks/ and colors/. Use consistent names: issue-01_p03_inks.png. Large files go through Git LFS.

`p03` is the panel number in reading order across the issue (Page 1 Panel 1 = p01, Page 1 Panel 2 = p02, Page 2 Panel 1 = p03). Stage is `pencils`, `inks`, `colors` or `flats`. Every scripted panel needs at least one image, for example `panels/issue-01/issue-01_p01_inks.png`.

Images must be valid PNG or JPEG files, at least 1000 x 750 pixels, and the exact pixel size for the panel. Run `python scripts/panel_spec.py 1` to print the size for each panel of issue 1. See docs/PANEL-ART-SPEC.md.
