# buy_agent

A shopping agent built on a local model, served by [Ollama](https://ollama.com), a
[vLLM](https://docs.vllm.ai) or
[TensorRT-LLM](https://nvidia.github.io/TensorRT-LLM/) you already run, or
whatever a [LiteLLM](https://docs.litellm.ai) proxy of yours routes to. Tell it
what you want to buy; it searches the web, pulls out up to 10 products with what
the pages say about them, ranks them, and logs the best 3.

![The search form, with its settings open](docs/ui.png)

![The top 3 of a run: price, rating, seller, quotes and what each score is made of](docs/results.png)

`demo/recordings/` holds three runs of that page,
[`wwii-books-1944-45.mpg`](demo/recordings/wwii-books-1944-45.mpg),
[`wwii-books-1944-45-with-sound.mpg`](demo/recordings/wwii-books-1944-45-with-sound.mpg)
(a note on each log line where the pipeline catches the model out) and
[`laptops-under-1000.mpg`](demo/recordings/laptops-under-1000.mpg), as MPEG
program streams, which browsers download rather than play; and
[`benchmark-on-cpu.mp4`](demo/recordings/benchmark-on-cpu.mp4), [the
benchmark](#the-benchmark)'s page scoring a real model on a CPU, which they play.

```
$ python -m buy_agent "wireless noise cancelling headphones under $200"

18:12:15 INFO  buy_agent.agent  | Shopping for: wireless noise cancelling headphones under $200
18:12:15 INFO  buy_agent.agent  | Asking gemma4:12b on Ollama at http://localhost:11434
18:12:17 INFO  buy_agent.agent  | Refined search query in 2.1 s (318 tokens read, 21 written: 339 of a 16,384-token context window): wireless noise cancelling headphones under $200 price review
18:12:19 INFO  buy_agent.search | Search returned 10 results
18:12:19 INFO  buy_agent.fetch  | Fetching 10 result page(s)
18:12:20 INFO  buy_agent.fetch  | Got usable page text from 10 of 10 result(s)
18:13:24 INFO  buy_agent.agent  | Extracted 9 candidate(s) in 1 min 04 s (9,812 tokens read, 1,204 written: 11,016 of a 16,384-token context window)
18:13:24 INFO  buy_agent.verif. | Dropped unsupported figures on 4 product(s)
==============================================================
TOP 3 OF 9 PRODUCTS, BEST SCORE FIRST
==============================================================
#1  Bose ANC
     score  : 0.967
     price  : 152.00
     rating : 4.7/5 (5,874 reviews)
     url    : https://...
     says   : the noise cancelling is uncanny for the money
     says   : the case is too bulky for a coat pocket
#2  ...
==============================================================
18:13:24 INFO  buy_agent.agent  | Finished in 1 min 09 s: query 2.1 s, search 1.9 s, fetch 1.2 s, extract 1 min 04 s
```

[docs/architecture.md](docs/architecture.md) draws it as C4 diagrams,
[How it works](#how-it-works) tells it in prose, and
[docs/adr/](docs/adr/README.md) says why it is this way.

## Setup

Everything runs locally; no API keys, no accounts. Python at the version in
[`.python-version`](.python-version) and, for the web UI, Node at the one in
[`.nvmrc`](.nvmrc) or later.

```powershell
# 1. Ollama, with a model pulled
ollama serve
ollama pull gemma4:12b

# 2. Python environment
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

# 3. Optional: only if you want it to pay for things (see "Letting it buy")
pip install -r requirements-ap2-deps.txt
pip install --no-deps -r requirements-ap2.txt

# 4. Optional: a picture of each result's page in the web UI
pip install -r requirements-screenshots.txt
python -m playwright install --only-shell chromium
```

`--no-deps` is deliberate: the AP2 SDK's metadata pins versions this project
does not use, so its real requirements are pinned in the first file. If that
first file fails asking for a C compiler, PyYAML has no wheel for your Python:
`$env:PYYAML_FORCE_LIBYAML = '0'` builds it as pure Python, as the scripts below do.

To work on it, `setup.ps1` sets up everything the gate needs, the AP2 SDK
included (without it the payment tests skip and the coverage floor is out of
reach), and checks the Python and Node versions and for CRLF line endings, which
fail the UI's format check. `preflight.ps1` runs the gate
([ADR-0067](docs/adr/0067-script-the-contributor-setup-and-the-gate.md)):

```powershell
.\scripts\setup.ps1        # .venv, requirements-dev.txt, the AP2 SDK, npm ci in ui/
.\scripts\preflight.ps1    # the gate CI applies, both halves; -Only python|ui for one
```

Alternatives: [another model server](#other-model-servers) skips step 1;
[Docker](docs/docker.md) needs neither toolchain; a release carries the built UI
as an archive and a `ghcr.io` image
([ADR-0030](docs/adr/0030-publish-a-release-as-an-archive-and-an-image.md));
[`compose.yaml`](docs/docker.md#deploying-it-for-more-than-one-machine) runs the
image beside Ollama and SearXNG for other machines, behind a token
([ADR-0092](docs/adr/0092-deploy-the-server-for-more-than-one-machine.md)), and
[`deploy/`](docs/docker.md#on-kubernetes) runs the same on Kubernetes
([ADR-0093](docs/adr/0093-run-on-kubernetes-what-compose-runs.md)).
`python -m scripts.update_ollama` re-pulls Ollama's models and reports which
moved ([docs/models.md](docs/models.md)).

## Usage

```powershell
python -m buy_agent "gaming laptop under 5000 PLN" --region pl-pl
python -m buy_agent "espresso machine" --model qwen2.5 --results 15 --top 5
python -m buy_agent "running shoes" --sort-by price --json results.json
python -m buy_agent "wireless earbuds" --source rtings.com --source @mkbhd
python -m buy_agent "headphones" --max-price 200 --min-rating 4.5 --min-reviews 500
python -m buy_agent "espresso machine" --compare          # ...and what moved since last time
python -m buy_agent "espresso machine" --alert-below 400  # exit 5 unless one is at or under 400
```

| Flag | Default | Meaning |
| --- | --- | --- |
| `--provider` | `ollama` (or `$BUY_AGENT_PROVIDER`) | `ollama`, `vllm`, `litellm` or `trtllm` |
| `--model` | the provider's own | Ollama tag, the name a vLLM or TensorRT-LLM was started with, or a LiteLLM alias |
| `--base-url` | the provider's own | Where that server listens |
| `--results` | `10` | How many products to find (1-50) |
| `--top` | `3` | How many to log (1-50) |
| `--sort-by` | `score` | `score`, `price` or `rating`; the report's heading names which |
| `--region` | `us-en` | Search region: a country, then a language -- `uk-en`, `pl-pl` |
| `--backend` | `ddg` (or `$BUY_AGENT_BACKEND`) | `ddg`, `searxng` or `brave` |
| `--currency` | the pages' own | Count this run's prices in this currency; nothing is converted |
| `--source` | -- | Take the facts from this source only; repeatable |
| `--max-price` | no limit | Report nothing dearer, in the run's currency |
| `--min-rating` | no limit | Report nothing rated below this, out of 5 |
| `--min-reviews` | no limit | Report nothing whose rating averages fewer reviews |
| `--alert-below` | no alert | Say whether anything in stock is at or under this price; removes nothing |
| `--cache-ttl` | `86400` | Seconds fetched pages and the model's answers are reused; `0` is off |
| `--journal` / `--no-journal` | `--journal` | Write this run down for the next run to compare against |
| `--compare` | off | Report what is cheaper, dearer, new or gone since the last run |
| `--temperature` | `0.0` | 0-2; above `0` answers vary, so they are never cached |
| `--num-ctx` | `16384` | Context window in tokens (Ollama only) |
| `--model-timeout` | `600` | Seconds to wait for one answer, which is asked once |
| `--think` / `--no-think` | `--no-think` | Force thinking mode on or off |
| `--cpu-only` / `--no-cpu-only` | `--no-cpu-only` | Keep the model off the GPU (Ollama only) |
| `--no-fetch` | off | Use search snippets only |
| `--json` | -- | Also write every result to a JSON file |
| `-v` | off | Debug logging |

The report goes to **stdout** and the timestamped progress to **stderr**, so
`> top.txt` keeps just the answer. Exit codes: `0` found products, `1` failed
(the reason is the last line on stderr), `2` usage error, `3` found nothing, `4`
asked to pay and did not, `5` an `--alert-below` nothing met, `130` Ctrl-C.
`--json` is written either way.

As a library:

```python
from buy_agent import AgentConfig, BuyAgent

agent = BuyAgent(AgentConfig(model="gemma4:12b", top_n=3))
ranked = agent.run("noise cancelling headphones under $200")   # logs the top 3
print(ranked[0].product.name, ranked[0].score)                 # returns all of them
```

### Other model servers

```powershell
python -m buy_agent "gaming laptop under $1500" --provider vllm
python -m buy_agent "espresso machine" --provider vllm --base-url http://gpu.lan:8000/v1
$env:BUY_AGENT_PROVIDER = 'trtllm'      # ...or once, for every run in this shell
```

`--provider` brings its own `--model` and `--base-url` defaults, as
`$OLLAMA_MODEL` and `$OLLAMA_HOST` are Ollama's. All three are asked through the
`openai` client for the same JSON schema, so the run is otherwise the same:

| Provider | `--model` | `--base-url` | `--think` is sent as |
| --- | --- | --- | --- |
| `vllm` | `$VLLM_MODEL` (`Qwen/Qwen3-8B`) | `$VLLM_HOST` (`http://localhost:8000/v1`) | `enable_thinking` |
| `litellm` | `$LITELLM_MODEL` (`local_model`, a placeholder for an alias in your proxy's `model_list`) | `$LITELLM_HOST` (`http://localhost:4000/v1`) | `reasoning_effort` |
| `trtllm` | `$TRTLLM_MODEL` (`Qwen/Qwen3-8B`) | `$TRTLLM_HOST` (`http://localhost:8000/v1`) | `enable_thinking` |

- **`--num-ctx` and `--cpu-only` are Ollama's**, so neither is sent and the form
  disables both.
- **A key, if there is one**, comes from `$VLLM_API_KEY`, `$LITELLM_API_KEY` or
  `$TRTLLM_API_KEY` only -- no flag, so it stays out of shell history and out of
  what the API hands the browser. `trtllm-serve` checks no key itself; that one is
  for a gateway in front of it.
- **A vLLM or TensorRT-LLM serves one model, chosen when it started.** Asking for
  another is answered with what it is serving and how to restart it.
- **TensorRT-LLM must be started with guided decoding on**, or the schema is not
  enforced, and the hint says so if it was not:

  ```bash
  echo 'guided_decoding_backend: xgrammar' > guided.yaml
  trtllm-serve Qwen/Qwen3-8B --extra_llm_api_options guided.yaml
  ```

- **Whether a request leaves the machine** is up to a LiteLLM proxy's
  `config.yaml`; the LiteLLM SDK is not a dependency.

Why a server you run fits
[ADR-0003](docs/adr/0003-local-ollama-no-api-keys.md)'s local model:
[ADR-0028](docs/adr/0028-serve-the-model-from-ollama-or-vllm.md),
[ADR-0068](docs/adr/0068-reach-a-litellm-proxy-as-a-third-model-server.md),
[ADR-0081](docs/adr/0081-reach-tensorrt-llm-as-a-fourth-model-server.md).

### Thinking models

The default model thinks, so thinking off and a 16384-token window are the
defaults too: inside Ollama's own 4096, the ~4.3k-token extraction prompt has the
model think until it is cut off, ending the run with `Invalid json output:`. The
wider window also fits the JSON for ten products (ADR-0050). Only a model you want
to hear reasoning from needs the flag:

```powershell
python -m buy_agent "wireless headphones under $200" --model qwen3.5:9b --think
```

Which model does best on your machine is what [the benchmark](#the-benchmark)
measures.

### Sources you trust

By default the facts come from whatever ten pages the search returned, usually
affiliate roundups. `--source` names a review site, a section of one, or a
YouTube handle, and the search goes there and nowhere else:

```powershell
python -m buy_agent "wireless earbuds under $150" --source rtings.com
python -m buy_agent "gaming laptop" --source @mkbhd --source notebookcheck.net
python -m buy_agent "espresso machine" --source https://www.seriouseats.com/coffee
```

Every figure and quote is checked against the pages read, so the report holds
only what a named source printed, and nothing falls back to the wider web. Each
source is searched separately and the pool cut back to `--results`. The
**domain** is enforced; a handle or section only narrows the search
([ADR-0027](docs/adr/0027-let-the-shopper-name-the-sources.md)). In the browser
it is **Trusted sources** under Settings.

### Saying what you will actually buy

"under $200" in the request only shapes the search query. Three flags say it as a
number, enforced in Python after duplicates merge and before ranking:

```powershell
python -m buy_agent "wireless headphones" --max-price 200
python -m buy_agent "espresso machine" --min-rating 4.5 --min-reviews 500
```

```
1 of 10 product(s) are within the limits (at most 200.00, rated at least 4.5)
```

- **A product whose figure the run never learned is kept**: a blank is more often
  a page that printed none than a product that costs too much
  ([ADR-0039](docs/adr/0039-enforce-the-shoppers-bounds-in-python.md)). It ranks
  after the products the limits could check, and says so
  ([ADR-0097](docs/adr/0097-rank-what-a-limit-could-not-check-after-what-it-could.md)).
- **Prices are compared inside one currency, never converted.** The run counts in
  the commonest currency its pages printed; a price in another passes the budget,
  scores as the dearest price does and is marked "assumed"
  ([ADR-0043](docs/adr/0043-compare-prices-only-within-one-currency.md)).
- **`--currency` names that scale** instead, and the budget is read in it:
  `--max-price 800 --currency PLN` means 800 złoty. A currency no page quotes gets
  a warning ([ADR-0056](docs/adr/0056-let-the-shopper-name-the-currency.md)).

A bound written in the request ("under $200", "at least 4 stars", "over 500
reviews") is applied as if its setting had been given, unless it was: the CLI logs
a line quoting your words and the flag it stands for, and the browser fills the box
and names it beside the request, with a button to search without it. The reading is
anchored on the unit, so "200 hours of battery" is no budget
([ADR-0094](docs/adr/0094-apply-a-bound-the-request-states-where-the-shopper-sees-it.md)).

### Letting it buy

Off by default, and impossible without the AP2 SDK. When on, the agent completes
the purchase, authorised by signed [AP2](https://ap2-protocol.org) mandates
rather than a card number:

```powershell
python -m buy_agent "wireless headphones under $200" --pay
```

```
  Pay 329.99 USD for Sony WH-1000XM5
    merchant  AudioSite
    page      https://audiosite.example/xm5
    rail      Dry run -- you will NOT be charged
  Type yes to authorise:
```

The prompt restates the **cart**, and a run with no terminal is refused rather
than assumed. **The default rail charges nobody**: it signs a real, verifiable
authorisation and stops. Paying for real means naming somewhere to pay:

```powershell
python -m buy_agent "headphones" --pay --rail http --merchant-url https://pay.example --spend-limit 250
```

No merchant is named anywhere in this project. The `http` rail asks
`{url}/checkout` for a signed checkout and presents the mandates at
`{url}/payment`; `python -m demo.merchant` is a local one that charges nobody
([demo/README.md](demo/README.md#a-merchant-for-the-http-rail)).
`--spend-limit` is a ceiling in the run's currency. Any of those flags without
`--pay` is named as idle.

**Only a product the sources priced can be bought**: a blanked price, an
unprinted currency, or a price outside the run's currency is refused -- the
opposite of the bounds, which keep what they cannot judge.

`$BUY_AGENT_AP2_KEY` points at an EC P-256 private key (`openssl ecparam -genkey
-name prime256v1 -noout -out agent-key.pem`); the dry run generates a throwaway
one. `$BUY_AGENT_AP2_MANDATE` names a pre-signed *open* mandate for buying while
you are not there; its constraints are checked before anything is sent
([ADR-0046](docs/adr/0046-pay-on-the-shoppers-behalf-with-ap2.md)). In the
browser, tick **Offer to pay for what it finds** and each card that can be bought
gets a Pay button that asks twice.

### Running the same search twice is nearly free

Page text and the model's answers are kept on disk for a day, so re-running to
change a bound, a weight or the order takes seconds and asks the shops nothing:

```powershell
python -m buy_agent "headphones" --cache-ttl 0      # every page and answer fresh
$env:BUY_AGENT_CACHE_DIR = "D:\scratch\buy-agent" # somewhere else
```

The page *text* is stored, not the excerpt, so a cached run extracts from what a
fresh one would; only pages that were read are stored, and a cache failure is a
miss, never a failed run
([ADR-0040](docs/adr/0040-cache-the-page-text-on-disk.md)). Each kind is capped
at 256 MB, oldest out first
([ADR-0052](docs/adr/0052-cap-the-cache-by-size-as-well-as-age.md)). An answer is
keyed on the whole question -- prompt, pages, schema, model, server, settings --
and a run above temperature 0 is never remembered
([ADR-0044](docs/adr/0044-remember-a-deterministic-model-answer.md)). A day-old
entry is a day-old price; use `--cache-ttl 0` when figures must be live.

### ...and it says what moved

`runs/`, beside the cache, keeps a name, price and currency per product for each
search:

```powershell
python -m buy_agent "espresso machine" --compare
```

```
==============================================================
WHAT CHANGED SINCE 11 SEP
==============================================================
  Sage Bambino Plus                329.00 USD, 20.00 USD cheaper than on 11 Sep.
  Gaggia Classic Evo Pro           449.00 USD, unchanged since 11 Sep.
  Breville Barista Express         699.00 USD, and not in the run of 11 Sep.
  De'Longhi Dedica                 Reported at 199.00 USD on 11 Sep, and not in
                                   this run.
==============================================================
```

It never expires and is bounded by count: ten runs per search, two hundred
searches, least recently run out first. A search is the request plus what shaped
it (region, scale, sources, bounds), never the model
([ADR-0060](docs/adr/0060-keep-a-run-journal-beside-the-cache-not-in-it.md)).
`--no-journal` writes nothing; the browser shows the comparison under the results.

### ...and whether the price you are waiting for has arrived

`--alert-below` (the form's **Price alert**) says whether anything found is at or
under a price, and removes nothing:

```powershell
python -m buy_agent "espresso machine" --alert-below 400 --top 1 && notify-me
```

```
PRICE ALERT MET: At or under 400.00 USD: Sage Bambino Plus at 329.00 USD.
```

Unlike `--max-price`, which keeps a product nobody priced, only a price this run
can place meets it, never one printed without its currency or one whose page says
out of stock. When nothing does, the run exits `5` and names the cheapest, so a
scheduled run is a price watch with the journal as its history
([ADR-0080](docs/adr/0080-tell-the-shopper-whether-a-price-alert-was-met.md)).

### What each page priced it at

Every grounded listing is kept as an **offer** (price, currency, shop, page), and
merging keeps all of them: the card says **3 listings, 129.00-149.00 USD** and the
CLI adds an `offers` line. Ranking, bounds and the currency vote read one headline
price, and the cart is built from the listing it came off, naming the shop that
quoted it
([ADR-0058](docs/adr/0058-keep-every-listing-a-product-was-priced-at.md)).

Where a page about it says so, a listing also says whether it is **in stock** and
**new, used or refurbished**: a `state` line on the CLI, a pill on the card. Both
are grounded and dropped with the price, a cheap refurbished pair says so wherever
its price is shown, and a listing marked out of stock is never paid for
([ADR-0079](docs/adr/0079-ground-a-listings-stock-and-condition-with-its-price.md)).

### What the pages say

Each product carries up to three quotes: `says` lines on the CLI, quoted lines on
each card, `opinions` in the JSON. Each page is swept twice, on separate budgets,
for lines quoting a figure and lines passing judgement, judged by a vocabulary of
verdicts ("reviewers found", "the downside is"), never of subject matter
([ADR-0024](docs/adr/0024-read-and-quote-what-the-sources-say.md)).

A quote must appear as running text (most of its overlapping five-word runs) on a
page that names the product, or it is dropped
([ADR-0025](docs/adr/0025-check-a-quote-against-the-page-it-came-from.md)). On a
roundup it must sit under the product: the nearest line at or above it naming any
product the run reported must name this one. A line restating a rating or a review
count is a figure, not a quote, unless it also judges
([ADR-0090](docs/adr/0090-keep-a-quote-only-where-a-page-judges-the-product-it-is-filed-under.md)).
Each quote links the page that printed it
([ADR-0042](docs/adr/0042-keep-the-page-a-quote-came-from.md)). Quotes are not
scored.

### Why the report is as short as it is

Five steps take a whole candidate out: a headline reported as a product, a name no
searched page mentions, a name that identifies nothing, a duplicate merged into
another, and anything outside your bounds. The CLI logs a count per step (names
under `-v`); the browser lists each under the results with Python's reason
([ADR-0055](docs/adr/0055-report-what-a-run-took-out.md)):

```
The 5 best kettles of 2026   Reads as an article or a shop, not a product.
Bonavita Gooseneck Kettle    No page that was searched mentions it.
Fellow Stagg EKG Pro         Outside the limits you set (at most 100.00 USD).
```

Steps that only *blank* a price, quote or link leave the product on its card.

## The web UI

`buy_agent.server` serves a JSON API and the Angular app built from `ui/`.

### Starting it on localhost

```powershell
.\scripts\start.ps1
```

It creates `.venv`, installs `requirements.txt`, starts Ollama, pulls the default
model and builds `ui/` where each is not already done, then serves and opens the
page; Ctrl+C stops the server, and Ollama if it started it. It takes no
arguments: the provider, model and address come from `$env:BUY_AGENT_PROVIDER`
and `$env:OLLAMA_MODEL`/`$env:OLLAMA_HOST` (or the `VLLM_`/`LITELLM_`/`TRTLLM_`
pairs), and for a server other than Ollama it waits for the one you run. Without
`npm` it serves the API and a 503 page. It installs the AP2 SDK only when
`$env:BUY_AGENT_RAIL`, `$env:BUY_AGENT_MERCHANT_URL`, `$env:BUY_AGENT_AP2_KEY` or
`$env:BUY_AGENT_AP2_MANDATE` is set. Under a restrictive execution policy, run
`powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1`.

By hand:

```powershell
# 1. Ollama, in its own terminal -- skip it if Ollama already runs as a service
ollama serve
ollama pull gemma4:12b

# 2. The UI, built once -- and again after any change under ui/src
cd ui; npm install; npm run build; cd ..

# 3. The server
.venv\Scripts\Activate.ps1
python -m buy_agent.server         # http://127.0.0.1:8000
```

Without step 2 the page is a 503 saying how to build it. `--ui-dir` points at a
build elsewhere; `--host`/`--port` move the loopback binding (vLLM also defaults
to port 8000, so give one of them another). The recordings at the top are of this
page with only the search, fetches and model scripted
([demo/README.md](demo/README.md)).

The server answers its own page and nothing else: a cross-site request, a foreign
`Origin` or a `Host` that merely resolves here is refused. `curl` still works;
another name needs `--allowed-host buy.lan`
([ADR-0018](docs/adr/0018-guard-the-loopback-server-against-other-pages.md)).

Under Settings, **Model server** picks Ollama, vLLM, LiteLLM or TensorRT-LLM, and
**Model** lists what that server serves, marking a configured model `not served`
and one that cannot chat `embedding only`
([ADR-0032](docs/adr/0032-say-which-models-can-answer-a-prompt.md)). A value the
server would refuse is refused on the page first, on the server's own ranges
([ADR-0033](docs/adr/0033-let-the-form-refuse-what-the-server-would.md)). A
failed or stopped run offers **Download log**; a finished one offers **Re-order
these**, which re-ranks without re-running
([ADR-0035](docs/adr/0035-re-sort-a-finished-run-without-running-it-again.md)),
and **Download results**, the document `--json` writes.

### A picture of each page

With [Playwright](https://playwright.dev/python/) installed (step 4 of
[Setup](#setup)), each card shows a picture of the page it links to, taken by one
headless browser the server launches on demand and closes after a minute idle.
Only a server bound to this machine takes pictures, since a browser on the network
would photograph a router's page for anyone who asked
([ADR-0065](docs/adr/0065-photograph-each-products-page-from-a-server-bound-to-this-machine.md)).

### The API

`GET /api/search/stream` relays a run's log lines as Server-Sent Events, ending
on `result` or `failure`. `POST /api/search` is the same run as one JSON reply:

```powershell
curl -X POST http://127.0.0.1:8000/api/search `
  -H "Content-Type: application/json" `
  -d '{"request": "espresso machine", "top": 5, "sort_by": "price"}'
```

| Endpoint | Answers with |
| --- | --- |
| `GET /api/config` | The form's defaults -- the same ones `--help` prints |
| `GET /api/models` | What a named server is serving, or why it could not be asked |
| `GET /api/sources` | Whether a Trusted sources field names sites |
| `GET /api/bounds` | What the request itself asks for, for the form to fill in and show |
| `GET /api/screenshot` | A JPEG of the page at `url`, where the server takes pictures |
| `POST /api/search` | One run, as JSON |
| `POST /api/rank` | A finished run's products in another order |
| `POST /api/pay` | One of those products bought, given the approval the page witnessed |
| `GET /api/search/stream` | One run, as an event stream |
| `GET /healthz` | That the server is up, to anybody, with no token |
| `GET /readyz` | 503 while it stops or while its model server does not answer |
| `GET /metrics` | Requests, runs and connections in Prometheus's format, behind the token |

A re-sort or a payment sends back the `seal` its run came with: the server takes
only the products it answered with. With `$BUY_AGENT_API_TOKEN` set, every request
but the probes carries it, as `Authorization: Bearer <token>` or as the password a
browser asks for (ADR-0092).

### The dev server

```powershell
python -m buy_agent.server         # in one terminal
cd ui; npm start                   # in another -- http://localhost:4200
```

It rebuilds on save and proxies `/api`. See `ui/README.md` and [the web tier's
components](docs/architecture.md#level-3----components-of-the-web-tier).

## How it works

```
request ──▶ [LLM] refine into a search query
                      │
                      ▼
            one text search, through whatever backend was named (10 results)
              -- or one search per trusted source, pooled
                      │
                      ▼
     fetch each page (or read yesterday's), keep the lines
     quoting a figure or an opinion
                      │
                      ▼
        [LLM] extract structured products from that text
                      │
                      ▼
   clean names ▶ ground against sources ▶ merge duplicates
                      │
                      ▼
   hold to the bounds you set ▶ rank ▶ log top 3
```

The control flow is fixed rather than a tool loop. The LLM does the two things
small models are reliable at -- rewording a request and reading facts out of
prose -- and Python does the rest (ADR-0002). What makes that work, beyond the
quotes and bounds above:

- **Structured output.** Both calls use JSON-schema mode, so decoding cannot
  drift into prose, and the schema asks for `-1` rather than `null` for an
  unknown price, so `"N/A"` is impossible (`buy_agent/models.py`).
- **Reading the pages, not the snippets.** A snippet for "headphones under $200"
  holds one number: the $200. Each page is fetched and condensed
  (`buy_agent/fetch.py`).
- **Reading what a page declares.** Most shops describe their products to search
  engines in schema.org JSON-LD, which is written out as the lines a shop would
  print -- "Sony WH-1000XM5: 348.00 USD, in stock, condition: new" -- ahead of the
  page's text, so the model reads it and grounding checks it like any other line
  (`buy_agent/structured.py`,
  [ADR-0078](docs/adr/0078-read-what-a-page-declares-as-lines-it-prints.md)).
- **Grounding.** `buy_agent/verification.py` drops products whose name no source
  mentions and blanks any figure the text does not show, so a blanked figure
  never wins: a rating or count scores neutral, a price as the dearest one.

### Ranking

`rank_products` scores each product in `[0, 1]`:

| Criterion | Weight | Notes |
| --- | --- | --- |
| Rating | 0.5 | `rating / 5` |
| Popularity | 0.2 | `log10(reviews)`, saturating at 1,000 reviews |
| Price | 0.3 | Relative to the other candidates: cheapest 1.0, dearest 0.0 |

A missing rating or review count scores 0.5, not 0, so an unpublished rating is
not buried under a bad one. A missing price scores what the dearest priced
candidate does (0.0 when prices differ): a product nobody priced can be neither
bought nor held to a budget, so it never wins on price
([ADR-0096](docs/adr/0096-score-an-unknown-price-as-the-dearest-one.md)). A
listing a page says is out of stock comes after every other, in every order
([ADR-0095](docs/adr/0095-rank-a-listing-no-page-has-in-stock-after-every-other.md)),
and a product a limit you set could not check comes after those it could; either
says why beside its score, on the card and in the report's `placed` line
([ADR-0097](docs/adr/0097-rank-what-a-limit-could-not-check-after-what-it-could.md)).
Change the mix with
`AgentConfig(weights=RankingWeights(rating=0.7, price=0.3, ...))`. Because 0.5 is
also an average score, each score reports its shares, their weights, and which
were assumed
([ADR-0041](docs/adr/0041-report-what-a-score-is-made-of.md),
[ADR-0045](docs/adr/0045-report-the-weights-a-score-was-blended-by.md)):

```
#1  Anker Soundcore Q30
     score  : 0.650  (rating 0.50 x0.50 assumed, popularity 0.50 x0.20 assumed, price 1.00 x0.30)
```

## The benchmark

Which local model should the agent use, and did a change to a prompt or a
threshold make it better? `benchmark/` scores runs against answer keys: it asks a
model the two things a run asks of one -- turn the request into a search query,
then read the products, figures and quotes off the pages -- over three fixed
shopping cases, through the real pipeline. Nothing touches the web, so every
model reads the same pages
([ADR-0036](docs/adr/0036-score-the-agent-against-a-fixed-answer-key.md),
[ADR-0070](docs/adr/0070-compare-local-models-and-give-the-comparison-a-page.md)).

![The benchmark's standings: qwen3:0.6b, run on a CPU, between the two reference answers](docs/benchmark.png)

That is a frame of
[`demo/recordings/benchmark-on-cpu.mp4`](demo/recordings/benchmark-on-cpu.mp4): 4
min 7 s, narrated and captioned, of the benchmark's page scoring a real
`qwen3:0.6b` in Ollama on four Xeon cores and no GPU. The recorder polls
`ollama ps` throughout and refuses to write a take in which any model had memory
on a GPU ([demo/README.md](demo/README.md#the-benchmark-on-a-cpu)).

### Reading the standings

Each case (headphones in dollars, a gaming laptop in the thousands, an espresso
machine in euros) is set with what trips a small model up: a headline or a shop
posing as a product, one product under two names, a monthly payment posing as the
price, a Canadian listing, decimal commas. It scores in `[0, 1]` for real
products, their own figures, verdicts their pages passed, links to pages about
them and the key's order, counted in found-versus-right pairs so that neither
silence nor nonsense earns anything; the query is scored apart. Two references
need no model: `perfect`, the key copied out, scores 1.000, and `sloppy` makes the
mistakes small models make. [docs/testing.md](docs/testing.md#the-benchmark) has
the metrics, the board and how the keys are kept honest.

### What the recorded run found

`qwen3:0.6b` (Q4_K_M, 397 MB, Ollama 0.35.1, 6 October 2026) scored 0.725,
between `sloppy`'s 0.605 and `perfect`'s 1.000, in 2 min 29 s for the whole
comparison (a take on 3 October, scored before ADR-0074, gave the same counts).
These are that day's scores: the scorer has moved since, and `sloppy` now scores
0.614 (0.726, 0.574, 0.540).
Every query passed every check, and nothing reported was invented or repeated. It
lost points by reporting too little -- three or four products for five slots, and
not one quote -- and, on the euro case, by misattributing two of nine figures and
linking one product to a page not about it:

| Case | Score | Real products, of 5 | Figures right | Model time |
| --- | --- | --- | --- | --- |
| `headphones` | 0.796 | 4 | 12 of 12 | 1 min 02 s, loading the model included |
| `laptops` | 0.736 | 3 | 9 of 9 | 45.0 s |
| `espresso` | 0.642 | 3 | 7 of 9 | 40.8 s |

That is one model, once, on one machine; [running it](#running-it) scores yours.

### Running it

```powershell
python -m benchmark.server                       # the page, on http://127.0.0.1:8100
python -m benchmark --all-models                 # every model the server holds, here
python -m benchmark --model qwen3:4b --model gemma4:12b --case espresso
python -m benchmark --scripted perfect           # no model at all: 1.000 by construction
python -m benchmark --baseline before.json       # what moved since an earlier --json
```

On the page, tick the models a server lists, the references and the cases, then
press **Run**; a model's name opens what it did on each case. `python -m benchmark
--help` lists the flags. The nightly integration run scores `qwen3:0.6b` on the
headphones case and fails under `benchmark.scoring.FLOORS`, a tripwire rather than
a target (ADR-0026, ADR-0072).

## Tests

`.\scripts\preflight.ps1` runs everything CI checks, in its order. Neither suite
touches the network or a model server, and both have coverage floors.
`integration/` runs against a real Ollama on a CPU-sized model, nightly with a
five-minute cap (ADR-0026). `tests/test_architecture.py` holds the import graph
([ADR-0047](docs/adr/0047-check-the-import-graph-with-archunit.md)) and
`tests/test_conventions.py` the rules between modules.
[docs/testing.md](docs/testing.md) has every command and the rest.

## Limitations

- **A figure can be real but attached to the wrong product.** Grounding checks
  that a number is in the sources, not whose it is; the benchmark's `attribution`
  metric measures this.
- **A quote is tied to the part of a page under a product's full name.** A verdict
  naming its product short ("The Sony is worth it") belongs to whichever product
  was named above it, as does one under a product the model never reported, and a
  bare price line can pass as a quote. The quote's `source` link shows the page;
  the benchmark's `faithful` metric measures this.
- **A variant named by a word can pass for its sibling.** Every word of a name
  with a digit in it must be on the pages (ADR-0099, ADR-0100), so "WH-1000XM6"
  no longer survives pages about the XM5; the other words need only reach the 0.6
  bar, so "Bose QuietComfort Ultra Earbuds" survives a page about the Ultra
  Headphones, and "Sony WH-1000XM5 Pro" one about the XM5.
- **Stock and condition are only what a page said**, and most say neither. An
  unknown standing is not refused at payment, ranking reads only "out of stock"
  (it goes last), and only
  JSON-LD declarations are read, not Microdata or RDFa.
- **A cached page or answer is as current as its age**, up to a day by default.
- **A named source is a domain, not an author.** `--source @mkbhd` keeps YouTube
  pages, including other people's.
- **Only a year is held to the request.** A name giving only years the request
  does not is dropped (ADR-0102); anything else the request asks for is the
  model's to keep to. A bare figure in the request ("laptop 2000", with no
  currency or "under") reads as a year, and the drops it causes are listed.
- **Names are only as specific as the model makes them.** `lfm2.5` reported "Bose
  ANC" for a product the page named in full.
- **A mixed-currency search scores most of itself on nothing**, since prices are
  never converted (ADR-0043); `--currency` picks which one is scored.
- **Paying is only as good as the page it read**: the merchant is the site the
  product page came from, shown before anything is signed.
- **No real money has moved through the `http` rail.** It has been driven against
  [`demo/merchant.py`](demo/README.md#a-merchant-for-the-http-rail) only; the two
  request shapes are this project's choice, the mandates the standard's.
- A 429 or 503 is retried once after its `Retry-After` (capped at five seconds), a
  failed search after two (ADR-0053). The model is asked once, bounded by
  `--model-timeout` (ADR-0051).
- Pages that refuse or need JavaScript fall back to their snippet, and the run
  says how fetching went: "Got usable page text from 0 of 10 result(s): 7 refused
  (403), 2 timed out".
- **Some hits come without an address.** `ddgs` reads Brave's results as Brave's
  own redirects (`/go/v1/...`), which lead nowhere off its page: such a hit is read
  from its title and snippet alone, linked nowhere, and counted in the log ("3 of
  them came with no address to read").
- DuckDuckGo rate-limits heavy use; `--backend searxng` (`$SEARXNG_HOST`) or
  `brave` (`$BRAVE_API_KEY`) are the way out
  ([ADR-0057](docs/adr/0057-a-search-backend-is-a-row-in-a-table.md)), though only
  the default is exercised against the real thing.
- No model larger than the nightly's `qwen3:0.6b` is scored on a schedule;
  [the benchmark](#the-benchmark) is how to find out on yours.

## License

[MIT](LICENSE). A release carries the same file, in the archive and at
`/app/LICENSE` in the image.
