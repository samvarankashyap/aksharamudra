# pdf.js (vendored)

The live preview draws the PDF with Mozilla's pdf.js, so the preview looks
the same in every browser and the page never depends on a network connection.

- Package: `pdfjs-dist` 4.10.38 (files `build/pdf.min.mjs`, `build/pdf.worker.min.mjs`)
- Licence: Apache License 2.0 (see `LICENSE`)
- Source: https://github.com/mozilla/pdf.js
- The same files were fetched from two CDNs (jsDelivr and unpkg) and compared; SHA-256:
  - `pdf.min.mjs` `27fc2a057a00f92a4334ad06e17dbd7259912954e9fb7f76400bcca5fd190a9c`
  - `pdf.worker.min.mjs` `1baa1844c89c80a5b2797c916e75ab29254be46d8e9cb53cb6364d7aad84be36`

To upgrade, replace the two `.mjs` files with the ones from a newer
`pdfjs-dist` release and update this note.
