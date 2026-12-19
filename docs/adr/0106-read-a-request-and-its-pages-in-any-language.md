# ADR-0106: Read a request and its pages in any language

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

A shopper writes in their own language, and the search region sends them to shops
writing in it. Every step after extraction read only English, and some read only the
letters a to z.

- **Names.** `extraction.NAME_TOKENS` was `[a-z0-9]+`. A name in Cyrillic, Greek,
  Arabic, Hebrew, Devanagari, Thai, Chinese, Japanese or Korean had no words at all,
  so `mentions_name` scored it 0 and grounding dropped it as named by no page
  ([ADR-0006](0006-ground-every-figure.md)). With only its Latin words left,
  "Пылесос Xiaomi" and "Чайник Xiaomi" were one product, and `deduplicate` merged a
  vacuum into a kettle. Letters outside a to z split words: "Słuchawki" was "s" and
  "uchawki", "हिन्दी" three letters, as Python's `\w` leaves combining marks out.
- **Quotes.** `running_words` used the same tokens, so a quote in any of those scripts
  matched nothing and `verify_opinions` dropped it
  ([ADR-0025](0025-check-a-quote-against-the-page-it-came-from.md)). Chinese and
  Japanese put no space between words, so splitting on spaces alone would have made a
  sentence one word.
- **Figures and standing.** A rating counted only beside "stars", "/5", "out of" or
  "rated"; a count only beside "reviews" and its kin; stock and condition only in
  English phrases ([ADR-0079](0079-ground-a-listings-stock-and-condition-with-its-price.md)).
  "4,5 von 5 Sternen", "5つ星のうち4.3", "1 234 opinii", "在庫あり" and "Нет в
  наличии" were all blanked, and `fetch` never kept the line in the first place.
- **Money.** A price line is kept only beside a currency `money.py` scans. "44,000円",
  "399,000원", "29 990 ₽", "12 999 грн" and "฿12,990" named none, so every price on such
  a shop was cut before the model saw it. "₹1,29,999", grouped the Indian way, read as
  1.29999, and digits in other scripts ("١٢٩٩") as no number.
- **Judgement and headlines.** `models.JUDGEMENT`, what `fetch` keeps as opinions, was
  English; so were the headline and trailing-word checks of `clean_products`, so
  "Die 10 besten Kopfhörer 2026" reached the report as a product.
- **The request.** `bounds.notice` read "under $200" and not "unter 200 €", "до 20000
  рублей" or "2万円以下" ([ADR-0094](0094-apply-a-bound-the-request-states-where-the-shopper-sees-it.md)).

None of this failed loudly: a run in Japanese ended with nothing found, or with every
figure blank.

## Decision

**Words are cut one way, whatever the script, in `words.py`.** `words.words_of(text)`
is what a name, a page and a quote are compared as. It reads figures as
`money.plain_figures` does (ASCII digits in any script, compatibility forms plain),
casefolds, and drops only the diacritics a writer may leave off: Latin, Greek and
Cyrillic accents, Hebrew points, Arabic vowel signs. A word is a run of letters, digits
and the combining marks `\w` leaves out. A run of Thai, Lao, Myanmar, Khmer, Chinese,
Japanese or Hangul is read as its overlapping pairs of letters, as no space says where a
word ends; Hangul joins them because its spaced words carry particles. `words.spelled`
is the same text with its words whole, the journal's `dedup_key`. `words.py` reaches
only `money.py` and nothing installed.

**A figure's words are listed per language, once.** `words.py` holds what makes a figure
a rating (`STARS`, `RATED`, `OUT_OF`) or a count of reviews (`REVIEWS`, `COUNTED`, and
`COUNTED_AFTER`/`COUNTED_BEFORE` for the scripts written without spaces). `verification`
grounds by them, `fetch` keeps lines by them and `bounds` notices by them. The languages
are English, German, French, Spanish, Italian, Portuguese, Dutch, Polish, Czech,
Swedish, Danish, Norwegian, Russian, Ukrainian, Turkish, Japanese, Chinese and Korean.
`models.STANDING_PHRASES` and `models.JUDGEMENT` stay where they are and gain the same
languages. Each standing phrase refuses the negation its language writes beside it
("nicht auf Lager", "нет в наличии", "在庫ありません"). As in English, "new" and "used"
alone never count ("Neu für 2026", "wird gebraucht").

**A currency is the spelling its shops print**, in `money.py` alone
([ADR-0054](0054-hold-the-currency-tables-in-one-module.md)): 円, 원, ₽ and "руб"/"рублей", ₴ and "грн", ฿
and "บาท", ₫, ₱, TL, лв, ₸, ₾, ₦, HK$, NT$, and the codes beside them. "元" is yuan and
both the Taiwan and Hong Kong dollars, and "kr" four crowns, so both are scanned and
never placed, like "¥". A currency word in a script without spaces ends anywhere
(`money.WORD_END`): "44,000円で". `plain_figures` ungroups lakh and crore and reads
every script's digits.

**Where a language has no words for something, the run falls back to what needs none.**
The name and the price need no vocabulary and survive in any script. A rating, count,
standing or verdict printed in words none of the lists hold is blanked or left out, as
an English page's bare "4.5" is. Nothing is translated, and no step asks the model which
language a page is in.

**`fetch` reads each line in its plain forms and weighs wide characters.** `condense`
keeps "￥44,000" as "¥44,000" and keeps a no-break space that groups thousands. A
Chinese, Japanese or Korean character counts three times against a line's floor, so a
verdict of eleven characters is long enough to be an opinion.

## Consequences

- **A new language is words in these lists, not code.** Add its rating, count and
  standing words to `words.py` and `models.STANDING_PHRASES`, its judgement to
  `models.JUDGEMENT`, its headline and trailing words to `extraction._ROUNDUP` and
  `_TRAILING_NOISE`, its "under" and "at least" to `bounds`, its colours and joins to
  `GENERIC_WORDS`, and a page to `tests/test_languages.py.WORDED`. A word in the lists is
  read on every page in every language, so none may be an English word that names
  something else: "note" stays out of `RATED`, as it names a phone ("Galaxy Note 4").
  `GENERIC_WORDS` takes no single letter and no English word.
- **A script written without spaces is matched by pairs.** Generic words in those
  scripts are not taken out, since a pair cannot say which word it belongs to; the 0.6
  bar and the model-number rule ([ADR-0099](0099-hold-a-names-model-numbers-to-the-page.md))
  still hold. "Compare token to token, never substring"
  ([ADR-0008](0008-post-extraction-order-and-shared-vocabulary.md)) holds with pairs as
  the tokens.
- **A change to `words_of` moves every comparison at once**: grounding, merging, quote
  checks, the journal's key, and the benchmark's scorer, which reads names with it.
  `words.py` is in `benchmark/pipeline.MODULES`. An English name reads as it did, apart
  from accents, which are now folded rather than splitting a word ("café" was "caf").
- **The prompts are unchanged.** They already tell the model to copy names, figures and
  quotes word for word. A rule to answer in the page's language is a prompt change, to
  be scored on every case before and after
  ([ADR-0089](0089-ask-for-one-product-at-least-and-leave-stock-to-the-schema.md),
  [ADR-0101](0101-end-the-extraction-prompt-by-asking-for-the-figures.md)).
- **The front end still speaks English.** Its labels, and the sentences Python writes
  for it, are not translated; that is a separate change.
- `tests/test_languages.py` runs a whole run, through `fetch`, over a shop's page in each
  language with words, and over Arabic, Hindi, Thai, Greek and Hebrew pages, which keep
  their name and price. `tests/test_words.py` holds the cutting, each language's figures
  and standing, their negations and near misses, and the headlines.
  `tests/test_architecture.py` holds `words.py` to the leaf rule, and lets `bounds.py`
  reach it beside `money.py`.
