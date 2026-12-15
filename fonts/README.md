# Fonts

Fonts used by the Markdown to PDF / IDML book pipeline. Every font file sits in
its own family folder.

* Ramabhadra and Noto Sans Symbols 2 are openly licensed (SIL OFL 1.1). Their
  licence text is next to them.
* JIMS is **not** openly licensed (freeware, all rights reserved) and is not
  covered by the project's Apache licence. Its two files are in the repository
  by decision of the repository's owner. Read the JIMS section below before
  sharing or publishing this folder.

Downloaded and verified on 2026-12-15. All values below were read from the font
files themselves with fontTools 4.69.1; shaping was checked with HarfBuzz 15.0.0.

## Files

| File | Family | Style | PostScript name | Licence | sha256 |
|---|---|---|---|---|---|
| `Ramabhadra/Ramabhadra-Regular.ttf` | Ramabhadra | Regular | `Ramabhadra` | SIL OFL 1.1 | `68c57789cdf358d70fa7f1fba7f9b93a09541018278dc2fdd98ab82d14a8ffad` |
| `Ramabhadra/OFL.txt` | (licence text for Ramabhadra) | | | SIL OFL 1.1 | `0c922e2d65050677c26ae8dc501bc9ad3e0059c4b10df2fc9717d7bdacdfeb6d` |
| `NotoSansSymbols2/NotoSansSymbols2-Regular.ttf` | Noto Sans Symbols 2 | Regular | `NotoSansSymbols2-Regular` | SIL OFL 1.1 | `7d5fb73b7ca67a6798101741f5d280a3d016a56a197afcd4199dbb57b4b82a21` |
| `NotoSansSymbols2/OFL.txt` | (licence text for Noto Sans Symbols 2) | | | SIL OFL 1.1 | `b118dd41337806a5d4797052c77caf3bd096aed783e5eb21b4d11154351e1ac0` |
| `JIMS/JIMS.otf` | JIMS | Regular | `JIMS` | no open licence: freeware, all rights reserved | `779b6de3efaa74f4d31a2209680a3e9a639d81124f6d419c052c0830ed631401` |
| `JIMS/JIMSItalic.otf` | JIMS | Italic | `JIMS-Italic` | no open licence: freeware, all rights reserved | `bc0d6bec17a60a9725deaea3712d1c2be39f11bb51761f6e053b5338783e666c` |
| `JIMS/README.md` | (licence status of JIMS and where it comes from) | | | | |

Verify with:

```bash
cd fonts
sha256sum -c <<'EOF'
68c57789cdf358d70fa7f1fba7f9b93a09541018278dc2fdd98ab82d14a8ffad  Ramabhadra/Ramabhadra-Regular.ttf
0c922e2d65050677c26ae8dc501bc9ad3e0059c4b10df2fc9717d7bdacdfeb6d  Ramabhadra/OFL.txt
7d5fb73b7ca67a6798101741f5d280a3d016a56a197afcd4199dbb57b4b82a21  NotoSansSymbols2/NotoSansSymbols2-Regular.ttf
b118dd41337806a5d4797052c77caf3bd096aed783e5eb21b4d11154351e1ac0  NotoSansSymbols2/OFL.txt
EOF
# The JIMS files can be absent (a copy of the project made without them):
sha256sum -c --ignore-missing <<'EOF'
779b6de3efaa74f4d31a2209680a3e9a639d81124f6d419c052c0830ed631401  JIMS/JIMS.otf
bc0d6bec17a60a9725deaea3712d1c2be39f11bb51761f6e053b5338783e666c  JIMS/JIMSItalic.otf
EOF
```

### Sources

Ramabhadra and Noto Sans Symbols 2 come from the official `google/fonts`
repository on GitHub, at commit `99c71a05dd6b9e1224bd42d3ecef52ad91f72f65`
(branch `main`, 2026-12-14). JIMS comes from a publisher's download page.

| File | Source URL |
|---|---|
| `Ramabhadra/Ramabhadra-Regular.ttf` | https://raw.githubusercontent.com/google/fonts/99c71a05dd6b9e1224bd42d3ecef52ad91f72f65/ofl/ramabhadra/Ramabhadra-Regular.ttf |
| `Ramabhadra/OFL.txt` | https://raw.githubusercontent.com/google/fonts/99c71a05dd6b9e1224bd42d3ecef52ad91f72f65/ofl/ramabhadra/OFL.txt |
| `NotoSansSymbols2/NotoSansSymbols2-Regular.ttf` | https://raw.githubusercontent.com/google/fonts/99c71a05dd6b9e1224bd42d3ecef52ad91f72f65/ofl/notosanssymbols2/NotoSansSymbols2-Regular.ttf |
| `NotoSansSymbols2/OFL.txt` | https://raw.githubusercontent.com/google/fonts/99c71a05dd6b9e1224bd42d3ecef52ad91f72f65/ofl/notosanssymbols2/OFL.txt |
| `JIMS/JIMS.otf`, `JIMS/JIMSItalic.otf` | the two members of https://freetelugufonts.com/download.php?file=JIMS.zip (ZIP downloaded 2026-12-15, sha256 `b3297c0949cb9d45cd19c67c7811ae34aef498c2cf61c465ab2883b23d4ae8d2`) |

Directory pages: https://github.com/google/fonts/tree/main/ofl/ramabhadra and
https://github.com/google/fonts/tree/main/ofl/notosanssymbols2

### Ramabhadra (Telugu, headings)

* Designer: Purushoth Kumar Guttula (the font's name table spells it
  "Purushoth Kumar Guthula"); Latin glyphs from Arimo by Steve Matteson;
  project led by Appaji Ambarisha Darbha; published by Silicon Andhra.
* Copyright: "Copyright (c) 2012 Andhra Pradesh Society for Knowledge Networks
  (fonts.siliconandhra.org). Digitized data copyright (c) 2010-2012 Google
  Corporation." No Reserved Font Name is declared.
* Names: family `Ramabhadra`, style `Regular`, full name `Ramabhadra`,
  PostScript name `Ramabhadra`, no typographic family/style records (name IDs
  16/17 absent), version string
  `Version 1.0.5; ttfautohint (vUNKNOWN) -l 7 -r 28 -G 50 -x 13 -D telu -f telu -w G -X ""`.
* Technology: static TrueType (`glyf`) outlines, 1235 glyphs, 224 mapped code
  points, `fsType` 0 (installable embedding: PDF embedding and subsetting allowed).
* Metrics (font units): unitsPerEm **830**; hhea ascent 1101, descent -474,
  lineGap 0; OS/2 typo 1101 / -474 / 0; win 1101 / 474; sxHeight 439;
  sCapHeight 571; space advance 220. Default line height is therefore 1.898 em,
  so the application must set leading explicitly.
* OpenType: GSUB script `telu` only (features `abvs akhn blwf blws haln psts`,
  25 lookups). The GPOS table has a `telu` script record but no features and no
  lookups: all conjuncts are precomposed ligature glyphs. No `tel2` tag.
* One weight only: there is no bold or italic Ramabhadra.
* Coverage: Latin A-Z a-z, digits, `. , ; : ! ? ' " ( ) -`, en dash, em dash,
  ellipsis, the four curly quotes, asterisk, Telugu digits, danda and double
  danda, ZWJ, ZWNJ and NBSP are present. Missing: U+00B7 middle dot, U+2726,
  U+2766, U+2042, U+2010, U+2011, U+00AD and, in the Telugu block, U+0C00,
  U+0C04, U+0C3C, U+0C5A, U+0C5D and U+0C77.
* Shaping check: all 85 distinct characters of `chivari_adugu.md` except U+2726
  are covered; the whole story shapes without a dotted circle; all
  consonant + virama + consonant pairs form one cluster except pairs whose
  second consonant is the archaic letter U+0C34.

### Noto Sans Symbols 2 (ornament fallback)

* Purpose: supplies ornaments that the Telugu fonts lack, above all U+2726
  BLACK FOUR POINTED STAR, which the story uses for scene breaks.
* Copyright: "Copyright 2022 The Noto Project Authors
  (https://github.com/notofonts/symbols)". No Reserved Font Name is declared.
* Names: family `Noto Sans Symbols 2`, style `Regular`, full name
  `Noto Sans Symbols 2 Regular`, PostScript name `NotoSansSymbols2-Regular`,
  version string `Version 2.008; ttfautohint (v1.8.4.7-5d5b)`.
* Technology: static TrueType (`glyf`) outlines, 2976 glyphs, 2955 mapped code
  points, `fsType` 0.
* Metrics (font units): unitsPerEm 1000; hhea 1069 / -630 / 0; OS/2 typo
  1069 / -630 / 0; win 1069 / 630; space advance 260. U+2726 has advance 870
  and ink from y = -42 to y = 726.
* Coverage: U+2726, U+2727, U+2736, U+2766, U+2767, U+2619, U+273D, U+2740,
  U+2756, U+25C6, U+25C7, U+2605, U+2606, U+2022 and U+00B7 are present.
  U+2042 ASTERISM and U+2051 are not. It has no Telugu glyphs.
* Use it only for characters the main font lacks. Its ASCII digits and asterisk
  are unusually wide (advance about 1.1 em) and are not meant for running text.

## JIMS: not openly licensed

The Telugu font "JIMS" was requested for this project. `JIMS/JIMS.otf` and
`JIMS/JIMSItalic.otf` are the two files of the ZIP that freetelugufonts.com
offers as a free download. They were copied into this folder, unchanged, on
2026-12-15. Unlike the other fonts here, JIMS has no open licence:

* What it is: a Telugu Unicode text font designed by Purushoth Kumar Guthula
  (the designer of Ramabhadra), version 1.00 dated 18 March 2018, published on
  his site https://www.telugufonts.in/ ("Funded by: JIMS-Ayushyam") and also
  offered at https://freetelugufonts.com/ , the site of Appaji Ambarisha Darbha.
  It is not part of the Silicon Andhra / Telugu Vijayam collection, is not on
  Google Fonts, and no open-source repository carrying it was found.
* Styles: Regular and Italic. There is no bold.
* Licence: no open licence. The font's own copyright record says
  "Copyright (c) 2018, Telugfonts.in, Hyderabad, INDIA. All rights reserved."
  and its trademark record says "JIMS is a trademark of the JIMS Homoeopathic
  Medical College & Hospital." It has no licence text or licence URL, the ZIP
  has no licence file, and neither site states one. Both sites offer it as a
  free download, so using it is free of charge, but nothing grants the right
  to redistribute the file (for example in a public repository or bundled with
  an application).

What follows from that:

* The two `.otf` files are in this repository by decision of the repository's
  owner. They are not covered by the project's Apache licence, and all rights
  in them remain with their owner. A rights holder who wants them removed can
  open an issue on the repository.
* The application does not pass JIMS on by itself: an exported package holds
  only fonts that have a licence file beside them, and names JIMS in its
  README as a font to install separately. Keep it that way: do not put a
  licence file into `JIMS/`.
* Anyone who redistributes this project decides for themselves whether to
  include `JIMS/`. The application has to work without it, and does: body
  text is then set in Ramabhadra.
* To ask the rights holder about redistribution, use the contact page of the
  publisher: https://www.telugufonts.in/contact.php

To fetch JIMS from the publisher (to compare, or after removing it):

```bash
mkdir -p fonts/JIMS && cd fonts/JIMS
curl -L -o JIMS.zip "https://freetelugufonts.com/download.php?file=JIMS.zip"
unzip -n JIMS.zip && rm JIMS.zip     # gives JIMS.otf and JIMSItalic.otf
sha256sum JIMS.otf JIMSItalic.otf
```

Expected values (files inspected on 2026-12-15):

| File | Family | Style | Full name | PostScript name | Size | sha256 |
|---|---|---|---|---|---|---|
| `JIMS.otf` | JIMS | Regular | `JIMS` | `JIMS` | 544100 | `779b6de3efaa74f4d31a2209680a3e9a639d81124f6d419c052c0830ed631401` |
| `JIMSItalic.otf` | JIMS | Italic | `JIMS Italic` | `JIMS-Italic` | 576680 | `bc0d6bec17a60a9725deaea3712d1c2be39f11bb51761f6e053b5338783e666c` |

Facts about JIMS that the pipeline needs:

* Names: typographic family and style records (name IDs 16/17) are present and
  equal the basic ones: `JIMS` / `Regular` and `JIMS` / `Italic`. Version string
  `Version 1.00;March 18, 2018` in both files.
* Despite the `.otf` extension both files contain TrueType (`glyf`) outlines.
* unitsPerEm **1248**; hhea 1050 / -850 / 0; OS/2 typo 1050 / -850 / 80 with
  the USE_TYPO_METRICS flag set; win 1050 / 850; `fsType` 0; 1296 glyphs;
  space advance 250; the Italic has italicAngle -12 and the same advances as
  the Regular.
* The OS/2 sxHeight 500 and sCapHeight 900 are nominal. Measured: Latin
  x-height 424, cap height 593, plain Telugu letters about 685 units tall.
* GSUB script `telu` (features `abvm abvs akhn blwf blwm blws haln psts ss01`);
  GPOS script `telu` (features `abvm blwm dist`).
* Missing characters: U+00A0 NO-BREAK SPACE, U+00B7, U+2726, U+2766, U+2042,
  and in the Telugu block U+0C04, U+0C3C, U+0C5D, U+0C77.
* Shaping check: all 85 distinct characters of `chivari_adugu.md` except U+2726
  are covered; the whole story shapes without a dotted circle; all 1296
  consonant + virama + consonant pairs form one cluster.

## Notes for the application

* Load fonts by file path, never by family name. This machine also has an older
  system copy of Ramabhadra (`/usr/share/fonts/truetype/teluguvijayam/ramabhadra.ttf`,
  version 1.00 from 2012) with the same family and PostScript names but
  different vertical metrics (hhea 750 / -640 / 30). A lookup by name through
  fontconfig returns that system copy.
* Treat JIMS as optional: offer it only when `JIMS/JIMS.otf` exists, and never
  copy the JIMS font files into an export or a package.
* Fall back per character: draw U+2726 and other ornaments with Noto Sans
  Symbols 2, everything else with the chosen Telugu font.
* Neither Telugu font has a bold. Markdown strong emphasis needs a deliberate
  choice, for example Ramabhadra as the bold companion of a lighter text face.
* Units per em are 830 and 1248, not 1000 or a power of two. Convert advances
  with the real unitsPerEm when writing PDF widths.
* Glyph names are not usable for text extraction (`U0C38_U0C4D_...` in
  Ramabhadra, `_705` style names in JIMS). Build the PDF ToUnicode mapping from
  the shaping clusters.
* With HarfBuzz, every akshara of the story is exactly one cluster in both
  Telugu fonts, so letter spacing can be added at cluster boundaries.
