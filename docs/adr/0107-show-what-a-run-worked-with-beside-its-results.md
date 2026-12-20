# ADR-0107: Show what a run worked with beside its results

- **Status:** Accepted
- **Date:** 2026-12-20

## Context

ADR-0084 had a run name its model and where its time went, as lines in the
progress log. Since the log folds once a run finds something, a shopper looking
at the results no longer saw any of it: which model answered, on which server,
what was searched for, which pages the model was given and how much of each, or
how long the steps took. All of that was in the log, a click and a scroll away,
and some of it was nowhere at all.

Nowhere at all was how much of the model's context each answer took. The
extraction prompt carries every page's condensed text (ADR-0019, ADR-0050), and
Ollama does not refuse a prompt longer than the window it was sent: it cuts it,
and the model answers from what is left. A run whose pages overflowed
`num_ctx` looked like a run that found little. Both kinds of server count the
tokens of each answer -- Ollama as `prompt_eval_count` and `eval_count`, the
OpenAI API as `usage` -- and the clients threw the counts away.

## Decision

A run keeps what it worked with, and both doors show it.

- Each chat model keeps a `chat.Meter` of its last answer: the server's two
  counts as a `chat.Usage`, `None` where the server gave none, and whether it was
  a remembered answer (ADR-0044) that took nothing. `chat.meter_of` reads it, and
  a model keeping none (a stand-in) is read as counting nothing. Every provider
  row fills it from its own reply; `cache.RememberedAnswers` passes its model's
  on, or marks a hit as reused.
- `BuyAgent.details` is the last run's `agent.RunDetails`: the model it opened
  (never one handed in, ADR-0084), the server and address, the context window
  sent where the row sends one (`takes_num_ctx`; else the server's own, unknown
  here), the search's backend, region, sources and the query searched, each
  model call (`ModelCall`: step, time, usage), each result as the extraction
  prompt carried it (`PageRead`: whether page text came with it, and how many
  characters), and each step's time. It is filled as the run goes, so a run that
  found nothing reports what it got to.
- Each model call's log line adds what it took ("4,312 tokens read, 208 written:
  4,520 of a 16,384-token context window"), and a prompt and answer that filled
  the window sent is a WARNING naming the row's `more_room`.
- The run payload carries it as `run`, written by `RunDetails.payload` with
  Python's sentences and labels (ADR-0012): `summary`, `search_label`,
  `time_label`, `context_label`, each call's `detail` and `share` of the window.
  A re-sort ran nothing and answers `run: null`; the page keeps the run's, as it
  keeps `dropped` (ADR-0035).
- The page shows it as Run details under the results: folded to its `summary`
  line, which is on show without a click, and open to the facts, a meter per
  model call where the window and the count are both known, and the pages the
  model read, linked.

## Consequences

- A new chat model row fills its meter from its own reply, or the page says its
  server counted nothing; `tests/test_providers.py` holds every row to it.
- `RunDetails`, `ModelCall`, `PageRead` and the steps are mirrored field for field
  in `ui/src/app/agent.types.ts`
  (`test_what_a_run_worked_with_is_mirrored_field_for_field_in_typescript`).
- A new step that calls the model goes through `BuyAgent._invoke` with its step's
  name, or its tokens and time are missing from the details.
- `--json` and Download results still hand over the products alone; the details
  are the payload's, not the results'.
- The meter's colour repeats the call's sentence and never replaces it.
