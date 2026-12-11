# Warsh Mushaf Review Checklist

Thank you for reviewing these pages. This document explains what to compare and how to
report what you find.

## What you received

- **`warsh_pages_white/`**: the 604 final page images (`001.png` … `604.png`), black text on
  a white background. These are the pages the app will show.
- **`warsh_overlays/`**: the same 604 pages with the app's highlight areas drawn on top:
  - **Tinted bands** (red / blue / green, alternating): the area highlighted for one ayah.
  - **Orange outlines**: the area highlighted when one word is tapped.

## Reference to compare against

The **King Fahd Complex (مجمع الملك فهد) Warsh mushaf**, 604-page / 15-line layout:

- Online: **https://quranpedia.net/mushaf/4** (Warsh). Each surah is at
  `https://quranpedia.net/surah/4/<surah number>`, e.g.
  [Yunus](https://quranpedia.net/surah/4/10). Page numbers are shown under each page.
- Or a printed / PDF copy of the same edition.

## Already checked by computer (no need to re-check)

- **Every page was compared word by word against Quranpedia's King Fahd Warsh text:** all
  604 pages contain the same ayahs, all 8,819 text lines break at the same words, and every
  line has the same words in the same order. The only differences are listed in section 2.
- Every surah has ayahs 1…N with no gaps, 6214 ayahs in total, and every ayah-number roundel
  shows the right number.
- Every word (77,428) has exactly one highlight box, no two boxes overlap, and every word box
  is inside its own ayah's band.
- No text is cut off at the page edges.

What the computer **cannot** check is the *picture*: each word is drawn from a font glyph,
and only a person can confirm the glyph looks right. That is what this review is for.

---

## 1. Visual check

Flip through the pages next to the reference. You do **not** need to compare word by word;
look for anything that *looks* wrong:

| # | Look for |
|---|----------|
| 1 | A word that looks different from the reference (wrong letters, diacritics, or Warsh marks such as the dots for tashil / imala) |
| 2 | Surah header or basmala missing, wrong, or in the wrong place (At-Tawba, page 187, correctly has no basmala) |
| 3 | Ayah roundels, hizb (۞) or sajda (۩) markers missing or misplaced |
| 4 | Pause (waqf) marks above words missing or on the wrong word |
| 5 | Anything broken: overlapping text, cut-off marks, odd spacing |

Line *width* and spacing will not match the reference exactly. That is expected and does not
need to be reported.

If time is limited, check at least the **surah-start pages** (most layout variety):

1, 2, 50, 77, 106, 128, 151, 177, 187, 208, 221, 235, 249, 255, 262, 267, 282, 293, 305,
312, 322, 332, 342, 350, 359, 367, 377, 385, 396, 404, 411, 415, 418, 428, 434, 440, 446,
453, 458, 467, 477, 483, 489, 496, 499, 502, 507, 511, 515, 518, 520, 523, 526, 528, 531,
534, 537, 542, 545, 549, 551, 553, 554, 556, 558, 560, 562, 564, 566, 568, 570, 572, 574,
575, 577, 578, 580, 582, 583, 585, 586, 587, 589, 590, 591, 592, 593, 594, 595, 596, 597,
598, 599, 600, 601, 602, 603, 604

and this **spread sample**: 5, 20, 35, 65, 80, 95, 110, 125, 140, 155, 170, 185, 200, 215,
230, 245, 260, 275, 290, 320, 335, 365, 380, 395, 410, 425, 455, 470, 485, 500, 530

---

## 2. Known differences from the reference (please confirm)

| # | Page | Line | Word | Our image | Quranpedia | Please answer |
|---|------|------|------|-----------|------------|---------------|
| A | 208 | 3 | ألر (10:1, first word) | **no** pause mark | has a pause mark | Does the printed mushaf have the mark? |
| C | 165 | 3 | أهلها (7:122) | **no** pause mark | has a pause mark | Does the printed mushaf have the mark? |
| F | 494 | 7 | يوم (43:65) | has a pause mark | **no** pause mark | Which is correct? |
| G | 262 | 8 | لو ما / لوما (15:7) | written as **two** words | written as **one** word | Which is correct? (This only affects word highlighting; the text looks the same.) |

Resolved by the comparison, no action needed: page 128 line 6 (الله), page 205 line 15
(عليهم), page 221 line 10 (الله). Our images match the reference there.

## 3. Tight spots (cosmetic)

At these places, ink from neighbouring words or lines touches very slightly. Is it
acceptable, or does it look wrong?

| Page | Where |
|------|-------|
| 259 | Between lines 10 and 11 (tail of رزقناهم) |
| 503 | Line 6, between بكم and إن |
| 202 | Between lines 2 and 3 |

## 4. Highlight areas (using `warsh_overlays/`)

While flipping through the overlay pages, report any of these:

- An ayah band that does not end exactly at its ayah roundel.
- A word with no orange box, or one box covering two words.
- A word box sitting clearly off its word.

---

## How to report

Please send back a list in this form (one row per problem). If a page is correct, there is
no need to list it. Just tell us which pages you checked.

| Page | Line | Problem (what the image shows vs. what the reference shows) |
|------|------|--------------------------------------------------------------|
| 63 | 4 | Example: the word جميعا looks different from the reference: … |

For section 2, a short answer per row is enough, e.g. **A: yes, the print has the mark**.
