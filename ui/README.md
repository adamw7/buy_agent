# buy_agent UI

An Angular front end: a second way into the `BuyAgent.run()` the CLI drives.
Searching, grounding and ranking all happen in Python.

## Running it

```powershell
python -m buy_agent.server            # http://127.0.0.1:8000, the API and the build
cd ui
npm install
npm run build                         # writes dist/ui/browser, which the server serves
npm start                             # dev server on :4200, proxying /api (proxy.conf.json)
npm test                              # vitest, in jsdom -- no browser needed
```

## How it is put together

| File | Responsibility |
| --- | --- |
| `src/app/app.ts` | The page: holds the run's state and stitches the four components together |
| `src/app/agent.ts` | The API: `/api/config`, `/api/models`, `/api/sources`, `/api/bounds`, and the event stream |
| `src/app/agent.types.ts` | The shapes the Python API answers with |
| `src/app/search-form/` | What to buy, plus the settings the CLI takes as flags |
| `src/app/progress-log/` | The agent's own log lines, as they arrive |
| `src/app/product-card/` | One ranked product |
| `src/app/run-details/` | What a run worked with: model, context used, search, pages, time |

`AgentService.search()` wraps an `EventSource` on `/api/search/stream`, ending on
`result` or `failure` (never `error`, on which `EventSource` reconnects and searches
again); unsubscribing is Stop. Nothing here decides an answer: the payload carries
`price_label`, `rating_label` and the rest beside the raw numbers, and sorting is a
request. The rules are in the repository's `CLAUDE.md`; this is their reasoning.

## The header pill

It says whether the model server answered. `App.unreachable` is Python's `hint`,
shown under the pill (a `title` is hover-only) with a **Check again** button. While
a listing is in flight it says **Asking &lt;label&gt;…**, naming the server in
`App.asking`, and the picker stands down. A run contradicting the pill (results
while unreachable, a 503 while up) asks again.

## `progress-log`

It follows the tail only while the reader is at the bottom (`sticking`). `App`
scrolls it into view with the run's first line (`nearest`), and it reserves the
height it will grow to, since with Settings open the form alone fills a laptop
screen. A failure's banner is scrolled to; a refusal is not, as the form marks and
opens the box it names.

While a run goes, the header's pill says which step it is on, in Python's words off
the stream's `step` events ("reading out the products · 2m 14s",
[ADR-0109](../docs/adr/0109-say-which-step-a-streamed-run-is-on.md)): extraction
logs nothing for minutes, and the pill is then all that moves. Before the first
step, and from a server sending none, it says "working".

Once a run finds something (`found`), the lines fold under the header, still
counted, behind **Show log** (`aria-expanded`): a real run logs dozens of lines,
which pushed results a panel's height down, a whole screen on a phone. They are
hidden, not removed, so the reader's place survives, and opening them is the
reader's choice until the next run (a re-sort is not one). A run that found
nothing, failed or was stopped keeps them open: they say which step left nothing.

**Download log** is offered only for a failed or stopped run, which leaves nothing
else on the page; `transcript()` adds the failure message and whole logger names.
`elapsed()` counts the wait each second (`8s`, `2m 14s`), since extraction logs
nothing for minutes, and `App.tabTitle` puts **Searching…**, **7 found**,
**Nothing found**, **Failed** or **Stopped** in the tab title, without a clock.

## `run-details`

The log folds once a run finds something, taking with it what the run worked with,
so `run-details` keeps that under the results (ADR-0107): folded to Python's
`summary` line, shown without a click (model, the most of the context one answer
took, pages read, time), and open to the facts -- a `<meter>` per model call where
both the window and the server's count are known, and the pages the model was
given, each marked page text or snippet only. Every sentence is Python's
(`detail`, `search_label`, `time_label`, `context_label`); a call nobody counted
says so rather than drawing an empty bar. A re-sort answers `run: null`, so `App`
keeps the run's, as it keeps `dropped`.

## `product-card`

Where the score did not decide a card's place (out of stock, or a figure no limit
could check), Python's `placement_note` says why beside the score
([ADR-0097](../docs/adr/0097-rank-what-a-limit-could-not-check-after-what-it-could.md)).

Buying takes **two** clicks. The second restates the *cart*: title, `pay_label` (in
the currency a page printed beside the price: a bare "329.00" is ranked in the
run's currency, never paid in it,
[ADR-0046](../docs/adr/0046-pay-on-the-shoppers-behalf-with-ap2.md)),
`pay_merchant` (most pages print no seller), the rail, and whether anyone is
charged. A product that may not be bought shows Python's `cannot_pay`. While
paying, the card in `paying` (a name, not a flag) says "Authorising … with …" and
every other button stands down; the receipt then says "Paid" or "Authorised".

Each step replaces the block before it, button included, so focus moves to its
replacement (`LANDING`): the cart, never the buy button, so Enter twice cannot skip
the confirmation; Pay again; the wait; the receipt. Focus the reader moved
elsewhere stays, and nothing scrolls. These blocks use only tokens `styles.css`
declares, each with a dark value, which a convention test holds every stylesheet
to, since jsdom measures no contrast.

Receipts belong to the product, not its rank: a re-sort renumbers from 1
([ADR-0035](../docs/adr/0035-re-sort-a-finished-run-without-running-it-again.md)),
so `App.receipts` and both loops key by name.

The linked page's site is a chip of its own unless the seller chip reads the same
(case and `www.` aside), lest a shop printed as its address show twice.

Under the figures it opens onto what each page priced it at: Python's
`offers_label` and each offer's `price_label`, linking its page
([ADR-0058](../docs/adr/0058-keep-every-listing-a-product-was-priced-at.md)). On
its right is a picture of the linked page, where `screenshots` says the server
takes them
([ADR-0065](../docs/adr/0065-photograph-each-products-page-from-a-server-bound-to-this-machine.md)):
`loading="lazy"`, 640 x 400 reserved in a grid column that exists only with a
picture, a failed image dropping the frame, remembered by address. On a phone it
goes under the text.

## `search-form`

**Noticed bounds.** `GET /api/bounds` reads "under $200" out of the request, and
the matching box is filled once, only while empty, under Python's note
([ADR-0094](../docs/adr/0094-apply-a-bound-the-request-states-where-the-shopper-sees-it.md)):
a hint, never a mark; a cleared box is not refilled. The note sits above the box's
hint, which names the currency the figure is read in. The panel is not opened for
it: a line beside the request (`fromRequest`) quotes each filled bound in the
shopper's words, with one button clearing them -- or, once the results came from
them (`searchedWithIt`), searching again without them. The request is read on
`change`, which Enter fires on its way to submitting, so a submit waits for a
reading on its way (`reading`, `held`) and goes with what it filled. `App` takes a
failed reading as noticing nothing.

**Storage.** Settings are remembered in `localStorage`, the request is not, and
every call is wrapped. `pay` is never remembered: "you may spend my money" is not a
standing answer. Nor are the three bounds, which belong to their request: restored
into a shut panel, one silently filtered the next visit's unrelated search. Such a
row declares `remembered: false` and is neither written nor read back
([ADR-0077](../docs/adr/0077-keep-the-shoppers-bounds-out-of-what-the-form-remembers.md)).

**Pickers.** The search backend's note comes from its row's `configured` and
`endpoint` ([ADR-0057](../docs/adr/0057-a-search-backend-is-a-row-in-a-table.md)).
**Count prices in** has a blank meaning "whatever the pages quote"
([ADR-0056](../docs/adr/0056-let-the-shopper-name-the-currency.md)) and names the
currency the budget boxes are read in. `App` sends the run's currency, or its voted
`scale`, back with a re-sort or payment, since a re-vote can break a tie the other
way.

**Paying.** The block is drawn only when `pay_available`, its fields only once
paying is ticked; `moves_money` and `needs_endpoint` come off the rail's row.
Paying runs no pipeline, so the form tells `App` its paying settings as they change
(`payWith`), and the Pay buttons, the cart's rail and the payment follow them as
they stand, not as the run started: ticked after the results, the box offers to pay
for them. They are held as a run is: while the form marks a paying box (an
unreadable spend limit reads as `null`, which the server takes for no limit),
`held` names it and each card says so in its button's place. A payment refused on
`merchant_url` is marked on that box like a run's refusal, held against the
`payment` it came from (what it sent, through which rail), so the dry run (whose
endpoint is as blank in a disabled box) or the switch turned off lets it go. A
refused spend limit is one cart over it, saying nothing about the box or other
cards, so it stays in the banner. The spend limit's hint names `countedIn`, the
results' currency a payment is checked in, and a card's confirmation closes when
the switch, the rail or `held` changes under what it restates.

**Refusals.** `problems()` checks each number against the server's ranges and the
sources against the last `/api/sources` answer
([ADR-0033](../docs/adr/0033-let-the-form-refuse-what-the-server-would.md)), gating
`canSubmit`; a field whose `off()` is true is neither checked nor sent. `notes()`
adds the server's `rejected` field while the box holds what `submitted` recorded,
so mark and banner leave together once it is typed over, and `options()` is the one
place the payload is built. A mark is `aria-invalid` plus `aria-describedby`
pointing at the sentence's `problemId`; hints and bound notes need no pointer, each
box sitting inside its label. `numberTyped` reads `validity.badInput`, since a box
of non-numbers otherwise reaches `ngModel` as `null`, the cleared box
([ADR-0012](../docs/adr/0012-the-browser-decides-nothing.md)). Sources are checked
on `change` and after `restore`.

**Settings** are drawn in five `<fieldset>`s, titled and ordered as `--help` groups
the flags (`__main__.SECTIONS`, ADR-0108): the shopper's limits first, the model's
tuning after. **Number boxes** are declared once in `numberFields` (key, label,
step, hint, group) and drawn by one `ng-template`; a convention test holds its keys to
`limits_payload`. `placeholders()` names each box's default. A mark opens the
Settings panel once per change of marks; closing it is the reader's.

**The model field** is a `<select>` over `GET /api/models`. A configured model not
served stays, as "not served"; one without the `completion` capability is
"embedding only" (`ModelOption.note`). An empty list falls back to a text box.
While `checking`, it is disabled and names the server awaited. Editing the address
emits `refresh` with a `ModelSource` (provider and address); changing the provider
refills model and address first. An address that is this server (vLLM's `:8000`)
is explained by the server and refused on `base_url`. `takes_num_ctx` and
`takes_cpu_only` disable fields that do not apply. A switched-off number box shows
nothing, so its placeholder (where the setting lives instead) reads, and keeps its
value for when it is switched on. `styles.css` gives a disabled field a dimmed fill
and text and a dashed edge, since the fill every field has hides the browser's own.

## Testing it

Components are tested in jsdom with `TestBed`, `AgentService` against a fake
`EventSource`. Each component also runs `src/app/a11y.ts`, applying `axe-core`
rules one at a time, each with the promise it holds
([ADR-0049](../docs/adr/0049-load-the-optional-pylint-checkers.md)'s argument, one
language over), not a blanket run of all 105. Rules needing a browser or whole
document, or about markup the app lacks, are listed as left out, and an
inconclusive rule fails. Two promises no axe rule states are asserted directly: log
lines land in a live region, and a coloured level is also named. Contrast and
target size need a browser.
