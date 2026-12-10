#!/usr/bin/env python3
"""
Convert real per-glyph bounding box data (from this repo's MySQL DB) into per-word Dart
`page_<N>_word_bounding_boxes.dart` files for the halaqat-flutter-app, mirroring the per-ayah
export in `export_flutter_bboxes.py`.

Input: a TSV dump (with header) of:
    page_number  line_number  sura_number  ayah_number  glyph_position  glyph_id  word_position
    min_x  max_x  min_y  max_y  img_width

`word_position` is NULL for glyph rows that are not a word's own designated starting glyph (e.g.
a floating diacritic mark rendered as its own glyph, or a trailing ayah-end ornament). Each such
row belongs to the most recently started word in the same ayah (glyphs are ordered left-to-right
within an ayah via `glyph_position`), except for a handful of trailing ornament glyphs after an
ayah's last word, which belong to no word and are dropped.

See PLAN_flutter_bbox_export.md for the query used to produce the per-ayah TSV; this script's
query additionally LEFT JOINs the `word` table on `glyph_id`:

    SELECT gpl.page_number, gpl.line_number, ga.sura_number, ga.ayah_number,
           ga.position AS glyph_position, gpl.glyph_id, w.position AS word_position,
           b.min_x, b.max_x, b.min_y, b.max_y, b.img_width
    FROM glyph_page_line gpl
    JOIN glyph_ayah ga ON ga.glyph_id = gpl.glyph_id
    JOIN glyph_page_line_bbox b ON b.glyph_page_line_id = gpl.glyph_page_line_id
    LEFT JOIN word w ON w.glyph_id = gpl.glyph_id
    ORDER BY gpl.page_number, ga.sura_number, ga.ayah_number, ga.position;
"""
import sys
from collections import defaultdict

from export_flutter_bboxes import compute_line_y_ranges, compute_shared_x_bounds

SRC_WIDTH = 1800
SRC_HEIGHT = 2912
OUT_WIDTH = 290
OUT_HEIGHT = 420

SX = OUT_WIDTH / SRC_WIDTH
SY = OUT_HEIGHT / SRC_HEIGHT


def parse_tsv(path):
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        idx = {name: i for i, name in enumerate(header)}
        for line in f:
            line = line.rstrip("\n")
            if not line:
                continue
            cols = line.split("\t")
            word_position_raw = cols[idx["word_position"]]
            rows.append(
                {
                    "page_number": int(cols[idx["page_number"]]),
                    "line_number": int(cols[idx["line_number"]]),
                    "sura_number": int(cols[idx["sura_number"]]),
                    "ayah_number": int(cols[idx["ayah_number"]]),
                    "glyph_position": int(cols[idx["glyph_position"]]),
                    "word_position": None if word_position_raw == "NULL" else int(word_position_raw),
                    # Optional column (generate_warsh.py emits it): glyphs that belong to no word
                    # even when they sit between two words, e.g. a mid-ayah hizb marker.
                    "is_ornament": "is_ornament" in idx and cols[idx["is_ornament"]] == "1",
                    "min_x": float(cols[idx["min_x"]]),
                    "max_x": float(cols[idx["max_x"]]),
                    "min_y": float(cols[idx["min_y"]]),
                    "max_y": float(cols[idx["max_y"]]),
                }
            )
    return rows


def build_words(rows, hafs_tweaks=True):
    # (page, sura, ayah) -> glyph rows, so we can forward-fill word_position in glyph order.
    by_ayah = defaultdict(list)
    for r in rows:
        by_ayah[(r["page_number"], r["sura_number"], r["ayah_number"])].append(r)

    # (page, sura, ayah, word_position) -> [min_x, max_x, min_y, max_y, line_number]
    word_rects = {}
    # (page, line) -> [(ornament_key, min_x, max_x), ...] — glyphs that belong to no word (the
    # ayah-end number roundel, or the rare leading ornament), kept only so the x-bounds pass below
    # treats them as real obstacles that a neighboring word's box must not cross into; they're
    # never turned into an emitted word (see the filtering step after compute_shared_x_bounds).
    ornament_items_by_line = defaultdict(list)
    ornament_seq = 0
    dropped = 0
    for key, glyphs in by_ayah.items():
        glyphs.sort(key=lambda r: r["glyph_position"])

        # Every ayah's glyph sequence ends with a `word_position IS NULL` glyph: the ayah-end
        # ornament (the small circle containing the ayah number), rendered as its own glyph but
        # not part of any word (verified: all 6236 ayahs end this way). Forward-filling it like a
        # normal trailing diacritic would merge the ornament's box into the last word's box even
        # when they're on the same line (unlike the cross-line case below, plain bbox-adjacency
        # doesn't distinguish an ornament from a real diacritic), so strip it unconditionally
        # before the per-word merge below.
        while glyphs and glyphs[-1]["word_position"] is None:
            r = glyphs.pop()
            ornament_seq += 1
            ornament_items_by_line[(r["page_number"], r["line_number"])].append(
                (("ornament", ornament_seq), r["min_x"], r["max_x"])
            )
            dropped += 1

        current_word = None
        for r in glyphs:
            if r["is_ornament"]:
                ornament_seq += 1
                ornament_items_by_line[(r["page_number"], r["line_number"])].append(
                    (("ornament", ornament_seq), r["min_x"], r["max_x"])
                )
                dropped += 1
                continue
            if r["word_position"] is not None:
                current_word = r["word_position"]
            if current_word is None:
                # Leading glyph(s) before this ayah's first word start; shouldn't happen but
                # skip defensively rather than mis-attribute them. Also registered as an obstacle
                # for the same reason as the trailing ornament above.
                ornament_seq += 1
                ornament_items_by_line[(r["page_number"], r["line_number"])].append(
                    (("ornament", ornament_seq), r["min_x"], r["max_x"])
                )
                dropped += 1
                continue

            word_key = (*key, current_word)
            if word_key not in word_rects:
                word_rects[word_key] = [r["min_x"], r["max_x"], r["min_y"], r["max_y"], r["line_number"]]
            else:
                acc = word_rects[word_key]
                if r["line_number"] != acc[4]:
                    # A word never legitimately spans two lines. A NULL-word_position glyph that
                    # lands on a different line than the rest of this word (e.g. a trailing
                    # ayah-end ornament glyph rendered at the start of the *next* line) is not
                    # actually part of this word — merging it would balloon the word's box across
                    # the gap between lines. Drop it instead, same as an orphan glyph, and register
                    # it as an obstacle on the line it actually sits on.
                    ornament_seq += 1
                    ornament_items_by_line[(r["page_number"], r["line_number"])].append(
                        (("ornament", ornament_seq), r["min_x"], r["max_x"])
                    )
                    dropped += 1
                    continue
                acc[0] = min(acc[0], r["min_x"])
                acc[1] = max(acc[1], r["max_x"])
                acc[2] = min(acc[2], r["min_y"])
                acc[3] = max(acc[3], r["max_y"])

    if dropped:
        print(f"WARNING: dropped {dropped} glyph rows with no preceding word start or on a mismatched line", file=sys.stderr)

    # A word's height should match the full line it sits on (like the per-ayah export's segs),
    # not just its own tight glyph-ink extent, so a word's highlight box lines up vertically with
    # its neighbors on the same line instead of every word having a slightly different height/y
    # depending on which glyphs (e.g. tall vs short diacritics) happen to be in it. Reuse the exact
    # same per-line y/h the ayah export computes, so word and ayah highlighting stay consistent.
    line_y_rounded = compute_line_y_ranges(rows, hafs_tweaks)

    # Close the horizontal gaps between neighboring words' tight ink extents by sharing each
    # INTERNAL boundary at the midpoint with its neighbor on the same line (same trick the ayah
    # export uses between ayat sharing a line). A raw per-word ink box leaves a dead zone between
    # two adjacent words that a tap can land in and hit neither; extending every word to the median
    # closes that gap entirely, so the space between two words always resolves to exactly one of
    # them. Unlike the ayah export, the line's outer two edges (first/last word) are NOT snapped out
    # to the page margin — a full-line ayah seg is meant to cover the whole line, but a word's box
    # should stay a word-sized target. Instead each outer edge mirrors the same extension its inner
    # edge already got from the median split with its one real neighbor, so it grows by a matching
    # small amount rather than none (a full tight ink box) or too much (all the way to the margin).
    # Ornament glyphs (the ayah-number roundel etc.) are mixed into this same per-line list, purely
    # so the shared-boundary math below knows they occupy real space and stops each of their two
    # neighboring words' boxes at the roundel's own edge instead of splitting straight through it —
    # ornament keys are filtered back out right after, they're never emitted as a word.
    words_by_line = defaultdict(list)  # (page, line) -> [(key, min_x, max_x), ...]
    for word_key, (min_x, max_x, min_y, max_y, line) in word_rects.items():
        page = word_key[0]
        words_by_line[(page, line)].append((word_key, min_x, max_x))
    for line_key, items in ornament_items_by_line.items():
        words_by_line[line_key].extend(items)

    all_x_bounds = compute_shared_x_bounds(words_by_line, outer_edge_mode="mirror")
    word_x_bounds = {key: bounds for key, bounds in all_x_bounds.items() if key in word_rects}

    # The median-sharing trick assumes neighbors on a line don't overlap, which holds for ayah
    # blocks but not always at word granularity: Uthmani mushaf script is fully justified via
    # kashida (elongation strokes) that can legitimately stretch one word's glyph box under a
    # neighboring word (verified visually for the cases this hits — a handful of words out of
    # 77k). That inverts the shared boundary into a negative width. Fall back to that word's own
    # tight ink extent (no gap-closing extension) rather than emit a corrupt box.
    for word_key, (x_out, x1_out) in list(word_x_bounds.items()):
        if x1_out <= x_out:
            min_x, max_x = word_rects[word_key][0], word_rects[word_key][1]
            word_x_bounds[word_key] = (round(min_x * SX), round(max_x * SX))

    # page -> [(sura, ayah, word_position, seg dict), ...]
    pages = defaultdict(list)
    for word_key, (min_x, max_x, min_y, max_y, line) in word_rects.items():
        page, sura, ayah, word_position = word_key
        x_out, x1_out = word_x_bounds[word_key]
        y_out, h_out = line_y_rounded[(page, line)]
        seg = {"x": x_out, "y": y_out, "w": x1_out - x_out, "h": h_out}
        pages[page].append((sura, ayah, word_position, seg))

    return pages


def emit_page_file(page_number, words):
    const_name = f"page{page_number}WordBoundingBoxes"
    lines = [f"const List<Map<String, dynamic>> {const_name} = ["]

    for sura, ayah, word_position, seg in sorted(words, key=lambda t: (t[0], t[1], t[2])):
        lines.append("  {")
        lines.append(f'    "sura_id": {sura},')
        lines.append(f'    "aya_id": {ayah},')
        lines.append(f'    "word_position": {word_position},')
        lines.append(f'    "x": {seg["x"]},')
        lines.append(f'    "y": {seg["y"]},')
        lines.append(f'    "w": {seg["w"]},')
        lines.append(f'    "h": {seg["h"]}')
        lines.append("  },")

    lines.append("];")
    lines.append("")
    return "\n".join(lines)


def emit_page_file_ayamodel(page_number, words):
    """Same per-word data, shaped to match `AyaBoundingBoxesModel.fromJson` (one word per list
    entry, with a single-rect `segs` list) so it can be consumed by the Flutter app's existing
    ayah-highlighting model/painter unchanged, for a quick visual test."""
    const_name = f"page{page_number}WordBoundingBoxes"
    lines = [f"const List<Map<String, dynamic>> {const_name} = ["]

    for sura, ayah, word_position, seg in sorted(words, key=lambda t: (t[0], t[1], t[2])):
        lines.append("  {")
        lines.append(f'    "sura_id": {sura},')
        lines.append(f'    "word_position": {word_position},')
        lines.append('    "segs": [')
        lines.append(f'      {{"x": {seg["x"]}, "y": {seg["y"]}, "w": {seg["w"]}, "h": {seg["h"]}}},')
        lines.append("    ],")
        lines.append(f'    "aya_id": {ayah}')
        lines.append("  },")

    lines.append("];")
    lines.append("")
    return "\n".join(lines)


def main():
    # --no-hafs-tweaks: see export_flutter_bboxes.py.
    args = [a for a in sys.argv[1:] if a != "--no-hafs-tweaks"]
    hafs_tweaks = len(args) == len(sys.argv) - 1
    if len(args) not in (2, 3):
        print(f"usage: {sys.argv[0]} [--no-hafs-tweaks] <input.tsv> <output_dir> [ayamodel_output_dir]", file=sys.stderr)
        sys.exit(1)

    tsv_path, out_dir = args[0], args[1]
    ayamodel_out_dir = args[2] if len(args) == 3 else None
    rows = parse_tsv(tsv_path)
    pages = build_words(rows, hafs_tweaks)

    out_of_range = 0
    for page_number, words in pages.items():
        for _, _, _, seg in words:
            if not (0 <= seg["x"] <= OUT_WIDTH and 0 <= seg["w"] <= OUT_WIDTH):
                out_of_range += 1
            if not (0 <= seg["y"] <= OUT_HEIGHT and 0 <= seg["h"] <= OUT_HEIGHT):
                out_of_range += 1

        content = emit_page_file(page_number, words)
        out_path = f"{out_dir}/page_{page_number}_word_bounding_boxes.dart"
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(content)

        if ayamodel_out_dir:
            ayamodel_content = emit_page_file_ayamodel(page_number, words)
            ayamodel_out_path = f"{ayamodel_out_dir}/page_{page_number}_word_bounding_boxes.dart"
            with open(ayamodel_out_path, "w", encoding="utf-8") as f:
                f.write(ayamodel_content)

    total_words = sum(len(words) for words in pages.values())
    print(f"Wrote {len(pages)} page files ({total_words} words) to {out_dir}")
    if ayamodel_out_dir:
        print(f"Wrote {len(pages)} AyaBoundingBoxesModel-shaped page files to {ayamodel_out_dir}")
    if out_of_range:
        print(f"WARNING: {out_of_range} seg values fell outside [0,{OUT_WIDTH}]/[0,{OUT_HEIGHT}]", file=sys.stderr)


if __name__ == "__main__":
    main()
