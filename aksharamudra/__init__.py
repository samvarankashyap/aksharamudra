"""Akshara Mudra (అక్షరముద్ర): a deterministic Telugu book typesetter.

The package turns a Markdown manuscript into a print-ready PDF and an Adobe
InDesign IDML document from one shared layout description.  Its defining
feature is that it works in *aksharas* (Telugu orthographic syllables):
letter spacing is added only between aksharas and words are only ever
divided between aksharas.

Pipeline, one sub-package per stage::

    Markdown text
      -> document   parse into a semantic Document (title, paragraphs, quotes ...)
      -> text       cut text into aksharas (the tokenizer)
      -> fonts      find fonts, shape text into glyphs with HarfBuzz
      -> layout     break paragraphs into lines, lines into pages
      -> render     write the result as PDF or as IDML

``settings`` holds every user-adjustable value, ``styles`` the resolved form
the engine works with, and ``pipeline`` the :class:`Typesetter` facade that
runs the stages in order.  ``web`` is the Flask application with the live
preview.

Nothing here calls a language model: every decision is rule-based and
repeatable.
"""

__version__ = "0.1.0"
