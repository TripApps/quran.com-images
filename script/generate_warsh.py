#!/usr/bin/env python3
"""
Render Warsh mushaf page images from the QCF4 Warsh page-glyph fonts, and dump every rendered
glyph's real pixel bounding box to a TSV that `export_flutter_bboxes.py` and
`export_flutter_word_bboxes.py` consume unchanged (same columns as their Hafs DB queries).

The Hafs pipeline (`generate.pl`) reads its page layout from the MySQL glyph tables, which only
describe the Hafs mushaf. Warsh layout data comes instead from the khatmah-warsh-qcf4 dataset
(https://github.com/LhacenMed/khatmah-warsh-qcf4): `pages/NNN.json` gives each page's 15 lines,
and each line's glyphs in reading order (right to left) with their glyph code, font, verse_key and
word position, while `fonts/` holds the King Fahd Complex QCF4 Warsh fonts (one font per ~12 pages,
every word a single pre-shaped glyph).

Like the QCF fonts generate.pl uses, these glyphs carry the mushaf's own line widths, so a full line
needs only a few pixels of justification: the leftover width is spread evenly over the gaps between
glyphs so every full line ends flush with both margins. Short lines (a surah's last line, pages
1-2) and the surah-name/basmala lines are centered at their natural width instead.

Output canvas is 1800x2912 like the Hafs images in output/, so the Flutter export's fixed
290x420 normalization applies to both.
"""
import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

from PIL import Image, ImageDraw, ImageFont

WIDTH = 1800
HEIGHT = 2912
LINES_PER_PAGE = 15

SIDE_MARGIN = 50
TEXT_WIDTH = WIDTH - 2 * SIDE_MARGIN
# Widest full line in the whole dataset (page 576 line 10), in font units at size 100 — sizing the
# font so it exactly fills TEXT_WIDTH means no line ever needs negative justification.
MAX_NATURAL_LINE_WIDTH_AT_100 = 1769.0
FONT_SIZE = int(100 * TEXT_WIDTH / MAX_NATURAL_LINE_WIDTH_AT_100)
# A line narrower than this fraction of the widest line is a short (centered) line, not a full one.
# Full lines sit at 0.90-1.00; the next widest short line is well under that.
JUSTIFY_MIN_FILL = 0.88

# Baselines are evenly spaced; the first/last are inset so tall marks above line 1 and deep
# descenders below line 15 stay on the canvas.
TOP_BASELINE = 190
BOTTOM_BASELINE = HEIGHT - 110
LINE_PITCH = (BOTTOM_BASELINE - TOP_BASELINE) / (LINES_PER_PAGE - 1)

HEADER_FONT_SCALE = 1.0
# The same decorative surah-name frame the Hafs pages use (the 'header-box' ornament glyph in
# 02-database.sql), drawn behind each Warsh surah name and scaled to span the text width.
HEADER_BOX_FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "res", "fonts", "QCF_BSML.TTF")
HEADER_BOX_CODE = 64544

NON_TEXT_LINE_TYPES = ("surah_header", "bismillah")
ORNAMENT_GLYPH_TYPES = ("aya_end", "special_standalone")

PNG_ALPHA_LEVELS = 16


class Fonts:
    def __init__(self, font_dir):
        self.font_dir = font_dir
        self.cache = {}

    def get(self, name, size):
        key = (name, size)
        if key not in self.cache:
            # Page fonts ship as QCF4_Warsh_NN_W.ttf while page JSON names them QCF4_Warsh_NN.
            path = os.path.join(self.font_dir, f"{name}_W.ttf")
            if not os.path.exists(path):
                path = os.path.join(self.font_dir, f"{name}.ttf")
            self.cache[key] = ImageFont.truetype(path, size)
        return self.cache[key]


def parse_pages(spec):
    pages = []
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            pages.extend(range(int(a), int(b) + 1))
        else:
            pages.append(int(part))
    return pages


def layout_line(glyphs, fonts, justify):
    """Returns [(glyph, font, pen_x)] with pen_x the glyph's left origin, laid out right to left."""
    placed = []
    advances = [fonts.get(g["font"], g["_size"]).getlength(chr(g["code"])) for g in glyphs]
    natural = sum(advances)
    gaps = len(glyphs) - 1
    extra = (TEXT_WIDTH - natural) / gaps if (justify and gaps > 0) else 0.0
    line_width = natural + extra * gaps
    right = SIDE_MARGIN + TEXT_WIDTH if justify else (WIDTH + line_width) / 2
    x = right
    for g, adv in zip(glyphs, advances):
        x -= adv
        placed.append((g, x))
        x -= extra
    return placed


def draw_header_box(draw, fonts, baseline, name_glyph):
    """Draws the frame centered horizontally on the page and vertically on the surah name's ink."""
    ch = chr(HEADER_BOX_CODE)
    probe = ImageFont.truetype(HEADER_BOX_FONT, 100)
    x0, y0, x1, y1 = probe.getbbox(ch, anchor="ls")
    # Fit the text width, unless that makes it tall enough to run into the neighboring lines.
    size = int(100 * min(TEXT_WIDTH / (x1 - x0), 0.85 * LINE_PITCH / (y1 - y0)))
    font = fonts.cache.setdefault(("header-box", size), ImageFont.truetype(HEADER_BOX_FONT, size))
    x0, y0, x1, y1 = font.getbbox(ch, anchor="ls")
    name_font = fonts.get(name_glyph["font"], name_glyph["_size"])
    _, name_y0, _, name_y1 = name_font.getbbox(chr(name_glyph["code"]), anchor="ls")
    name_center_y = baseline + (name_y0 + name_y1) / 2
    draw.text(
        ((WIDTH - (x1 - x0)) / 2 - x0, name_center_y - (y0 + y1) / 2),
        ch, font=font, fill=(0, 0, 0, 255), anchor="ls",
    )


def save_png(image, path):
    """Saves black-on-transparent text as a palette PNG (black at PNG_ALPHA_LEVELS opacities),
    like the Hafs images in output/ — under half the size of RGBA with no visible difference."""
    step = 255 / (PNG_ALPHA_LEVELS - 1)
    alpha = image.getchannel("A").point(lambda v: int(round(v / step)))
    paletted = Image.frombytes("P", image.size, alpha.tobytes())
    paletted.putpalette([0, 0, 0] * PNG_ALPHA_LEVELS)
    transparency = bytes(int(round(i * step)) for i in range(PNG_ALPHA_LEVELS))
    paletted.save(path, optimize=True, transparency=transparency)


def load_page(data_dir, n):
    with open(os.path.join(data_dir, "pages", f"{n:03d}.json"), encoding="utf-8") as f:
        return json.load(f)


def build_word_positions(data_dir):
    """(verse_key, dataset position) -> position counting only real words. Built from every page
    up front because an ayah can continue onto the next page."""
    word_positions = {}
    count_by_ayah = {}
    for n in range(1, 605):
        for line in load_page(data_dir, n)["lines"]:
            for g in line["words"]:
                if g.get("position") is None or g["type"] in ORNAMENT_GLYPH_TYPES:
                    continue
                count = count_by_ayah.get(g["verse_key"], 0) + 1
                count_by_ayah[g["verse_key"]] = count
                word_positions[(g["verse_key"], g["position"])] = count
    return word_positions


def render_page(page, fonts, out_dir, word_positions):
    tsv_rows = []
    image = Image.new("RGBA", (WIDTH, HEIGHT), (255, 255, 255, 0))
    draw = ImageDraw.Draw(image)

    glyph_position_by_ayah = {}
    for line in page["lines"]:
        line_number = line["line"]
        glyphs = line["words"]
        line_type = glyphs[0]["type"]
        baseline = TOP_BASELINE + (line_number - 1) * LINE_PITCH

        size = FONT_SIZE
        if line_type == "surah_header":
            size = int(FONT_SIZE * HEADER_FONT_SCALE)
        for g in glyphs:
            g["_size"] = size

        if line_type == "surah_header":
            draw_header_box(draw, fonts, baseline, glyphs[0])

        justify = False
        if line_type not in NON_TEXT_LINE_TYPES:
            natural = sum(fonts.get(g["font"], size).getlength(chr(g["code"])) for g in glyphs)
            justify = natural >= JUSTIFY_MIN_FILL * MAX_NATURAL_LINE_WIDTH_AT_100 * size / 100

        for g, x in layout_line(glyphs, fonts, justify):
            font = fonts.get(g["font"], g["_size"])
            ch = chr(g["code"])
            draw.text((x, baseline), ch, font=font, fill=(0, 0, 0, 255), anchor="ls")
            if line_type in NON_TEXT_LINE_TYPES:
                continue

            min_x, min_y, max_x, max_y = draw.textbbox((x, baseline), ch, font=font, anchor="ls")
            sura, ayah = (int(v) for v in g["verse_key"].split(":"))
            pos = glyph_position_by_ayah.get((sura, ayah), 0) + 1
            glyph_position_by_ayah[(sura, ayah)] = pos
            # The dataset numbers the hizb (۞) and sajda (۩) markers as words, shifting every
            # following word in that ayah up by one. Hafs word data counts only real words, so
            # renumber them here and flag the markers (and the ayah-end roundel) as ornaments.
            is_ornament = g["type"] in ORNAMENT_GLYPH_TYPES
            word_position = None if is_ornament else word_positions[(g["verse_key"], g["position"])]
            tsv_rows.append(
                (
                    page["page"], line_number, sura, ayah, pos,
                    f'{g["font"]}:{g["code"]}', "NULL" if word_position is None else word_position,
                    int(is_ornament), min_x, max_x, min_y, max_y, WIDTH,
                )
            )

    save_png(image, os.path.join(out_dir, f"{page['page']}.png"))
    return tsv_rows


def render_page_number(args):
    n, data_dir, out_dir, word_positions = args
    fonts = Fonts(os.path.join(data_dir, "fonts"))
    rows = render_page(load_page(data_dir, n), fonts, out_dir, word_positions)
    print(f"Page: {n}", file=sys.stderr)
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, help="khatmah-warsh-qcf4 checkout (pages/ and fonts/)")
    ap.add_argument("--output", required=True, help="directory for <page>.png images")
    ap.add_argument("--tsv", required=True, help="glyph bounding box TSV to write")
    ap.add_argument("--pages", default="1-604")
    args = ap.parse_args()

    os.makedirs(args.output, exist_ok=True)
    word_positions = build_word_positions(args.data)
    tsv_rows = []
    jobs = [(n, args.data, args.output, word_positions) for n in parse_pages(args.pages)]
    with ProcessPoolExecutor() as ex:
        for rows in ex.map(render_page_number, jobs):
            tsv_rows.extend(rows)

    with open(args.tsv, "w", encoding="utf-8") as f:
        f.write("\t".join([
            "page_number", "line_number", "sura_number", "ayah_number", "glyph_position",
            "glyph_id", "word_position", "is_ornament", "min_x", "max_x", "min_y", "max_y", "img_width",
        ]) + "\n")
        for row in tsv_rows:
            f.write("\t".join(str(v) for v in row) + "\n")
    print(f"Wrote {len(tsv_rows)} glyph rows to {args.tsv}", file=sys.stderr)


if __name__ == "__main__":
    main()
