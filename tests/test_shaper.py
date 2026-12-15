"""Tests for the HarfBuzz wrapper (``aksharamudra.fonts.shaper``)."""

from __future__ import annotations

import pytest

from aksharamudra.fonts.shaper import Shaper, contains_notdef, total_advance
from aksharamudra.text.akshara import AksharaTokenizer


def clusters_of(glyphs) -> list[int]:
    """Distinct cluster values in order of first appearance."""
    seen: list[int] = []
    for glyph in glyphs:
        if glyph.cluster not in seen:
            seen.append(glyph.cluster)
    return seen


def test_empty_text_gives_no_glyphs(shaper: Shaper, ramabhadra) -> None:
    assert shaper.shape("", ramabhadra) == ()


def test_conjunct_is_one_cluster(shaper: Shaper, ramabhadra) -> None:
    """స్త్రీ is six characters but one akshara, hence one cluster."""
    glyphs = shaper.shape("స్త్రీ", ramabhadra, script="Telu")
    assert glyphs
    assert clusters_of(glyphs) == [0]
    assert not contains_notdef(glyphs)
    # The conjunct was really formed: far fewer glyphs than characters.
    assert len(glyphs) < len("స్త్రీ")


@pytest.mark.parametrize(
    "word",
    ["స్త్రీత్వం", "కృష్ణా", "ద్రౌపది", "ప్రాణదీపం", "శిఖరాగ్రం", "అశ్వత్థామ", "జ్ఞాపకాలు", "స్వర్గారోహణం"],
)
def test_clusters_coincide_with_aksharas(shaper: Shaper, ramabhadra, word: str) -> None:
    """HarfBuzz cluster starts are exactly the tokenizer's akshara starts."""
    glyphs = shaper.shape(word, ramabhadra, script="Telu")
    akshara_starts = [unit.start for unit in AksharaTokenizer().tokenize(word)]
    assert sorted(clusters_of(glyphs)) == akshara_starts


def test_clusters_are_python_string_indices(shaper: Shaper, ramabhadra) -> None:
    """Cluster values index the Python string even after non-ASCII text."""
    text = "రామ క్షమ"
    glyphs = shaper.shape(text, ramabhadra, script="Telu")
    assert sorted(clusters_of(glyphs)) == [0, 2, 3, 4, 7]
    assert text[3] == " " and text[4:7] == "క్ష"


def test_advances_are_in_font_units(shaper: Shaper, ramabhadra) -> None:
    glyphs = shaper.shape(" ", ramabhadra)
    assert len(glyphs) == 1
    assert glyphs[0].advance == ramabhadra.space_advance
    assert total_advance(shaper.shape("  ", ramabhadra)) == 2 * ramabhadra.space_advance


def test_whole_run_and_separate_aksharas_have_the_same_width(shaper: Shaper, ramabhadra) -> None:
    """Shaping akshara by akshara gives the same advances as shaping the word,
    so a line can be cut between any two aksharas without reshaping."""
    word = "స్వర్గారోహణం"
    whole = total_advance(shaper.shape(word, ramabhadra, script="Telu"))
    parts = sum(
        total_advance(shaper.shape(unit.text, ramabhadra, script="Telu"))
        for unit in AksharaTokenizer().tokenize(word)
    )
    assert whole == parts


def test_missing_character_is_reported_as_notdef(shaper: Shaper, ramabhadra, symbols_face) -> None:
    """Ramabhadra has no ✦; the symbols font has."""
    assert contains_notdef(shaper.shape("✦", ramabhadra))
    assert not contains_notdef(shaper.shape("✦", symbols_face))


def test_latin_text_shapes(shaper: Shaper, ramabhadra) -> None:
    glyphs = shaper.shape("Telugu 2026", ramabhadra, script="Latn", language="en")
    assert len(glyphs) == len("Telugu 2026")
    assert [glyph.cluster for glyph in glyphs] == list(range(len("Telugu 2026")))
    assert not contains_notdef(glyphs)


def test_results_are_cached(ramabhadra) -> None:
    shaper = Shaper()
    first = shaper.shape("ధర్మరాజు", ramabhadra, script="Telu")
    second = shaper.shape("ధర్మరాజు", ramabhadra, script="Telu")
    assert first is second
    info = shaper.cache_info()
    assert (info["hits"], info["misses"], info["entries"]) == (1, 1, 1)
    # A different script, language or feature set is a different entry.
    shaper.shape("ధర్మరాజు", ramabhadra, script="Telu", language="sa")
    shaper.shape("ధర్మరాజు", ramabhadra, script="Telu", features=(("akhn", False),))
    assert shaper.cache_info()["entries"] == 3
    shaper.clear_cache()
    assert shaper.cache_info() == {"entries": 0, "capacity": 60_000, "hits": 0, "misses": 0}


def test_cache_is_bounded(ramabhadra) -> None:
    shaper = Shaper(cache_size=3)
    for word in ["క", "ఖ", "గ", "ఘ", "చ"]:
        shaper.shape(word, ramabhadra)
    assert shaper.cache_info()["entries"] == 3


def test_cache_can_be_disabled(ramabhadra) -> None:
    shaper = Shaper(cache_size=0)
    assert shaper.shape("క", ramabhadra) == shaper.shape("క", ramabhadra)
    assert shaper.cache_info()["entries"] == 0


def test_feature_switch_changes_shaping(shaper: Shaper, ramabhadra) -> None:
    """Turning the akhand feature off must stop క్ష from becoming one glyph
    cluster of the usual shape (the result differs from the default)."""
    default = shaper.shape("క్ష", ramabhadra, script="Telu")
    without = shaper.shape("క్ష", ramabhadra, script="Telu", features=(("akhn", False), ("blwf", False)))
    assert [g.gid for g in default] != [g.gid for g in without]


def test_story_shapes_without_missing_glyphs_except_the_star(shaper: Shaper, ramabhadra, story_text: str) -> None:
    """Every akshara of the story has glyphs in Ramabhadra."""
    tokenizer = AksharaTokenizer()
    missing = {
        unit.text
        for unit in tokenizer.tokenize(story_text)
        if unit.kind.is_wordlike and contains_notdef(shaper.shape(unit.text, ramabhadra, script=unit.script))
    }
    assert missing == set()
