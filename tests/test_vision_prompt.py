"""The vision prompt transcribes unless translation is asked for."""
import inspect

from corpus.vision.ocr import PROMPT_TRANSLATE, PROMPT_VERBATIM, select_prompt


def test_default_prompt_transcribes():
    assert select_prompt() == (PROMPT_VERBATIM, "verbatim-v1")


def test_a_reason_mentioning_cjk_does_not_translate():
    # the text used to be searched for "CJK", as qc_scan's reason has it
    text, prompt_id = select_prompt("substantial CJK content")
    assert prompt_id == "verbatim-v1"
    assert text.startswith(PROMPT_VERBATIM)
    assert "manifest" not in inspect.signature(select_prompt).parameters


def test_translation_is_explicit():
    assert select_prompt(translate=True) == (PROMPT_TRANSLATE, "translate-v1")
