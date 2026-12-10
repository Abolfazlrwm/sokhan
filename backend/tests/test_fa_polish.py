"""fa_polish: orthographic Persian ASR repair — deterministic and safe.

The polisher may only repair surface orthography. It must never change
which words a sentence contains (beyond fusing tokens that belong behind
one ZWNJ), because the same function runs on both sides of the WER
benchmark and inside the product pipeline.
"""

import json
from pathlib import Path

import pytest
from sokhan.core.fa_polish import polish_transcript

# Inputs with the output this implementation gives; the browser demo's port
# (space/demo.js) is held to the same file by space/check_demo_ui.js.
PARITY_CASES = Path(__file__).parent / "data" / "fa_polish_parity.json"


def test_zwnj_prefix_fusion():
    assert polish_transcript("تو من رو مامنو می کنی؟") == "تو من رو مامنو می‌کنی؟"


def test_zwnj_inside_single_token():
    assert polish_transcript("نمیدونم چی میخواد") == "نمی‌دونم چی می‌خواد"


def test_suffix_fusion():
    assert (
        polish_transcript("پروانه های کوپی لفت را به وجود اورد")
        == "پروانه‌های کوپی لفت را به وجود اورد"
    )


def test_split_imperative_repair():
    assert polish_transcript("میگه بی پوش بی بین اندازت هست") == "می‌گه بپوش ببین اندازت هست"


def test_standalone_bei_is_untouched():
    # "بی" is a real word ("without"); only imperative pairs are repaired.
    assert polish_transcript("بی پول نمی ره") == "بی پول نمی‌ره"


def test_arabic_chars_and_digits():
    assert polish_transcript("سلام 3 ساعته 2024") == "سلام ۳ ساعته ۲۰۲۴"


def test_decimal_point_stays_glued():
    assert polish_transcript("قیمت 3.5 تومن شد") == "قیمت ۳.۵ تومن شد"


def test_no_space_before_closing_mark():
    assert polish_transcript("حالا چی ؟") == "حالا چی؟"


def test_idempotent():
    once = polish_transcript("میگه بی پوش بی بین اندازت هست")
    assert polish_transcript(once) == once


def test_never_rewords():
    # Acoustic mishears pass through untouched — polish is not a rewriter.
    src = "و سیار خوبین آلیر"
    assert polish_transcript(src) == src


def test_empty_and_whitespace_safe():
    assert polish_transcript("") == ""
    assert polish_transcript("   ") == "   "


def test_suffix_keeps_the_punctuation_after_it():
    # It used to be dropped: "کتاب ها؟" came out as "کتاب‌ها".
    assert polish_transcript("کتاب ها؟ همه ی جاده ها.") == "کتاب‌ها؟ همه‌ی جاده‌ها."
    assert polish_transcript("در کشور (های) میزبان") == "در کشور (های) میزبان"
    assert polish_transcript("کتاب، ها") == "کتاب، ها"


def test_suffix_glued_to_a_final_heh_gets_its_zwnj():
    assert polish_transcript("جادههای ابریشم و ایدهها") == "جاده‌های ابریشم و ایده‌ها"
    assert polish_transcript("نامههایشان") == "نامه‌هایشان"
    assert polish_transcript("سادهتر و سادهترین") == "ساده‌تر و ساده‌ترین"


def test_short_comparatives_stay_whole():
    assert polish_transcript("بهتر و بهترین و مهتر") == "بهتر و بهترین و مهتر"


def test_clitics_written_apart_are_joined():
    assert polish_transcript("بنزین تمام کرده ایم.") == "بنزین تمام کرده‌ایم."
    assert polish_transcript("یه کار حرفه ای بود") == "یه کار حرفه‌ای بود"
    assert polish_transcript("بفرمایید خونه ی ما") == "بفرمایید خونه‌ی ما"
    assert polish_transcript("خسته ام، بریم") == "خسته‌ام، بریم"


@pytest.mark.parametrize("text", ["گفت که ای خدا", "یه جاده، ای وای", "نه ای", "راه ای"])
def test_clitics_stay_apart_after_short_words_punctuation_or_other_endings(text):
    assert polish_transcript(text) == text


def test_join_clitics_can_be_switched_off():
    assert polish_transcript("کرده ایم و جادههای", join_clitics=False) == "کرده ایم و جاده‌های"


def test_verb_forms_beyond_the_most_common_ones():
    assert polish_transcript("میتوانیم بریم ولی نمیتونم") == "می‌توانیم بریم ولی نمی‌تونم"
    assert polish_transcript("میکردند و میگفتن") == "می‌کردند و می‌گفتن"
    assert polish_transcript("نمیدیم") == "نمی‌دیم"


def test_impersonal_forms_without_a_person_ending():
    # Seen in a real transcript: "با اتومبیل نمیتوان به قلعه‌ی الموت رفت".
    assert polish_transcript("با اتومبیل نمیتوان رفت") == "با اتومبیل نمی‌توان رفت"
    assert polish_transcript("میتوان گفت که میبایست رفت") == "می‌توان گفت که می‌بایست رفت"


@pytest.mark.parametrize(
    "text", ["دو و میدانی", "نبرد میدوی", "میخونه", "چشمای میشی", "میدان", "میگو", "میز", "میان"]
)
def test_words_that_only_look_like_verbs_are_untouched(text):
    assert polish_transcript(text) == text


def test_new_rules_are_idempotent():
    once = polish_transcript("کرده ایم جادههای سادهتر میکردند کتاب ها؟")
    assert polish_transcript(once) == once


def test_parity_cases_match_this_implementation():
    cases = json.loads(PARITY_CASES.read_text(encoding="utf-8"))
    assert len(cases) >= 40
    mismatches = [case for case in cases if polish_transcript(case["input"]) != case["expected"]]
    assert mismatches == []
