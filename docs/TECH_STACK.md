# Tech stack

What the application is built on, and why.

## Requirements that decided it

1. Markdown in; PDF **and** InDesign IDML out, from one layout.
2. Letter spacing by akshara, not by code point or glyph.
3. No LLM at run time: deterministic, every decision a setting.
4. Live preview that shows the real PDF.
5. Runs on one computer with no paid software.

## The stack

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.12 | Present on the machine; HarfBuzz and fontTools bindings are first-class. Node.js was not installed, so the Node alternative was not prototyped. |
| Web server | Flask 3 | Small, no build step; the API is a dozen JSON routes. |
| Markdown | markdown-it-py | CommonMark-compliant, reports the source lines of every block (needed to edit a paragraph in place). |
| Shaping | HarfBuzz (uharfbuzz) | The reference shaper for Indic scripts; gives glyphs with cluster numbers, which map back to aksharas. |
| Fonts | fontTools | Reads metrics, subsets fonts for embedding. |
| Layout | Own engine | See below. |
| PDF | Own writer | See below. |
| IDML | Own writer | IDML is zipped XML; no library writes it for Telugu with the control needed. |
| Browser | Plain JavaScript modules + pdf.js 4.10 (vendored) | No build tooling; pdf.js draws the same PDF bytes that are exported. |
| Tests | pytest, pikepdf (qpdf), poppler's pdftotext | Syntax and text-extraction checks on real output. |

## Why an own layout engine

HTML-to-PDF tools (a browser, WeasyPrint) and Typst can set Telugu, but none
exposes what this project needs:

* **Akshara-level spacing.** CSS `letter-spacing` and its equivalents add space
  per glyph or per code point, which tears conjuncts apart. Here the text is
  cut into aksharas first and space goes only between them.
* **One layout, two outputs.** The IDML must describe the same paragraphs,
  styles, frames and (optionally) line breaks as the PDF. That needs the layout
  as data, not as a finished PDF.
* **Rules a publisher asks for**, such as keeping a sentence's first word off
  the end of a line, are a few lines in an own line breaker and impossible to
  add to someone else's.
* **A page map** (where every akshara sits) for selecting text in the preview.

The engine is conventional: Knuth–Plass optimal line breaking (with a greedy
alternative), glue with stretch and shrink for word spaces and akshara gaps,
and a paginator with widow, orphan and keep rules.

## Why an own PDF writer

The layout already knows every glyph and its position, so the PDF writer only
has to place them: subset TrueType fonts embedded as CID fonts, glyph ids
written directly, and each word tagged with its Unicode text (`/ActualText`)
so that search and copy give the manuscript's words. The browser-made
reference PDF of the story fails that last point. Output has no timestamps and
is byte-identical for identical input.

## IDML

Written to the layout of files exported by InDesign (DOM version 15.0):
World-Ready composers, Telugu language, paragraph and character styles from
the settings, one threaded text frame per page, master spreads for page
numbers and running heads. Local formatting becomes overrides on character and
paragraph ranges. A structural validator runs on every export.

InDesign was not available to open the result; `README.md` lists what that
leaves unverified.

## Persistence

* **Settings**: one JSON object, the same shape in the browser, on disk and in
  the API.
* **Manuscript**: the `.md` file itself, written atomically (temporary file,
  then rename), with a content hash to detect changes made by other programs.
* **Versions**: plain files beside the manuscript (a JSON index plus one text
  file per distinct state). Git was considered and not used: it would mean
  taking over, or creating, a repository in the user's folder.

## What was not chosen

| Option | Reason |
|---|---|
| Node.js + Paged.js / Puppeteer | Browser layout: no akshara-level spacing, no layout data for IDML. |
| Typst | Good PDF, but no akshara control and no route to IDML. |
| TeX (XeLaTeX / LuaTeX) | Not installed; heavy; IDML would still need a second layout. |
| Scribus scripting | Not installed; its IDML support is import-only. |
| An LLM to "fix" layout | Ruled out by requirement 3. |
