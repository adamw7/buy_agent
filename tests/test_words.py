"""Words in any language (ADR-0106): how text is cut, what each step reads a page's
figures, standing and verdicts by, and what it refuses -- the negations and the near
misses -- in the languages it has words for."""

from __future__ import annotations

import pytest

from buy_agent.extraction import clean_name, deduplicate, looks_like_a_product
from buy_agent.fetch import condense, quotes_a_figure, reads_like_an_opinion
from buy_agent.models import Product, dedup_key
from buy_agent.money import code_for, placeable, plain_figures
from buy_agent.verification import (
    mentions_name,
    mentions_rating,
    mentions_review_count,
    mentions_standing,
    quotes_sources,
    running_words,
)
from buy_agent.words import fold, spelled, words_of

# -- how text is cut into words ---------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Sony WH-1000XM5", ("sony", "wh", "1000xm5")),
        # Letters outside a-z are letters: once, "Słuchawki" was "s" and "uchawki".
        ("Słuchawki Sony", ("słuchawki", "sony")),
        # Cyrillic, which had no words at all.
        ("Наушники Xiaomi", ("наушники", "xiaomi")),
        # A letter's marks stay on it: "हिन्दी" was three letters.
        ("सोनी हेडफ़ोन", ("सोनी", "हेडफ़ोन")),
        # Case folded, accents a writer may drop dropped, full-width forms plain.
        ("Pokémon STRASSE Ｓｏｎｙ", ("pokemon", "strasse", "sony")),
        ("Ёлка İPHONE", ("елка", "iphone")),
        # Digits of any script are ASCII.
        ("Pro ١٥ ४५", ("pro", "15", "45")),
        # Scripts without spaces read as pairs of letters, split from the Latin.
        ("索尼WH-1000XM5耳机", ("索尼", "wh", "1000xm5", "耳机")),
        ("ソニー", ("ソニ", "ニー")),
        # Hangul is spaced, but its words carry particles: "소니의" still holds "소니".
        ("소니의 헤드폰", ("소니", "니의", "헤드", "드폰")),
        # A run of one letter is that letter.
        ("新 款", ("新", "款")),
    ],
)
def test_text_is_cut_into_the_same_words_whatever_its_script(text: str, expected) -> None:
    assert words_of(text) == expected


def test_a_name_is_spelled_whole_for_the_journal() -> None:
    """The journal's key keeps a word whole and its marks on it."""
    assert spelled("Sony — WH-1000XM5 (Schwarz)") == "sony wh 1000xm5 schwarz"
    assert dedup_key("सोनी  हेडफ़ोन!") == "सोनी हेडफ़ोन"
    assert dedup_key("Pokémon") == dedup_key("POKEMON")


def test_folding_keeps_the_marks_that_make_a_letter() -> None:
    """Thai and Indic marks are the letter, unlike an accent a writer may leave off."""
    assert fold("ที่") == "ที่"
    assert fold("é") == "e"


@pytest.mark.parametrize(
    ("name", "own", "other"),
    [
        ("Пылесос Xiaomi Mi Robot", "Пылесос Xiaomi Mi Robot — 19 990 ₽", "Чайник Xiaomi Mi"),
        ("ソニー ワイヤレスイヤホン", "ソニー ワイヤレスイヤホン 在庫あり", "パナソニック 炊飯器"),
        ("小米空气净化器", "小米空气净化器 价格 ¥899", "华为无线耳机 价格 ¥599"),
        ("หูฟังไร้สาย", "หูฟังไร้สาย ราคา ฿990", "เครื่องดูดฝุ่น ราคา ฿990"),
    ],
)
def test_a_name_written_wholly_in_another_script_is_grounded_on_its_own_page(
    name: str, own: str, other: str
) -> None:
    """Once, a name with no letters a-z had no words, so no page ever named it."""
    assert mentions_name(own, name)
    assert not mentions_name(other, name)


def test_products_named_apart_only_in_another_script_are_not_merged() -> None:
    """With the Cyrillic words gone, both were "xiaomi" and one swallowed the other."""
    products = [Product(name="Пылесос Xiaomi"), Product(name="Чайник Xiaomi")]

    assert [product.name for product in deduplicate(products, 10)] == [
        "Пылесос Xiaomi",
        "Чайник Xiaomi",
    ]


@pytest.mark.parametrize("colour", ["Schwarz", "noir", "czarne", "чёрный", "siyah"])
def test_a_colour_in_another_language_names_the_same_product(colour: str) -> None:
    products = [Product(name=f"Sony WH-1000XM5 {colour}"), Product(name="Sony WH-1000XM5")]

    assert [product.name for product in deduplicate(products, 10)] == ["Sony WH-1000XM5"]


def test_a_quote_in_a_script_without_spaces_is_matched_and_a_made_up_one_is_not() -> None:
    page = running_words("索尼 WH-1000XM5\n降噪效果出色，佩戴舒适，性价比很高。")

    assert quotes_sources(page, "降噪效果出色，佩戴舒适")
    assert not quotes_sources(page, "音质非常好，电池续航很长")


# -- figures ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("printed", "plain"),
    [
        ("١٬٢٩٩٫٥٠", "1299.50"),
        ("४५", "45"),
        ("１２，９８０円", "12980円"),
        ("４．５／５", "4.5/5"),
        ("₹1,29,999", "₹129999"),
        ("12,34,567.50", "1234567.50"),
        # A thousands comma every three digits is still one, not a lakh.
        ("$1,299,999", "$1299999"),
    ],
)
def test_a_figure_is_read_in_any_digits_and_grouping(printed: str, plain: str) -> None:
    assert plain_figures(printed) == plain


@pytest.mark.parametrize(
    ("spelling", "code"),
    [("円", "JPY"), ("원", "KRW"), ("₽", "RUB"), ("рублей", "RUB"), ("грн", "UAH"),
     ("₴", "UAH"), ("฿", "THB"), ("TL", "TRY"), ("NT$", "TWD"), ("HK$", "HKD")],
)
def test_a_currency_is_placed_in_the_spelling_its_shops_print(spelling: str, code: str) -> None:
    assert placeable(spelling) == code


@pytest.mark.parametrize("spelling", ["元", "kr"])
def test_a_currency_several_countries_print_is_read_but_never_placed(spelling: str) -> None:
    assert placeable(spelling) is None
    assert code_for(spelling) == spelling.upper()


@pytest.mark.parametrize(
    "line", ["44,000円で販売中", "399,000원에 판매", "售价2299元起", "12 999 грн", "3 490 kr"]
)
def test_a_price_running_on_into_its_sentence_is_kept(line: str) -> None:
    """A currency written without spaces runs straight on: "円で", "원에"."""
    assert quotes_a_figure(line)


@pytest.mark.parametrize(
    ("page", "rating"),
    [
        ("4,5 von 5 Sternen", 4.5),
        ("4.5★", 4.5),
        ("★4.5", 4.5),
        ("5つ星のうち4.3", 4.3),
        ("評価4.3", 4.3),
        ("评分 4.8", 4.8),
        ("평점 4.7", 4.7),
        ("4.7점", 4.7),
        ("Рейтинг: 4,7 из 5", 4.7),
        ("5 üzerinden 4,6", 4.6),
    ],
)
def test_a_rating_is_read_beside_its_scale_in_each_language(page: str, rating: float) -> None:
    assert mentions_rating(plain_figures(page), rating)


@pytest.mark.parametrize("page", ["4,5 von 10 Punkten", "Note 4 Pro", "評価10件"])
def test_a_figure_beside_no_scale_of_five_is_no_rating(page: str) -> None:
    """Out of ten is no rating out of five, and "Note" names a phone."""
    assert not mentions_rating(plain_figures(page), 4.5 if "4,5" in page else 4.0)


@pytest.mark.parametrize(
    ("page", "count"),
    [
        ("1.234 Bewertungen", 1234),
        ("1234 opinii", 1234),
        ("1024 отзыва", 1024),
        ("1,234個の評価", 1234),
        ("2000条评价", 2000),
        ("1,234개 리뷰", 1234),
        ("レビュー 512", 512),
    ],
)
def test_a_count_is_read_beside_what_it_counts_in_each_language(page: str, count: int) -> None:
    assert mentions_review_count(plain_figures(page), count)


def test_a_counter_of_anything_is_no_count_of_reviews() -> None:
    """"件" counts anything, search results included."""
    assert not mentions_review_count("検索結果 1234件", 1234)


# -- standing --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("page", "standing"),
    [
        ("Auf Lager", "in stock"),
        ("En stock", "in stock"),
        ("В наличии", "in stock"),
        ("在庫あり", "in stock"),
        ("在庫あります", "in stock"),
        ("有货", "in stock"),
        ("재고 있음", "in stock"),
        ("Ausverkauft", "out of stock"),
        ("Rupture de stock", "out of stock"),
        ("Нет в наличии", "out of stock"),
        ("在庫切れ", "out of stock"),
        ("缺货", "out of stock"),
        ("품절", "out of stock"),
        ("Zustand: Neu", "new"),
        ("新品", "new"),
        ("Gebraucht - Sehr gut", "used"),
        ("d'occasion", "used"),
        ("中古", "used"),
        ("新品同様", "used"),
        ("б/у", "used"),
        ("Generalüberholt", "refurbished"),
        ("整備済み品", "refurbished"),
    ],
)
def test_a_standing_is_read_in_each_language(page: str, standing: str) -> None:
    assert mentions_standing(page, standing)


@pytest.mark.parametrize(
    ("page", "standing"),
    [
        ("Nicht auf Lager", "in stock"),
        ("Plus en stock", "in stock"),
        ("Niet op voorraad", "in stock"),
        ("Нет в наличии", "in stock"),
        ("Není skladem", "in stock"),
        ("在庫ありません", "in stock"),
        ("没有货", "in stock"),
        ("新品同様", "new"),
        # Alone, "neu" and "gebraucht" are everywhere ("wird gebraucht": is needed).
        ("Neu für 2026", "new"),
        ("Wird gebraucht", "used"),
    ],
)
def test_a_negation_or_a_near_miss_is_no_standing(page: str, standing: str) -> None:
    assert not mentions_standing(page, standing)


# -- judgement and headlines --------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "Fazit: hervorragende Geräuschunterdrückung",
        "Nous recommandons ce casque",
        "Polecam, bardzo wygodne",
        "Очень удобные, рекомендую",
        "総評：長時間でも快適です",
        "降噪效果出色，佩戴舒适",
        "착용감이 편안해서 추천합니다",
    ],
)
def test_judgement_is_read_in_each_language(line: str) -> None:
    assert reads_like_an_opinion(line)


def test_a_short_verdict_in_a_wide_script_is_kept_as_an_opinion() -> None:
    """Eleven characters of Chinese say what thirty of English do."""
    kept = condense("索尼 WH-1000XM5\n降噪效果出色，佩戴舒适", max_chars=0, opinion_chars=400)

    assert "降噪效果出色,佩戴舒适" in kept, "kept, its comma in its plain form"


def test_a_full_width_price_is_kept_in_its_plain_form() -> None:
    assert condense("価格：￥44,000", max_chars=400) == "価格:¥44,000"


def test_a_no_break_space_grouping_a_count_survives_condensing() -> None:
    kept = condense("4,6 sur 5 étoiles (2\u202f310 avis)", max_chars=400)

    assert mentions_review_count(plain_figures(kept), 2310)


@pytest.mark.parametrize(
    "headline",
    [
        "Die 10 besten Kopfhörer 2026",
        "Les meilleurs casques sans fil",
        "Los 7 mejores auriculares",
        "10 лучших наушников",
        "Топ 10 наушников",
        "ワイヤレスイヤホンおすすめ10選",
        "十大降噪耳机推荐",
        "무선 이어폰 추천 순위",
        "Kaufberatung: Kopfhörer",
        "¿Qué auriculares comprar？",
    ],
)
def test_a_headline_in_another_language_is_no_product(headline: str) -> None:
    assert not looks_like_a_product(headline)


@pytest.mark.parametrize(
    "name", ["Sony WH-1000XM5 im Test", "Sony WH-1000XM5 – recenzja", "Sony WH-1000XM5 レビュー"]
)
def test_a_review_pages_word_is_cut_off_a_name_in_each_language(name: str) -> None:
    assert clean_name(name) == "Sony WH-1000XM5"
