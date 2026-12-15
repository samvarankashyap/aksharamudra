# Akshara Mudra

Typeset a Telugu manuscript written in Markdown into a print-ready **PDF** and
an editable **InDesign IDML** file, for standard publication sizes, with a
live preview in the browser.

Every typographic decision is a setting. Nothing is decided by an AI model at
run time: the same manuscript and settings always give the same bytes.

The project grew around one story, `chivari_adugu.md`, which is used as the
test manuscript throughout.

## Quick start

Needs Python 3.12 or newer. Nothing else is installed system-wide: no
InDesign, no LaTeX, no Node.js.

```bash
git clone git@github.com:samvarankashyap/aksharamudra.git
cd aksharamudra
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt        # to run
.venv/bin/pip install -r requirements-dev.txt    # to run the tests as well

.venv/bin/python run.py --port 5050        # then open http://127.0.0.1:5050/
```


`run.py` opens `chivari_adugu.md`. To work on another book:

```bash
.venv/bin/python run.py --manuscript path/to/book.md
.venv/bin/python run.py --manuscript path/to/book.md --read-only   # never write to the file
```

**The application edits the file it is started on.** Changes made in the
browser are written into the `.md` as you make them. Before the first write the
file is stored, as it was, as version 1 of its history (see
[Version history](#version-history)), so the text you started from can always
be brought back.

Without the browser:

```bash
.venv/bin/python -m aksharamudra render chivari_adugu.md --size demy-1-8 --pdf --idml
.venv/bin/python -m aksharamudra render chivari_adugu.md --size all --preset-type -o output/all_sizes
.venv/bin/python -m aksharamudra sizes       # the page-size presets
.venv/bin/python -m aksharamudra settings    # every setting with its default
.venv/bin/python -m aksharamudra fonts       # the fonts found in fonts/
.venv/bin/python -m aksharamudra aksharas "స్వర్గారోహణం"
```

`--set group.field=value` overrides one setting; `--settings file.json` loads
settings saved from the browser.

## Using the editor

The window has the preview on the right and five tabs on the left.

| Tab | What it is for |
|---|---|
| **Book** | Settings for the whole book: page size and margins, fonts, sizes, line spacing, akshara and word spacing, line breaking, page numbers, running heads, PDF and IDML options. A red dot marks a changed setting; click it to reset. |
| **Selection** | Formatting for the selected text or paragraphs only. |
| **Manuscript** | The Markdown source. The preview follows as you type. |
| **Aksharas** | Shows how any text is cut into aksharas. |
| **History** | Saved versions of the manuscript: compare, go back. |

### In the preview

| Action | Result |
|---|---|
| Click in a paragraph | Selects that paragraph (for paragraph formatting) |
| Drag | Selects a stretch of text, akshara by akshara |
| Shift + click | Extends the selection |
| Double-click a paragraph, or Enter / F2 | Opens that paragraph for editing in place |
| Esc | Clears the selection, or cancels an edit |

**Formatting a selection.** With something selected, the Selection tab offers
two scopes. *Selected text*: font, size, akshara spacing, bold, italic, ink.
*Paragraph*: alignment, font, size, line spacing, akshara spacing, indents,
space before and after, start on a new page, keep with next. A red dot marks a
value set locally; clicking it returns to the book's setting. The local
changes are listed under the form and can be removed one by one.

**Editing a paragraph in place.** Double-click a paragraph: a text box opens
over it with that paragraph's Markdown. It is an ordinary text box, so any
input method works in it, including browser extensions such as Google Input
Tools. Ctrl+Enter or *Save* keeps the edit; Esc cancels. **Enter makes a line
break** at that place on the page; a blank line splits the paragraph in two;
emptying the box deletes it. The edit is written to the
same lines of the `.md` file, the preview is re-typeset, and local formatting
on that paragraph follows its text.

**Undo and redo.** The ↶ ↷ buttons, Ctrl+Z, and Ctrl+Y (or Ctrl+Shift+Z) undo
and redo every kind of change: settings, local formatting, edits, restored
versions. While the cursor is in a text box, Ctrl+Z undoes typing in that box,
as in any browser. Undo history lasts until the tab is closed; the version
history is the lasting record.

### Version history

Kept beside the manuscript, in plain files:

```
book.md
.aksharamudra/book.md/settings.json     settings last used with this manuscript
.aksharamudra/book.md/versions.json     the list of versions
.aksharamudra/book.md/objects/          their texts
```

Each version is a full copy of the manuscript, with its settings (which hold
the local formatting). Settings are stored as *what differs from the
defaults*, so a setting you never touched follows the default of the release
you are running, also for a manuscript saved long ago.

* The application saves automatically. One automatic version absorbs the
  saves of about ten minutes, then the next begins; the newest 200 are kept.
* **Save version** keeps the present state for good, with an optional note.
  Adding a note to an automatic version keeps that one for good too.
* **Compare** shows, line by line, how a version differs from the text now.
* **Go back to this** restores a version. The present state is saved as a
  version first, so going back can be undone.
* If another program changes the file while it is open here, the next save is
  refused and a bar asks which text to keep. The other one stays in the history.

To keep the history out of a git repository, add `.aksharamudra/` to
`.gitignore`; to put it under git, commit the folder.

### Exports

*PDF*, *IDML* and *Package* (a zip with PDF, IDML, manuscript, settings and the
redistributable fonts) in the top bar. All three are made from what the preview
shows: the manuscript as edited, the book settings and the local formatting.

## Typographic rules built in

* **Akshara spacing.** Letter spacing is added only between whole aksharas
  (a consonant cluster with its vowel sign and modifiers), never inside one.
  Latin letters and digits have their own spacing setting.
* **Akshara stretch.** Justification may open the gaps between aksharas a
  little (default 2 % of the type size) before word spaces grow large.
* **Sentence-start rule.** A line never ends with the lone first word of a new
  sentence; that word moves to the next line. Setting: *Line breaking → Keep a
  sentence's first word off the line end* (on by default).
* **Word division** between aksharas is available (with or without a hyphen)
  and off by default.
* Widows and orphans, headings kept with their text, a sunk title, scene-break
  ornaments.

## Publication sizes

22 presets in `aksharamudra/data/page_sizes.json`: Indian trade sizes (Demy,
Crown and Royal 1/8, 1/4 and 1/16), ISO A4–A6 and B5–B6, UK A and B format,
Demy and Royal, and US trade sizes. Each carries margins and a type size that
suit it; *Custom* takes any width and height.

The Indian sizes are trade conventions and presses differ by a few
millimetres. Confirm the trim size with your printer before final output.

To render the story at every preset, PDF and IDML:

```bash
.venv/bin/python -m aksharamudra render chivari_adugu.md --size all --preset-type -o output/all_sizes
```

`output/` is not kept in the repository: the files are made from the sources.

## Fonts

Put font files in `fonts/`, one folder per family, and restart the application.

| Family | Licence | In an exported package | Used for |
|---|---|---|---|
| **Ramabhadra** | SIL OFL 1.1 | yes | headings; body text when JIMS is absent |
| **Noto Sans Symbols 2** | SIL OFL 1.1 | yes | ornaments such as ✦ |
| **JIMS** Regular and Italic | freeware, all rights reserved | **no** | body text (the default) |

JIMS is not open source: it is free to use, but no licence comes with it, and
it is not covered by this project's Apache licence. Its files are in the
repository so that a clone sets the book as designed; they are never put into
an exported package. [`fonts/JIMS/README.md`](fonts/JIMS/README.md) has the
details. Without the JIMS files the application sets body text in Ramabhadra.
Any openly licensed Telugu font (Mandali, NTR, Noto Serif Telugu, …) can be
dropped into `fonts/` and chosen in the Book tab; the first one found of JIMS,
Mandali, NTR, Noto Serif Telugu, Noto Sans Telugu is the default text font.
[`fonts/README.md`](fonts/README.md) has the sources, checksums and licence
notes of everything in the folder.

The PDF writer embeds fonts with TrueType outlines. A font with PostScript
(CFF) outlines is refused with a message.

## How it works

```
Markdown ─► parser ─► analyzer ─► local changes ─► akshara tokenizer ─► HarfBuzz
            (blocks)  (roles)     (per selection)   (break and spacing    (glyphs)
                                                     units)
        ─► line breaker ─► paginator ─► page furniture ─► PDF writer
           (Knuth–Plass    (widows,     (folios,          IDML writer
            or greedy)      keeps)       running heads)
```

| Package | Contents |
|---|---|
| `aksharamudra/document/` | Markdown parser, document model, analyzer, local changes, paragraph editing |
| `aksharamudra/text/` | Akshara tokenizer, script detection, sentence scanner |
| `aksharamudra/fonts/` | Font registry, font faces, HarfBuzz shaper |
| `aksharamudra/layout/` | Itemizer, composer, line breaker, paginator, furniture, selection maps |
| `aksharamudra/render/pdf/` | PDF writer (font subsetting, text that can be searched and copied) |
| `aksharamudra/render/idml/` | IDML writer and validator |
| `aksharamudra/workspace/` | The manuscript file on disk and its version history |
| `aksharamudra/web/` | Flask application and the browser interface (plain JavaScript modules, pdf.js) |
| `aksharamudra/settings.py` | Every setting, with its label, limits and help text; the interface is generated from it |

`docs/TECH_STACK.md` explains why the stack is what it is.

## Tests

```bash
.venv/bin/python -m pytest -q          # 770 tests, about 16 seconds
.venv/bin/python scripts/check_source.py
```

The tests use their own frozen copy of the story, `tests/data/chivari_adugu.md`,
because the copy in the project root is a working file that the application
edits. Four tests expect JIMS to be the text font and are skipped (with a
reason) where the JIMS files have been removed.

`scripts/check_source.py` enforces one rule of this code base: invisible
characters (zero-width joiners, no-break spaces, line separators) are written
in source only as escapes, never literally. `--fix` rewrites any it finds.

## Repository layout

```
aksharamudra/            the application (see "How it works")
fonts/                   font files, one folder per family, with licence notes
tests/                   the test suite; tests/data/ holds its frozen manuscript
scripts/check_source.py  the invisible-character check
docs/TECH_STACK.md       why the stack is what it is
CHECKLIST.md             what was asked for, and the state of each item
LICENSE, NOTICE          Apache License 2.0, and what it does not cover
chivari_adugu.md         the story the project was built around
chivari_adugu.pdf        the browser-made PDF the work started from, for comparison
run.py                   starts the web application on the story
```

Not in the repository: `.venv/`, `output/` (rendered books) and
`.aksharamudra/` (editing history kept beside a manuscript).

## Not verified

* **The IDML has not been opened in InDesign.** No InDesign is available on the
  machine this was built on. The files pass a structural validator and follow
  the layout of IDML files exported by InDesign, but three things can only be
  settled by opening one: that it opens without warnings, that InDesign applies
  tracking per akshara cluster the way the preview does, and that the *locked*
  line-break mode justifies as intended. Expect line breaks in *reflow* mode to
  differ from the preview, since InDesign composes the text itself.
* **Mouse and keyboard in the browser** were checked in headless Chrome through
  address-bar hooks that call the same code paths. Real dragging, real
  Ctrl+Z / Ctrl+Y presses and typing through an input-method extension were not
  machine-tested.
* **The file-conflict bar** was tested at the server (the save is refused and
  the other text is kept); its two buttons were not exercised in a browser.

## Known limits

* Fonts with CFF outlines cannot be embedded in the PDF.
* A local font or size change does not change the paragraph's line spacing;
  set the paragraph's line spacing as well if lines collide.
* Paragraphs written as HTML in the manuscript (for example
  `<div align="center">…</div>`), code blocks and table rows cannot be edited
  in place; edit them in the Manuscript tab.
* In the Manuscript tab the text is plain Markdown: a single new line inside a
  paragraph is only a space. Write a line break there as a backslash at the
  end of the line (the in-place editor does this for you).
* Local formatting follows its text through an in-place edit: to a new
  position, and across a split into the paragraph that now holds it. It is
  dropped when more than half of the formatted text was retyped. Edits made in
  the Manuscript tab are not tracked this way: there a paragraph is found
  again by its first 32 characters.
* Tables are set as plain paragraphs; images and footnotes are not supported.
* *Open .md…* in the browser loads a copy that the browser holds. Only the file
  named with `--manuscript` is saved to disk and versioned.
* The server is Flask's development server, meant for one person on their own
  computer.

## Licences

* The project's own code and documents: **Apache License 2.0** (see
  [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE)).

Not covered by that licence, each under its own terms:

* `chivari_adugu.md` (and its copies `chivari_adugu.pdf` and
  `tests/data/chivari_adugu.md`) is a short story that belongs to its author.
  It is here as the manuscript the software is tested on.
* Ramabhadra and Noto Sans Symbols 2: SIL Open Font License 1.1 (the licence
  text is next to each font).
* JIMS: freeware, all rights reserved by its publisher; see
  [`fonts/JIMS/README.md`](fonts/JIMS/README.md).
* pdf.js, in `aksharamudra/web/static/vendor/pdfjs/`: Apache License 2.0 (the
  licence text is in that folder).
