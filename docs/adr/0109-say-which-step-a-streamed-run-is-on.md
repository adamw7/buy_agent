# ADR-0109: Say which step a streamed run is on

- **Status:** Accepted
- **Date:** 2026-12-20

## Context

While a run streams, the page's Progress header said "working" and a clock. The
lines under it are what said what the run was doing, and the longest step says
nothing: extraction is one model call, minutes on a CPU, and logs nothing until it
answers (ADR-0011's pings exist for that silence). A shopper looking at "working ·
2m 14s" over a line reading "Fetching 10 result page(s)" could not tell a run
reading out the products from one stuck on the pages.

The run already knows. `BuyAgent.run` calls its checkpoint before each step
(ADR-0034), and the benchmark's page already turns those names into words
(`benchmark.server.DOING`), with "query" its own name for the time before the
first, when the model refines the request. The stream's checkpoint used them only
to stop.

## Decision

The stream says which step is starting, in Python's words.

- `agent.DOING` holds a phrase per step name, "query" included, in words that fit
  inside a sentence ("reading the pages"). The benchmark's page and the stream
  both read it; there is no second table.
- `BuyAgentHandler._search` calls its checkpoint with "query" once the run is
  admitted, before the agent's first step, so a reader gone before the first model
  call stops the run there too.
- `server._stop_when` takes an `announce`, called after the stop check. The
  stream's queues a `server._Step` between the log lines, so it arrives in the
  order the run reached it, and relays it as a `step` event:
  `{"step": "extract", "doing": "reading out the products"}`. A name with no phrase
  is said by its name.
- The page keeps the last `doing` (`App.doing`), cleared when a run starts, and
  `progress-log` shows it in the header's pill in place of "working" while the run
  goes. Before the first step event, and from a server that sends none, it says
  "working" as before. The browser writes no phrase of its own (ADR-0012).

`POST /api/search` answers once and has no steps to say.

## Consequences

The step under way is on screen through the silences, in the words the benchmark
already uses for it.

- A step added to `BuyAgent.run` announces itself to the checkpoint (ADR-0034) and
  needs a phrase in `agent.DOING`; `tests/test_benchmark_server.py` holds the
  table to the names the pipeline announces.
- `step` is an event the page reads, not an ending: like `log` and `ping` it
  never closes the stream. `ui/src/app/agent.types.ts` mirrors it as `RunStep`.
- A step event is queued, never sent from the worker thread, so it keeps its
  place among the lines; `tests/test_server.py` checks the order.
