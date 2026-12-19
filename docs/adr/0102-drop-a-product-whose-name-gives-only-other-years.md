# ADR-0102: Drop a product whose name gives only years the request does not

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

"campaign series book in 1944", run through the browser on `gemma4:12b`, reported
"The Kuban 1943" second of three. It was a real book, named and priced on the
publisher's page for the series, so it passed every check a product has to pass
(ADR-0006): it was simply not what was asked for. `EXTRACTION_PROMPT` tells the model
to extract products "that match the shopper's request"; the model listed every book on
the page it could price, and nothing in Python asked whether a product matched the
request at all.

Asking the model harder is the fix ADR-0002 rules out: a prompt change has to be scored
on every case on more than one CPU (ADR-0089, ADR-0101), and would still be a small
model's judgement. Most of what "matches the request" means is judgement Python cannot
make. A year is the exception: a name that says 1943 is a 1943 book, model or vintage,
and a request that says 1944 asked for something else.

ADR-0094 keeps a bound read out of the request (`bounds.py`) to the two doors, so that
nothing removes products for words in the request without saying so where the shopper
looks. A year is no bound: there is no setting for it and no box to fill. What ADR-0094
guards against -- a removal nobody is told about -- is answered here the way ADR-0055
answers it for every other step: the removal is recorded, with its reason, in the run's
`dropped`, and counted in the log.

## Decision

**A product whose name gives a year, where the request gives one, is dropped unless one
of its years is one the request asked for.** `extraction.drop_other_years` runs right
after `clean_products` and before `ground`, reading the request the shopper typed (never
the refined query). A name giving no year stays; a request giving no year drops nothing.

**A year is read only where it can be nothing else, on both sides.**

- Four digits from 1800 to 2049, standing alone: not inside a model number ("2000D",
  "WH-1000XM5"), a grouped or decimal figure ("1,944"), a path or an item number.
  Outside that range a four-digit figure is likelier a model number ("GTX 1660",
  "RTX 2080") than a year.
- Not money, a measure or a label: nothing beside a currency (`money`'s signs, words
  and codes, codes read as written), after a comparison ("under", "about", "for",
  "between", "do"), after the other end of a range that is no year ("1500 and 2000"),
  in a dimension ("2560 x 1600"), before a unit ("1800 rpm", "2000W") or after a
  model's label ("Series 1900", "Model 2024").
- A span ("1943-45", "1939 to 1945", "2023/24") covers every year in it, and is read
  only up to fifty years wide: "1800-2000" is a budget, and no year.

In doubt, a figure is no year. On the request's side that leaves the rule off; on a
name's side it keeps the product.

**The removal says what it compared.** Step `year`, reason "Names 1943; your request
names 1944.", one INFO line counting them with the request's years, the names at DEBUG.
A run every candidate of which this removed says the year check was among the checks
none passed.

## Consequences

The report keeps to the years a shopper names, for books on a campaign, a model year
("MacBook Air 2024") or a vintage, without a prompt change or a setting. What it costs:

- **A bare figure in the request reads as a year.** "laptop 2000", with no currency and
  no "under", drops a "MacBook Air (2024)". "under 2000", "2000 zł" and "for 2000" do
  not. The drop is listed in `dropped` with both years, which is what makes the
  misreading visible.
- **A year written for recency is taken at its word.** "best laptop 2026" drops a model
  named "(2025)". The name and the request disagree, and the shopper wrote the year.

The obligations.

- **Reading stays conservative.** A new shape is read as a year only if it can be
  nothing else; `test_a_figure_that_may_be_something_else_is_no_year` lists the shapes
  that must stay unread, `test_a_year_is_read_as_written_alone_or_as_a_span` those that
  must be read.
- **It is a heuristic that takes something away**, so it logs how many at INFO and which
  at DEBUG, and records each removal (`tests/test_logging_contract.py`).
- **It reads only years out of the request, and imports nothing of `bounds.py`**
  (`tests/test_architecture.py`). Another rule reading the request inside the pipeline
  is another decision, and needs its own record.
- **`extraction.py` is in `benchmark.pipeline.MODULES`**, so the change moves the code
  fingerprint the board keys runs on. No benchmark request names a year, so no case
  scores differently.
