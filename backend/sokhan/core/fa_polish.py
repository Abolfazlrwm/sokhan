"""Orthographic polish for Persian ASR output (v2 quality pass).

Whisper writes Persian reasonably but its orthography is sloppy: prefixes
that belong behind a ZWNJ arrive as separate tokens ("می کنی") or glued to
the verb ("میکنی"), suffixes are glued to a final ه ("جادههای"), clitics
are written as words of their own ("کرده ایم"), the imperative prefix "ب"
is mis-split into the real word "بی" ("بی پوش" for "بپوش"), Arabic
look-alike code points leak through, and Latin digits appear in Persian
sentences.

`polish_transcript` repairs exactly these surface forms — it never rewords
(colloquial speech stays colloquial), so it is safe to apply to BOTH the
reference and the hypothesis in WER evaluation (benchmarks v2) and to the
product transcript in the pipeline. Every rule is deterministic and
unit-tested (`tests/test_fa_polish.py`).

Not a fix for acoustic errors: when the model mishears a word no amount of
text surgery recovers it — that is what bigger checkpoints are for (the
measured stack: small 78.0% -> medium 59.8% WER, see benchmarks/).
"""

from __future__ import annotations

import re

_ZWNJ = "\u200c"

# ---------------------------------------------------------------- characters

# Arabic-block look-alikes -> Persian. Deliberately does NOT touch alef
# variants (آ أ إ) — polish is for display, unlike the search normalizer.
_ARABIC_CHARS = {
    "\u064a": "\u06cc",  # yeh -> farsi yeh
    "\u0649": "\u06cc",  # alef maksura -> farsi yeh
    "\u0643": "\u06a9",  # kaf -> keheh
    "\u0629": "\u0647",  # teh marbuta -> heh
    "\u0640": "",  # tatweel -> drop
    # Arabic-Indic digits -> Persian digits
    "\u0660": "\u06f0",
    "\u0661": "\u06f1",
    "\u0662": "\u06f2",
    "\u0663": "\u06f3",
    "\u0664": "\u06f4",
    "\u0665": "\u06f5",
    "\u0666": "\u06f6",
    "\u0667": "\u06f7",
    "\u0668": "\u06f8",
    "\u0669": "\u06f9",
}

# Latin digits -> Persian digits (Persian-first product).
_LATIN_DIGITS = {d: chr(0x06F0 + i) for i, d in enumerate("0123456789")}

# ------------------------------------------------------------------- lexicon

# می/نمی verb forms Whisper writes without the ZWNJ ("میکنم" -> "می‌کنم"),
# generated from verb stems and person endings, formal and colloquial. A
# form that is also another word is left out: میدانی ("field", as in
# دو و میدانی), میدوی (Midway), میخونه (tavern), میشی (hazel).
_PRESENT_STEMS = (
    "کن", "شو", "گوی", "خواه", "دان", "ده", "بر", "رو", "آی", "شنو", "بین", "توان",
    "زن", "گیر", "خور", "رس", "نویس", "خوان", "گذار", "ساز", "پرس", "فهم", "کش",
    "گرد", "نشین", "پذیر", "فرست", "رسان", "شناس", "ترس", "خند", "دو", "آور", "خر",
    "فروش", "پوش", "بند", "شکن", "ریز", "سوز", "افت", "اندیش", "مان", "گذر", "خواب",
)  # fmt: skip
_PRESENT_ENDINGS = ("م", "ی", "د", "یم", "ید", "ند")
_COLLOQUIAL_STEMS = (
    "گ", "د", "ر", "دون", "تون", "خون", "ش", "ذار", "کن", "زن", "گیر", "خور", "رس",
    "بین", "پرس", "فهم", "کش", "شنو", "نویس", "خواب", "پوش", "خر", "ساز", "فرست",
    "ترس", "خند", "شناس", "گرد", "بند", "ریز", "افت", "بر",
)  # fmt: skip
_COLLOQUIAL_ENDINGS = ("م", "ی", "ه", "یم", "ین", "ن")
_PAST_STEMS = (
    "کرد", "شد", "گفت", "خواست", "دانست", "رفت", "آمد", "اومد", "داد", "برد", "زد",
    "گرفت", "خورد", "رسید", "نوشت", "خواند", "خوند", "توانست", "تونست", "دونست",
    "دید", "شنید", "گذاشت", "ذاشت", "ساخت", "پرسید", "فهمید", "کشید", "گشت", "نشست",
    "پذیرفت", "فرستاد", "رساند", "شناخت", "ترسید", "خندید", "دوید", "آورد", "خرید",
    "فروخت", "پوشید", "بست", "شکست", "ریخت", "سوخت", "افتاد", "ماند", "موند", "گذشت",
    "خوابید",
)  # fmt: skip
_PAST_ENDINGS = ("م", "ی", "", "یم", "ید", "ند", "ین", "ن")
# Colloquial "want": میخوام, but the third person is میخواد.
_COLLOQUIAL_WANT = ("خوام", "خوای", "خواد", "خوایم", "خواین", "خوان")
# Impersonal forms without a person ending: می‌توان ("one can"), می‌بایست.
_IMPERSONAL = ("توان", "بایست")
_NOT_VERBS = frozenset({"میدانی", "میدوی", "میخونه", "میشی"})


def _verb_forms() -> frozenset[str]:
    forms = {stem + ending for stem in _PRESENT_STEMS for ending in _PRESENT_ENDINGS}
    forms |= {stem + ending for stem in _COLLOQUIAL_STEMS for ending in _COLLOQUIAL_ENDINGS}
    forms |= {stem + ending for stem in _PAST_STEMS for ending in _PAST_ENDINGS}
    forms |= set(_COLLOQUIAL_WANT) | set(_IMPERSONAL)
    return frozenset(prefix + form for prefix in ("می", "نمی") for form in forms) - _NOT_VERBS


_ZWNJ_WORDS = _verb_forms()

# A suffix glued to a final ه makes the ه take its medial shape, which is
# never right: "جادههای" -> "جاده‌های", "سادهتر" -> "ساده‌تر". Comparatives
# need a stem of three letters or more, so بهتر, مهتر and کهتر stay whole.
_GLUED_PLURAL = re.compile("^(.+ه)(ها|های|هایی|هایم|هایت|هایش|هایمان|هایتان|هایشان)$")
_GLUED_COMPARATIVE = re.compile("^(.{2,}ه)(تر|ترین)$")

# The imperative "ب" is frequently mis-heard as the real word "بی" and
# emitted as its own token: "بپوش ببین" -> "بی پوش بی بین". Only
# unambiguous imperatives are repaired, and only right after "بی"/"به".
_SPLIT_IMPERATIVES = {
    "پوش": "بپوش",
    "بین": "ببین",
    "بینم": "ببینم",
    "بینی": "ببینی",
    "بینید": "ببینید",
    "بینند": "ببینند",
    "خواب": "بخواب",
    "خور": "بخور",
    "شین": "بشین",
    "نشین": "بنشین",
    "گیر": "بگیر",
    "گو": "بگو",
    "گوی": "بگو",
    "بخش": "ببخش",
}

# Separated ZWNJ prefixes: "می کنم" -> "می‌کنم" (fused with the next token).
_PREFIX_TOKENS = ("می", "نمی")

# Separated ZWNJ suffixes: "پروانه های" -> "پروانه‌های" (fused with previous).
_SUFFIX_TOKENS = ("ها", "های", "هایی", "تر", "ترین")

# Clitics written as separate words after a final ه (fused with previous
# when `join_clitics`): "خسته ام" -> "خسته‌ام", "جاده ای" -> "جاده‌ای",
# "خونه ی" -> "خونه‌ی". The previous word needs three letters or more, so
# که ای / نه ای stay apart, and a word ending in اه (راه, دانشگاه) ends in
# a spoken h that takes the clitic without a ZWNJ (راهی). A vocative ای
# after such a word ("به کعبه ای اعرابی", verse) is joined too: rare in
# speech, common in poetry.
_CLITIC_TOKENS = ("ام", "ای", "ایم", "اید", "اند", "ی")

# Punctuation marks that swallow the space BEFORE them (closing marks only —
# opening « and ( keep their leading space).
_CLOSING_PUNCT = "،؛:.!?؟…»)"

# ----------------------------------------------------------------- pipeline


def _fix_chars(text: str) -> str:
    out: list[str] = []
    for ch in text:
        if ch in _ARABIC_CHARS:
            out.append(_ARABIC_CHARS[ch])
        elif ch in _LATIN_DIGITS:
            out.append(_LATIN_DIGITS[ch])
        else:
            out.append(ch)
    return "".join(out)


def _split_edges(token: str) -> tuple[str, str, str]:
    """Split a token into (leading punct, core, trailing punct)."""
    core = token.strip("،؛:.!?؟…«»()\"'-–—,")
    if not core:
        return token, "", ""
    start = token.index(core)
    return token[:start], core, token[start + len(core) :]


def _zwnj_in_word(word: str) -> str:
    """Insert the ZWNJ after a leading می/نمی prefix inside one token."""
    if word.startswith("نمی") and len(word) > 3:
        return "نمی" + _ZWNJ + word[3:]
    if word.startswith("می") and len(word) > 2:
        return "می" + _ZWNJ + word[2:]
    return word


def _zwnj_after_final_heh(word: str) -> str:
    """ZWNJ between a final ه and a glued suffix: "جادههای" -> "جاده‌های"."""
    match = _GLUED_PLURAL.match(word) or _GLUED_COMPARATIVE.match(word)
    return match.group(1) + _ZWNJ + match.group(2) if match else word


def _fix_tokens(text: str, join_clitics: bool) -> str:
    tokens = text.split()
    fixed: list[str] = []
    for token in tokens:
        leading, core, trailing = _split_edges(token)
        if not core:
            fixed.append(token)
            continue
        if core in _ZWNJ_WORDS:
            core = _zwnj_in_word(core)
        else:
            core = _zwnj_after_final_heh(core)
        fixed.append(leading + core + trailing)
    # Split-imperative repair needs the previous token, so run after folding.
    fused = _fuse(fixed, join_clitics)
    repaired: list[str] = []
    for token in fused.split():
        leading, core, trailing = _split_edges(token)
        if core in _SPLIT_IMPERATIVES and not leading and repaired:
            previous_leading, previous_core, previous_trailing = _split_edges(repaired[-1])
            if previous_core in ("بی", "به") and not previous_trailing:
                # "«بی پوش،" -> "«بپوش،": the marks around the pair survive.
                repaired[-1] = previous_leading + _SPLIT_IMPERATIVES[core] + trailing
                continue
        repaired.append(token)
    return " ".join(repaired)


def _joins_clitic(previous: str, token: str) -> bool:
    """True for a clitic written apart after a final ه: "خسته" + "ام"."""
    leading, core, _trailing = _split_edges(token)
    if leading or core not in _CLITIC_TOKENS:
        return False
    _leading, previous_core, previous_trailing = _split_edges(previous)
    return (
        len(previous_core) >= 3
        and previous_core.endswith("ه")
        and not previous_core.endswith("اه")
        and not previous_trailing
    )


def _fuse(tokens: list[str], join_clitics: bool) -> str:
    """Join tokens that belong behind one ZWNJ ("می کنم", "جاده ها").

    A suffix or clitic keeps the punctuation that follows it ("کتاب ها؟" ->
    "کتاب‌ها؟") and is never glued across punctuation ("کتاب، ها").
    """
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        leading, core, _trailing = _split_edges(tok)
        if tok in _PREFIX_TOKENS and i + 1 < len(tokens):
            out.append(tok + _ZWNJ + tokens[i + 1])
            i += 2
            continue
        if (
            out
            and not leading
            and out[-1][-1].isalpha()
            and (core in _SUFFIX_TOKENS or (join_clitics and _joins_clitic(out[-1], tok)))
        ):
            out[-1] = out[-1] + _ZWNJ + tok
            i += 1
            continue
        out.append(tok)
        i += 1
    return " ".join(out)


def _fix_spacing(text: str) -> str:
    """No space before a closing mark, one space after (digit-safe)."""
    text = text.replace(_ZWNJ + " ", _ZWNJ).replace(" " + _ZWNJ, _ZWNJ)
    out: list[str] = []
    for i, ch in enumerate(text):
        if ch in _CLOSING_PUNCT and out and out[-1] == " ":
            out.pop()
        out.append(ch)
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if ch in _CLOSING_PUNCT and nxt and nxt not in _CLOSING_PUNCT and nxt != " ":
            # 3.5 / ۱۲٫۵ keep the dot glued to both digits
            if not (ch in ".،" and out[-2:-1] and out[-2].isdigit() and nxt.isdigit()):
                out.append(" ")
    return "".join(out)


def polish_transcript(text: str, *, join_clitics: bool = True) -> str:
    """Repair Persian ASR orthography without rewording. Deterministic.

    `join_clitics=False` leaves clitics written as separate words alone
    ("خسته ام"). The benchmark's normalization v3 predates that rule and
    passes False, so the published word error rates stay reproducible
    (`benchmarks/scoring.py`).
    """
    if not text or not text.strip():
        return text
    polished = _fix_chars(text)
    polished = _fix_tokens(polished, join_clitics)
    polished = _fix_spacing(polished)
    return polished.strip()
