"""The two LLM steps (query, then products) and the clean-up after them (ADR-0004,
ADR-0088)."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, NamedTuple

from buy_agent.chat import Prompt
from buy_agent.models import (
    MAX_OPINIONS,
    QUALIFIERS,
    Offer,
    Removal,
    and_list,
    distinct_quotes,
    nothing_recorded,
)
from buy_agent.money import SCANNED_CODES, SIGNS, WORDS
from buy_agent.words import spelled, words_of

if TYPE_CHECKING:
    from collections.abc import Sequence

    from buy_agent.models import Opinion, Product, Recorder
    from buy_agent.search import SearchResult

logger = logging.getLogger(__name__)

QUERY_PROMPT = Prompt(
    system=(
        "You turn a shopper's request into one web search query that will surface "
        "actual products for sale with prices and reviews.\n"
        "Keep the shopper's constraints (budget, brand, size, use case). "
        "Add words like 'price' or 'review' when useful. "
        "Do not add constraints the shopper never mentioned. "
        "Answer with the query only, no explanation."
    ),
    human="Shopper's request: {request}",
)

EXTRACTION_PROMPT = Prompt(
    system=(
        "You extract concrete, buyable products from web search results.\n"
        "Rules:\n"
        "- Extract at most {limit} distinct products that match the shopper's request.\n"
        "- Only use facts present in the results. Never invent a price or a rating.\n"
        "- Unknown price or rating is -1; unknown review count is 0; unknown text "
        "is empty; no opinions is an empty list.\n"
        "- Ratings go on a 0-5 scale. Convert a 0-10 or percentage score first.\n"
        "- A name is a specific model, such as 'Sony WH-1000XM5'. Never an article "
        "headline, a shop name, or a category.\n"
        f"- opinions are up to {MAX_OPINIONS} short quotes saying what the product "
        "is like to own: praise, a complaint, a verdict. Copy them word for word "
        "from the results. Never write your own, and never give a product an "
        "opinion the results gave to a different one.\n"
        "\n"
        "Example of the naming rule, on an unrelated product:\n"
        "  TITLE: 9 Best Electric Kettles of 2026 | KitchenSite\n"
        "  SNIPPET: The Fellow Stagg EKG is $165 (4.6/5 from 3,200 ratings). "
        "The Bonavita Gooseneck is $80.\n"
        "  PAGE: We loved the Stagg's precise temperature control, but the "
        "handle gets warm.\n"
        "Correct: 'Fellow Stagg EKG' (price 165, rating 4.6, review_count 3200, "
        "opinions [\"We loved the Stagg's precise temperature control\", "
        "\"the handle gets warm\"]) and 'Bonavita Gooseneck' (price 80, "
        "rating -1, opinions []).\n"
        "Wrong: '9 Best Electric Kettles of 2026' or 'KitchenSite' -- those are "
        "the article and the website, not products.\n"
        "The example shows the format only. Every number and every quote you "
        "report must appear in the search results below."
    ),
    # The last words before the answer ask for the figures (ADR-0101): without them a
    # small model's greedy answer writes -1 for every one on most CPUs. Scored as
    # worded; a rewording is a new prompt, scored on every case on more than one CPU.
    human=(
        "Shopper's request: {request}\n\nSearch results:\n\n{results}\n\n"
        "Copy each product's price, rating and review count exactly as the results "
        "print them; -1 only where the results print none."
    ),
)

#: The words a roundup ranks with.
SUPERLATIVES = r"(?:best|top|cheapest|worst|greatest)"

#: A name opening on a superlative: "12 Best ...", "The 5 Best ...", "Top ...".
_SUPERLATIVE = re.compile(rf"^\s*(the\s+)?(\d+\s+)?{SUPERLATIVES}\b", re.IGNORECASE)

#: The same headline in the other languages read (ADR-0106): "Die 10 besten ...", "Les
#: meilleurs ...", "10 лучших ...", "おすすめ10選", "十大...推荐", "추천 순위".
_ROUNDUP = r"""
      ^\s*(?:die|les|los|las|le|i|gli|os|as|de|het|el|la)?\s*(?:top\s*)?(?:\d+\s+)?
      (?:besten?|meilleur(?:e?s)?|mejores?|migliori|melhores|beste|najlepsz\w*|лучш\w*
        |найкращ\w*|bästa|bedste|nejlepší)\b
    | ^\s*(?:топ|рейтинг|en\s+iyi)\b
    | \b(?:kaufberatung|ratgeber|guide\s+d['’]achat|gu[ií]a\s+de\s+compra|guida\s+all['’]acquisto
        |guia\s+de\s+compra|koopgids|poradnik\s+zakupowy|подборка)\b
    | おすすめ|オススメ|ランキング|\d+選|推荐|推薦|排行|排名|十大|盘点|盤點|추천|순위|베스트
"""

#: Article headlines the model mistakes for products.
_NOT_A_PRODUCT = re.compile(
    rf"""
      {_SUPERLATIVE.pattern}
    | \bbuy(ing)?\s+guide\b
    | ^\s*(how|why|what|which|where)\b                            # "How to choose ..."
    | \b(deals|coupons?)\b
    | {_ROUNDUP}
    """,
    re.IGNORECASE | re.VERBOSE,
)

#: What makes a name a question, in any script.
_QUESTION_MARKS = frozenset("?？¿؟")

#: Publisher credit at the end of a headline: "Sony WH-1000XM5 | AudioSite".
_SITE_SUFFIX = re.compile(r"\s+\|\s+")

#: Words models tack onto a name when copying it off a review page, in each language
#: read: "... im Test", "... recenzja", "... обзор", "... レビュー", "... 评测".
_TRAILING_NOISE = re.compile(
    r"\s*[-|:,–—]?\s*(?:\b(?:reviews?|prices?|deals?|on sale|tested|hands[- ]on|im\s+test"
    r"|testbericht|recenzja|recensione|análisis|обзор|огляд)\b"
    r"|レビュー|评测|評測|리뷰)\s*$",
    re.IGNORECASE,
)

#: Letters and digits in one token, as a model number has ("1000xm5").
_MODEL_NUMBER = re.compile(r"\b(?=[a-z0-9]*[a-z])(?=[a-z0-9]*\d)[a-z0-9]+\b", re.IGNORECASE)

#: Article titles run long.
_MAX_NAME_LENGTH = 80

#: Words that describe a product without identifying it (ADR-0008), folded as
#: :func:`buy_agent.words.words` reads a name. Beside English, the colours and joins of
#: the languages written with spaces that ``words`` has figures for (ADR-0106): no single
#: letters, which name models ("Nikon Z 6"), and no word an English name carries.
GENERIC_WORDS = frozenset(
    spelled(
        """
        a an and the with for
        wireless wired bluetooth
        headphone headphones headset earbud earbuds earphones buds
        noise cancelling canceling cancellation anc
        over on in ear ears overear onear inear
        black white silver blue red grey gray
        new latest edition version model

        und mit für kabellos kabellose schwarz weiß weiss silber blau rot grau
        et avec pour sans fil noir noire blanc blanche argent bleu rouge gris
        con para inalámbrico inalámbricos negro blanco plata azul rojo
        con senza fili nero bianco argento blu rosso grigio
        sem fio preto branco prata azul vermelho cinza
        voor draadloos draadloze zwart wit zilver blauw rood grijs
        dla bezprzewodowe bezprzewodowy czarny czarne biały białe srebrny niebieski
        czerwony szary
        och med för trådlös trådlösa svart vit silver blå röd grå
        og til trådløs trådløse hvit hvid sølv blå rød grå
        для беспроводные беспроводной черный чёрный белый серебристый синий
        красный серый
        для бездротові бездротовий чорний білий сріблястий синій червоний сірий
        ve ile için kablosuz siyah beyaz gümüş mavi kırmızı gri
        """
    ).split()
)

#: A year, alone or as a span ("1944", "1943-45", "1944 or 1945"), standing on its own
#: rather than inside a model number ("2000D", "WH-1000XM5"), a path, or a grouped or
#: decimal figure ("1,944"). Only 1800 to 2049, where products name years: outside them
#: a four-digit figure is likelier a model number ("GTX 1660", "RTX 2080") (ADR-0102).
_YEAR = re.compile(
    r"""
    (?<![\w.,/#+]) (?<!\w-)
    (?P<first>18\d\d|19\d\d|20[0-4]\d)
    (?: \s* (?:[-–—/]|\bto\b|\band\b|\bor\b) \s* (?P<last>\d{4}|\d{2}) )?
    (?!\w|[.,]\d)
    """,
    re.IGNORECASE | re.VERBOSE,
)

_MONEY_WORDS = "|".join(WORDS)
#: Read as written, as everywhere: "try 2024" is no Turkish lira.
_MONEY_CODES = "|".join(SCANNED_CODES)

#: Just before a figure, what makes it money, a measure or a label and never a year: a
#: currency, a comparison ("under 2000", "up to 2000", "for about 1900": every word
#: ``bounds`` reads a budget or a count after), the other end of a range of something
#: else ("between 1500 and 2000"), a dimension ("2560 x 1600"), or a model's label
#: ("Series 1900"). In doubt, a figure is no year, and drops nothing.
_NOT_A_YEAR_BEFORE = re.compile(
    rf"""
    (?: [{re.escape(SIGNS)}<>≤≥~]
      | (?-i:\b(?:{_MONEY_CODES}))
      | \b(?:{_MONEY_WORDS}
          |under|below|over|above|than|max|maximum|most|least|around|about|approx
          |up\s+to|(?:max|min)(?:imum)?\s+of
          |approximately|roughly|budget|between|within|for|do|od|poniżej|powyżej|około|ok
          |series|model|no|nr|type|mk|mark|gen|version|ver|part|sku|ref)
      | \d \s* (?:[-–—/x×*]|to|and|or)
    ) \.? \s* $
    """,
    re.IGNORECASE | re.VERBOSE,
)

#: Just after a figure, what makes it money, a measure or a count and never a year:
#: "2000 zł", "1500 USD", "1920 x 1080", "1800 rpm", "2000 or less", "2000+ reviews".
_NOT_A_YEAR_AFTER = re.compile(
    rf"""
    \s* (?: [{re.escape(SIGNS)}%°+]
      | (?-i:(?:{_MONEY_CODES})\b)
      | [x×*] \s* \d
      | (?:{_MONEY_WORDS}
          |w|kw|kwh|wh|mah|rpm|dpi|ppi|hz|khz|mhz|ghz|mm|cm|km|inch|inches|ft|gb|tb|mb
          |kb|mbps|gbps|kg|lb|lbs|pounds|oz|ml|cc|nits?|lm|lumens?|mph|psi|btu|va
          |watts?|pcs|pieces|mg|kcal|calories|px|cores?|threads?|max|budget
          |reviews?|reviewers?|ratings?|votes?|stars?
          |or\s+(?:less|under|below|cheaper|so))\b
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)

#: How far back the words before a figure are read: past "approximately", and spaces.
_CONTEXT = 40

#: The widest span read as years ("1939-45", "1947-1991"); a wider one is a range of
#: something else ("1800-2000" of a budget), and no year.
_WIDEST_SPAN = 50


def format_results(results: Sequence[SearchResult]) -> str:
    return "\n\n".join(
        f"[{index}]\n{result.as_prompt_block()}" for index, result in enumerate(results, start=1)
    )


def clean_name(name: str) -> str:
    """Strip the page furniture models copy along with a product name."""
    name = _SITE_SUFFIX.split(name.strip(), maxsplit=1)[0]
    name = _TRAILING_NOISE.sub("", name)
    return name.strip(" -|:,").strip()


def looks_like_a_product(name: str) -> bool:
    """Whether ``name`` reads like a product rather than the page it came from."""
    name = name.strip()
    if not name or len(name) > _MAX_NAME_LENGTH or not _QUESTION_MARKS.isdisjoint(name):
        return False
    if not _NOT_A_PRODUCT.search(name):
        return True
    if not _SUPERLATIVE.match(name):
        return False
    # Past the superlative and the next word (a category, or a brand).
    tail = _SUPERLATIVE.sub("", name, count=1).split(maxsplit=1)
    return len(tail) > 1 and bool(_MODEL_NUMBER.search(tail[1]))


def clean_products(
    products: Sequence[Product], *, record: Recorder = nothing_recorded
) -> list[Product]:
    """Tidy names and drop articles or shops reported as products (ADR-0055)."""
    kept: list[Product] = []
    discarded: list[str] = []
    for product in products:
        name = clean_name(product.name)
        if looks_like_a_product(name):
            kept.append(product.model_copy(update={"name": name}))
        else:
            discarded.append(name or product.name)
            reason = "Reads as an article or a shop, not a product."
            record(Removal(name=discarded[-1], step="clean", reason=reason))
    if discarded:
        # Count at INFO, names at DEBUG.
        logger.info("Discarded %d result(s) that were pages, not products", len(discarded))
        logger.debug("Discarded as pages, not products: %s", ", ".join(repr(n) for n in discarded))
    return kept


class _Years(NamedTuple):
    """Years as a name or a request writes them, and the first and last they cover."""

    written: str
    first: int
    last: int

    def meet(self, other: _Years) -> bool:
        return self.first <= other.last and other.first <= self.last


def _years_in(text: str) -> list[_Years]:
    """The years ``text`` names, leaving out every figure that may be something else."""
    named: list[_Years] = []
    for match in _YEAR.finditer(text):
        start, end = match.span()
        if _NOT_A_YEAR_BEFORE.search(text, max(0, start - _CONTEXT), start):
            continue
        if _NOT_A_YEAR_AFTER.match(text, end):
            continue
        first = int(match["first"])
        last = _last_year(first, match["last"])
        if last is not None:
            named.append(_Years(match.group(0), first, last))
    return named


def _last_year(first: int, written: str | None) -> int | None:
    """A span's last year: "45" after 1943 is 1945, "02" after 1998 is 2002; ``None``
    where it runs backwards or wider than years do."""
    if written is None:
        return first
    last = int(written)
    if len(written) == 2:
        last += first // 100 * 100
        if last < first:
            last += 100
    return last if first <= last <= first + _WIDEST_SPAN else None


def drop_other_years(
    products: Sequence[Product], request: str, *, record: Recorder = nothing_recorded
) -> list[Product]:
    """Drop what names only years the request does not, where it names one: "The Kuban
    1943" asked for "a Campaign book on 1944" (ADR-0102). A name naming no year stays,
    and everything does when the request names none."""
    asked = _years_in(request)
    if not asked:
        return list(products)
    wanted = " or ".join(years.written for years in asked)
    kept: list[Product] = []
    dropped: list[str] = []
    for product in products:
        named = _years_in(product.name)
        if not named or any(years.meet(other) for years in named for other in asked):
            kept.append(product)
            continue
        dropped.append(product.name)
        theirs = and_list([years.written for years in named])
        reason = f"Names {theirs}; your request names {wanted}."
        record(Removal(name=product.name, step="year", reason=reason))
    if dropped:
        # Count at INFO, names at DEBUG.
        logger.info("Dropped %d product(s) naming a year other than %s", len(dropped), wanted)
        logger.debug("Naming another year: %s", ", ".join(repr(name) for name in dropped))
    return kept


def deduplicate(
    products: Sequence[Product], limit: int, *, record: Recorder = nothing_recorded
) -> list[Product]:
    """Drop repeats, keeping the most complete entry (ADR-0055, ADR-0058)."""
    # ``dedup_key`` is costly, so it is read once per product.
    keyed: dict[bool, list[Product]] = {True: [], False: []}
    for product in products:
        keyed[bool(product.dedup_key)].append(product)
    named = [_as_a_listing(product) for product in keyed[True]]
    nameless = keyed[False]
    for product in nameless:
        reason = "The name identifies nothing."
        record(Removal(name=product.name, step="deduplicate", reason=reason))
    if nameless:
        # Count at INFO, names at DEBUG.
        logger.info("Dropped %d result(s) whose name identifies nothing", len(nameless))
        logger.debug(
            "Nothing to identify them by: %s",
            ", ".join(repr(product.name) for product in nameless),
        )
    deduped = merge_variants(named, record=record)
    merged = len(named) - len(deduped)
    if merged:
        logger.info("Merged %d duplicate listing(s)", merged)
    return deduped[:limit]


def _as_a_listing(product: Product) -> Product:
    """A listing carrying its price as its one offer: seeded after ``ground`` and
    before merging (ADR-0058)."""
    if product.price is None:
        return product
    offer = Offer.model_validate(product.model_dump(include=set(Offer.model_fields)))
    return product.model_copy(update={"offers": [offer]})


def merge_variants(
    products: Sequence[Product], *, record: Recorder = nothing_recorded
) -> list[Product]:
    """Fold together names that identify the same thing (ADR-0055), until no two left
    do: a merge keeps the shorter name, which can match an entry the longer one did not
    ("... Wireless" and "... Black" both fold into the bare name, never into each other),
    so a single pass left a repeat wherever the model listed the longer names first."""
    merged = list(products)
    while len(folded := _fold_once(merged, record)) < len(merged):
        merged = folded
    return folded


def _fold_once(products: Sequence[Product], record: Recorder) -> list[Product]:
    """Each product folded into the first earlier entry naming the same thing."""
    merged: list[Product] = []
    for product in products:
        for index, existing in enumerate(merged):
            if _same_product(existing.name, product.name):
                # The shorter name survives; the other leaves the report.
                logger.debug("Folded %r together with %r", existing.name, product.name)
                merged[index] = _combine(existing, product)
                # After the merge: ``_combine`` picks the survivor.
                kept = merged[index].name
                gone = product.name if kept != product.name else existing.name
                if gone != kept:
                    reason = f"Folded into {kept}, which names the same thing."
                    record(Removal(name=gone, step="merge", reason=reason))
                break
        else:
            merged.append(product)
    return merged


def _same_product(left: str, right: str) -> bool:
    """Whether two names differ only by descriptive words."""
    left_tokens = frozenset(words_of(left))
    right_tokens = frozenset(words_of(right))
    if not left_tokens or not right_tokens:
        return False
    if not (left_tokens <= right_tokens or right_tokens <= left_tokens):
        return False
    return (left_tokens ^ right_tokens) <= GENERIC_WORDS


#: Fields a weaker listing may fill in (ADR-0022). ``opinions`` and ``offers`` never
#: conflict, so both are kept whole by merges of their own (ADR-0042, ADR-0058).
_MERGEABLE_FIELDS = ("price", "rating", "seller", "url", "notes")


def _combine(first: Product, second: Product) -> Product:
    winner, loser = (
        (first, second) if _completeness(first) >= _completeness(second) else (second, first)
    )
    updates = _fill_gaps(winner, loser)
    updates["name"] = min(first.name, second.name, key=len)
    updates["opinions"] = _merge_opinions(winner, loser)
    updates["offers"] = _merge_offers(winner, loser)
    return winner.model_copy(update=updates)


def _merge_opinions(winner: Product, loser: Product) -> list[Opinion]:
    return distinct_quotes([*winner.opinions, *loser.opinions])


def _merge_offers(winner: Product, loser: Product) -> list[Offer]:
    """Both listings' offers, the winner's first; the headline stays the winner's."""
    seen: dict[tuple[float, str | None, str | None, str | None], Offer] = {}
    for offer in (*winner.offers, *loser.offers):
        seen.setdefault((offer.price, offer.currency, offer.seller, offer.url), offer)
    return list(seen.values())


def _fill_gaps(winner: Product, loser: Product) -> dict[str, object]:
    """The fields ``loser`` can contribute because ``winner`` left them blank."""
    updates: dict[str, object] = {}
    for figure in _MERGEABLE_FIELDS:
        qualifiers = QUALIFIERS.get(figure, ())
        ours, theirs = getattr(winner, figure), getattr(loser, figure)
        if ours is None and theirs is not None:
            # The loser's figure moves with its qualifiers (ADR-0022).
            updates[figure] = theirs
            updates.update({name: getattr(loser, name) for name in qualifiers})
        elif ours is not None and ours == theirs:
            # Same figure on both, so the loser's qualifiers describe it too.
            updates.update(
                {
                    name: getattr(loser, name)
                    for name in qualifiers
                    if getattr(winner, name) is None and getattr(loser, name) is not None
                }
            )
    return updates


def _completeness(product: Product) -> int:
    return sum(
        value is not None
        for value in (product.price, product.rating, product.review_count, product.url)
    )
