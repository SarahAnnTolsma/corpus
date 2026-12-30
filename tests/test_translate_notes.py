"""The model's working notes in a translation: found, and dropped without losing text."""
import pytest

from corpus.translate import drop_working_notes, is_working_note, working_notes

SRC = ("berge des Landes hinweg nach Osten verfolgt. Die Schichten liegen flach und enthalten viele Knochen.\n\n"
       "Die zweite Lage ist mergelig und arm an Resten.")
GOOD = ("mountains of the country and followed eastward. The beds lie flat and contain many bones.\n\n"
        "The second layer is marly and poor in remains.")


@pytest.mark.parametrize("note", [
    "berge des Landes hinweg nach Osten verfolgt. → need to translate to English.",
    'berge des Landes hinweg → "mountains of the country". Begin translating.',
    "berge des Landes hinweg nach Osten verfolgt.\n\n(Translation:)",
    "berge des Landes hinweg nach Osten verfolgt.\n\n→ Translation:",
    "berge des Landes... → translate.",
    "The text begins mid-sentence, so I'll translate it as is.",
    "berge des Landes hinweg — translate everything.",
    '<invoke name="noop">\n</invoke>',
    "thinking The input is a page. Preserve structure.\n\n---",
])
def test_notes_are_dropped(note):
    cleaned, dropped = drop_working_notes(note + "\n\n" + GOOD, SRC)
    assert cleaned == GOOD
    assert dropped


def test_a_translation_after_the_arrow_is_kept():
    first, second = GOOD.split("\n\n")
    cleaned, dropped = drop_working_notes(f"berge des Landes hinweg nach Osten verfolgt. → {first}\n\n{second}", SRC)
    assert cleaned == GOOD and dropped


def test_a_translation_after_a_bracketed_label_is_kept():
    first, second = GOOD.split("\n\n")
    text = f"{SRC.split(chr(10))[0]}\n\n[Translation of the passage above:] {first}\n\n{second}"
    assert drop_working_notes(text, SRC)[0] == GOOD


def test_a_first_attempt_between_two_notes_goes():
    text = ("berge des Landes → I'll translate this.\n\nmountains, first try.\n\n---\n\nNow write the final.\n\n" + GOOD)
    assert drop_working_notes(text, SRC)[0] == GOOD


def test_nothing_is_dropped_when_too_little_would_be_left():
    text = "berge des Landes → need to translate.\n\nmountains."
    assert drop_working_notes(text, SRC) == (text, [])
    assert working_notes(text, SRC) == [0]


def test_a_blank_page_goes_back_to_its_marker():
    assert drop_working_notes('thinking The input is "[empty page 7]".', "\n\n[empty page 7]\n\n---\n\n")[0] == "[empty page 7]\n\n---"


@pytest.mark.parametrize("para", [
    "I will give the complete list of the species further on.",
    "Let me thank everyone who helped in the field.",
    "The page begins with a drawing of the skull.",
    "| a → b | c |",
])
def test_the_authors_own_words_are_left(para):
    assert not is_working_note(para, SRC)
    assert drop_working_notes(para + "\n\n" + GOOD, SRC) == (para + "\n\n" + GOOD, [])


def test_arrows_the_source_prints_are_left():
    src = "Stufe A → Stufe B, darüber Mergel."
    assert not is_working_note("Stage A → Stage B, above it marl.", src)
