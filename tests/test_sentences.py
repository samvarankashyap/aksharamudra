"""Tests of the sentence-start rule: a line never ends with the lone first
word of a new sentence.

The three ``EXAMPLES`` are the cases the rule was written for, taken from
the guinea-pig story: in each, the last word used to be stranded at the end
of a line.
"""

from __future__ import annotations

import pytest

from aksharamudra.document.model import FORCED_LINE_BREAK
from aksharamudra.pipeline import Typesetter, TypesetJob
from aksharamudra.presets import CUSTOM_PRESET_ID, default_catalog
from aksharamudra.settings import Settings
from aksharamudra.text.sentences import SentenceScanner

#: ``(text up to and including the stranded word, the stranded word)``.
EXAMPLES = [
    ("“గతం అంతా ఒక్కసారి నా మీద దాడి చేస్తోంది స్వామి... కళ్ళు తిరుగుతున్నాయి...” అంటూ", "అంటూ"),
    ("“నేనెవర్ని?” ప్రశ్నించింది ద్రౌపది. చిద్విలాసంగా నవ్వినట్టున్నాడు కృష్ణుడు. “నవ్వకు", "“నవ్వకు"),
    ("“నిజానికి ఆ రాత్రే యుద్ధం జరగాల్సింది. అప్పుడే అందరినీ నరికి పారేయాల్సింది. నీ", "నీ"),
]


@pytest.fixture(scope="module")
def typesetter() -> Typesetter:
    """One typesetter for the module (it loads the fonts once)."""
    return Typesetter()


@pytest.fixture(scope="module")
def scanner() -> SentenceScanner:
    """The scanner under test."""
    return SentenceScanner()


def stranded_openers(job: TypesetJob) -> list[str]:
    """Return every sentence opener that ends a line of ``job``'s layout."""
    scanner = SentenceScanner()
    found: list[str] = []
    for composed in job.layout.blocks:
        text = composed.block.text
        openers = {opener.end: opener for opener in scanner.openers(text)}
        for line in composed.lines:
            words = [placed.atom for placed in line.atoms if not placed.atom.synthetic and placed.atom.text.strip()]
            if line.is_last or not words:
                continue
            opener = openers.get(words[-1].end)
            # An opener that also starts the line is not stranded: the
            # measure is simply too narrow for two words.
            if opener is not None and opener.start > line.start:
                found.append(text[opener.start:opener.end])
    return found


# ------------------------------------------------------------------- scanner


@pytest.mark.parametrize("word", ["అన్నాడు.", "ఏమిటి?", "ఆగు!", "తిరుగుతున్నాయి...”", "వెళ్ళాడు…", "శ్లోకం।", "ముగిసింది॥", "(నిజం.)"])
def test_words_that_end_a_sentence(scanner: SentenceScanner, word: str) -> None:
    assert scanner.ends_sentence(word)


@pytest.mark.parametrize("word", ["అన్నాడు", "ద్రౌపది,", "“నవ్వకు", "”", "", "అతడు;"])
def test_words_that_do_not_end_a_sentence(scanner: SentenceScanner, word: str) -> None:
    assert not scanner.ends_sentence(word)


@pytest.mark.parametrize(("text", "word"), EXAMPLES)
def test_the_reported_examples_are_recognised(scanner: SentenceScanner, text: str, word: str) -> None:
    """In each example the last word opens a sentence, once more text follows it."""
    paragraph = text + " తరువాత మాట."
    openers = [paragraph[opener.start:opener.end] for opener in scanner.openers(paragraph)]
    assert word in openers
    last = scanner.openers(paragraph)[-1]
    assert paragraph[last.start:last.end] == word
    assert paragraph[last.start:last.next_end] == word + " తరువాత"


def test_opener_ranges_and_protected_spaces(scanner: SentenceScanner) -> None:
    text = "రాముడు వచ్చాడు. సీత నవ్వింది."
    (opener,) = scanner.openers(text)
    assert text[opener.start:opener.end] == "సీత"
    assert text[opener.start:opener.next_end] == "సీత నవ్వింది."
    assert scanner.protected_spaces(text) == frozenset({opener.end})
    assert text[opener.end] == " "


def test_first_word_of_the_paragraph_is_not_an_opener(scanner: SentenceScanner) -> None:
    assert scanner.openers("రాముడు వచ్చాడు") == []


def test_last_word_of_the_paragraph_needs_no_protection(scanner: SentenceScanner) -> None:
    assert scanner.openers("రాముడు వచ్చాడు. సరే") == []


def test_one_word_sentence_is_not_an_opener(scanner: SentenceScanner) -> None:
    """"అవును." is a whole sentence: there is nothing to keep it with."""
    text = "వచ్చాడా? అవును. అతడు వచ్చాడు."
    assert [text[o.start:o.end] for o in scanner.openers(text)] == ["అతడు"]


def test_forced_line_breaks_are_respected(scanner: SentenceScanner) -> None:
    """A line break written in the manuscript wins over the rule."""
    before = f"వచ్చాడు.{FORCED_LINE_BREAK}సీత నవ్వింది కదా."
    after = f"వచ్చాడు. సీత{FORCED_LINE_BREAK}నవ్వింది కదా."
    assert scanner.openers(before) == []
    assert scanner.openers(after) == []


def test_empty_and_blank_text(scanner: SentenceScanner) -> None:
    assert scanner.openers("") == []
    assert scanner.openers("   ") == []
    assert scanner.protected_spaces("") == frozenset()


# -------------------------------------------------------------------- layout


@pytest.mark.parametrize("algorithm", ["optimal", "greedy"])
@pytest.mark.parametrize("preset", [preset.id for preset in default_catalog()])
def test_story_has_no_stranded_opener(typesetter: Typesetter, story_text: str, preset: str, algorithm: str) -> None:
    """At every publication size, with both line breakers."""
    settings = Settings()
    settings.apply_page_preset(typesetter.catalog.get(preset), margins=True, type_size=True)
    settings.line_breaking.algorithm = algorithm
    job = typesetter.typeset(story_text, settings)
    assert stranded_openers(job) == []
    assert job.layout.stats.overfull_lines == 0


def test_the_rule_can_be_switched_off(typesetter: Typesetter, story_text: str) -> None:
    """Without the rule the story does strand openers, which is why it exists."""
    settings = Settings()
    settings.line_breaking.keep_sentence_start = False
    job = typesetter.typeset(story_text, settings)
    assert stranded_openers(job)


@pytest.mark.parametrize("algorithm", ["optimal", "greedy"])
@pytest.mark.parametrize(("text", "word"), EXAMPLES)
def test_examples_at_many_widths(typesetter: Typesetter, text: str, word: str, algorithm: str) -> None:
    """Whatever the measure, the example's opener never ends a line."""
    markdown = text + " మరికొన్ని మాటలు ఇక్కడ వస్తాయి, వాక్యం ఇంకా కొనసాగుతుంది.\n"
    settings = Settings()
    settings.line_breaking.algorithm = algorithm
    settings.page.preset = CUSTOM_PRESET_ID
    line_counts = set()
    for width in range(230, 520, 9):
        settings.page.width = float(width)
        job = typesetter.typeset(markdown, settings)
        line_counts.add(job.layout.stats.lines)
        assert stranded_openers(job) == [], f"stranded at page width {width} pt"
    assert len(line_counts) > 1, "the widths tried must give different line breaks"


def test_locked_idml_marks_openers_no_break(typesetter: Typesetter) -> None:
    """InDesign gets the same rule: the opener and the next word are NoBreak."""
    import io
    import zipfile

    markdown = "రాముడు అడవికి వెళ్ళాడు. సీత కూడా అతనితో పాటు వెళ్ళింది.\n"
    data = typesetter.render_idml(markdown, Settings())
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        stories = [archive.read(name).decode("utf-8") for name in archive.namelist() if name.startswith("Stories/")]
    marked = [story for story in stories if 'NoBreak="true"' in story]
    assert len(marked) == 1
    assert "సీత కూడా" in marked[0]
