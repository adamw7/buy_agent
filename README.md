# buy_agent

A shopping agent on a local model, served by [Ollama](https://ollama.com), a
[vLLM](https://docs.vllm.ai) or [TensorRT-LLM](https://nvidia.github.io/TensorRT-LLM/)
you run, or whatever your [LiteLLM](https://docs.litellm.ai) proxy routes to. Say
what you want to buy; it searches the web, extracts up to 10 products and what the
pages say about them, ranks them and logs the best 3.

![The search form, with its settings open](docs/ui.png)

![The top 3 of a run: price, rating, seller, quotes and what each score is made of](docs/results.png)

`demo/recordings/` holds runs of that page --
[`wwii-books-1944-45.mpg`](demo/recordings/wwii-books-1944-45.mpg),
[`wwii-books-1944-45-with-sound.mpg`](demo/recordings/wwii-books-1944-45-with-sound.mpg)
(narrating where the pipeline catches the model out) and
[`laptops-under-1000.mpg`](demo/recordings/laptops-under-1000.mpg), which browsers
download rather than play -- and
[`benchmark-on-cpu.mp4`](demo/recordings/benchmark-on-cpu.mp4), [the
benchmark](#the-benchmark) scoring a real model on a CPU.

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

[docs/architecture.md](docs/architecture.md) draws it (C4),
[How it works](#how-it-works) tells it, and [docs/adr/](docs/adr/README.md) says why.

## Setup

Local only: no API keys, no accounts. Python as in
[`.python-version`](.python-version); for the web UI, Node as in [`.nvmrc`](.nvmrc)
or later.

```powershell
# 1. Ollama, with a model pulled
ollama serve
ollama pull gemma4:12b

# 2. Python environment
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

# 3. Optional: paying for things (see "Letting it buy")
pip install -r requirements-ap2-deps.txt
pip install --no-deps -r requirements-ap2.txt

# 4. Optional: a picture of each result's page in the web UI
pip install -r requirements-screenshots.txt
python -m playwright install --only-shell chromium
```

`--no-deps` is deliberate: the AP2 SDK's metadata pins versions this project does
not use, so its real requirements are pinned in the first file. If that file asks
for a C compiler, PyYAML has no wheel for your Python;
`$env:PYYAML_FORCE_LIBYAML = '0'` builds it as pure Python.

To contribute, `setup.ps1` installs everything the gate needs (the AP2 SDK too, or
the payment tests skip and coverage falls short) and checks the toolchain versions
and for CRLF endings; `preflight.ps1` runs the gate
([ADR-0067](docs/adr/0067-script-the-contributor-setup-and-the-gate.md)):

```powershell
.\scripts\setup.ps1        # .venv, requirements-dev.txt, the AP2 SDK, npm ci in ui/
.\scripts\preflight.ps1    # the gate CI applies; -Only python|ui for one half
```

Alternatives: [another model server](#other-model-servers) skips step 1;
[Docker](docs/docker.md) needs neither toolchain; a release ships the built UI as
an archive and a `ghcr.io` image
([ADR-0030](docs/adr/0030-publish-a-release-as-an-archive-and-an-image.md));
[`compose.yaml`](docs/docker.md#deploying-it-for-more-than-one-machine) serves
other machines beside Ollama and SearXNG, behind a token
([ADR-0092](docs/adr/0092-deploy-the-server-for-more-than-one-machine.md)), as
[`deploy/`](docs/docker.md#on-kubernetes) does on Kubernetes
([ADR-0093](docs/adr/0093-run-on-kubernetes-what-compose-runs.md)).
`python -m scripts.update_ollama` re-pulls Ollama's models and reports which moved
([docs/models.md](docs/models.md)).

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
| `--model` | the provider's own | Ollama tag, the model a vLLM or TensorRT-LLM serves, or a LiteLLM alias |
| `--base-url` | the provider's own | Where that server listens |
| `--results` | `10` | How many products to find (1-50) |
| `--top` | `3` | How many to log (1-50) |
| `--sort-by` | `score` | `score`, `price` or `rating`; the heading names which |
| `--region` | `us-en` | Search region, country then language: `uk-en`, `pl-pl` |
| `--backend` | `ddg` (or `$BUY_AGENT_BACKEND`) | `ddg`, `searxng` or `brave` |
| `--currency` | the pages' own | Count prices in this currency; nothing is converted |
| `--source` | -- | Take the facts from this source only; repeatable |
| `--max-price` | no limit | Report nothing dearer, in the run's currency |
| `--min-rating` | no limit | Report nothing rated below this, out of 5 |
| `--min-reviews` | no limit | Report nothing rated by fewer reviews |
| `--alert-below` | no alert | Say whether anything in stock is at or under this price; removes nothing |
| `--cache-ttl` | `86400` | Seconds pages and answers are reused; `0` is off |
| `--journal` / `--no-journal` | `--journal` | Record this run for the next to compare against |
| `--compare` | off | Report what is cheaper, dearer, new or gone since the last run |
| `--temperature` | `0.0` | 0-2; above `0` answers vary, so are never cached |
| `--num-ctx` | `16384` | Context window in tokens (Ollama only) |
| `--model-timeout` | `600` | Seconds to wait for one answer, asked once |
| `--think` / `--no-think` | `--no-think` | Force thinking mode on or off |
| `--cpu-only` / `--no-cpu-only` | `--no-cpu-only` | Keep the model off the GPU (Ollama only) |
| `--no-fetch` | off | Use search snippets only |
| `--json` | -- | Also write every result to a JSON file |
| `-v` | off | Debug logging |

The report goes to **stdout**, progress to **stderr**, so `> top.txt` keeps just
the answer. Exit codes: `0` found products, `1` failed (reason on stderr's last
line), `2` usage error, `3` found nothing, `4` asked to pay and did not, `5` an
`--alert-below` nothing met, `130` Ctrl-C. `--json` is written either way.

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

Each provider brings its own `--model` and `--base-url` defaults, as
`$OLLAMA_MODEL` and `$OLLAMA_HOST` are Ollama's. The other three are asked through
the `openai` client for the same JSON schema:

| Provider | `--model` | `--base-url` | `--think` is sent as |
| --- | --- | --- | --- |
| `vllm` | `$VLLM_MODEL` (`Qwen/Qwen3-8B`) | `$VLLM_HOST` (`http://localhost:8000/v1`) | `enable_thinking` |
| `litellm` | `$LITELLM_MODEL` (`local_model`, a placeholder for an alias in your proxy's `model_list`) | `$LITELLM_HOST` (`http://localhost:4000/v1`) | `reasoning_effort` |
| `trtllm` | `$TRTLLM_MODEL` (`Qwen/Qwen3-8B`) | `$TRTLLM_HOST` (`http://localhost:8000/v1`) | `enable_thinking` |

- **`--num-ctx` and `--cpu-only` are Ollama's**: not sent elsewhere, and disabled
  in the form.
- **A key** comes only from `$VLLM_API_KEY`, `$LITELLM_API_KEY` or
  `$TRTLLM_API_KEY` -- no flag, so it stays out of shell history and the browser.
  `trtllm-serve` checks none itself; that one is for a gateway in front.
- **A vLLM or TensorRT-LLM serves the one model it started with.** Asking for
  another is answered with what it serves and how to restart it.
- **TensorRT-LLM needs guided decoding on**, or the schema is not enforced (the
  hint says so):

  ```bash
  echo 'guided_decoding_backend: xgrammar' > guided.yaml
  trtllm-serve Qwen/Qwen3-8B --extra_llm_api_options guided.yaml
  ```

- **Whether a request leaves the machine** is up to the LiteLLM proxy's
  `config.yaml`; the LiteLLM SDK is not a dependency.

Why a server you run is still [ADR-0003](docs/adr/0003-local-ollama-no-api-keys.md)'s
local model: [ADR-0028](docs/adr/0028-serve-the-model-from-ollama-or-vllm.md),
[ADR-0068](docs/adr/0068-reach-a-litellm-proxy-as-a-third-model-server.md),
[ADR-0081](docs/adr/0081-reach-tensorrt-llm-as-a-fourth-model-server.md).

### Thinking models

The default model thinks, so thinking off and a 16384-token window are defaults
too: in Ollama's own 4096, the ~4.3k-token extraction prompt has it think until cut
off (`Invalid json output:`), and the wider window fits ten products' JSON
(ADR-0050). Turn it on only to hear the reasoning:

```powershell
python -m buy_agent "wireless headphones under $200" --model qwen3.5:9b --think
```

[The benchmark](#the-benchmark) measures which model does best on your machine.

### Sources you trust

By default the facts come from whatever pages the search returned, usually
affiliate roundups. `--source` names a review site, a section of one, or a YouTube
handle, and the search goes there only:

```powershell
python -m buy_agent "wireless earbuds under $150" --source rtings.com
python -m buy_agent "gaming laptop" --source @mkbhd --source notebookcheck.net
python -m buy_agent "espresso machine" --source https://www.seriouseats.com/coffee
```

Each source is searched separately and the pool cut to `--results`; every figure
and quote is checked against those pages, and nothing falls back to the wider web.
The **domain** is enforced; a handle or section only narrows the search
([ADR-0027](docs/adr/0027-let-the-shopper-name-the-sources.md)). In the browser:
**Trusted sources** under Settings.

### Saying what you will actually buy

Three flags bound the results, enforced in Python after duplicates merge and before
ranking:

```powershell
python -m buy_agent "wireless headphones" --max-price 200
python -m buy_agent "espresso machine" --min-rating 4.5 --min-reviews 500
```

```
1 of 10 product(s) are within the limits (at most 200.00, rated at least 4.5)
```

- **A product missing the figure is kept** -- a blank is more often a page that
  printed none than a product too dear
  ([ADR-0039](docs/adr/0039-enforce-the-shoppers-bounds-in-python.md)) -- and ranks
  after those the limits could check, saying so
  ([ADR-0097](docs/adr/0097-rank-what-a-limit-could-not-check-after-what-it-could.md)).
- **Prices compare within one currency, never converted**: the commonest one the
  pages printed. A price in another passes the budget, scores as the dearest and
  is marked "assumed"
  ([ADR-0043](docs/adr/0043-compare-prices-only-within-one-currency.md)).
- **`--currency` names the scale** instead: `--max-price 800 --currency PLN` is 800
  złoty. A currency no page quotes gets a warning
  ([ADR-0056](docs/adr/0056-let-the-shopper-name-the-currency.md)).

A bound written in the request ("under $200", "at least 4 stars", "over 500
reviews") applies as if its setting were given, unless it was: the CLI logs your
words and the flag they stand for; the browser fills the box, names it beside the
request, and offers to search without it. It is read only next to its unit, so
"200 hours of battery" is no budget
([ADR-0094](docs/adr/0094-apply-a-bound-the-request-states-where-the-shopper-sees-it.md)).

### Letting it buy

Off by default, and impossible without the AP2 SDK. When on, the agent buys,
authorised by signed [AP2](https://ap2-protocol.org) mandates rather than a card
number:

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

The prompt restates the **cart**; without a terminal the run is refused. **The
default rail charges nobody**: it signs a real, verifiable authorisation and stops.
Paying for real needs somewhere to pay:

```powershell
python -m buy_agent "headphones" --pay --rail http --merchant-url https://pay.example --spend-limit 250
```

No merchant is named in this project. The `http` rail asks `{url}/checkout` for a
signed checkout and presents the mandates at `{url}/payment`;
`python -m demo.merchant` is a local one that charges nobody
([demo/README.md](demo/README.md#a-merchant-for-the-http-rail)). `--spend-limit` is
a ceiling in the run's currency. These flags without `--pay` are named as idle.

**Only a product the sources priced can be bought**: a blanked price, an unprinted
currency or a price outside the run's currency is refused -- unlike the bounds,
which keep what they cannot judge.

`$BUY_AGENT_AP2_KEY` points at an EC P-256 private key (`openssl ecparam -genkey
-name prime256v1 -noout -out agent-key.pem`); the dry run makes a throwaway one.
`$BUY_AGENT_AP2_MANDATE` names a pre-signed *open* mandate for buying while you are
away, its constraints checked before anything is sent
([ADR-0046](docs/adr/0046-pay-on-the-shoppers-behalf-with-ap2.md)). In the
browser, **Offer to pay for what it finds** gives each buyable card a Pay button
that asks twice.

### Running the same search twice is nearly free

Page text and model answers are cached on disk for a day, so a re-run to change a
bound, weight or order takes seconds and asks the shops nothing:

```powershell
python -m buy_agent "headphones" --cache-ttl 0      # every page and answer fresh
$env:BUY_AGENT_CACHE_DIR = "D:\scratch\buy-agent" # somewhere else
```

The whole page text is stored, so a cached run extracts what a fresh one would; a
cache failure is a miss, never a failed run
([ADR-0040](docs/adr/0040-cache-the-page-text-on-disk.md)). Each kind is capped at
256 MB, oldest out first
([ADR-0052](docs/adr/0052-cap-the-cache-by-size-as-well-as-age.md)). An answer is
keyed on the whole question (prompt, pages, schema, model, server, settings); runs
above temperature 0 are never cached
([ADR-0044](docs/adr/0044-remember-a-deterministic-model-answer.md)). A day-old
entry is a day-old price: use `--cache-ttl 0` for live figures.

### ...and it says what moved

`runs/`, beside the cache, keeps name, price and currency per product per search:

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

It never expires: ten runs per search, two hundred searches, least recently run
out first. A search is the request plus what shaped it (region, scale, sources,
bounds), never the model
([ADR-0060](docs/adr/0060-keep-a-run-journal-beside-the-cache-not-in-it.md)).
`--no-journal` writes nothing; the browser shows the comparison under the results.

### ...and whether the price you wait for has arrived

`--alert-below` (the form's **Price alert**) says whether anything is at or under a
price, removing nothing:

```powershell
python -m buy_agent "espresso machine" --alert-below 400 --top 1 && notify-me
```

```
PRICE ALERT MET: At or under 400.00 USD: Sage Bambino Plus at 329.00 USD.
```

Only a price the run can place meets it -- not one without its currency or marked
out of stock. When nothing does, the run exits `5` naming the cheapest, so a
scheduled run is a price watch with the journal as history
([ADR-0080](docs/adr/0080-tell-the-shopper-whether-a-price-alert-was-met.md)).

### What each page priced it at

Every grounded listing is kept as an **offer** (price, currency, shop, page), and
merging keeps them all: the card says **3 listings, 129.00-149.00 USD**, the CLI
adds an `offers` line. Ranking, bounds and the currency vote read one headline
price; the cart is built from its listing, naming that shop
([ADR-0058](docs/adr/0058-keep-every-listing-a-product-was-priced-at.md)).

Where a page about it says so, a listing is also **in stock** or not and **new,
used or refurbished** (a `state` line, a pill on the card), grounded and dropped
with the price. Out of stock is never paid for
([ADR-0079](docs/adr/0079-ground-a-listings-stock-and-condition-with-its-price.md)).

### What the pages say

Each product carries up to three quotes (`says` lines, quoted lines on each card,
`opinions` in the JSON). Pages are swept twice, on separate budgets: for lines
quoting a figure, and for lines passing judgement by a vocabulary of verdicts
("reviewers found", "the downside is"), never of subject matter
([ADR-0024](docs/adr/0024-read-and-quote-what-the-sources-say.md)).

A quote must appear as running text (most of its overlapping five-word runs) on a
page naming the product
([ADR-0025](docs/adr/0025-check-a-quote-against-the-page-it-came-from.md)), under
it on a roundup: the nearest line above naming any reported product must name this
one. A line restating a rating or count is a figure unless it also judges
([ADR-0090](docs/adr/0090-keep-a-quote-only-where-a-page-judges-the-product-it-is-filed-under.md)).
Each quote links its page
([ADR-0042](docs/adr/0042-keep-the-page-a-quote-came-from.md)). Quotes are not
scored.

### Why the report is as short as it is

Five steps remove a candidate: a headline posing as a product, a name no searched
page mentions, a name that identifies nothing, a duplicate merged away, and
anything outside your bounds. The CLI logs a count per step (names under `-v`);
the browser lists each under the results with Python's reason
([ADR-0055](docs/adr/0055-report-what-a-run-took-out.md)):

```
The 5 best kettles of 2026   Reads as an article or a shop, not a product.
Bonavita Gooseneck Kettle    No page that was searched mentions it.
Fellow Stagg EKG Pro         Outside the limits you set (at most 100.00 USD).
```

Steps that only *blank* a price, quote or link leave the product in.

## The web UI

`buy_agent.server` serves a JSON API and the Angular app built from `ui/`.

### Starting it on localhost

```powershell
.\scripts\start.ps1
```

It creates `.venv`, installs `requirements.txt`, starts Ollama, pulls the default
model and builds `ui/` where not yet done, then serves and opens the page; Ctrl+C
stops the server, and Ollama if it started it. No arguments: provider, model and
address come from `$env:BUY_AGENT_PROVIDER` and `$env:OLLAMA_MODEL`/`$env:OLLAMA_HOST`
(or the `VLLM_`/`LITELLM_`/`TRTLLM_` pairs), waiting for a non-Ollama server you
run. Without `npm` it serves the API and a 503 page. It installs the AP2 SDK only
when `$env:BUY_AGENT_RAIL`, `$env:BUY_AGENT_MERCHANT_URL`, `$env:BUY_AGENT_AP2_KEY`
or `$env:BUY_AGENT_AP2_MANDATE` is set. Under a restrictive execution policy:
`powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1`.

By hand:

```powershell
# 1. Ollama, in its own terminal -- unless it runs as a service
ollama serve
ollama pull gemma4:12b

# 2. The UI, built once -- and after any change under ui/src
cd ui; npm install; npm run build; cd ..

# 3. The server
.venv\Scripts\Activate.ps1
python -m buy_agent.server         # http://127.0.0.1:8000
```

Without step 2 the page is a 503 saying how to build it. `--ui-dir` points at
another build; `--host`/`--port` move the loopback binding (vLLM also defaults to
8000, so move one). The recordings above are this page with search, fetches and
model scripted ([demo/README.md](demo/README.md)).

The server answers only its own page: a cross-site request, a foreign `Origin` or
a `Host` that merely resolves here is refused. `curl` works; another name needs
`--allowed-host buy.lan`
([ADR-0018](docs/adr/0018-guard-the-loopback-server-against-other-pages.md)).

Under Settings, **Model server** picks the provider and **Model** lists what it
serves, marking a configured model `not served` and one that cannot chat
`embedding only` ([ADR-0032](docs/adr/0032-say-which-models-can-answer-a-prompt.md)).
The page refuses what the server would, on its ranges
([ADR-0033](docs/adr/0033-let-the-form-refuse-what-the-server-would.md)). A failed
or stopped run offers **Download log**; a finished one **Re-order these**, which
re-ranks without re-running
([ADR-0035](docs/adr/0035-re-sort-a-finished-run-without-running-it-again.md)), and
**Download results**, what `--json` writes.

### A picture of each page

With [Playwright](https://playwright.dev/python/) installed (step 4 of
[Setup](#setup)), each card shows its page, taken by one headless browser launched
on demand and closed after a minute idle. Only a server bound to this machine takes
pictures: one on the network would photograph a router's page for anyone
([ADR-0065](docs/adr/0065-photograph-each-products-page-from-a-server-bound-to-this-machine.md)).

### The API

`GET /api/search/stream` relays a run's log lines as Server-Sent Events, with a
`step` event as each step starts, ending on `result` or `failure`; `POST /api/search` is the same run as one JSON reply:

```powershell
curl -X POST http://127.0.0.1:8000/api/search `
  -H "Content-Type: application/json" `
  -d '{"request": "espresso machine", "top": 5, "sort_by": "price"}'
```

| Endpoint | Answers with |
| --- | --- |
| `GET /api/config` | The form's defaults, as `--help` prints them |
| `GET /api/models` | What a named server serves, or why it could not be asked |
| `GET /api/sources` | Whether a Trusted sources field names sites |
| `GET /api/bounds` | What the request itself asks for, for the form to fill in |
| `GET /api/screenshot` | A JPEG of the page at `url`, where the server takes pictures |
| `POST /api/search` | One run, as JSON |
| `POST /api/rank` | A finished run's products in another order |
| `POST /api/pay` | One of those products bought, with the approval the page witnessed |
| `GET /api/search/stream` | One run, as an event stream |
| `GET /healthz` | That the server is up, to anybody, with no token |
| `GET /readyz` | 503 while it stops or its model server does not answer |
| `GET /metrics` | Requests, runs and connections for Prometheus, behind the token |

A re-sort or payment sends back its run's `seal`: the server takes back only the
products it gave. With `$BUY_AGENT_API_TOKEN` set, every request but the probes
carries it, as `Authorization: Bearer <token>` or a browser's password (ADR-0092).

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

The control flow is fixed, not a tool loop: the LLM does what small models are
reliable at -- rewording a request, reading facts out of prose -- and Python the
rest (ADR-0002). Beyond the quotes and bounds above:

- **Structured output.** Both calls use JSON-schema mode, so decoding cannot drift
  into prose; an unknown price is `-1`, not `null`, so `"N/A"` is impossible
  (`buy_agent/models.py`).
- **Pages, not snippets.** A snippet for "headphones under $200" holds one number:
  the $200. Each page is fetched and condensed (`buy_agent/fetch.py`).
- **What a page declares.** Shops' schema.org JSON-LD is written as lines a shop
  would print -- "Sony WH-1000XM5: 348.00 USD, in stock, condition: new" -- ahead of
  the page text, read and grounded like any other line (`buy_agent/structured.py`,
  [ADR-0078](docs/adr/0078-read-what-a-page-declares-as-lines-it-prints.md)).
- **Grounding.** `buy_agent/verification.py` drops products no source names and
  blanks figures the text does not show, so a blank never wins: a rating or count
  scores neutral, a price as the dearest.

### Ranking

`rank_products` scores each product in `[0, 1]`:

| Criterion | Weight | Notes |
| --- | --- | --- |
| Rating | 0.5 | `rating / 5` |
| Popularity | 0.2 | `log10(reviews)`, saturating at 1,000 reviews |
| Price | 0.3 | Relative to the other candidates: cheapest 1.0, dearest 0.0 |

A missing rating or count scores 0.5, not 0, so an unpublished rating is not buried
under a bad one. A missing price scores as the dearest (0.0 when prices differ):
what nobody priced can be neither bought nor budgeted
([ADR-0096](docs/adr/0096-score-an-unknown-price-as-the-dearest-one.md)). A listing
out of stock comes after every other, in every order
([ADR-0095](docs/adr/0095-rank-a-listing-no-page-has-in-stock-after-every-other.md)),
and a product a limit could not check after those it could; each says why beside
its score, on the card and in the report's `placed` line
([ADR-0097](docs/adr/0097-rank-what-a-limit-could-not-check-after-what-it-could.md)).
Change the mix with `AgentConfig(weights=RankingWeights(rating=0.7, price=0.3, ...))`.
Each score reports its shares, weights and which were assumed
([ADR-0041](docs/adr/0041-report-what-a-score-is-made-of.md),
[ADR-0045](docs/adr/0045-report-the-weights-a-score-was-blended-by.md)):

```
#1  Anker Soundcore Q30
     score  : 0.650  (rating 0.50 x0.50 assumed, popularity 0.50 x0.20 assumed, price 1.00 x0.30)
```

## The benchmark

Which local model should the agent use, and did a prompt or threshold change help?
`benchmark/` asks a model what a run asks -- a search query, then the products,
figures and quotes on the pages -- over three fixed cases, through the real
pipeline, and scores it against answer keys. Nothing touches the web, so every
model reads the same pages
([ADR-0036](docs/adr/0036-score-the-agent-against-a-fixed-answer-key.md),
[ADR-0070](docs/adr/0070-compare-local-models-and-give-the-comparison-a-page.md)).

![The benchmark's standings: qwen3:0.6b, run on a CPU, between the two reference answers](docs/benchmark.png)

A frame of [`demo/recordings/benchmark-on-cpu.mp4`](demo/recordings/benchmark-on-cpu.mp4):
4 min 7 s, narrated and captioned, scoring `qwen3:0.6b` in Ollama on four Xeon
cores, no GPU -- the recorder refuses a take where `ollama ps` ever showed GPU
memory ([demo/README.md](demo/README.md#the-benchmark-on-a-cpu)).

### Reading the standings

Each case (headphones in dollars, a gaming laptop in the thousands, an espresso
machine in euros) carries what trips small models: a headline or shop posing as a
product, one product under two names, a monthly payment posing as the price, a
Canadian listing, decimal commas. It scores in `[0, 1]` for real products, their
figures, their pages' verdicts, links to pages about them and the key's order, in
found-versus-right pairs so neither silence nor nonsense earns anything; the query
is scored apart. Two references need no model: `perfect` (the key, 1.000) and
`sloppy` (a small model's mistakes). [docs/testing.md](docs/testing.md#the-benchmark)
has the metrics, the board and how the keys are kept honest.

### What the recorded run found

`qwen3:0.6b` (Q4_K_M, 397 MB, Ollama 0.35.1, 6 October 2026) scored 0.725, between
`sloppy`'s 0.605 and `perfect`'s 1.000, in 2 min 29 s. (The scorer has moved since;
`sloppy` now scores 0.614: 0.726, 0.574, 0.540.) Every query passed and nothing
reported was invented or repeated; it lost points by reporting too little (three or
four products for five slots, no quotes) and, on the euro case, misattributing two
figures and mislinking one product:

| Case | Score | Real products, of 5 | Figures right | Model time |
| --- | --- | --- | --- | --- |
| `headphones` | 0.796 | 4 | 12 of 12 | 1 min 02 s, loading the model included |
| `laptops` | 0.736 | 3 | 9 of 9 | 45.0 s |
| `espresso` | 0.642 | 3 | 7 of 9 | 40.8 s |

One model, once, on one machine; [running it](#running-it) scores yours.

### Running it

```powershell
python -m benchmark.server                       # the page, on http://127.0.0.1:8100
python -m benchmark --all-models                 # every model the server holds, here
python -m benchmark --model qwen3:4b --model gemma4:12b --case espresso
python -m benchmark --scripted perfect           # no model at all: 1.000 by construction
python -m benchmark --baseline before.json       # what moved since an earlier --json
```

On the page, tick models, references and cases, then **Run**; a model's name opens
what it did per case. `python -m benchmark --help` lists the flags. The nightly
integration run scores `qwen3:0.6b` on `headphones` and fails under
`benchmark.scoring.FLOORS`, a tripwire, not a target (ADR-0026, ADR-0072).

## Tests

`.\scripts\preflight.ps1` runs what CI checks, in its order. Neither suite touches
the network or a model server; both have coverage floors. `integration/` runs
nightly against a real Ollama on a CPU-sized model, capped at five minutes
(ADR-0026). `tests/test_architecture.py` holds the import graph
([ADR-0047](docs/adr/0047-check-the-import-graph-with-archunit.md)),
`tests/test_conventions.py` the rules between modules.
[docs/testing.md](docs/testing.md) has the rest.

## Limitations

- **A figure can be real but someone else's.** Grounding checks a number is in the
  sources, not whose it is; the benchmark's `attribution` measures this.
- **A quote belongs to the nearest full name above it.** A verdict naming its
  product short ("The Sony is worth it") goes to whichever product was named above,
  as does one under a product the model never reported, and a bare price line can
  pass as a quote. Its `source` link shows the page; `faithful` measures this.
- **A variant named by a word can pass for its sibling.** Every word of a name with
  a digit must be on the pages (ADR-0099, ADR-0100), so "WH-1000XM6" fails on XM5
  pages; other words need only the 0.6 bar, so "Bose QuietComfort Ultra Earbuds"
  survives a page about the Ultra Headphones, and "Sony WH-1000XM5 Pro" one about
  the XM5.
- **Stock and condition are only what a page said**, and most say neither. Unknown
  standing is not refused at payment, ranking reads only "out of stock", and only
  JSON-LD is read, not Microdata or RDFa.
- **A cached page or answer is as current as its age**, a day by default.
- **A source is a domain, not an author.** `--source @mkbhd` keeps other people's
  YouTube pages too.
- **Only a year is held to the request.** A name giving only years the request does
  not is dropped (ADR-0102); the rest is the model's to keep. A bare figure ("laptop
  2000") reads as a year, and the drops it causes are listed.
- **Names are as specific as the model makes them.** `lfm2.5` reported "Bose ANC"
  for a product the page named in full.
- **A mixed-currency search scores most of itself on nothing** (ADR-0043);
  `--currency` picks the one scored.
- **Paying is as good as the page read**: the merchant is the product page's site,
  shown before anything is signed.
- **No real money has moved through the `http` rail**, only
  [`demo/merchant.py`](demo/README.md#a-merchant-for-the-http-rail); its two request
  shapes are this project's, the mandates the standard's.
- A 429 or 503 is retried once after its `Retry-After` (capped at five seconds), a
  failed search after two (ADR-0053). The model is asked once, bounded by
  `--model-timeout` (ADR-0051).
- Pages that refuse or need JavaScript fall back to their snippet, and the run says
  how fetching went: "Got usable page text from 0 of 10 result(s): 7 refused (403),
  2 timed out".
- **Some hits have no address.** `ddgs` gives Brave's results as Brave's own
  redirects (`/go/v1/...`): such a hit is read from title and snippet, linked
  nowhere, and counted ("3 of them came with no address to read").
- DuckDuckGo rate-limits heavy use; `--backend searxng` (`$SEARXNG_HOST`) or `brave`
  (`$BRAVE_API_KEY`) are the way out
  ([ADR-0057](docs/adr/0057-a-search-backend-is-a-row-in-a-table.md)), though only
  the default is tested against the real thing.
- No model above the nightly's `qwen3:0.6b` is scored on a schedule;
  [the benchmark](#the-benchmark) finds out on yours.

## License

[MIT](LICENSE). A release carries it in the archive and at `/app/LICENSE` in the
image.
