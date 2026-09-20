# Export accurate per-ayah bounding boxes from quran.com-images DB, in the Flutter app's format

## Context

The Flutter app (`halaqat-flutter-app`) highlights ayahs on rendered Quran page images using per-page Dart files at
`packages/quran_info/lib/page_data/data/pages_bounding_boxes/page_<N>_bounding_boxes.dart`. That data was pulled from
some other GitHub repo and is not accurate. This repo (`quran.com-images`) already computes real pixel bounding boxes
for every glyph while rendering page images, keyed by `sura_number`/`ayah_number`, and its Docker MySQL instance
(`qurancom-images-mysql-1`) already has this data populated for 604 pages at `img_width = 1800` (matching the
604 already-generated PNGs in `output/`, confirmed all `1800x2912`). The goal is to derive per-ayah rectangles from
this real data and emit them in the exact same Dart format the Flutter app already consumes, so the user can drop
them in and visually compare highlight accuracy against the current (inaccurate) data.

## Key facts established (verified against live DB + code)

- DB join path: `glyph_page_line` (per-glyph: `page_number`, `line_number`, `position`, `glyph_id`) joins to
  `glyph_ayah` (per-glyph: `sura_number`, `ayah_number`, `position`, `glyph_id`) via `glyph_id` — verified 1:1
  correspondence works correctly (each glyph_id is a per-position font glyph, unique per page). Joins to
  `glyph_page_line_bbox` (`min_x/max_x/min_y/max_y/img_width`) via `glyph_page_line_id`. Only rows with
  `line_type = 'ayah'` have bboxes (confirmed: 88,245/88,245 rows).
- The Flutter format (`packages/quran_info/lib/page_data/data/pages_bounding_boxes/page_1_bounding_boxes.dart` etc.,
  and its model at `packages/quran_info/lib/src/models/aya_bounding_boxes_model.dart` /
  `ayah_seg_bb_model.dart`) is:
  ```dart
  const List<Map<String, dynamic>> page<N>BoundingBoxes = [
    {
      "sura_id": <int>,
      "segs": [ {"y": <int>, "x": <int>, "w": <int>, "h": <int>}, ... ],  // one seg per line the ayah touches
      "aya_id": <int>
    },
    ...
  ];
  ```
- Critically, these x/y/w/h values are **not real pixels** — `packages/quran_info/lib/src/widgets/ayah_painter.dart`
  always divides them by a fixed reference canvas `contentWidth = 290`, `contentHeight = 420` to get a fraction,
  then multiplies by whatever the real rendered image size is. So our export must normalize into that same
  290×420 reference space, not emit raw 1800×2912 pixels.
- Source canvas is uniformly `1800 x 2912` across all 604 already-generated pages (confirmed via `file output/*.png`),
  so a single fixed normalization factor works for every page: `sx = 290/1800`, `sy = 420/2912`.
- Fetcher (`packages/quran_info/lib/src/helpers/quran_bounding_box_fetcher.dart`) already imports all 604 files by
  exact filename — as long as we keep filenames/const names identical, no other Dart code needs to change.

## Plan

### 1. Query the data
Run against the already-running `qurancom-images-mysql-1` container (no need to regenerate images/DB — data already exists):

```sql
SELECT gpl.page_number, gpl.line_number, ga.sura_number, ga.ayah_number, ga.position,
       b.min_x, b.max_x, b.min_y, b.max_y, b.img_width
FROM glyph_page_line gpl
JOIN glyph_ayah ga ON ga.glyph_id = gpl.glyph_id
JOIN glyph_page_line_bbox b ON b.glyph_page_line_id = gpl.glyph_page_line_id
ORDER BY gpl.page_number, ga.sura_number, ga.ayah_number, gpl.line_number, ga.position;
```

Executed via `docker exec qurancom-images-mysql-1 mysql -unextgen -pnextgen nextgen --batch -e "..."`, dumped to a TSV
file in the scratchpad directory.

### 2. Write a converter script: `script/export_flutter_bboxes.py`
(Python: no extra DB driver needed since data comes from the TSV dump above; easiest for string/number formatting.)

Logic:
1. Parse the TSV rows.
2. Group by `(page_number, sura_number, ayah_number, line_number)` → compute one rect per line via
   `x = min(min_x)`, `w = max(max_x) - x`, `y = min(min_y)`, `h = max(max_y) - y` (merges all glyphs of that ayah
   on that line, matching the existing format's "one seg per line" granularity).
3. Normalize each rect from source pixels into the fixed 290×420 canvas:
   `x_out = round(x * 290 / 1800)`, `w_out = round(w * 290 / 1800)`,
   `y_out = round(y * 420 / 2912)`, `h_out = round(h * 420 / 2912)`.
4. Group rects by `(page_number, sura_number, ayah_number)` into an ordered `segs` list (ordered by `line_number`).
5. Sort ayah entries per page by `(sura_number, ayah_number)` (matches natural top-to-bottom page order).
6. Emit one file per page, byte-for-byte matching existing style:
   - Filename: `page_<N>_bounding_boxes.dart`
   - Const name: `page<N>BoundingBoxes`
   - Key order: `sura_id`, `segs`, `aya_id`; seg key order: `y`, `x`, `w`, `h` (matches current files exactly)

### 3. Output to a staging directory
Write the 604 generated files to `output/flutter_bboxes/` in this repo (not the Flutter repo), so they can be diffed
against the current Flutter files before touching that app at all.

### 4. Verification
- Sanity-check all emitted x/y/w/h fall within `[0,290]`/`[0,420]`.
- Spot-check page 1 and page 2 output against the existing hand-authored files (structurally: same ayah count per
  page, same rough seg count for wrapped ayahs).
- Cross-check a couple of specific rects against the real page image: take one ayah's *un-normalized* `min_x/max_x/
  min_y/max_y` from the SQL query and crop that box out of `output/<page>.png` (e.g. with `magick`/`convert` or PIL)
  to visually confirm it actually frames that ayah's glyphs before trusting the normalization math.
- Diff file count (604) and run `dart format`/`dart analyze` on a couple of generated files if `dart` is available
  locally, to confirm valid Dart syntax.
- Once satisfied, manually copy the staged files from `output/flutter_bboxes/` over
  `packages/quran_info/lib/page_data/data/pages_bounding_boxes/` in the Flutter repo (single `cp`), then run the
  Flutter app and visually compare ayah highlight alignment against the current data, on both a normal page and
  page 1/2 (which have the special sura-header layout).

### Known caveat to watch for during verification
Page 1 had 38 total `ayah`-type glyph rows but only 36 joined to `glyph_ayah` (page 2: 50 vs 44) — a couple of
decorative/ornament glyphs (e.g. ayah-end marker circles) are marked `line_type='ayah'` but aren't part of any
ayah's text. The `JOIN` (not `LEFT JOIN`) naturally excludes these, which is the correct behavior, but worth
confirming visually on page 1 that no real ayah glyph is being silently dropped.
