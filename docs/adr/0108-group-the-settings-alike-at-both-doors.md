# ADR-0108: Group the settings alike at both doors

- **Status:** Accepted
- **Date:** 2026-12-20

## Context

A run takes twenty-four settings (ADR-0071), and both doors drew them as one
list. `--help` printed thirty flags in the order `api.OPTIONS` declares them, so
`--max-price` came ninth, after the model server's address and the search
backend, and `--sort-by` came after the context window. The form's Settings panel
was one grid of twenty-two boxes in nearly that order: a shopper opening it for a
price limit read past the model server, its address, the region, the backend and
the currency first, and the paying switch sat under the context window.

Most of these settings are set once for a machine (the model, its tuning, what is
cached) and a few are set per search (the bounds, the order, how many). One list
gave the two kinds the same weight and the per-search ones the worse place.

## Decision

The settings are drawn in five groups, the same at both doors, under the same
titles and in the same order, what a shopper sets per search first:

1. **Limits and order**: the bounds, the price alert, how many to find and show,
   the currency, the order.
2. **Where to search**: the sources, the region, the backend, reading the pages.
3. **The model**: the server, model and address, then its tuning.
4. **What is kept**: the cache's lifetime and the journal (`--compare` too).
5. **Paying**: the switch, then what it unlocks.

`__main__.SECTIONS` names each group's title and its flags' `dest`s, in order;
`build_parser` adds an argument group per entry, leaving `--json`, `-v` and
`--version` with `--help`. The form draws a `<fieldset>` per group with the title
as its `<legend>`; a number box names its group as `section` on its
`numberFields` row, and `fieldsIn(section)` draws them.

## Consequences

- A new setting goes in one group at each door: a `dest` in `SECTIONS`, and its
  box inside that group's `<fieldset>` (a number box by its row's `section`).
  `test_every_setting_is_in_one_group_of_the_help` fails on a row, `--sort-by`,
  `--source` or `--compare` in no group or two, and a flag in no group would not
  be added to the parser at all.
- `test_the_form_groups_its_settings_as_the_help_does` holds the form's legends
  to `SECTIONS`' titles in order, and the form's spec which box is in which group.
- A group's order is a claim about what a shopper reaches for: a setting moves
  between groups at both doors at once, never at one.
- Parsing is unchanged: argument groups only place help, so no flag, default or
  exit code moved.
