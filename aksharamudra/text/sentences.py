"""Finding the first word of each sentence inside a paragraph.

A rule of good book typesetting, in Telugu as elsewhere: a line should not
end with the lone first word of a new sentence.

    … నరికి పారేయాల్సింది. నీ        ← bad: "నీ" is stranded at the line end
    వాళ్ళ కోసం …

    … నరికి పారేయాల్సింది.           ← good: the new sentence starts the line
    నీ వాళ్ళ కోసం …

The typesetter obeys the rule by keeping a sentence's first word together
with its second word: the space between them is not a place where a line
may end.  The line then ends either before the new sentence or at least
two words into it.

:class:`SentenceScanner` finds those words.  It works on plain text and
knows nothing about fonts or layout, so the line breaker and the IDML
exporter can both use it and always agree.

What counts as the end of a sentence
    A word that ends in ``.``, ``!``, ``?``, an ellipsis or a danda — with
    any closing quotation marks or brackets after it, as in ``అన్నాడు.”``.
    Abbreviations ("డా.") are also taken for sentence ends; the only effect
    is that the two words after them stay on one line, which does no harm.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..document.model import FORCED_LINE_BREAK

#: Characters that end a sentence.
TERMINATORS = frozenset(".!?" + "\N{HORIZONTAL ELLIPSIS}" + "\N{DEVANAGARI DANDA}" + "\N{DEVANAGARI DOUBLE DANDA}")
#: Characters that may follow the terminator and still belong to the sentence.
CLOSERS = frozenset(
    "\"')]}"
    + "\N{RIGHT DOUBLE QUOTATION MARK}"
    + "\N{RIGHT SINGLE QUOTATION MARK}"
    + "\N{RIGHT-POINTING DOUBLE ANGLE QUOTATION MARK}"
    + "\N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK}"
)
#: Characters that separate words.  The forced line break is one of them.
_SEPARATORS = frozenset(" \t\n" + chr(0x00A0) + FORCED_LINE_BREAK)


@dataclass(frozen=True)
class SentenceOpener:
    """The first word of a sentence that begins inside a paragraph."""

    #: Character range of the word itself.
    start: int
    end: int
    #: End of the word after it.  ``text[start:next_end]`` is what must stay
    #: on one line.
    next_end: int


class SentenceScanner:
    """Finds sentence-opening words."""

    def openers(self, text: str) -> list[SentenceOpener]:
        """Return the first word of every sentence that starts mid-paragraph.

        A word is left out if nothing needs protecting: when it is the last
        word of the paragraph, when it is a whole sentence by itself
        ("అవును."), or when the manuscript forces a line break right before
        or after it.
        """
        words = self._words(text)
        found: list[SentenceOpener] = []
        for index in range(1, len(words) - 1):
            before, word, after = words[index - 1], words[index], words[index + 1]
            if not self.ends_sentence(text[before[0]:before[1]]):
                continue
            if self.ends_sentence(text[word[0]:word[1]]):
                continue
            if FORCED_LINE_BREAK in text[before[1]:word[0]] or FORCED_LINE_BREAK in text[word[1]:after[0]]:
                continue
            found.append(SentenceOpener(word[0], word[1], after[1]))
        return found

    def protected_spaces(self, text: str) -> frozenset[int]:
        """Return the positions of the spaces a line may not end at.

        Each position is that of the first space after a sentence opener.
        """
        return frozenset(opener.end for opener in self.openers(text))

    @staticmethod
    def ends_sentence(word: str) -> bool:
        """True if ``word`` ends a sentence (ignoring closing quotes and brackets)."""
        end = len(word)
        while end > 0 and word[end - 1] in CLOSERS:
            end -= 1
        return end > 0 and word[end - 1] in TERMINATORS

    @staticmethod
    def _words(text: str) -> list[tuple[int, int]]:
        """Return the ``(start, end)`` ranges of the words of ``text``."""
        words: list[tuple[int, int]] = []
        start: int | None = None
        for index, char in enumerate(text):
            if char in _SEPARATORS:
                if start is not None:
                    words.append((start, index))
                    start = None
            elif start is None:
                start = index
        if start is not None:
            words.append((start, len(text)))
        return words
