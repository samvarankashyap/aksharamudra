"""Tests for the akshara tokenizer (``aksharamudra.text.akshara``).

The expected segmentations are written out by hand: every word below was
checked against how the word is actually written, akshara by akshara.
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from aksharamudra.text.akshara import AksharaTokenizer, TokenizerOptions
from aksharamudra.text.scripts import ZWJ, ZWNJ
from aksharamudra.text.units import UnitKind

STORY = Path(__file__).resolve().parent / "data" / "chivari_adugu.md"


@pytest.fixture(scope="module")
def tokenizer() -> AksharaTokenizer:
    """The tokenizer with default options (vowel-less consonants stay separate)."""
    return AksharaTokenizer()


@pytest.fixture(scope="module")
def attaching() -> AksharaTokenizer:
    """A tokenizer that joins vowel-less consonants to the akshara before them."""
    return AksharaTokenizer(TokenizerOptions(final_virama="attach"))


# ------------------------------------------------------------------ Telugu words

TELUGU_WORDS = [
    # (word, expected aksharas)
    ("చివరి", ["చి", "వ", "రి"]),
    ("అడుగు", ["అ", "డు", "గు"]),
    ("స్త్రీత్వం", ["స్త్రీ", "త్వం"]),
    ("కృష్ణా", ["కృ", "ష్ణా"]),
    ("ద్రౌపది", ["ద్రౌ", "ప", "ది"]),
    ("ప్రాణదీపం", ["ప్రా", "ణ", "దీ", "పం"]),
    ("శిఖరాగ్రం", ["శి", "ఖ", "రా", "గ్రం"]),
    ("స్వర్గారోహణం", ["స్వ", "ర్గా", "రో", "హ", "ణం"]),
    ("అశ్వత్థామ", ["అ", "శ్వ", "త్థా", "మ"]),
    ("జ్ఞాపకాలు", ["జ్ఞా", "ప", "కా", "లు"]),
    ("క్షుద్రమైన", ["క్షు", "ద్ర", "మై", "న"]),
    ("డగ్గుత్తికైంది", ["డ", "గ్గు", "త్తి", "కైం", "ది"]),
    ("నిల్చున్నాడు", ["ని", "ల్చు", "న్నా", "డు"]),
    ("లక్ష్మి", ["ల", "క్ష్మి"]),
    ("దుఃఖం", ["దుః", "ఖం"]),
    ("అంతఃపురం", ["అం", "తః", "పు", "రం"]),
    ("ఐదుగురు", ["ఐ", "దు", "గు", "రు"]),
    ("రాళ్ళబండి", ["రా", "ళ్ళ", "బం", "డి"]),
    ("డాక్టర్", ["డా", "క్ట", "ర్"]),
    ("ఋషి", ["ఋ", "షి"]),
    ("కౄరం", ["కౄ", "రం"]),
]


@pytest.mark.parametrize("word, expected", TELUGU_WORDS)
def test_telugu_words(tokenizer: AksharaTokenizer, word: str, expected: list[str]) -> None:
    """Conjuncts, vowel signs and closing marks stay inside one akshara."""
    assert tokenizer.split(word) == expected


@pytest.mark.parametrize("word, expected", TELUGU_WORDS)
def test_every_unit_of_a_word_is_a_telugu_akshara(
    tokenizer: AksharaTokenizer, word: str, expected: list[str]
) -> None:
    units = tokenizer.tokenize(word)
    assert all(unit.kind is UnitKind.AKSHARA and unit.script == "Telu" for unit in units)
    assert tokenizer.count_aksharas(word) == len(expected)


# -------------------------------------------------------------- vowel-less finals


def test_final_virama_is_separate_by_default(tokenizer: AksharaTokenizer) -> None:
    assert tokenizer.split("రామన్") == ["రా", "మ", "న్"]
    assert tokenizer.split("సర్వేశ్వర్") == ["స", "ర్వే", "శ్వ", "ర్"]


def test_final_virama_can_attach_to_the_previous_akshara(attaching: AksharaTokenizer) -> None:
    assert attaching.split("రామన్") == ["రా", "మన్"]
    assert attaching.split("సర్వేశ్వర్") == ["స", "ర్వే", "శ్వర్"]
    # A vowel-less cluster of several consonants attaches as a whole.
    assert attaching.split("ట్రస్ట్") == ["ట్రస్ట్"]


def test_attach_never_crosses_a_space_or_starts_a_word(attaching: AksharaTokenizer) -> None:
    # Nothing to attach to at the start of the text or after a space.
    assert attaching.split("న్") == ["న్"]
    assert attaching.split("క న్") == ["క", " ", "న్"]
    assert attaching.split("a న్") == ["a", " ", "న్"]


def test_attach_keeps_offsets_consistent(attaching: AksharaTokenizer) -> None:
    text = "రామన్ వచ్చెన్."
    units = attaching.tokenize(text)
    assert "".join(unit.text for unit in units) == text
    for unit in units:
        assert text[unit.start : unit.end] == unit.text


# ----------------------------------------------------------------------- joiners


def test_zwnj_after_virama_ends_the_akshara(tokenizer: AksharaTokenizer) -> None:
    """``C virama ZWNJ C`` asks for a visible virama: two aksharas."""
    assert tokenizer.split("క్" + ZWNJ + "ష") == ["క్" + ZWNJ, "ష"]


def test_zwj_after_virama_keeps_the_akshara_together(tokenizer: AksharaTokenizer) -> None:
    """``C virama ZWJ C`` still joins: one akshara."""
    assert tokenizer.split("క్" + ZWJ + "ష") == ["క్" + ZWJ + "ష"]


def test_trailing_joiner_stays_with_its_akshara(tokenizer: AksharaTokenizer) -> None:
    assert tokenizer.split("క" + ZWNJ + "క") == ["క" + ZWNJ, "క"]
    assert tokenizer.split("న్" + ZWJ) == ["న్" + ZWJ]


# -------------------------------------------------------------------- mixed text


def test_mixed_text_kinds_and_scripts(tokenizer: AksharaTokenizer) -> None:
    units = tokenizer.tokenize("“రా, 12 ౧౨ Ab!”")
    assert [(unit.text, unit.kind, unit.script) for unit in units] == [
        ("“", UnitKind.PUNCT, "Zyyy"),
        ("రా", UnitKind.AKSHARA, "Telu"),
        (",", UnitKind.PUNCT, "Zyyy"),
        (" ", UnitKind.SPACE, "Zyyy"),
        ("1", UnitKind.DIGIT, "Zyyy"),
        ("2", UnitKind.DIGIT, "Zyyy"),
        (" ", UnitKind.SPACE, "Zyyy"),
        ("౧", UnitKind.DIGIT, "Telu"),
        ("౨", UnitKind.DIGIT, "Telu"),
        (" ", UnitKind.SPACE, "Zyyy"),
        ("A", UnitKind.LETTER, "Latn"),
        ("b", UnitKind.LETTER, "Latn"),
        ("!", UnitKind.PUNCT, "Zyyy"),
        ("”", UnitKind.PUNCT, "Zyyy"),
    ]


def test_latin_spacing_applies_to_latin_letters_and_ascii_digits_only(tokenizer: AksharaTokenizer) -> None:
    flags = {unit.text: unit.latin_spaced for unit in tokenizer.tokenize("రా a 7 ౭ , ✦")}
    assert flags == {"రా": False, "a": True, "7": True, "౭": False, ",": False, " ": False, "✦": False}


def test_combining_marks_stay_with_their_base(tokenizer: AksharaTokenizer) -> None:
    assert tokenizer.split("éa") == ["é", "a"]


def test_spaces_tabs_and_line_breaks(tokenizer: AksharaTokenizer) -> None:
    units = tokenizer.tokenize("a b\u00a0c\td\r\ne\nf\u2028g")
    assert [(unit.text, unit.kind) for unit in units] == [
        ("a", UnitKind.LETTER),
        (" ", UnitKind.SPACE),
        ("b", UnitKind.LETTER),
        ("\u00a0", UnitKind.NBSP),
        ("c", UnitKind.LETTER),
        ("\t", UnitKind.TAB),
        ("d", UnitKind.LETTER),
        ("\r\n", UnitKind.LINEBREAK),
        ("e", UnitKind.LETTER),
        ("\n", UnitKind.LINEBREAK),
        ("f", UnitKind.LETTER),
        ("\u2028", UnitKind.LINEBREAK),
        ("g", UnitKind.LETTER),
    ]


def test_danda_is_punctuation_not_an_akshara(tokenizer: AksharaTokenizer) -> None:
    units = tokenizer.tokenize("రామ।")
    assert [unit.kind for unit in units] == [UnitKind.AKSHARA, UnitKind.AKSHARA, UnitKind.PUNCT]


def test_symbols(tokenizer: AksharaTokenizer) -> None:
    units = tokenizer.tokenize("✦ ✦")
    assert [unit.kind for unit in units] == [UnitKind.SYMBOL, UnitKind.SPACE, UnitKind.SYMBOL]


def test_other_indic_scripts(tokenizer: AksharaTokenizer) -> None:
    assert tokenizer.split("क्षत्रिय") == ["क्ष", "त्रि", "य"]  # Devanagari
    assert tokenizer.split("ಕನ್ನಡ") == ["ಕ", "ನ್ನ", "ಡ"]  # Kannada
    assert {unit.script for unit in tokenizer.tokenize("क्ष")} == {"Deva"}
    assert {unit.script for unit in tokenizer.tokenize("ಕ")} == {"Knda"}


def test_a_conjunct_never_joins_two_scripts(tokenizer: AksharaTokenizer) -> None:
    # Telugu KA + Telugu virama + Devanagari KA: the virama cannot join them.
    assert tokenizer.split("క్क") == ["క్", "क"]


# ---------------------------------------------------------------- malformed text


def test_orphan_dependent_signs_become_their_own_units(tokenizer: AksharaTokenizer) -> None:
    assert tokenizer.split("ా") == ["ా"]
    assert tokenizer.split("్క") == ["్", "క"]
    assert tokenizer.split(" ం") == [" ", "ం"]
    assert tokenizer.split("ాం") == ["ాం"]  # orphan sign keeps the marks that follow it


def test_repeated_signs_stay_in_one_unit(tokenizer: AksharaTokenizer) -> None:
    assert tokenizer.split("కాాా") == ["కాాా"]
    assert tokenizer.split("క్్క") == ["క్్", "క"]


def test_empty_string(tokenizer: AksharaTokenizer) -> None:
    assert tokenizer.tokenize("") == []
    assert tokenizer.count_aksharas("") == 0


# -------------------------------------------------------------------- invariants


def _assert_tiles(tokenizer: AksharaTokenizer, text: str) -> None:
    """Units must cover ``text`` exactly, in order, with no empty unit."""
    units = tokenizer.tokenize(text)
    position = 0
    for unit in units:
        assert unit.start == position
        assert unit.end > unit.start
        assert unit.text == text[unit.start : unit.end]
        position = unit.end
    assert position == len(text)


@pytest.mark.parametrize("final_virama", ["separate", "attach"])
def test_units_tile_the_story(final_virama: str) -> None:
    text = STORY.read_text(encoding="utf-8")
    _assert_tiles(AksharaTokenizer(TokenizerOptions(final_virama=final_virama)), text)


@pytest.mark.parametrize("seed", range(40))
def test_units_tile_random_text(seed: int) -> None:
    """Any string at all, however malformed, is tiled exactly."""
    rng = random.Random(seed)
    alphabet = (
        [chr(cp) for cp in range(0x0C00, 0x0C80)]
        + [chr(cp) for cp in range(0x0900, 0x0980)]
        + [chr(cp) for cp in range(0x0C80, 0x0D00)]
        + list("abcXYZ019 .,;!?-\t\n\r\u00a0\u2028\u200c\u200d́✦“”")
    )
    text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 120)))
    for final_virama in ("separate", "attach"):
        _assert_tiles(AksharaTokenizer(TokenizerOptions(final_virama=final_virama)), text)


def test_story_statistics(tokenizer: AksharaTokenizer) -> None:
    """A regression guard on the guinea-pig text."""
    text = STORY.read_text(encoding="utf-8")
    units = tokenizer.tokenize(text)
    aksharas = [unit for unit in units if unit.kind is UnitKind.AKSHARA]
    assert len(aksharas) == tokenizer.count_aksharas(text) == 2950
    # No akshara of the story contains a space or a line break.
    assert not any(ch.isspace() for unit in aksharas for ch in unit.text)
    # Every akshara starts with a base letter (the story is well-formed Telugu).
    from aksharamudra.text.scripts import TELUGU, CharClass

    bases = {CharClass.CONSONANT, CharClass.VOWEL, CharClass.OTHER_LETTER, CharClass.DEAD_CONSONANT}
    assert all(TELUGU.classify(ord(unit.text[0])) in bases for unit in aksharas)
