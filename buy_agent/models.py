"""Data models (ADR-0004)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from math import isfinite
from typing import TYPE_CHECKING, Annotated, Literal, TypeAlias, cast, get_args

from pydantic import BaseModel, Field

from buy_agent.money import amount_label, code_for
from buy_agent.words import spelled

if TYPE_CHECKING:
    from collections.abc import Callable

_UNKNOWN_NUMBER = -1.0
_WHITESPACE = re.compile(r"\s+")

MAX_OPINIONS = 3

#: Longer than this is a retelling, not a quote.
_MAX_OPINION_LENGTH = 240

#: Whether a listing can be bought now, and what state it comes in (ADR-0079).
Availability: TypeAlias = Literal["in stock", "out of stock"]
Condition: TypeAlias = Literal["new", "used", "refurbished"]

#: The shopper's limits, by setting: what ``Constraints`` marks a product it kept but
#: could not check against (ADR-0097).
Limit: TypeAlias = Literal["max_price", "min_rating", "min_reviews"]

#: How a page prints each standing: what grounding looks for and ``fetch`` keeps. "New"
#: and "used" alone are everywhere ("new for 2026", "used it daily"), so each needs the
#: words that make it a listing's condition -- in every language ``words`` reads figures
#: in (ADR-0106), each phrase refusing the negation its language puts before it
#: ("nicht auf Lager", "нет в наличии") or after it ("在庫ありません").
STANDING_PHRASES: dict[str, str] = {
    "in stock": "|".join(
        (
            r"(?<!not )(?<!no longer )\bin[-\s]stock\b|\bavailable\s+now\b",
            r"(?<!nicht )\bauf\s+lager\b|(?<!nicht )\bvorrätig\b|\bsofort\s+lieferbar\b",
            r"(?<!pas )(?<!plus )(?<!no hay )\ben\s+stock\b|\ben\s+existencias?\b",
            r"\bdisponibilità\s+immediata\b|(?<!sem )\bem\s+estoque\b",
            r"(?<!niet )\bop\s+voorraad\b",
            r"(?<!brak )(?<!nie ma )\b(?:na\s+stanie|w\s+magazynie)\b",
            r"(?<!není )\bskladem\b",
            r"(?<!ej )(?<!inte )\bi\s+lager\b|(?<!ikke )\bp[åa]\s+lager\b",
            r"(?<!нет )\bв\s+наличии\b|(?<!немає )\bв\s+наявності\b",
            r"\bstokta\s+(?:var|mevcut)\b",
            r"在庫あり(?!ませ)|在庫有り|(?<![没無无])有货|(?<![没無无])有貨|(?<![無无])现货|(?<![無无])現貨",
            r"재고\s*있음",
        )
    ),
    "out of stock": "|".join(
        (
            r"\bout[-\s]of[-\s]stock\b|\bsold[-\s]out\b|\bcurrently\s+unavailable\b"
            r"|\bnot\s+in\s+stock\b|\bno\s+longer\s+available\b|\bdiscontinued\b",
            r"\bnicht\s+(?:auf\s+lager|vorrätig|lieferbar|verfügbar)\b|\bausverkauft\b",
            r"\b(?:pas|plus)\s+en\s+stock\b|\brupture\s+de\s+stock\b|\bépuisée?s?\b",
            r"\bagotad[oa]s?\b|\bsin\s+(?:stock|existencias)\b|\besaurit[oa]\b",
            r"\besgotad[oa]s?\b|\bsem\s+estoque\b",
            r"\bniet\s+op\s+voorraad\b|\buitverkocht\b",
            r"\bniedostępn[yae]\b|\bbrak\s+(?:na\s+stanie|w\s+magazynie|towaru)\b",
            r"\bwyprzedan[yae]\b|\bnení\s+skladem\b|\bvyprodáno\b",
            r"\b(?:ej|inte)\s+i\s+lager\b|\bslutsåld\b|\bikke\s+p[åa]\s+lager\b",
            r"\budsolgt\b|\butsolgt\b",
            r"\bнет\s+в\s+наличии\b|\bнемає\s+в\s+наявності\b|\bstokta\s+yok\b|\btükendi\b",
            r"在庫切れ|在庫なし|在庫ありません|売り切れ|品切れ|缺货|缺貨|售罄|无货|無貨|已售完",
            r"품절|재고\s*없음",
        )
    ),
    "new": "|".join(
        (
            r"\bbrand[-\s]new\b|\bcondition:?\s+new\b|\bnew\s+condition\b"
            r"|\bfactory[-\s]sealed\b",
            r"\bzustand:?\s+neu\b|\bneuware\b|\bfabrikneu\b|\boriginalverpackt\b",
            r"\bétat\s*:?\s*neuf\b|\bneuf\s+sous\s+blister\b",
            r"\b(?:estado|condición)\s*:?\s*nuevo\b|\bnuevo\s+a\s+estrenar\b",
            r"\b(?:condizioni|stato)\s*:?\s*nuovo\b|\b(?:estado|condição)\s*:?\s*novo\b",
            r"\bstaat\s*:?\s*nieuw\b|\bstan\s*:?\s*nowy\b|\bfabrycznie\s+now[yae]\b",
            r"\bstav\s*:?\s*nový\b|\bskick\s*:?\s*ny\b",
            r"\bсостояние\s*:?\s*нов(?:ое|ый|ая)\b|\bстан\s*:?\s*нов(?:ий|е|а)\b",
            r"\bsıfır\s+ürün\b",
            r"新品(?!同様)|全新|새\s*상품|새\s*제품|미개봉",
        )
    ),
    "used": "|".join(
        (
            r"\bpre[-\s]?owned\b|\bsecond[-\s]?hand\b|\bcondition:?\s+used\b"
            r"|\bused\s+condition\b"
            r"|\bused\s*[-(:]\s*(?:like\s+new|very\s+good|good|acceptable)\b",
            r"\bzustand:?\s+gebraucht\b|\bgebrauchtware\b"
            r"|\bgebraucht\s*[-(:]\s*(?:wie\s+neu|sehr\s+gut|gut|akzeptabel)\b",
            r"\bd['’]occasion\b|\bde\s+segunda\s+mano\b|\bdi\s+seconda\s+mano\b",
            r"\bde\s+segunda\s+mão\b|\bseminovo\b|\btweedehands\b",
            r"\bz\s+drugiej\s+ręki\b|\bstan\s*:?\s*używany\b|\bbegagnad\b",
            r"\bб/у\b|\bб/в\b|\bподержанн(?:ый|ая|ое|ые)\b|\bikinci\s+el\b",
            r"中古|新品同様|二手|중고",
        )
    ),
    "refurbished": "|".join(
        (
            r"\brefurbished\b|\brenewed\b|\breconditioned\b",
            r"\bgeneralüberholt\b|\breconditionnée?s?\b|\breacondicionad[oa]s?\b",
            r"\bricondizionat[oaie]\b|\brecondicionad[oa]s?\b|\bodnowion[yae]\b",
            r"\bgereviseerd\b|\brepasovan[ýáé]\b|\bвосстановленн(?:ый|ая|ое|ые)\b",
            r"\bвідновлен(?:ий|а|е|і)\b|\byenilenmiş\b",
            r"整備済み|整備品|再生品|翻新|官翻|리퍼",
        )
    ),
}

#: How a page judges a product rather than prices it: the lines ``fetch`` keeps as
#: opinions, and what a quote restating a rating or a count needs to be one (ADR-0024,
#: ADR-0090).
JUDGEMENT = re.compile(
    r"""
      # Plural only: a singular "pro" is half the products on the page
      # ("AirPods Pro"), while "pros and cons" is nobody's model name.
      \b(?:pros|cons|downsides?|drawbacks?|upsides?|complaints?|verdict)\b
    | \b(?:we|i|reviewers?|testers?|owners?|users?|buyers?|critics?)\s+
      (?:\w+\s+){0,2}?
      (?:like[ds]?|love[ds]?|hate[ds]?|found|felt|prefer(?:red)?|praise[ds]?
        |complain(?:ed|ing)?|noticed|report(?:ed)?|recommend(?:ed)?|wish(?:ed)?)\b
    | \b(?:in\s+(?:our|my)\s+tests?|hands[-\s]on|bottom\s+line|tested\s+by)\b
    | \b(?:comfortable|uncomfortable|impressive|disappointing|excellent|superb
        |mediocre|flimsy|sturdy|durable|underwhelming|outstanding|punchy|muddy
        |boomy|tinny|harsh|roomy|cramped)\b
    | \bbest\s+(?:for|value|overall)\b
    | \bworth\s+(?:it|the)\b
    | \bvalue\s+for\s+money\b
    | \b(?:highly\s+)?recommend(?:ed|s)?\b

    # The same judgement in the other languages read (ADR-0106): pros and cons, a
    # verdict, praise or a complaint, value for money, a recommendation.
    | \b(?:vorteile|nachteile|fazit|testurteil|bequem\w*|unbequem\w*|beeindruckend\w*
        |enttäuschend\w*|hervorragend\w*|ausgezeichnet\w*|empfehlenswert\w*|empfehlen
        |preis[-\s]leistungs?[-\s]?verhältnis)\b
    | \b(?:avantages|inconvénients|points\s+forts|points\s+faibles|notre\s+avis
        |confortables?|inconfortables?|impressionnante?s?|décevante?s?|médiocres?
        |rapport\s+qualité[-\s]prix|recommandée?s?|(?:je|nous)\s+recommandons
        |je\s+recommande)\b
    | \b(?:ventajas|desventajas|inconvenientes|veredicto|cómod[oa]s?|incómod[oa]s?
        |impresionantes?|decepcionantes?|excelentes?|relación\s+calidad[-\s]precio
        |recomendad[oa]s?|recomiendo|recomendamos)\b
    | \b(?:pregi|difetti|verdetto|comod[oaie]|scomod[oaie]|impressionant[ei]
        |deludent[ei]|eccellent[ei]|rapporto\s+qualità[-\s]prezzo|consigliat[oaie]
        |consiglio)\b
    | \b(?:vantagens|desvantagens|veredito|confortáve(?:l|is)|desconfortáve(?:l|is)
        |decepcionantes?|custo[-\s]benefício|recomendo)\b
    | \b(?:voordelen|nadelen|pluspunten|minpunten|oordeel|comfortabele?|oncomfortabele?
        |indrukwekkende?|teleurstellende?|uitstekende?|aanrader|aanbevolen)\b
    | \b(?:zalety|wady|werdykt|plusy|minusy|wygodn[eyaią]|niewygodn[eyaią]
        |rozczarowując[eyaią]|świetn[eyaią]|doskonał[eyaią]|polecam|polecamy
        |godn[ey]\s+polecenia|stosunek\s+jakości\s+do\s+ceny)\b
    | \b(?:klady|zápory|výhody|nevýhody|pohodln[ýáé]|nepohodln[ýáé]|výborn[ýáé]
        |skvěl[ýáé]|doporučuji|doporučujeme)\b
    | \b(?:fördelar|nackdelar|omdöme|bekväma?|obekväma?|imponerande|utmärkta?
        |rekommenderas|rekommenderar|prisvärda?|fordele|ulemper|fordeler|behagelige?
        |ubehagelige?|imponerende|skuffende|fremragende|utmerket|anbefales|anbefaler)\b
    | \b(?:достоинства|недостатки|плюсы|минусы|вердикт|удобн(?:ые|ый|ая|ое)
        |неудобн(?:ые|ый|ая|ое)|отличн(?:ые|ый|ая|ое)|превосходн(?:ые|ый|ая|ое)
        |разочаровывающ\w*|впечатляющ\w*|рекомендую|рекомендуем|советую)\b
    | \b(?:переваги|недоліки|плюси|мінуси|зручн(?:і|ий|а|е)|незручн(?:і|ий|а|е)
        |чудов(?:і|ий|а|е)|рекомендую|рекомендуємо)\b
    | \b(?:artıları|eksileri|avantajları|dezavantajları|etkileyici|mükemmel|harika
        |tavsiye\s+ederim|fiyat[-/\s]performans)\b
    | メリット|デメリット|良い点|悪い点|気になる点|長所|短所|総評|快適|満足|不満|残念
    | 素晴らしい|使いやすい|使いにくい|コスパ|おすすめ(?:です|します|できる)
    | 优点|缺点|優點|缺點|值得买|值得買|性价比|性價比|舒适|舒適|失望|出色|满意|滿意
    | 不满|不滿|好评|好評|差评|差評|推荐购买|推薦購買
    | 장점|단점|총평|만족|불만|실망|편안|훌륭|가성비|추천합니다
    """,
    re.IGNORECASE | re.VERBOSE,
)
#: What a model may write for each standing, folded; anything else is unknown.
_STANDING_SPELLINGS: dict[str, str] = {
    spelling: standing
    for standing, spellings in {
        # Beside English, the word a page in another language read prints (ADR-0106).
        "in stock": (
            "in stock|in-stock|instock|available|auf lager|vorrätig|en stock|disponible"
            "|en existencia|disponibile|em estoque|disponível|op voorraad|na stanie"
            "|dostępny|skladem|i lager|på lager|в наличии|в наявності|stokta var"
            "|在庫あり|有货|有貨|现货|現貨|재고 있음"
        ),
        "out of stock": (
            "out of stock|out-of-stock|outofstock|sold out|unavailable|discontinued"
            "|nicht auf lager|nicht vorrätig|ausverkauft|rupture de stock|épuisé|agotado"
            "|sin stock|esaurito|esgotado|uitverkocht|niet op voorraad|niedostępny"
            "|brak na stanie|není skladem|vyprodáno|slutsåld|udsolgt|utsolgt"
            "|нет в наличии|немає в наявності|stokta yok|tükendi"
            "|在庫切れ|在庫なし|売り切れ|品切れ|缺货|缺貨|售罄|无货|無貨|품절|재고 없음"
        ),
        "new": "new|brand new|neu|neuf|nuevo|nuovo|novo|nieuw|nowy|nový|ny|новый|новий|yeni"
        "|新品|全新|새상품|새 상품",
        "used": (
            "used|pre-owned|preowned|second-hand|secondhand|gebraucht|d'occasion|occasion"
            "|usado|usato|gebruikt|tweedehands|używany|použitý|begagnad|б/у|б/в"
            "|подержанный|вживаний|ikinci el|中古|二手|중고"
        ),
        "refurbished": (
            "refurbished|renewed|reconditioned|generalüberholt|reconditionné"
            "|reacondicionado|ricondizionato|recondicionado|gereviseerd|odnowiony"
            "|repasovaný|восстановленный|відновлений|yenilenmiş|整備済み|整備品|翻新|리퍼"
        ),
    }.items()
    for spelling in spellings.split("|")
}


class ExtractedProduct(BaseModel):
    """One product as read out of the search results by the LLM."""

    name: Annotated[str, Field(description="Product name including brand and model.")]
    price: Annotated[
        float,
        Field(description="Numeric price without currency symbol. Use -1 if unknown."),
    ] = _UNKNOWN_NUMBER
    currency: Annotated[
        str, Field(description="ISO currency code such as USD or EUR. Empty if unknown.")
    ] = ""
    rating: Annotated[
        float, Field(description="Average review score on a 0-5 scale. Use -1 if unknown.")
    ] = _UNKNOWN_NUMBER
    review_count: Annotated[
        int, Field(description="Number of reviews the rating is based on. Use 0 if unknown.")
    ] = 0
    seller: Annotated[
        str, Field(description="Shop or site offering it, e.g. Amazon. Empty if unknown.")
    ] = ""
    url: Annotated[
        str, Field(description="Link to the product or the page it was found on.")
    ] = ""
    notes: Annotated[
        str, Field(description="One short sentence on what stands out about this product.")
    ] = ""
    availability: Annotated[
        str,
        Field(description='"in stock" or "out of stock", as the results say. Empty if unknown.'),
    ] = ""
    condition: Annotated[
        str,
        Field(
            description='"new", "used" or "refurbished", as the results say. Empty if unknown.'
        ),
    ] = ""
    opinions: Annotated[
        list[str],
        Field(
            description=(
                "Up to 3 short quotes, copied word for word from the results, saying "
                "what this product is like to own -- praise, complaints, a verdict. "
                "Empty list if the results give no opinion about it."
            )
        ),
    ] = []

    def to_product(self) -> Product:
        """Sentinels back into ``None``; a qualifier never outlives its figure."""
        rating = self.rating if 0 <= self.rating <= 5 else None
        # ``> 0``: models also write 0 for unknown, and "$0 shipping" would ground it.
        price = self.price if isfinite(self.price) and self.price > 0 else None
        return Product(
            name=_clean(self.name),
            price=price,
            currency=code_for(self.currency) if price is not None else None,
            # A listing's standing describes its price, and goes with it (ADR-0022).
            availability=_availability(self.availability) if price is not None else None,
            condition=_condition(self.condition) if price is not None else None,
            rating=rating,
            review_count=(
                self.review_count if rating is not None and self.review_count > 0 else None
            ),
            seller=_clean(self.seller) or None,
            url=_clean(self.url) or None,
            notes=_clean(self.notes) or None,
            opinions=_quotes(self.opinions),
        )


class Opinion(BaseModel):
    """A quote about a product, and the page that printed it (ADR-0025, ADR-0042,
    ADR-0017)."""

    text: str
    url: str | None = None


class Offer(BaseModel):
    """One listing's price, currency, shop and page, kept whole by merges (ADR-0058)."""

    price: float
    currency: str | None = None
    seller: str | None = None
    url: str | None = None
    availability: Availability | None = None
    condition: Condition | None = None


class ProductList(BaseModel):
    """Ollama's structured output needs a JSON object at the root."""

    # One product at least is asked of the grammar, not of the reader: a small model
    # closes the list on a figure it cannot write as a number ("279,00 €"), so whether
    # nothing was found is Python's call, and an empty answer still reads (ADR-0089).
    products: Annotated[
        list[ExtractedProduct],
        Field(
            description="The products found in the search results.",
            json_schema_extra={"minItems": 1},
        ),
    ] = []


class SearchQuery(BaseModel):
    """The query the LLM rewrites the request into."""

    query: Annotated[
        str, Field(description="A web search query likely to surface products for sale.")
    ]


class Product(BaseModel):
    """A product candidate, with unknown fields left as ``None``."""

    name: str
    price: Annotated[float | None, Field(allow_inf_nan=False)] = None
    currency: str | None = None
    #: The headline listing's, grounded as its price is and blanked with it (ADR-0079).
    availability: Availability | None = None
    condition: Condition | None = None
    rating: Annotated[float | None, Field(allow_inf_nan=False, ge=0, le=5)] = None
    review_count: int | None = None
    seller: str | None = None
    url: str | None = None
    opinions: list[Opinion] = []
    #: Every priced listing, the headline among them; seeded by ``deduplicate``.
    offers: list[Offer] = []
    notes: str | None = None
    #: The limits set for the run that had no figure to check this product by, which
    #: kept it (ADR-0039) and rank it after those they could check (ADR-0097).
    unchecked: list[Limit] = []

    @property
    def dedup_key(self) -> str:
        return dedup_key(self.name)

    def price_label(self) -> str:
        return price_label(self.price, self.currency)

    def rating_label(self) -> str:
        if self.rating is None:
            return "unrated"
        reviews = f" ({self.review_count:,} reviews)" if self.review_count else ""
        return f"{self.rating:.1f}/5{reviews}"

    def listing_label(self) -> str | None:
        """ "In stock, refurbished", or ``None`` where no page said either (ADR-0079)."""
        said = [value for value in (self.availability, self.condition) if value]
        return ", ".join(said).capitalize() if said else None

    def offers_label(self) -> str | None:
        """The spread of listings' prices in the headline's currency, with the others
        counted and said to be elsewhere; ``None`` for fewer than two (ADR-0058)."""
        if len(self.offers) < 2:
            return None
        listings = f"{len(self.offers)} listings"
        placed = sorted(offer.price for offer in self.offers if offer.currency == self.currency)
        if not placed:
            return listings
        spread = (
            amount_label(placed[0], self.currency)
            if placed[0] == placed[-1]
            else f"{placed[0]:,.2f}-{amount_label(placed[-1], self.currency)}"
        )
        elsewhere = [offer.currency for offer in self.offers if offer.currency != self.currency]
        if not elsewhere:
            return f"{listings}, {spread}"
        # Said, not only counted: "2 listings, 749.00 USD" read as two shops at 749.00.
        codes = set(elsewhere)
        if codes == {None}:
            where = "with no currency printed"
        elif len(codes) == 1:
            where = f"in {codes.pop()}"
        else:
            where = "in other currencies"
        return f"{listings}: {spread}, and {len(elsewhere)} {where}"


#: Fields that describe another field, and move with it (ADR-0022).
QUALIFIERS: dict[str, tuple[str, ...]] = {
    "price": ("currency", "availability", "condition"),
    "rating": ("review_count",),
}


def dominant_currency(products: Iterable[Product], named: str | None = None) -> str | None:
    """``named`` if given (ADR-0056), else the majority of priced products' (ADR-0043)."""
    if named:
        return named
    counted = Counter(
        product.currency
        for product in products
        # A currency with no price describes nothing (ADR-0022).
        if product.price is not None and product.currency is not None
    )
    # Stable, so equal counts stay in first-seen order.
    return counted.most_common(1)[0][0] if counted else None


def comparable_price(product: Product, currency: str | None) -> float | None:
    """``product``'s price if it is on this run's scale, else ``None`` (ADR-0043)."""
    on_the_scale = currency is None or product.currency in (None, currency)
    return product.price if on_the_scale else None


class ScoreParts(BaseModel):
    """What one product's blended score is made of, a share per criterion (ADR-0041)."""

    rating: float
    popularity: float
    price: float
    total: float
    #: The criteria scored for want of a figure: ``NEUTRAL``, or for a price the
    #: dearest placed price's share (ADR-0096).
    neutral: list[str] = []


class RankedProduct(BaseModel):
    """A product, the score it was sorted by, and what that score is made of."""

    product: Product
    breakdown: ScoreParts
    rank: int
    #: The currency the set was ranked in, which a re-sort or a payment reuses rather
    #: than voting again (ADR-0056).
    scale: str | None = None

    @property
    def score(self) -> float:
        return self.breakdown.total


class Removal(BaseModel):
    """One candidate that left the report, and what took it out (ADR-0055)."""

    name: str
    step: str
    #: The sentence the browser shows.
    reason: str


#: How a step reports what it removed, beside returning survivors (ADR-0055).
Recorder: TypeAlias = "Callable[[Removal], None]"


def nothing_recorded(_removal: Removal) -> None:
    """The default recorder."""


def dedup_key(name: str) -> str:
    """A name modulo case, punctuation, spacing and optional diacritics, in any script
    (ADR-0106); shared with the journal."""
    return spelled(name)


def price_label(price: float | None, currency: str | None) -> str:
    """A price as every surface writes it, an unknown one included (ADR-0012)."""
    return "price unknown" if price is None else amount_label(price, currency)


def and_list(items: list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _clean(value: str) -> str:
    return _WHITESPACE.sub(" ", value).strip()


def distinct_quotes(values: Iterable[Opinion]) -> list[Opinion]:
    """The first spelling of each quote, at most :data:`MAX_OPINIONS` of them."""
    seen: dict[str, Opinion] = {}
    for quote in values:
        seen.setdefault(quote.text.casefold(), quote)
    return list(seen.values())[:MAX_OPINIONS]


def _availability(value: str) -> Availability | None:
    """A model's word for whether a listing is in stock, if it is one."""
    return cast("Availability | None", _standing(value, get_args(Availability)))


def _condition(value: str) -> Condition | None:
    """A model's word for the state a listing comes in, if it is one."""
    return cast("Condition | None", _standing(value, get_args(Condition)))


def _standing(value: str, allowed: tuple[str, ...]) -> str | None:
    said = _STANDING_SPELLINGS.get(_clean(value).casefold())
    return said if said in allowed else None


def _quotes(values: list[str]) -> list[Opinion]:
    """Tidy quotes, dropping blanks, repeats and paragraphs (ADR-0042)."""
    cleaned = (_clean(value) for value in values)
    return distinct_quotes(
        Opinion(text=quote) for quote in cleaned if quote and len(quote) <= _MAX_OPINION_LENGTH
    )
