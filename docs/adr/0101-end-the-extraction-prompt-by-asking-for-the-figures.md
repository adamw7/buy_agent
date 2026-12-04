# ADR-0101: End the extraction prompt by asking for the figures

- **Status:** Accepted
- **Date:** 2026-12-04

## Context

From 28 November the nightly run (ADR-0026, ADR-0072) failed `figures` on five nights
of six: `qwen3:0.6b` named the five right headphones and wrote `-1` or `0` for every
price, rating and review count, scoring 0/15 figures and 0.492 overall. It was first
put down to Ollama 0.40.19, which had shipped the night before. It was not:

- On one runner (AMD EPYC 9V45), Ollama 0.40.18 and 0.40.19 each blanked every figure
  on a cold run and got every figure right on an identical second run, whose prompt
  the server had cached. The runner image was the same on passing and failing nights.
- One cold headphones run per job, twelve jobs, Ollama 0.40.20, at temperature 0:
  the shipped prompt blanked every figure on four of six draws (EPYC 9V45, EPYC 9V74,
  and twice on a Xeon Platinum), and kept 12/12 only on the two that landed on an
  EPYC 7763.

At temperature 0 the answer is greedy, and on these pages the model's first figure
sits on a knife-edge between the price and `-1`: the CPU's floating-point arithmetic
tips it. Once one product says `-1`, every product after copies it. This is the
failure ADR-0089 saw on `laptops`, from a rule that pulled the model's attention off
the figures. The nightly measured the hardware it drew rather than this code, and
would have gone on doing so as runners moved to newer CPUs.

The same twelve jobs asked with one line added after the search results, the last
words before the answer:

> Copy each product's price, rating and review count exactly as the results print
> them; -1 only where the results print none.

kept 12/12 figures and scored 0.858 on all six draws, the four CPU kinds included.
Over every case (one job each, five runs per job, first run quoted, so each pair
below drew its own CPU):

| case | before | after |
| --- | --- | --- |
| `headphones` | 0.852, 12/12 figures (EPYC 7763); 0.492, 0/15 (the other three) | 0.858, 12/12 (all four) |
| `laptops` | 0.726, 6/9 (EPYC 9V74) | 0.741, 6/6 (EPYC 9V74) |
| `espresso` | 0.736, 9/9 (EPYC 9V45) | 0.808, 11/12 (EPYC 7763) |

`qwen3:1.7b` was tried too, with the shipped prompt: 0.983 with 15/15 figures on
`headphones` on an EPYC 9V45, 0.983 on `laptops` and 0.862 on `espresso`. It was
steady, and its 44 seconds of model time fitted the nightly's limit, but it moved
the question rather than answering it: shoppers run small models too, and their
CPUs vary just as runners' do.

## Decision

**`EXTRACTION_PROMPT`'s human turn ends by asking for the figures**, after the search
results and in the words above. The rules in the system turn stay as they were. The
nightly keeps `qwen3:0.6b`.

## Consequences

The nightly measures the code again, on whichever CPU it draws; a shopper on a small
model gets the figures the pages print whatever their processor.

What it costs. The line is the prompt's second mention of `-1` and words it loosely:
a review count's sentinel is `0` (ADR-0004), as the system turn says, and
`to_product` reads both. It was scored as worded, and a rewording is a new prompt.

The obligations.

- **A prompt change is scored on more than one CPU.** ADR-0089 asks for every case
  before and after; on a small model at temperature 0 one run on one machine is one
  draw. Fan the run out over jobs (one cold run each, the CPU printed) until each
  variant has met more than one kind, and quote the draws.
- **The figures are asked for last.** A new rule goes in the system turn, never after
  this line; the answer starts with what was read most recently.
- **A night with every figure blank is a prompt question before a server one.** The
  nightly prints what the model answered before grounding; when every product has
  `-1`, rerun the same build on other CPUs before blaming a release.
