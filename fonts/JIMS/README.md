# JIMS (not openly licensed)

`JIMS.otf` and `JIMSItalic.otf` in this folder are the Telugu font JIMS
(Regular and Italic, by Purushoth Kumar Guthula, version 1.00 of 18 March
2018). They are the two files of the ZIP that https://freetelugufonts.com/
offers as a free download, copied here unchanged on 2026-12-15.

JIMS is **not** open source and is **not** covered by this project's Apache
licence. Its copyright record reads "Copyright (c) 2018, Telugfonts.in,
Hyderabad, INDIA. All rights reserved." and no licence text accompanies it:
not in the font, not in the ZIP, not on the publisher's pages. The publisher
offers it free of charge.

* The two files are kept in this repository, by decision of the repository's
  owner, so that a fresh clone sets the book in the font it was designed with.
  All rights in them remain with their owner. If you hold those rights and
  want the files removed, please open an issue on the repository.
* The application never copies JIMS into an exported package (`Package` in
  the editor): a package holds only fonts that have a licence file beside
  them. The package's README names JIMS as a font to install separately.
* If you pass this project on, you decide for yourself whether to include
  this folder. Without it the application sets body text in Ramabhadra.

To fetch the files from the publisher (to compare, or after removing them):

```bash
cd fonts/JIMS
curl -L -o JIMS.zip "https://freetelugufonts.com/download.php?file=JIMS.zip"
unzip -n JIMS.zip && rm JIMS.zip
sha256sum JIMS.otf JIMSItalic.otf
```

Expected sha256 (files inspected on 2026-12-15):

```
779b6de3efaa74f4d31a2209680a3e9a639d81124f6d419c052c0830ed631401  JIMS.otf
bc0d6bec17a60a9725deaea3712d1c2be39f11bb51761f6e053b5338783e666c  JIMSItalic.otf
```

Font names: family `JIMS`; styles `Regular` (full name `JIMS`, PostScript name
`JIMS`) and `Italic` (full name `JIMS Italic`, PostScript name `JIMS-Italic`).

See `../README.md` for metrics, coverage and the full licence findings.
Publisher pages: https://www.telugufonts.in/ (designer's site, download needs
registration) and https://freetelugufonts.com/ (direct download). To ask the
rights holder about redistribution: https://www.telugufonts.in/contact.php
