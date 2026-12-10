#!/usr/bin/env python3
"""
Convert real per-glyph bounding box data (from this repo's MySQL DB) into the Dart
`page_<N>_bounding_boxes.dart` format consumed by the halaqat-flutter-app.

Input: a TSV dump (with header) of:
    page_number  line_number  sura_number  ayah_number  position  min_x  max_x  min_y  max_y  img_width

See PLAN_flutter_bbox_export.md for the query used to produce that TSV and the full
rationale behind the normalization below.
"""
import sys
from collections import defaultdict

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
            rows.append(
                {
                    "page_number": int(cols[idx["page_number"]]),
                    "line_number": int(cols[idx["line_number"]]),
                    "sura_number": int(cols[idx["sura_number"]]),
                    "ayah_number": int(cols[idx["ayah_number"]]),
                    "min_x": float(cols[idx["min_x"]]),
                    "max_x": float(cols[idx["max_x"]]),
                    "min_y": float(cols[idx["min_y"]]),
                    "max_y": float(cols[idx["max_y"]]),
                }
            )
    return rows


def compute_line_y_ranges(rows, hafs_tweaks=True):
    """(page, line) -> (y_out, h_out) in the 290x420 output canvas: each text line's full vertical
    extent, extended to tile edge-to-edge with its neighboring lines (see inline comments below).
    This is the single source of truth for a line's height — both the per-ayah export (whose segs
    span the full line height) and the per-word export (which should match the containing line's
    height rather than each word's own tight ink extent) depend on it, so they stay pixel-identical
    for the same (page, line).
    """
    # (page, line) -> [min_y, max_y] across ALL ayat sharing that line (full line ink extent)
    full_line_y = defaultdict(lambda: [float("inf"), float("-inf")])
    for r in rows:
        line_key = (r["page_number"], r["line_number"])
        ly = full_line_y[line_key]
        ly[0] = min(ly[0], r["min_y"])
        ly[1] = max(ly[1], r["max_y"])

    # Extend each line's [min_y, max_y] to the midpoint with its vertical neighbors on the same
    # page, so consecutive lines' highlight rects tile edge-to-edge with no gap between them
    # (matches the old hand-authored data's full-line-height behavior, unlike raw per-glyph ink
    # bounds which leave the natural inter-line whitespace unhighlighted).
    lines_by_page = defaultdict(list)
    for (page, line) in full_line_y:
        lines_by_page[page].append(line)

    # A line only extends toward a neighbor that is truly the adjacent text line (line_number
    # differs by exactly 1). A surah's last line and the next surah's first line can land next to
    # each other in this per-page list while several line_numbers apart — a surah-name header
    # occupies the skipped numbers between them — so treating them as adjacent would stretch the
    # extension across that header band. When a line lacks a usable neighbor on one side (the
    # page's first/last line, or either side of a surah-header gap like this one), it mirrors the
    # same half-gap extension its *other* side gets from its own true neighbor, rather than getting
    # zero extension and coming out visibly shorter than the rest.
    line_y_range = {}  # (page, line) -> (top, bottom) extended
    for page, lines in lines_by_page.items():
        lines.sort()
        n = len(lines)
        for i, line in enumerate(lines):
            min_y, max_y = full_line_y[(page, line)]
            prev_adjacent = i > 0 and lines[i] - lines[i - 1] == 1
            next_adjacent = i < n - 1 and lines[i + 1] - lines[i] == 1

            if prev_adjacent:
                prev_max_y = full_line_y[(page, lines[i - 1])][1]
                top = (prev_max_y + min_y) / 2
            elif next_adjacent:
                next_min_y = full_line_y[(page, lines[i + 1])][0]
                top = min_y - (next_min_y - max_y) / 2
            else:
                top = min_y

            if next_adjacent:
                next_min_y = full_line_y[(page, lines[i + 1])][0]
                bottom = (max_y + next_min_y) / 2
            elif prev_adjacent:
                prev_max_y = full_line_y[(page, lines[i - 1])][1]
                bottom = max_y + (min_y - prev_max_y) / 2
            else:
                bottom = max_y

            top = max(top, 0.0)
            bottom = min(bottom, float(SRC_HEIGHT))
            line_y_range[(page, line)] = (top, bottom)

    # Pages 1 and 2 open with a decorative surah-name banner that isn't glyph data (it has no bbox
    # rows at all, ornamental rather than text), so the general mirror-a-normal-line-gap logic above
    # has no way to know the first tracked line's real top-side neighbor is that banner, not another
    # text line. Page 1's first tracked line (line 2, Bismillah) extends all the way to the top of
    # the page (y=0) — matching how every other outer touching edge in this pipeline (x-margins,
    # first/last line on ordinary pages) extends fully to the true page boundary rather than
    # stopping partway. Page 2 doesn't get the same treatment: the element directly above its first
    # tracked line isn't the banner but an untracked Basmala line sitting close beneath it (real gap
    # only ~5px), which the generic heuristic already extends into reasonably.
    if hafs_tweaks and (1, 2) in line_y_range:
        line_y_range[(1, 2)] = (0.0, line_y_range[(1, 2)][1])

    # Round each line's top/bottom boundary to a single shared integer *once*, then derive height
    # by subtracting those integers. Rounding y and h independently (round(top), round(bottom-top))
    # can disagree by 1px with the neighboring line's independently-rounded top, since round(a) +
    # round(b) != round(a+b) in general — rounding the boundary once and reusing it for both
    # neighbors guarantees adjacent lines share the exact same edge, with no gap or overlap.
    line_y_rounded = {
        key: (round(top * SY), round(bottom * SY)) for key, (top, bottom) in line_y_range.items()
    }

    # Manual fine-tune (in OUTPUT units, applied after rounding so the shift is exact): shift every
    # line on page 1 down by 7 output units and on page 2 down by 9, uniformly — each line keeps its
    # own height, only its position moves. Requested directly after visual review.
    for page, delta in ({1: 7, 2: 9} if hafs_tweaks else {}).items():
        for (p, line), (y_out, y_bottom_out) in list(line_y_rounded.items()):
            if p == page:
                line_y_rounded[(p, line)] = (y_out + delta, y_bottom_out + delta)

    return {key: (y_out, y_bottom_out - y_out) for key, (y_out, y_bottom_out) in line_y_rounded.items()}


def compute_shared_x_bounds(items_by_line, outer_edge_mode="margin"):
    """items_by_line: (page, line) -> [(key, min_x, max_x), ...] in SOURCE pixels, one item per
    segment sharing that line (an ayah's segment on that line, or a word). Returns key -> (x_out,
    x1_out) in the OUTPUT canvas: each item is sorted left-to-right by its own raw x extent, then
    its x0/x1 becomes the shared boundary with its neighbor(s) on that line — each INTERNAL
    boundary is the midpoint of the two neighbors' raw edges, rounded *once* and shared by both.
    Rounding each side's edge independently (as a plain per-item ink extent) can leave a spurious
    1-2 unit gap between two neighbors sharing a line even though the real inter-item space rounds
    away to ~0 at this scale; sharing one rounded value for the boundary guarantees the two
    segments touch exactly, with no gap or overlap — and, for words specifically, this also removes
    the untappable dead zone between adjacent word highlight boxes.

    `outer_edge_mode` controls each line's two OUTER edges (the first item's left edge and the last
    item's right edge, which have no neighbor to share a boundary with):
      "margin" — snap to the page's true edge (0 / OUT_WIDTH, covering the natural page margin —
                 used for ayah segs, to match the old hand-authored data's x=0,w=290 convention).
      "mirror" — extend past the item's own tight ink edge by the same distance its INNER edge just
                 got extended toward its neighbor (i.e. half the gap to that neighbor's own tight
                 edge). Used for words: it gives the first/last word on a line a bit of the same
                 gap-closing tap-target growth every other word gets from the median split, without
                 ballooning all the way out to the page margin. A line with only one item has no
                 neighbor to measure that distance from, so it falls back to the item's own tight
                 edge (zero extension) in that case.
    """
    bounds = {}
    for (page, line), items in items_by_line.items():
        items = sorted(items, key=lambda t: t[1])
        n = len(items)
        edges = [0] * (n + 1)
        tight_left0 = round(items[0][1] * SX)
        tight_right_n = round(items[-1][2] * SX)
        edges[0] = 0 if outer_edge_mode == "margin" else tight_left0
        edges[n] = OUT_WIDTH if outer_edge_mode == "margin" else tight_right_n
        for i in range(1, n):
            prev_max_x = items[i - 1][2]
            cur_min_x = items[i][1]
            edges[i] = round((prev_max_x + cur_min_x) / 2 * SX)
        if outer_edge_mode == "mirror" and n > 1:
            first_own_right = round(items[0][2] * SX)
            inner_extension_first = max(0, edges[1] - first_own_right)
            edges[0] = max(0, tight_left0 - inner_extension_first)

            last_own_left = round(items[-1][1] * SX)
            inner_extension_last = max(0, last_own_left - edges[n - 1])
            edges[n] = min(OUT_WIDTH, tight_right_n + inner_extension_last)
        for i, (key, _, _) in enumerate(items):
            bounds[key] = (edges[i], edges[i + 1])
    return bounds


def build_pages(rows, hafs_tweaks=True):
    # (page, sura, ayah, line) -> rect in source pixels (x from this ayah's own glyphs only)
    line_rects = defaultdict(lambda: [float("inf"), float("-inf"), float("inf"), float("-inf")])
    # tracks [min_x, max_x, min_y, max_y]
    for r in rows:
        key = (r["page_number"], r["sura_number"], r["ayah_number"], r["line_number"])
        acc = line_rects[key]
        acc[0] = min(acc[0], r["min_x"])
        acc[1] = max(acc[1], r["max_x"])
        acc[2] = min(acc[2], r["min_y"])
        acc[3] = max(acc[3], r["max_y"])

    line_y_rounded = compute_line_y_ranges(rows, hafs_tweaks)

    segs_by_line = defaultdict(list)  # (page, line) -> [(key, min_x, max_x), ...]
    for key, (min_x, max_x, min_y, max_y) in line_rects.items():
        page, sura, ayah, line = key
        segs_by_line[(page, line)].append((key, min_x, max_x))

    line_x_bounds = compute_shared_x_bounds(segs_by_line)  # (page, sura, ayah, line) -> (x0_out, x1_out)

    # page -> (sura, ayah) -> list of (line_number, seg dict)
    pages = defaultdict(lambda: defaultdict(list))
    for (page, sura, ayah, line), (min_x, max_x, min_y, max_y) in line_rects.items():
        x_out, x1_out = line_x_bounds[(page, sura, ayah, line)]
        w_out = x1_out - x_out
        y_out, h_out = line_y_rounded[(page, line)]

        seg = {"y": y_out, "x": x_out, "w": w_out, "h": h_out}
        pages[page][(sura, ayah)].append((line, seg))

    if hafs_tweaks:
        apply_hafs_page_3_tweak(pages)

    return pages


def apply_hafs_page_3_tweak(pages):
    # Special case, page 3: move the shared boundary between ayah 6 and ayah 7 on line 2 the other
    # way — ayah 7's segment widens by 9 from its far edge, and ayah 6's segment starts 9 later
    # (narrowing by 9 to keep its far edge, which touches the page margin, in place).
    for _, seg in pages[3][(2, 7)]:
        if seg["y"] == 31:
            seg["w"] += 9
    for _, seg in pages[3][(2, 6)]:
        if seg["y"] == 31:
            seg["x"] += 9
            seg["w"] -= 9


def emit_page_file(page_number, ayat_by_key):
    const_name = f"page{page_number}BoundingBoxes"
    lines = [f"const List<Map<String, dynamic>> {const_name} = ["]

    for (sura, ayah) in sorted(ayat_by_key.keys()):
        segs = sorted(ayat_by_key[(sura, ayah)], key=lambda t: t[0])
        lines.append("  {")
        lines.append(f'    "sura_id": {sura},')
        lines.append('    "segs": [')
        for _, seg in segs:
            lines.append(f'      {{"y": {seg["y"]}, "x": {seg["x"]}, "w": {seg["w"]}, "h": {seg["h"]}}},')
        lines.append("    ],")
        lines.append(f'    "aya_id": {ayah}')
        lines.append("  },")

    lines.append("];")
    lines.append("")
    return "\n".join(lines)


def main():
    # --no-hafs-tweaks: skip the manual fine-tunes made for specific Hafs pages (1, 2 and 3) when
    # exporting another mushaf, e.g. the Warsh TSV from generate_warsh.py.
    args = [a for a in sys.argv[1:] if a != "--no-hafs-tweaks"]
    hafs_tweaks = len(args) == len(sys.argv) - 1
    if len(args) != 2:
        print(f"usage: {sys.argv[0]} [--no-hafs-tweaks] <input.tsv> <output_dir>", file=sys.stderr)
        sys.exit(1)

    tsv_path, out_dir = args
    rows = parse_tsv(tsv_path)
    pages = build_pages(rows, hafs_tweaks)

    out_of_range = 0
    for page_number, ayat_by_key in pages.items():
        for segs in ayat_by_key.values():
            for _, seg in segs:
                if not (0 <= seg["x"] <= OUT_WIDTH and 0 <= seg["w"] <= OUT_WIDTH):
                    out_of_range += 1
                if not (0 <= seg["y"] <= OUT_HEIGHT and 0 <= seg["h"] <= OUT_HEIGHT):
                    out_of_range += 1

        content = emit_page_file(page_number, ayat_by_key)
        out_path = f"{out_dir}/page_{page_number}_bounding_boxes.dart"
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(content)

    print(f"Wrote {len(pages)} page files to {out_dir}")
    if out_of_range:
        print(f"WARNING: {out_of_range} seg values fell outside [0,{OUT_WIDTH}]/[0,{OUT_HEIGHT}]", file=sys.stderr)


if __name__ == "__main__":
    main()
