"""Words in any language (ADR-0106): how text is cut into them whatever its script, and
the words a page or a request prints a rating or a count of reviews with. No I/O."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from itertools import pairwise

from buy_agent.money import plain_figures

#: Diacritics a writer may leave off: the accents of Latin, Greek and Cyrillic letters
#: ("Pokémon" and "Pokemon", "ё" and "е"), Hebrew points, Arabic vowel signs and the
#: Arabic stretching mark. The marks of Indic or Thai script stay: they are the letter.
_OPTIONAL: dict[int, None] = {
    point: None
    for point in (*range(0x300, 0x370), *range(0x591, 0x5C8), *range(0x64B, 0x660), 0x670)
    if unicodedata.category(chr(point)) == "Mn"
} | {0x640: None}


def _class_of(points: list[int]) -> str:
    """``points`` as the inside of a character class, in ranges."""
    spans: list[list[int]] = []
    for point in points:
        if spans and spans[-1][1] == point - 1:
            spans[-1][1] = point
        else:
            spans.append([point, point])
    return "".join(
        re.escape(chr(first)) + ("" if first == last else f"-{re.escape(chr(last))}")
        for first, last in spans
    )


#: Combining marks, which ``\w`` leaves out: "हिन्दी" is one word, not three letters.
_MARKS = [point for point in range(0x300, 0x10000) if unicodedata.category(chr(point))[0] == "M"]
_MARK = f"[{_class_of(_MARKS)}]"

#: Scripts written without spaces between words -- Thai, Lao, Myanmar, Khmer, Chinese,
#: Japanese -- and Hangul, whose spaced words carry their particles ("소니의").
_UNSPACED = (
    "\u0e00-\u0eff"
    "\u1000-\u109f"
    "\u1780-\u17ff"
    "\u3005-\u3007"
    "\u3040-\u30ff\u31f0-\u31ff"
    "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003134f"
    "\uac00-\ud7af"
)

#: One letter of such a script with its marks ("ที่" is one), or a run of letters, digits
#: and marks of any other.
_TOKEN = re.compile(
    rf"(?P<unit>(?=[^\W_])[{_UNSPACED}]{_MARK}*)|(?:(?![{_UNSPACED}])(?:[^\W_]|{_MARK}))+"
)
_WORD = re.compile(rf"(?:[^\W_]|{_MARK})+")
_HAS_UNSPACED = re.compile(f"[{_UNSPACED}]")


def fold(text: str) -> str:
    """``text`` as words are compared: in ASCII digits, compatibility forms plain
    ("Ｓｏｎｙ"), case folded ("STRASSE" is "Straße"), optional diacritics dropped."""
    decomposed = unicodedata.normalize("NFKD", plain_figures(text).casefold())
    return unicodedata.normalize("NFC", decomposed.translate(_OPTIONAL))


@lru_cache(maxsize=512)
def words_of(text: str) -> tuple[str, ...]:
    """The words of ``text``, folded. A run of a script written without spaces is read as
    its overlapping pairs of letters ("耳机" in "索尼耳机"), as no space says where one of
    its words ends; a run of one letter is that letter. Cached: grounding reads the same
    page for every product."""
    folded = fold(text)
    if not _HAS_UNSPACED.search(folded):
        return tuple(_WORD.findall(folded))
    cut: list[str] = []
    run: list[str] = []
    end = -1
    for match in _TOKEN.finditer(folded):
        if match.lastgroup != "unit":
            cut += _pairs(run)
            run = []
            cut.append(match.group())
            continue
        if match.start() != end:
            cut += _pairs(run)
            run = []
        run.append(match.group())
        end = match.end()
    return (*cut, *_pairs(run))


def _pairs(run: list[str]) -> list[str]:
    return run if len(run) < 2 else [first + second for first, second in pairwise(run)]


def spelled(text: str) -> str:
    """``text`` folded, its words whole and one space apart: a name modulo case,
    punctuation, spacing and optional diacritics."""
    return " ".join(_WORD.findall(fold(text)))


# -- how a figure is printed as a rating or a count of reviews, in each language read --

# English, German, French, Spanish, Italian, Portuguese, Dutch, Polish, Czech, Swedish,
# Danish, Norwegian, Russian, Ukrainian, Turkish, Japanese, Chinese and Korean. A page in
# another language still has its prices read, which need no word; its ratings and counts
# are blanked, as an English page's are when it prints them bare.

#: Between a figure and its scale: "4.5 out of 5", "4,5 von 5", "4,5 из 5".
OUT_OF = r"(?:out\s+of|of|von|sur|de|su|van|na|z|ze|из|з|av|af)"

#: After a figure, what makes it a rating: "4.5 stars", "4,5 Sterne", "4.5★", "4.5점".
STARS = (
    r"(?:(?:stars?|sterne?n?|étoiles?|estrellas?|stelle|stella|estrelas?|sterren|ster"
    r"|gwiazd(?:ka|ki|ek|y)?|звезд[аы]?|звёзд|зір(?:ка|ки|ок)|yıldız"
    r"|stjärn(?:a|or)|stjern(?:e|er)|hvězd(?:a|y|ičk[ay]|iček))\b"
    r"|[★⭐]|星|점)"
)

#: Before a figure, what makes it a rating: "rated 4.6", "Bewertung: 4,5", "評価4.3",
#: "5つ星のうち4.3", "평점 4.5".
RATED = (
    r"(?:(?:rated|rating|score[ds]?|bewertung|bewertet|valoración|calificación"
    r"|puntuación|valutazione|avaliação|beoordeling|waardering|ocena|hodnocení|betyg"
    r"|рейтинг|оценка|оцінка|puan|5\s+üzerinden)\b"
    r"|[★⭐]|評価|评分|評分|星|5つ星のうち|5点満点中|평점|별점|5점\s*만점에)"
)

#: What a count of reviews counts, in a language written with spaces: "3,200 ratings",
#: "1.234 Bewertungen", "120 opinii", "350 отзывов".
REVIEWS = (
    r"(?:reviews?|ratings?|votes?"
    r"|bewertungen|rezensionen|kundenbewertungen|sternebewertungen"
    r"|avis|évaluations|commentaires"
    r"|reseñas|opiniones|valoraciones|calificaciones|votos"
    r"|recensioni|valutazioni|opinioni|voti"
    r"|avaliações|comentários|opiniões"
    r"|beoordelingen|recensies"
    r"|opinii|opinie|recenzji|recenzje|ocen|oceny"
    r"|recensioner|omdömen|röster|anmeldelser|vurderinger"
    r"|hodnocení|recenzí|recenze"
    r"|отзыв(?:а|ов)?|оцен(?:ка|ки|ок)|відгук(?:и|ів)?|оцін(?:ка|ки|ок)"
    r"|değerlendirme|yorum|inceleme)"
)

#: Who or what a count of reviews counts: the reviews, or the people who wrote them
#: ("1,024 customers", "500 Käufer", "200 покупателей").
COUNTED = (
    rf"(?:{REVIEWS}|reviewers?|shoppers?|customers?|buyers?|owners?|users?"
    r"|kunden|käufer|nutzer|clients|acheteurs|utilisateurs|clientes|compradores|usuarios"
    r"|clienti|acquirenti|utenti|usuários|utilizadores|klanten|kopers|gebruikers"
    r"|klientów|kupujących|użytkowników|kunder|zákazníků|uživatelů"
    r"|покупател(?:ь|я|ей)|пользовател(?:ь|я|ей)|покупц(?:я|і|ів)|користувач(?:а|і|ів)?)"
)

#: The same in Japanese, Chinese and Korean, which need no space: straight after the
#: figure ("1,234件のレビュー", "2000条评价", "1,234개의 리뷰") ...
COUNTED_AFTER = (
    r"(?:\s*(?:(?:件|個|个|条|條|개|건|人)(?:の|의)?\s*)?(?:カスタマー)?"
    r"(?:レビュー|評価|口コミ|评价|評價|评论|評論|리뷰|평가|상품평|후기))"
)
#: ... or before it ("レビュー数 1,234", "累计评价 2000", "리뷰 1,234").
COUNTED_BEFORE = r"(?:レビュー|口コミ|评价|評價|评论|評論|리뷰|상품평|후기)"
