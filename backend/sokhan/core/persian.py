"""Helpers for normalizing Persian text (Arabic code points to Persian)."""

import re
import unicodedata

# Characters that look identical but come from the Arabic block. Users type
# both depending on keyboard layout, so search must treat them as equal.
_ARABIC_TO_PERSIAN = {
    "\u064a": "\u06cc",  # yeh -> farsi yeh
    "\u0649": "\u06cc",  # alef maksura -> farsi yeh
    "\u0643": "\u06a9",  # kaf -> keheh
    "\u0629": "\u0647",  # teh marbuta -> heh
    "\u0622": "\u0627",  # alef with madda -> alef
    "\u0623": "\u0627",  # alef with hamza above -> alef
    "\u0625": "\u0627",  # alef with hamza below -> alef
}
_ZWNJ = "\u200c"
_TATWEEL = "\u0640"

# Persian and Latin punctuation plus quote marks. Replaced by a space during
# search normalization so a phrase query matches across the sentence marks
# the punctuation-restoration pass adds.
_PUNCTUATION_CHARS = frozenset("،؛:.!?؟…«»()\"'-–—,")

# Search-only folding (audit ASR-01). Arabic diacritics (harakat, tanvin,
# shadda, sukun, superscript alef and Quranic annotation marks) are optional
# in Persian writing, so "کِتاب" must find "کتاب".
_DIACRITICS = re.compile("[\u064b-\u065f\u0670\u06d6-\u06ed]")
# Persian (۰-۹) and Arabic-Indic (٠-٩) digits fold to ASCII, so "۱۴۰۳",
# "١٤٠٣" and "1403" are the same query.
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
# Hamza seats and heh-with-yeh are typed several ways ("پائیز" / "پاییز",
# "مؤسسه" / "موسسه", "خانۀ" / "خانه").
_SEARCH_LETTERS = str.maketrans({"\u0626": "\u06cc", "\u0624": "\u0648", "\u06c0": "\u0647"})


def normalize_persian(text: str) -> str:
    """Lowercase and map Arabic look-alikes to Persian equivalents.

    Zero-width non-joiners and tatweel are removed so identical words written
    with different keyboard habits match in archive search.

    Kept byte-compatible with the WER benchmark and the training pipeline,
    which normalize with this exact function — their measured numbers must
    stay stable, so punctuation handling deliberately lives in
    `normalize_for_search` instead.
    """
    lowered = text.lower()
    replaced = "".join(_ARABIC_TO_PERSIAN.get(char, char) for char in lowered)
    return replaced.replace(_ZWNJ, "").replace(_TATWEEL, "")


def strip_punctuation(text: str) -> str:
    """Replace punctuation marks with spaces (word boundaries stay words)."""
    return "".join(" " if char in _PUNCTUATION_CHARS else char for char in text)


def normalize_for_search(text: str) -> str:
    """Search-key normalization used for `jobs.text_normalized` and queries.

    On top of `normalize_persian`:

    - NFKC first, so Arabic presentation forms (U+FB50–U+FEFF, e.g. pasted
      from PDFs) become the ordinary letters;
    - Arabic diacritics are dropped;
    - Persian and Arabic-Indic digits become ASCII digits;
    - hamza carriers and heh-with-yeh fold to their base letters;
    - punctuation becomes spaces and whitespace runs collapse, so
      "حالت چطوره" keeps matching the "حالت، چطوره؟" the punctuation pass
      stores.

    Changing this function changes stored keys: ship a migration that
    recomputes `jobs.text_normalized` (see migration 0006).
    """
    folded = unicodedata.normalize("NFKC", text)
    folded = normalize_persian(folded)
    folded = _DIACRITICS.sub("", folded).translate(_DIGITS).translate(_SEARCH_LETTERS)
    return " ".join(strip_punctuation(folded).split())
