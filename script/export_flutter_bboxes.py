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


def build_pages(rows):
    # (page, sura, ayah, line) -> rect in source pixels (x from this ayah's own glyphs only)
    line_rects = defaultdict(lambda: [float("inf"), float("-inf"), float("inf"), float("-inf")])
    # (page, line) -> [min_y, max_y] across ALL ayat sharing that line (full line ink extent)
    full_line_y = defaultdict(lambda: [float("inf"), float("-inf")])
    # tracks [min_x, max_x, min_y, max_y]
    for r in rows:
        key = (r["page_number"], r["sura_number"], r["ayah_number"], r["line_number"])
        acc = line_rects[key]
        acc[0] = min(acc[0], r["min_x"])
        acc[1] = max(acc[1], r["max_x"])
        acc[2] = min(acc[2], r["min_y"])
        acc[3] = max(acc[3], r["max_y"])

        line_key = (r["page_number"], r["line_number"])
        ly = full_line_y[line_key]
        ly[0] = min(ly[0], r["min_y"])
        ly[1] = max(ly[1], r["max_y"])

    # For every line, sort the ayat sharing it left-to-right by their own raw x extent, then find
    # each ayah segment's x0/x1 as the shared boundary with its neighbor(s) on that line: the
    # outermost ayah's outer edge snaps to the page's true edge (0 / SRC_WIDTH — covering the
    # natural page margin, matching the old hand-authored data's x=0,w=290 whole-line convention),
    # and each INTERNAL boundary between two ayat is the midpoint of their two raw edges, rounded
    # *once* and shared by both neighbors. Rounding each side's edge independently (as a plain
    # per-ayah ink extent) can leave a spurious 1-2 unit gap between two ayat sharing a line even
    # though the real inter-word space rounds away to ~0 at this scale; sharing one rounded value
    # for the boundary guarantees the two segments touch exactly, with no gap or overlap.
    segs_by_line = defaultdict(list)  # (page, line) -> [(sura, ayah, min_x, max_x), ...]
    for (page, sura, ayah, line), (min_x, max_x, min_y, max_y) in line_rects.items():
        segs_by_line[(page, line)].append((sura, ayah, min_x, max_x))

    line_x_bounds = {}  # (page, sura, ayah, line) -> (x0_out, x1_out)
    for (page, line), items in segs_by_line.items():
        items.sort(key=lambda t: t[2])
        n = len(items)
        edges = [0] * (n + 1)
        edges[0] = 0
        edges[n] = OUT_WIDTH
        for i in range(1, n):
            prev_max_x = items[i - 1][3]
            cur_min_x = items[i][2]
            edges[i] = round((prev_max_x + cur_min_x) / 2 * SX)
        for i, (sura, ayah, _, _) in enumerate(items):
            line_x_bounds[(page, sura, ayah, line)] = (edges[i], edges[i + 1])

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

    # Round each line's top/bottom boundary to a single shared integer *once*, then derive height
    # by subtracting those integers. Rounding y and h independently (round(top), round(bottom-top))
    # can disagree by 1px with the neighboring line's independently-rounded top, since round(a) +
    # round(b) != round(a+b) in general — rounding the boundary once and reusing it for both
    # neighbors guarantees adjacent lines share the exact same edge, with no gap or overlap.
    line_y_rounded = {
        key: (round(top * SY), round(bottom * SY)) for key, (top, bottom) in line_y_range.items()
    }

    # page -> (sura, ayah) -> list of (line_number, seg dict)
    pages = defaultdict(lambda: defaultdict(list))
    for (page, sura, ayah, line), (min_x, max_x, min_y, max_y) in line_rects.items():
        x_out, x1_out = line_x_bounds[(page, sura, ayah, line)]
        w_out = x1_out - x_out
        y_out, y_bottom_out = line_y_rounded[(page, line)]
        h_out = y_bottom_out - y_out

        seg = {"y": y_out, "x": x_out, "w": w_out, "h": h_out}
        pages[page][(sura, ayah)].append((line, seg))

    return pages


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
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} <input.tsv> <output_dir>", file=sys.stderr)
        sys.exit(1)

    tsv_path, out_dir = sys.argv[1], sys.argv[2]
    rows = parse_tsv(tsv_path)
    pages = build_pages(rows)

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
