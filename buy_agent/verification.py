"""Check extracted products against their source text (ADR-0006, ADR-0017, ADR-0024,
ADR-0025, ADR-0090, ADR-0099, ADR-0100)."""

from __future__ import annotations

import logging
import re
from itertools import pairwise
from typing import TYPE_CHECKING

from buy_agent.extraction import GENERIC_WORDS, SUPERLATIVES
from buy_agent.models import (
    JUDGEMENT,
    QUALIFIERS,
    STANDING_PHRASES,
    Removal,
    nothing_recorded,
)
from buy_agent.money import plain_figures
from buy_agent.words import (
    COUNTED,
    COUNTED_AFTER,
    COUNTED_BEFORE,
    OUT_OF,
    RATED,
    STARS,
    words_of,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from buy_agent.models import Opinion, Product, Recorder
    from buy_agent.search import SearchResult

logger = logging.getLogger(__name__)

#: Share of a name's distinctive words that must appear in the sources.
NAME_COVERAGE = 0.6

#: A quote is matched as overlapping runs of this many words, most of which must be found.
_QUOTE_WINDOW = 5
_QUOTE_COVERAGE = 0.6

#: A rating counts only beside its scale, in any language ``words`` reads (ADR-0106):
#: "4.3/5", "4.3 stars", "4,3 von 5 Sternen", "rated 4.3", "5つ星のうち4.3".
_RATING_AFTER = rf"(?:\s*(?:/\s*5\b|{OUT_OF}\s+5\b)|[\s-]*{STARS})"
#: A generous gap, for "rated a solid 4.6".
_RATING_BEFORE = rf"{RATED}(?![^\d]{{0,12}}{SUPERLATIVES}\b)[^\d]{{0,12}}"
_RATING_OUT_OF_TEN = rf"\s*(?:/\s*10\b|{OUT_OF}\s+10\b)"

#: A review count counts only beside who is counted: bare, "720" matches "WH-CH720N".
#: Two words of room: "1,024 verified customer reviews"; none in a script without
#: spaces: "1,234件のレビュー".
_COUNT_AFTER = rf"(?:\s+(?:\w+\s+){{0,2}}{COUNTED}\b|{COUNTED_AFTER})"
#: The same gap :data:`_RATING_BEFORE` leaves, for "Reviews (3,200)".
_COUNT_BEFORE = rf"(?:{COUNTED}\b|{COUNTED_BEFORE})[^\d]{{0,12}}"

#: Any rating or count of reviews, as :func:`mentions_rating` and
#: :func:`mentions_review_count` read one: what a quote restating figures prints.
_STATED_FIGURE = re.compile(
    rf"\d{_RATING_AFTER}|{_RATING_BEFORE}\d|\d{_COUNT_AFTER}|{_COUNT_BEFORE}\d", re.IGNORECASE
)


def build_haystack(results: Sequence[SearchResult]) -> str:
    """All the text the model was shown, numbers normalised."""
    return plain_figures(
        " ".join(f"{result.title} {result.snippet} {result.content}" for result in results)
    )


def mentions_number(haystack: str, value: float) -> bool:
    """Whether ``value`` appears in ``haystack`` as a standalone number: "129.00" backs
    129, and "129.99" does not."""
    literal = _as_literal(value)
    pattern = rf"(?<![\d.]){re.escape(literal)}{_same_figure(literal)}"
    return re.search(pattern, haystack) is not None


def _as_literal(value: float) -> str:
    """As a page writes it: 129.0 -> "129"."""
    return f"{value:.0f}" if float(value).is_integer() else f"{value:.10g}"


def _same_figure(literal: str) -> str:
    """What may follow ``literal`` and still be the same figure: trailing zeros."""
    zeros = r"0*" if "." in literal else r"(?:\.0+)?"
    return rf"{zeros}(?!\.?\d)"


def mentions_rating(haystack: str, value: float) -> bool:
    """Whether ``value`` appears in ``haystack`` written as a rating."""
    literal = _as_literal(value)
    figure = rf"{re.escape(literal)}{_same_figure(literal)}"
    after = rf"(?<![\d.]){figure}{_RATING_AFTER}"
    before = rf"{_RATING_BEFORE}{figure}(?!{_RATING_OUT_OF_TEN})(?!\s*{SUPERLATIVES}\b)"
    return bool(
        re.search(after, haystack, re.IGNORECASE)
        or re.search(before, haystack, re.IGNORECASE)
    )


def mentions_review_count(haystack: str, value: float) -> bool:
    """Whether ``value`` appears in ``haystack`` written as a count of reviews."""
    literal = _as_literal(value)
    figure = rf"(?<![\d.]){re.escape(literal)}(?!\d)"
    return bool(
        re.search(rf"{figure}{_COUNT_AFTER}", haystack, re.IGNORECASE)
        or re.search(rf"{_COUNT_BEFORE}{figure}", haystack, re.IGNORECASE)
    )


def distinctive_words(name: str) -> list[str]:
    """The words of ``name`` that identify something rather than describe it."""
    return [token for token in words_of(name) if token not in GENERIC_WORDS]


def word_coverage(tokens: Sequence[str], text: str) -> float:
    """Share of ``tokens`` appearing in ``text`` as words of their own."""
    return _coverage(tokens, frozenset(words_of(text)))


def _coverage(tokens: Sequence[str], words: frozenset[str]) -> float:
    return sum(token in words for token in tokens) / len(tokens) if tokens else 0.0


def _model_numbers(words: Iterable[str]) -> set[str]:
    """The words of a name with a digit in them: what tells one model from the next."""
    return {word for word in words if any(character.isdigit() for character in word)}


def mentions_name(haystack: str, name: str) -> bool:
    """Whether the distinctive words of ``name`` appear in ``haystack``, its model
    numbers every one: the 0.6 bar alone let "WH-1000XM6" pass on a page about the XM5,
    borrowing its figures, link and quotes (ADR-0099, ADR-0100)."""
    tokens = distinctive_words(name)
    written = words_of(haystack)
    printed = frozenset(written)
    numbers = _model_numbers(tokens)
    if not numbers <= printed:
        # Spelt across two words is the same number: "16GB" printed as "16 GB".
        printed |= numbers & {first + second for first, second in pairwise(written)}
        # And the other way round: "256 GB" named, "256GB" printed (ADR-0100).
        printed |= _run_together(words_of(name), numbers - printed, printed)
    return numbers <= printed and _coverage(tokens, printed) >= NAME_COVERAGE


def _run_together(
    named: Sequence[str], missing: set[str], printed: frozenset[str]
) -> set[str]:
    """The ``missing`` numbers of a name the pages print run together with the name's
    word beside them: "256" of "256 GB", on a page printing "256GB" (ADR-0100)."""
    found: set[str] = set()
    for first, second in pairwise(named):
        if first + second in printed:
            found |= missing & {first, second}
    return found


def drop_ungrounded(
    products: Sequence[Product], haystack: str, *, record: Recorder = nothing_recorded
) -> list[Product]:
    """Remove products ``haystack`` never mentions."""
    kept: list[Product] = []
    dropped: list[str] = []
    for product in products:
        if mentions_name(haystack, product.name):
            kept.append(product)
        else:
            dropped.append(product.name)
            reason = "No page that was searched mentions it."
            record(Removal(name=product.name, step="ground", reason=reason))

    if dropped:
        logger.info("Dropped %d product(s) absent from the search results", len(dropped))
        logger.debug(
            "Absent from the search results: %s", ", ".join(repr(name) for name in dropped)
        )
    return kept


def ground(
    products: Sequence[Product],
    results: Sequence[SearchResult],
    *,
    record: Recorder = nothing_recorded,
) -> list[Product]:
    """Keep only the products, figures, quotes and links the sources support. Only a
    dropped product is recorded; blanked fields show on the card (ADR-0055)."""
    haystack = build_haystack(results)
    kept = verify_numbers(drop_ungrounded(products, haystack, record=record), haystack)
    kept = verify_standing(kept, results)
    return attribute_sources(verify_opinions(kept, results), results)


def source_urls(results: Sequence[SearchResult]) -> set[str]:
    return {result.url for result in results if result.url}


def _page_haystacks(results: Sequence[SearchResult]) -> list[tuple[str | None, str]]:
    """Each result as its URL and the text that page printed (ADR-0042)."""
    return [(result.url or None, build_haystack([result])) for result in results]


def attribute_sources(
    products: Sequence[Product], results: Sequence[SearchResult]
) -> list[Product]:
    """Point each product at a searched page that mentions it (ADR-0017)."""
    known = source_urls(results)
    pages = [(url, text) for url, text in _page_haystacks(results) if url]

    attributed: list[Product] = []
    invented = 0
    for product in products:
        url = product.url if product.url in known else None
        if url is None:
            if product.url:
                invented += 1
                logger.debug("Never searched: %r for %r", product.url, product.name)
            url = next((page for page, text in pages if mentions_name(text, product.name)), None)
        attributed.append(
            product if url == product.url else product.model_copy(update={"url": url})
        )

    if invented:
        logger.info("Dropped %d link(s) to pages that were never searched", invented)
    return attributed


_GROUNDED_FIGURES: tuple[tuple[str, Callable[[str, float], bool]], ...] = (
    ("price", mentions_number),
    ("rating", mentions_rating),
    ("review_count", mentions_review_count),
)


def verify_numbers(products: Sequence[Product], haystack: str) -> list[Product]:
    """Blank out any price, rating or review count ``haystack`` does not contain."""
    verified: list[Product] = []
    dropped = 0

    for product in products:
        updates: dict[str, None] = {}
        for figure, supported in _GROUNDED_FIGURES:
            value = getattr(product, figure)
            if value is not None and not supported(haystack, value):
                updates[figure] = None
                # Only those it carries, so the DEBUG line names what went.
                carried = QUALIFIERS.get(figure, ())
                updates.update(dict.fromkeys(n for n in carried if getattr(product, n) is not None))

        if updates:
            dropped += 1
            logger.debug("Unsupported %s for %r", "/".join(sorted(updates)), product.name)
        verified.append(product.model_copy(update=updates) if updates else product)

    if dropped:
        logger.info("Dropped unsupported figures on %d product(s)", dropped)
    return verified


def mentions_standing(haystack: str, value: str) -> bool:
    """Whether ``haystack`` says a listing is ``value``: "in stock", "refurbished"."""
    return re.search(STANDING_PHRASES[value], haystack, re.IGNORECASE) is not None


_STANDINGS = ("availability", "condition")


def verify_standing(
    products: Sequence[Product], results: Sequence[SearchResult]
) -> list[Product]:
    """Blank a stock or condition no page about the product prints (ADR-0079)."""
    pages = _page_haystacks(results)
    verified: list[Product] = []
    dropped = 0

    for product in products:
        said = {field: getattr(product, field) for field in _STANDINGS}
        if not any(said.values()):
            verified.append(product)
            continue
        mine = [text for _url, text in pages if mentions_name(text, product.name)]
        updates: dict[str, None] = {
            field: None
            for field, value in said.items()
            if value and not any(mentions_standing(text, value) for text in mine)
        }
        if updates:
            dropped += 1
            logger.debug("Unsupported %s for %r", "/".join(sorted(updates)), product.name)
        verified.append(product.model_copy(update=updates) if updates else product)

    if dropped:
        logger.info("Dropped an unsupported stock or condition on %d product(s)", dropped)
    return verified


def running_words(text: str) -> str:
    """``text`` as its words, one space apart: what a quote is matched as."""
    return " ".join(words_of(text))


def _runs(words: list[str]) -> list[str]:
    """Overlapping runs of :data:`_QUOTE_WINDOW` words, or the whole of a shorter quote."""
    return [
        " ".join(words[start : start + _QUOTE_WINDOW])
        for start in range(max(1, len(words) - _QUOTE_WINDOW + 1))
    ]


def quotes_sources(haystack_words: str, quote: str) -> bool:
    """Whether ``quote`` reads as running text out of ``haystack_words``."""
    words = running_words(quote).split()
    if not words:
        return False
    padded = f" {haystack_words} "
    runs = _runs(words)
    return sum(f" {run} " in padded for run in runs) / len(runs) >= _QUOTE_COVERAGE


def judges(quote: str) -> bool:
    """Whether ``quote`` passes judgement, rather than restating a rating or a count of
    reviews that grounding checks as a figure (ADR-0090)."""
    return bool(JUDGEMENT.search(quote)) or not _STATED_FIGURE.search(plain_figures(quote))


def said_of(text: str, quote: str, name: str, names: Sequence[str]) -> bool:
    """Whether ``text`` prints ``quote`` where it is talking about ``name``: the nearest
    line naming any of ``names``, at or above the line holding most of the quote, names
    this one (ADR-0090)."""
    lines = text.split("\n")
    runs = _runs(running_words(quote).split())
    held = [sum(f" {run} " in f" {running_words(line)} " for run in runs) for line in lines]
    for line in reversed(lines[: held.index(max(held)) + 1]):
        named = [other for other in names if mentions_name(line, other)]
        if named:
            return name in named
    return False


def verify_opinions(
    products: Sequence[Product], results: Sequence[SearchResult]
) -> list[Product]:
    """Keep the quotes that judge, which a page about this product printed where it was
    talking about this product, with that page (ADR-0024, ADR-0042, ADR-0090)."""
    pages = [(url, text, running_words(text)) for url, text in _page_haystacks(results)]
    names = [product.name for product in products]
    verified: list[Product] = []
    dropped = 0

    for product in products:
        mine = [
            (url, text, words) for url, text, words in pages if mentions_name(text, product.name)
        ]
        kept: list[Opinion] = []
        for opinion in product.opinions:
            if not judges(opinion.text):
                continue
            # The first page printing it about this product; its URL may be ``None``.
            for url, text, words in mine:
                if quotes_sources(words, opinion.text) and said_of(
                    text, opinion.text, product.name, names
                ):
                    kept.append(opinion.model_copy(update={"url": url}))
                    break

        if len(kept) != len(product.opinions):
            dropped += len(product.opinions) - len(kept)
            logger.debug("Unsupported opinion(s) for %r", product.name)
        verified.append(product.model_copy(update={"opinions": kept}))

    if dropped:
        logger.info("Dropped %d opinion(s) no page passed on that product", dropped)
    return verified
