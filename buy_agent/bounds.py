"""Bounds read out of the request's own words, which the doors apply and say so
(ADR-0094). Each is anchored on its unit, so "under 20 hours" is left alone."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from buy_agent.money import (
    APOSTROPHE_THOUSANDS,
    GROUP_SPACES,
    SCANNED_CODES,
    SIGNS,
    SPACED_THOUSANDS,
    WORD_END,
    WORDS,
    plain_figures,
    ungroup,
)
from buy_agent.words import COUNTED_AFTER, COUNTED_BEFORE, OUT_OF, REVIEWS, STARS

#: Named as the settings that enforce them.
Bound = Literal["max_price", "min_rating", "min_reviews"]

_TOP_RATING = 5.0

#: A number in any convention ("1.299,99", "1 500 zł", "1'299"), read whole and only from where it
#: starts: the atomic group never gives part of one back ("1500" read as "150"), and none
#: starts inside another. A run of digits and separators is then read once, not once per
#: digit and length -- which took a minute and a half over 4,000 characters of "1.1.1".
_NUMBER = (
    rf"(?<![\d,.])(?:{SPACED_THOUSANDS}|{APOSTROPHE_THOUSANDS}"
    rf"|(?>\d(?:[\d,.]*\d)?)(?![{re.escape(GROUP_SPACES)}]\d{{3}}(?!\d)))"
)

_SIGN = f"[{re.escape(SIGNS)}]" if SIGNS else r"(?!)"

#: After the figure ("200 USD", "200円"); every pattern here is ``IGNORECASE`` anyway.
_UNIT = rf"(?:\s*(?:{'|'.join((*WORDS, *SCANNED_CODES))}){WORD_END})"

#: Joins that may follow a budget ("under 1500 and ..."), unlike "under 200 hours", in
#: each language read (ADR-0106): "unter 200 und ...", "до 200 и ...".
_CARRIES_ON = (
    "and", "or", "but", "with", "without", "for", "from", "in", "on", "that", "which",
    "plus", "if", "ideally", "preferably",
    "und", "oder", "mit", "ohne", "für", "et", "ou", "avec", "sans", "pour", "y", "o",
    "con", "sin", "para", "e", "com", "sem", "of", "met", "zonder", "voor", "i", "lub",
    "albo", "z", "bez", "dla", "och", "eller", "med", "utan", "uden", "til", "a", "nebo",
    "s", "pro", "и", "или", "с", "без", "для", "і", "або", "з", "ve", "veya", "ile", "için",
)

#: A count in Chinese, Japanese and Korean, which "2万円" writes as 2 and then 10,000.
_SCALES = {"千": 1_000, "천": 1_000, "万": 10_000, "萬": 10_000, "만": 10_000}
_SCALE = rf"(?P<scale>[{''.join(_SCALES)}])"

#: After a figure, "or less" and "or more" in the languages that write it so: "2万円以下",
#: "200元以内", "20만원 이하", "500 TL altı", "500件以上".
_OR_LESS = r"(?:以下|以内|未満|まで|이하|이내|미만|까지|altı\b|altında\b|['’]?y?[ae]\s+kadar\b)"
_OR_MORE = r"(?:以上|이상)"
#: The counters of reviews ("500件", "500条", "500개").
_COUNTER = r"(?:件|個|个|条|條|개|건)"

#: Marks a measure is written with, as a word unit is: inches and feet, straight or as a
#: phone types them ("27"", "5'5"), a share, degrees, and a fraction ("1/2 inch").
_MEASURE = "\"'%/°’”′″"

#: What may follow a bare figure for it to be an amount: a currency, a join, or no word
#: and no mark of a measure -- "under 27" monitor" is a size, not a budget of 27, and
#: "до 200 часов" hours, not roubles.
_NOTHING_ELSE = (
    rf"(?:{_UNIT}|(?![\s-]*(?:[^\W\d_]|[{re.escape(_MEASURE)}]))"
    rf"|(?=\s+(?:{'|'.join(_CARRIES_ON)})\b))"
)

#: Not in a letter running on ("$2k" is no budget of 2), unless a currency ("$200USD").
_FIGURE_ENDS = rf"(?={_UNIT}|(?![^\W\d_]))"

#: "Under" in each language read, before the figure (ADR-0106); Chinese runs on into it.
_UNDER = r"""
    (?:\b(?:under|below|less\s+than|cheaper\s+than|no\s+more\s+than|up\s+to
         |at\s+most|max(?:imum)?(?:\s+of)?
         |unter|bis(?:\s+zu)?|höchstens|maximal|weniger\s+als|nicht\s+mehr\s+als
         |günstiger\s+als|billiger\s+als
         |moins\s+de|sous|jusqu['’]à|au\s+plus|pas\s+plus\s+de|inférieur\s+à
         |menos\s+de|por\s+debajo\s+de|hasta|como\s+máximo|máximo|no\s+más\s+de
         |sotto(?:\s+i)?|meno\s+di|fino\s+a|al\s+massimo|massimo|non\s+più\s+di
         |abaixo\s+de|até|no\s+máximo|não\s+mais\s+de
         |onder|minder\s+dan|tot|maximaal|hooguit|niet\s+meer\s+dan|goedkoper\s+dan
         |do|poniżej|mniej\s+niż|maksymalnie|nie\s+więcej\s+niż|tańsz[eya]\s+niż
         |méně\s+než|maximálně
         |upp\s+till|op\s+til|opp\s+til|högst|højst|høyst|mindre\s+(?:än|end|enn)
         |до|дешевле|не\s+дороже|меньше|менее|максимум|не\s+более
         |дешевше|не\s+дорожче|менше|не\s+більше
         |en\s+fazla|maksimum)
      |低于|低於|不超过|不超過|不高于|不高於)
"""

#: "At least" in each language read, before the figure.
_AT_LEAST = r"""
    \b(?:at\s+least|min(?:imum)?(?:\s+of)?|over|above|better\s+than|from|more\s+than
       |mindestens|ab|über|mehr\s+als|au\s+moins|plus\s+de|al\s+menos|mínimo|más\s+de
       |desde|almeno|minimo|più\s+di|pelo\s+menos|no\s+mínimo|mais\s+de|a\s+partir\s+de
       |minimaal|minstens|ten\s+minste|meer\s+dan|vanaf|co\s+najmniej|ponad|powyżej|od
       |alespoň|minimálně|nejméně|přes|minst|mindst|över|fra|från|не\s+менее|минимум|от
       |более|больше|выше|не\s+менше|щонайменше|від|понад|більше|en\s+az)
"""

_MAX_PRICE = re.compile(
    rf"""
      {_UNDER}
      \s*(?:{_SIGN}\s*({_NUMBER}){_FIGURE_ENDS}|({_NUMBER}){_NOTHING_ELSE})
    | (?:{_SIGN}\s*)?\b({_NUMBER}){_UNIT}?\s+or\s+(?:less|under|cheaper)\b
    | (?:{_SIGN}\s*)?(?<![\w.,])({_NUMBER})\s*{_SCALE}?{_UNIT}?\s*{_OR_LESS}
    """,
    re.IGNORECASE | re.VERBOSE,
)

#: Only beside its scale, as :mod:`buy_agent.verification` reads one.
_MIN_RATING = re.compile(
    rf"""
      {_AT_LEAST}
      \s*({_NUMBER})\s*(?:\+\s*)?(?:{STARS}|/\s*5\b|{OUT_OF}\s+5\b)
    | \b({_NUMBER})\s*\+\s*(?:{STARS}|/\s*5\b)
    | \b({_NUMBER})\s*(?:stars?|/\s*5\b)\s+or\s+(?:better|higher|more|above)\b
    | (?:星|★)\s*({_NUMBER})\s*つ?\s*{_OR_MORE}
    | (?<![\w.,])({_NUMBER})\s*(?:つ星|星|점)\s*{_OR_MORE}
    """,
    re.IGNORECASE | re.VERBOSE,
)

#: Only beside who is counted.
_MIN_REVIEWS = re.compile(
    rf"""
      (?:{_AT_LEAST}|\bwith)
      \s*({_NUMBER})\+?\s*{REVIEWS}\b
    | \b({_NUMBER})\s*\+\s*{REVIEWS}\b
    | (?<![\w.,])({_NUMBER})\s*{_COUNTER}?\s*{_OR_MORE}\s*(?:の|의)?{COUNTED_AFTER}
    | (?<![\w.,])({_NUMBER}){COUNTED_AFTER}\s*{_OR_MORE}
    | {COUNTED_BEFORE}\s*({_NUMBER})\s*{_COUNTER}?\s*{_OR_MORE}
    | (?:超过|超過)\s*({_NUMBER}){COUNTED_AFTER}
    """,
    re.IGNORECASE | re.VERBOSE,
)

_PATTERNS: tuple[tuple[Bound, re.Pattern[str]], ...] = (
    ("max_price", _MAX_PRICE),
    ("min_rating", _MIN_RATING),
    ("min_reviews", _MIN_REVIEWS),
)


class Noticed(BaseModel):
    """One bound the request asked for in words, and never got."""

    bound: Bound
    value: float
    #: The shopper's words, quoted back so a misreading is visible.
    phrase: str

    @property
    def figure(self) -> str:
        """As typed: 200, not 200.0, and 1234567, never ``:g``'s 1.23457e+06."""
        return f"{self.value:.0f}" if self.value.is_integer() else str(self.value)

    @property
    def note(self) -> str:
        """Why the box holds a number nobody typed."""
        return f'From your request: "{self.phrase}". Clear the box to search without it.'


def notice(request: str) -> list[Noticed]:
    """The first bound per setting ``request`` asks for in words; the doors hold the
    ranges (ADR-0033)."""
    return [
        found
        for bound, pattern in _PATTERNS
        if (found := _first(bound, pattern, request)) is not None
    ]


def _first(bound: Bound, pattern: re.Pattern[str], request: str) -> Noticed | None:
    for match in pattern.finditer(request):
        value = _figure(match)
        if value is None or not _plausible(bound, value):
            continue
        return Noticed(bound=bound, value=value, phrase=match.group(0).strip())
    return None


def _figure(match: re.Match[str]) -> float | None:
    """The match's one captured figure, or ``None`` if it is no number ("1.2.3")."""
    written = next(group for group in match.groups() if group)
    scale = _SCALES.get(match.groupdict().get("scale") or "", 1)
    try:
        # The currency that let a space group it is outside the capture.
        return float(plain_figures(ungroup(written))) * scale
    except ValueError:
        return None


def _plausible(bound: Bound, value: float) -> bool:
    """Positive, a rating out of five, a count whole."""
    if value <= 0:
        return False
    if bound == "min_reviews":
        return value.is_integer()
    return bound != "min_rating" or value <= _TOP_RATING
