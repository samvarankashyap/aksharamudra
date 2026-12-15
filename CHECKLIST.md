# Akshara Mudra: implementation checklist

Goal: Markdown manuscript in, print-ready PDF and editable InDesign IDML out,
for standard Telugu publication sizes, with a live preview and every
typographic decision exposed as a setting. No LLM at run time.

Guinea pig: `chivari_adugu.md`.

Legend: `[x]` done and tested · `[~]` done, with a stated limit · `[ ]` not done

## 0. Feasibility and tech stack

- [x] Survey the machine (Python 3.12, no Node.js, no TeX, poppler tools, Chrome)
- [x] Inspect the existing `chivari_adugu.pdf` (browser-made, 5 × 7.5 in; text extraction splits words)
- [x] Decide the stack: Python + Flask, own layout engine on HarfBuzz, own PDF and IDML writers
- [x] `docs/TECH_STACK.md`: the decision and the reasons
- [ ] Node.js alternative was not prototyped (Node is not installed here; the Python stack met every requirement)

## 1. Foundations

- [x] Units and errors (`units.py`, `errors.py`)
- [x] Document model: flat list of blocks with roles and source lines (`document/model.py`)
- [x] Settings: 17 groups, 116 typed fields, schema for the UI, validation (`settings.py`)
- [x] Publication sizes: 22 presets — Indian Crown/Demy/Royal fractions, ISO, UK and US trade (`data/page_sizes.json`)
- [~] Indian sizes are trade conventions, not a standard: confirm the trim with the printer
- [x] Fonts folder: Ramabhadra (OFL), JIMS (freeware, no open licence; never put into a package), Noto Sans Symbols 2 (OFL)
- [x] Font registry and font face wrapper (`fonts/registry.py`, `fonts/face.py`)
- [x] Akshara tokenizer: Telugu, Kannada, Devanagari; ZWJ/ZWNJ; word-final pollu option (`text/akshara.py`)
- [x] HarfBuzz shaper with cache (`fonts/shaper.py`)
- [x] Resolved styles and style builder (`styles.py`, `style_builder.py`)
- [x] Line breaking: greedy and optimal (Knuth-Plass), justified and ragged (`layout/linebreak.py`)
- [x] Source hygiene guard: no invisible characters in source, docstrings everywhere (`scripts/check_source.py`)

## 2. Layout engine

- [x] Markdown parser and document analyzer (author line, scene breaks, section openings)
- [x] Itemizer: text to atoms (shaping runs, font fallback for ornaments)
- [x] Paragraph composer: akshara spacing, akshara stretch in justification, word division between aksharas, alignment
- [x] Sentence-start rule: a line never ends with the lone first word of a new sentence (`text/sentences.py`)
- [x] Paginator: widows, orphans, keep-with-next, title sink, thematic rules
- [x] Page furniture: page numbers (Latin or Telugu numerals), running heads
- [x] Layout engine that connects the stages (`layout/engine.py`)

## 3. Output

- [x] PDF renderer: embedded subset fonts, exact glyph positions, searchable text (ActualText)
- [~] PDF embeds TrueType-outline fonts only; fonts with CFF outlines are rejected with a message
- [x] IDML exporter, "reflow" mode: paragraph styles, threaded frames, master spread, World-Ready composer
- [x] IDML exporter, "locked" mode: the preview's line breaks as forced line breaks
- [x] IDML structural validator (runs on every export)
- [ ] IDML opened in a real InDesign — not possible on this machine; see "Not verified" in `README.md`
- [x] Hand-off package: PDF + IDML + manuscript + settings + redistributable fonts (`packaging.py`)

## 4. Application

- [x] Flask API: bootstrap, preview, exports, presets, akshara inspector, font rescan
- [x] Web UI: settings panel generated from the schema, live PDF preview (pdf.js), Markdown editor, exports
- [x] Formatting by selection: click / drag in the preview, "Selection" tab, local changes stored in the settings
- [x] Undo / redo: buttons, Ctrl+Z, Ctrl+Y (Ctrl+Shift+Z) for every change to manuscript and settings
- [x] Inline paragraph editing in the preview (double-click), written back to the right lines of the `.md`
- [x] Autosave into the manuscript file, with conflict detection when another program changed it
- [x] Version history beside the file: automatic and named versions, compare, go back (`workspace/`)
- [x] Settings stored as what differs from the defaults, so a changed default reaches old manuscripts (`settings_record.py`)
- [x] Command line: `python -m aksharamudra render book.md --size demy-1-8 --pdf --idml`
- [x] The story rendered at every publication size (22 PDFs + 22 IDMLs; `render --size all -o output/all_sizes`, the folder is not kept in git)

## 5. Quality

- [x] 770 automated tests (`pytest`), about 16 seconds
- [x] End-to-end tests on `chivari_adugu.md` at every page size, both line breakers
- [x] Text-extraction check: `pdftotext` output equals the manuscript's words
- [x] PDF syntax check with qpdf (pikepdf) at every size
- [x] Visual proofing of rendered pages at several sizes (conjuncts, spacing, page furniture)
- [~] Browser checks ran in headless Chrome through address-bar hooks; real mouse dragging and
      real key presses (Ctrl+Z, typing with an input method) were not machine-tested
- [~] Bug exploration run (three independent reviews plus end-to-end checks): fixed so far —
      formatting lost when a paragraph is split, saved settings freezing old defaults,
      bars wrapping untidily in narrow windows; the other findings are open

## 6. Documentation

- [x] `README.md`: how to run, how to use the editor, how the pipeline works, limits
- [x] `docs/TECH_STACK.md`
- [x] Font licences: `fonts/README.md`
- [x] Project licence: Apache 2.0 (`LICENSE`, `NOTICE`)
- [x] Inline documentation: module, class and function docstrings (enforced by a test)
