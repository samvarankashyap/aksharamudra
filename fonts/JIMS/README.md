# JIMS (not openly licensed: local use only)

`JIMS.otf` and `JIMSItalic.otf` in this folder are the Telugu font JIMS
(Regular and Italic, by Purushoth Kumar Guthula, version 1.00 of 18 March
2018). They are the two files of the ZIP that https://freetelugufonts.com/
offers as a free download, copied here on 2026-12-15 for use on this machine.

JIMS has no open licence. Its copyright record reads "Copyright (c) 2018,
Telugfonts.in, Hyderabad, INDIA. All rights reserved." and no licence text
accompanies it: not in the font, not in the ZIP, not on the publisher's pages.
The publisher offers it free of charge, so using it is free. Nothing grants the
right to pass the font files on. Therefore:

* Do not publish these two files: not in a public repository, not inside an
  application package or container image, not in an archive of the project
  that goes to someone else.
* `.gitignore` in this folder keeps them out of version control. For the same
  reason a fresh checkout of the project will not contain them.

To fetch the files again from the publisher:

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
registration) and https://freetelugufonts.com/ (direct download). To ask for a
redistribution permission: https://www.telugufonts.in/contact.php
