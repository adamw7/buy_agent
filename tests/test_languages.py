"""A run in any language (ADR-0106): a shop's page in the shopper's language, fetched for
real and condensed, read by a model that copies it as printed, and grounded -- the name,
every figure the page prints, the stock, the condition and the quote all survive, linked
to the page. A language with no words for ratings keeps its name and its price."""

from __future__ import annotations

from typing import NamedTuple

import pytest

from buy_agent.agent import BuyAgent
from buy_agent.config import AgentConfig
from buy_agent.models import ExtractedProduct, ProductList
from buy_agent.search import SearchResult

from tests.conftest import FakeLLM
from tests.test_fetch import make_response, stub_client


class Shop(NamedTuple):
    """One page in one language, and what a model copying it would answer."""

    name: str
    lines: tuple[str, ...]
    price: float
    currency: str
    rating: float = -1
    review_count: int = 0
    availability: str = ""
    condition: str = ""
    quote: str = ""
    #: Another product, on a page of its own, named in the same language.
    rival: str = ""


#: A page per language ``words`` has figures for: every figure, standing and verdict on
#: it is printed the way shops in that language print them.
WORDED: dict[str, Shop] = {
    "German": Shop(
        name="Sony WH-1000XM5 Kopfhörer Schwarz",
        lines=(
            "Preis: 299,99 €",
            "Bewertung: 4,5 von 5 Sternen (1.234 Bewertungen)",
            "Auf Lager, sofort lieferbar",
            "Zustand: Neu",
            "Fazit: Hervorragende Geräuschunterdrückung und sehr bequem auf langen Flügen.",
        ),
        price=299.99, currency="EUR", rating=4.5, review_count=1234,
        availability="in stock", condition="new",
        quote="Hervorragende Geräuschunterdrückung und sehr bequem auf langen Flügen",
        rival="Bose QuietComfort Ultra Kopfhörer",
    ),
    "French": Shop(
        name="Casque Sony WH-1000XM5 Noir",
        lines=(
            "Prix : 329,00 €",
            "4,6 sur 5 étoiles (2\u202f310 avis)",
            "En stock",
            "État : neuf",
            "Nous recommandons ce casque : confortable et une réduction de bruit impressionnante.",
        ),
        price=329.0, currency="EUR", rating=4.6, review_count=2310,
        availability="in stock", condition="new",
        quote="confortable et une réduction de bruit impressionnante",
        rival="Casque Bose QuietComfort Ultra",
    ),
    "Spanish": Shop(
        name="Auriculares Sony WH-1000XM5 Negro",
        lines=(
            "Precio: 279,90 €",
            "Valoración: 4,4 de 5 estrellas (856 reseñas)",
            "En stock",
            "Estado: nuevo",
            "Muy cómodos y la cancelación de ruido es excelente, los recomiendo.",
        ),
        price=279.9, currency="EUR", rating=4.4, review_count=856,
        availability="in stock", condition="new",
        quote="Muy cómodos y la cancelación de ruido es excelente",
        rival="Auriculares Bose QuietComfort Ultra",
    ),
    "Italian": Shop(
        name="Cuffie Sony WH-1000XM5 Nero",
        lines=(
            "Prezzo: 289,00 €",
            "Valutazione: 4,5 su 5 stelle (640 recensioni)",
            "Disponibilità immediata",
            "Condizioni: nuovo",
            "Comode da indossare per ore e la riduzione del rumore è eccellente.",
        ),
        price=289.0, currency="EUR", rating=4.5, review_count=640,
        availability="in stock", condition="new",
        quote="Comode da indossare per ore e la riduzione del rumore è eccellente",
        rival="Cuffie Bose QuietComfort Ultra",
    ),
    "Portuguese": Shop(
        name="Fone de Ouvido Sony WH-1000XM5 Preto",
        lines=(
            "Preço: R$ 1.999,00",
            "Avaliação: 4,7 de 5 estrelas (1.024 avaliações)",
            "Em estoque",
            "Condição: novo",
            "Recomendo: muito confortável e o cancelamento de ruído é excelente.",
        ),
        price=1999.0, currency="BRL", rating=4.7, review_count=1024,
        availability="in stock", condition="new",
        quote="muito confortável e o cancelamento de ruído é excelente",
        rival="Fone de Ouvido Bose QuietComfort Ultra",
    ),
    "Dutch": Shop(
        name="Sony WH-1000XM5 Koptelefoon Zwart",
        lines=(
            "Prijs: € 299,00",
            "Beoordeling: 4,5 van 5 sterren (512 beoordelingen)",
            "Op voorraad",
            "Staat: nieuw",
            "Een aanrader: comfortabel en de ruisonderdrukking is uitstekend.",
        ),
        price=299.0, currency="EUR", rating=4.5, review_count=512,
        availability="in stock", condition="new",
        quote="comfortabel en de ruisonderdrukking is uitstekend",
        rival="Bose QuietComfort Ultra Koptelefoon",
    ),
    "Polish": Shop(
        name="Słuchawki Sony WH-1000XM5 Czarne",
        lines=(
            "Cena: 1 299,00 zł",
            "Ocena: 4,8 na 5 (1234 opinii)",
            "Produkt dostępny w magazynie",
            "Stan: nowy",
            "Polecam, bardzo wygodne i świetna redukcja szumów.",
        ),
        price=1299.0, currency="PLN", rating=4.8, review_count=1234,
        availability="in stock", condition="new",
        quote="bardzo wygodne i świetna redukcja szumów",
        rival="Słuchawki Bose QuietComfort Ultra",
    ),
    "Czech": Shop(
        name="Sluchátka Sony WH-1000XM5 Černá",
        lines=(
            "Cena: 8 990 Kč",
            "Hodnocení: 4,6 z 5 hvězdiček (320 hodnocení)",
            "Skladem",
            "Stav: nový",
            "Doporučuji, velmi pohodlná a výborné potlačení hluku.",
        ),
        price=8990.0, currency="CZK", rating=4.6, review_count=320,
        availability="in stock", condition="new",
        quote="velmi pohodlná a výborné potlačení hluku",
        rival="Sluchátka Bose QuietComfort Ultra",
    ),
    "Swedish": Shop(
        name="Sony WH-1000XM5 hörlurar svart",
        lines=(
            "Pris: 3 490 kr",
            "Betyg: 4,5 av 5 stjärnor (210 omdömen)",
            "Finns i lager",
            "Skick: ny",
            "Mycket bekväma och brusreduceringen är utmärkt, rekommenderas.",
        ),
        price=3490.0, currency="SEK", rating=4.5, review_count=210,
        availability="in stock", condition="new",
        quote="Mycket bekväma och brusreduceringen är utmärkt",
        rival="Bose QuietComfort Ultra hörlurar",
    ),
    "Russian": Shop(
        name="Наушники Sony WH-1000XM5 чёрные",
        lines=(
            "Цена: 29 990 ₽",
            "Рейтинг: 4,7 из 5 (1024 отзыва)",
            "В наличии",
            "Состояние: новое",
            "Очень удобные, шумоподавление отличное, рекомендую.",
        ),
        price=29990.0, currency="RUB", rating=4.7, review_count=1024,
        availability="in stock", condition="new",
        quote="Очень удобные, шумоподавление отличное",
        rival="Наушники Bose QuietComfort Ultra",
    ),
    "Ukrainian": Shop(
        name="Навушники Sony WH-1000XM5 чорні",
        lines=(
            "Ціна: 12 999 грн",
            "Рейтинг: 4,8 з 5 (512 відгуків)",
            "Є в наявності",
            "Стан: новий",
            "Дуже зручні, шумозаглушення чудове, рекомендую всім.",
        ),
        price=12999.0, currency="UAH", rating=4.8, review_count=512,
        availability="in stock", condition="new",
        quote="Дуже зручні, шумозаглушення чудове",
        rival="Навушники Bose QuietComfort Ultra",
    ),
    "Turkish": Shop(
        name="Sony WH-1000XM5 Kulaklık Siyah",
        lines=(
            "Fiyat: 11.999,00 TL",
            "Puan: 4,6 (842 değerlendirme)",
            "Stokta var",
            "Sıfır ürün",
            "Mükemmel ses kalitesi, çok rahat, tavsiye ederim.",
        ),
        price=11999.0, currency="TRY", rating=4.6, review_count=842,
        availability="in stock", condition="new",
        quote="Mükemmel ses kalitesi, çok rahat",
        rival="Bose QuietComfort Ultra Kulaklık",
    ),
    "Japanese": Shop(
        name="ソニー WH-1000XM5 ワイヤレスヘッドホン ブラック",
        lines=(
            "価格：￥44,000（税込）",
            "5つ星のうち4.5 (1,234個の評価)",
            "在庫あり",
            "新品",
            "総評：ノイズキャンセリングは最高クラスで、長時間でも快適です。",
        ),
        price=44000.0, currency="JPY", rating=4.5, review_count=1234,
        availability="in stock", condition="new",
        quote="ノイズキャンセリングは最高クラスで、長時間でも快適です",
        rival="ボーズ QuietComfort Ultra ヘッドホン",
    ),
    "Chinese": Shop(
        name="索尼 WH-1000XM5 无线降噪耳机 黑色",
        lines=(
            "价格：¥2,299",
            "评分 4.8 (2000条评价)",
            "现货",
            "全新",
            "降噪效果出色，佩戴舒适，性价比很高。",
        ),
        price=2299.0, currency="CNY", rating=4.8, review_count=2000,
        availability="in stock", condition="new",
        quote="降噪效果出色，佩戴舒适",
        rival="博士 QuietComfort Ultra 无线耳机",
    ),
    "Korean": Shop(
        name="소니 WH-1000XM5 무선 헤드폰 블랙",
        lines=(
            "가격: 399,000원",
            "평점 4.7 (1,234개 리뷰)",
            "재고 있음",
            "새 상품",
            "노이즈 캔슬링이 훌륭하고 착용감이 편안해서 추천합니다.",
        ),
        price=399000.0, currency="KRW", rating=4.7, review_count=1234,
        availability="in stock", condition="new",
        quote="노이즈 캔슬링이 훌륭하고 착용감이 편안해서",
        rival="보스 QuietComfort Ultra 헤드폰",
    ),
}

#: A page in a script ``words`` cuts but has no figure words for: its name and its price,
#: which need none, survive; its rating, printed in words read nowhere, is blanked.
UNWORDED: dict[str, Shop] = {
    "Arabic": Shop(
        name="سماعات سوني WH-1000XM5 لاسلكية",
        lines=("السعر: SAR ١٬٢٩٩", "التقييم ٤٫٥ من ٥"),
        price=1299.0, currency="SAR", rating=4.5,
        rival="سماعات بوز QuietComfort Ultra",
    ),
    "Hindi": Shop(
        name="सोनी WH-1000XM5 वायरलेस हेडफ़ोन",
        lines=("कीमत: ₹1,29,990", "रेटिंग 4.5 में से 5"),
        price=129990.0, currency="INR", rating=4.5,
        rival="बोस QuietComfort Ultra हेडफ़ोन",
    ),
    "Thai": Shop(
        name="หูฟังไร้สาย Sony WH-1000XM5 สีดำ",
        lines=("ราคา ฿12,990",),
        price=12990.0, currency="THB",
        rival="หูฟังไร้สาย Bose QuietComfort Ultra",
    ),
    "Greek": Shop(
        name="Ακουστικά Sony WH-1000XM5 Μαύρα",
        lines=("Τιμή: 349,00 €",),
        price=349.0, currency="EUR",
        rival="Ακουστικά Bose QuietComfort Ultra",
    ),
    "Hebrew": Shop(
        name="אוזניות סוני WH-1000XM5 שחורות",
        lines=("מחיר: ₪1,299",),
        price=1299.0, currency="ILS",
        rival="אוזניות בוז QuietComfort Ultra",
    ),
}

_PRICE_OF_THE_RIVAL = 199.0


def _page(name: str, lines: tuple[str, ...]) -> str:
    body = "".join(f"<p>{line}</p>" for line in (name, *lines))
    return f"<html><body>{body}</body></html>"


def _run(monkeypatch: pytest.MonkeyPatch, shop: Shop) -> dict[str, object]:
    """``shop`` and its rival, each on a page of its own, through a whole run."""
    pages = {
        "https://shop.example/a": _page(shop.name, shop.lines),
        "https://shop.example/b": _page(shop.rival, (f"{_PRICE_OF_THE_RIVAL:.0f} €",)),
    }
    monkeypatch.setattr(
        "buy_agent.agent.search_web",
        lambda *_args, **_kwargs: [SearchResult(url=url) for url in pages],
    )
    stub_client(monkeypatch, lambda asked: make_response(asked, pages[str(asked)]))
    answer = ProductList(
        products=[
            ExtractedProduct(
                name=shop.name,
                price=shop.price,
                currency=shop.currency,
                rating=shop.rating,
                review_count=shop.review_count,
                availability=shop.availability,
                condition=shop.condition,
                opinions=[shop.quote] if shop.quote else [],
            ),
            ExtractedProduct(name=shop.rival, price=_PRICE_OF_THE_RIVAL, currency="EUR"),
        ]
    )
    ranked = BuyAgent(AgentConfig(cache_ttl=0), llm=FakeLLM(products=answer)).run(shop.name)
    return {entry.product.name: entry.product for entry in ranked}


@pytest.mark.parametrize("language", sorted(WORDED))
def test_every_figure_a_page_prints_survives_in_its_language(
    monkeypatch: pytest.MonkeyPatch, language: str
) -> None:
    shop = WORDED[language]

    found = _run(monkeypatch, shop)

    assert set(found) == {shop.name, shop.rival}, "a product went, or two merged"
    product = found[shop.name]
    assert (product.price, product.currency) == (shop.price, shop.currency)
    assert (product.rating, product.review_count) == (shop.rating, shop.review_count)
    assert (product.availability, product.condition) == (shop.availability, shop.condition)
    assert [(opinion.text, opinion.url) for opinion in product.opinions] == [
        (shop.quote, "https://shop.example/a")
    ]
    assert product.url == "https://shop.example/a"
    assert found[shop.rival].url == "https://shop.example/b"


@pytest.mark.parametrize("language", sorted(UNWORDED))
def test_a_name_and_a_price_survive_in_any_script(
    monkeypatch: pytest.MonkeyPatch, language: str
) -> None:
    shop = UNWORDED[language]

    found = _run(monkeypatch, shop)

    assert set(found) == {shop.name, shop.rival}, "a product went, or two merged"
    product = found[shop.name]
    assert (product.price, product.currency, product.url) == (
        shop.price, shop.currency, "https://shop.example/a",
    )
    assert product.rating is None, "a rating is grounded only beside words read as one"
