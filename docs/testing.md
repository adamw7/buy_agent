# Tests

Two unit suites, one per language, the build in a browser, and the checks around
them: what the [README](../README.md) leaves out.

```powershell
.\scripts\setup.ps1           # what every line below needs, the AP2 SDK included
.\scripts\preflight.ps1       # everything ci.yml checks: its jobs run this script

python -m pytest              # whole suite
python -m pytest tests/test_ranking.py::test_cheaper_wins_when_rating_is_equal
python -m pytest -n 3 --cov   # three workers, with coverage and its floor
python -m pylint buy_agent    # the linter, from the repository root
python -m mypy buy_agent      # the type checker, likewise

cd ui; npm test               # the UI's tests, in jsdom
cd ui; npm run test:coverage  # the same, with a coverage floor
cd ui; npm run lint           # ESLint and angular-eslint, templates included

python -m pytest integration  # against a real Ollama; see below
python -m pytest browser      # the build in Chromium; see below
```

## The unit suites

2720 Python tests and 379 UI tests, touching neither the network nor a model
server:

- the model is faked through `BuyAgent(llm=...)`, a class with one `answer`
  method, the whole of `chat.ChatModel`;
- search and fetch are patched on `buy_agent.agent`; the backends' own tests patch
  `buy_agent.search.DDGS` and `buy_agent.search.httpx.get` (ADR-0057);
- the clients `buy_agent.providers` builds are patched where it imports them;
- server tests hand `create_server` a stub agent and a stand-in camera, and
  `screenshots.Camera` takes `launch=`, so no test starts a browser (ADR-0065).

The only sockets are loopback. `conftest.py` points `$BUY_AGENT_CACHE_DIR` at a
scratch directory per test (ADR-0044) and unsets `$BUY_AGENT_AP2_KEY`,
`$BUY_AGENT_AP2_MANDATE` and `$BUY_AGENT_MERCHANT_URL`, so a developer's paying
setup never reaches the suite.

Payment tests sign real SD-JWT mandates with keys made in the test and read them
back through the AP2 SDK's verifier. That needs `pip install -r
requirements-ap2-deps.txt`, then `pip install --no-deps -r requirements-ap2.txt`
(`--no-deps` on the second only, or `cryptography` arrives without `cffi`). The
HTTP rail's transport is patched in `buy_agent.rails`.

### What skips

Optional prerequisites skip, never fail:

- **`needs_ap2`** (48 tests) asks `mandates.available()` once, on the parametrised
  case that reaches signing, not the whole function. Both workflows install the
  SDK; the coverage floor needs it.
- **`needs_powershell`** skips 16 of the 22 tests in `tests/test_start_script.py`
  and all 4 in `tests/test_setup_scripts.py` without `pwsh` or `powershell`.
- `tests/test_session_hook.py` (12) skips on Windows.
- One test in `tests/test_benchmark_server.py` binds to `::1`, skipping where it
  cannot.

So the SDK without PowerShell reads `2456 passed, 20 skipped`;
`requirements-dev.txt` alone, `2408 passed, 68 skipped`.

### Across processes

The gate runs `python -m pytest -n 3 --cov` (ADR-0076):
[pytest-xdist](https://pypi.org/project/pytest-xdist/) shares tests over three
workers, and [pytest-cov](https://pypi.org/project/pytest-cov/) combines their
coverage into `.coverage`, prints `.coveragerc`'s table and fails under its
`fail_under`; `python -m coverage report` rereads it. Three was measured on CI's
runners (timings in the ADR), and every machine runs three, since `ci.yml` checks
through `preflight.ps1` (ADR-0091).

`pytest.ini` asks for no workers, so a bare run, a single test, `integration/` and
mutmut run in one process. A test passing alone and failing under `-n 3` leans on
another's leftover state, or checks what its code does on its own thread after
answering: the camera answers before letting a crashed browser go, so those tests
wait for its thread, not the answer.

### `pytest.ini`

- **Deprecation warnings are errors**, in both suites, so a moved pin says which
  call needs changing. A dependency's warning about itself gets an `ignore` line
  naming the message, module and the upgrade that removes it.
- **`timeout = 60`** per test, via
  [pytest-timeout](https://pypi.org/project/pytest-timeout/). Nothing sleeps, so a
  minute catches a stuck test (a fetch reaching the real web, an unanswered
  socket), not a slow one. Linux fails the test; Windows dumps every stack and
  ends the process.
- Live tests use `integration.LIVE_TIMEOUT_SECONDS` (120), held by a convention
  test above the unit cap and below `integration.yml`'s five minutes.

### Pylint and mypy

Both run after the tests, over the package `.coveragerc` names in `source` and
`setup.cfg` mutates, and must report nothing. `ci.yml` restores `.mypy_cache`,
keyed on the job's requirements files and `setup.cfg`; a warm cache turns nine
seconds into one (ADR-0076).

**Pylint** (ADR-0048) leaves out the tests, whose fixtures shadow names by design.
`.pylintrc` turns off three checks (docstrings everywhere, too few public methods,
too many dataclass fields), each with its reason; anything else is suppressed on
its line with a sentence above, a convention test fails a suppression without one,
and `useless-suppression` fails a stale one. Fifteen of the twenty-five optional
checkers are loaded, each a rule the package already follows; the other ten carry
their reasons in the same file (ADR-0049).

**Mypy** (ADR-0063), in `setup.cfg [mypy]`: default checks plus
`warn_unused_ignores`, not `strict`. Libraries neither tool can read (the AP2 SDK
and its two signing libraries, Playwright, `lxml`) are listed per tool, as
`ignore_missing_imports` and `ignored-modules`/`extension-pkg-allow-list`, and a
convention test keeps the lists together.

### The UI's checks

- **`npm run build` is the type check.** `ui/tsconfig.json` sets `strict` and
  `strictTemplates`; `ui/tsconfig.app.json` adds `noUncheckedIndexedAccess` for
  shipped code only, so maps a template looks up by payload key (`App.receipts`,
  the form's `limits` and `placeholders`) declare `| undefined` themselves.
- **`npm run lint`**: ESLint with `typescript-eslint` and `angular-eslint` over
  `src/`, templates and specs included, configured like `.pylintrc` (ADR-0066).
  `no-restricted-syntax` refuses `on*` attributes and `javascript:` URLs, which
  the CSP would block and jsdom would not.
- **`npm run format:check`**: Prettier; `npm run format` fixes it.
- **Accessibility**: `ui/src/app/a11y.ts` runs `axe-core` over each component in
  `TestBed`, rules enabled one at a time with reasons; an inconclusive rule fails.
  Contrast and target size need a real browser, and stay out of the browser tests
  too while the light theme fails contrast (ADR-0087). Detail in `ui/README.md`.

### Coverage

Python: 99% of lines and branches (`.coveragerc`) over `buy_agent/` in `source`,
plus `benchmark/` and `scripts/` in `source_dirs`, measured but not mutated,
linted or type-checked (ADR-0064). UI: 98% of statements and lines in
`ui/angular.json`; no branch floor, since v8 attributes template branches to
unreachable positions.

### Convention tests

Coverage cannot see rules *between* files, so `tests/test_conventions.py` asserts
them (ADR-0014):

- the three failure modes are handled in all three places, and every sort
  criterion, provider, rail and backend is offered everywhere;
- both front ends refuse a number in the same words, the form takes its ranges off
  the server, and `ui/src/app/agent.types.ts` mirrors every payload (ADR-0033,
  ADR-0071); the form's groups of settings are `--help`'s, titled alike
  (ADR-0108);
- the `Dockerfile`, `.dockerignore`, workflows, release, nightly, mutation and
  audit settings agree, and every model server's variables are named wherever
  listed by hand (ADR-0081);
- every workflow sets Python and Node up from `.python-version` and `.nvmrc`, the
  scripts read them, and nothing writes either version down; `ci.yml` checks only
  through `scripts/preflight.ps1`, beside installing (ADR-0091);
- workflows name actions by major tag; Renovate pins images by digest, not actions
  (ADR-0103);
- everything a release publishes is scanned before it is pushed and attested, and
  only a job that attests can mint a token naming the run (ADR-0069);
- the image installs `requirements-lock.txt`, which pins what `requirements.txt`
  pins, names a regeneration command Renovate can parse in its header, and
  constrains every install of `requirements-dev.txt`; `compose.yaml` refuses to
  start without a token, gives the server longer to stop than it drains for, and
  points the `searxng` row at a SearXNG answering JSON (ADR-0092);
- `deploy/kustomization.yaml` applies every manifest beside it; no pod is told
  where its Services are; the token is a Secret's required key; the probes ask
  what the server answers without one; the image's numeric user runs the pod and
  owns its cache, mounted where the image keeps it; and the cluster runs compose's
  images, which Renovate reads in both (ADR-0093);
- ADRs are indexed, skills name real paths, and every Markdown link resolves;
- every package module is named in a box of `docs/architecture.md`'s diagrams, and
  every component a box names exists;
- `ci.yml`'s browser job runs the browser tests a bare run leaves out, refuses to
  pass by skipping them, opens the build the `ui` job tested (ADR-0087), and
  installs the browser as `screenshots.INSTALL` says, no `--with-deps` (ADR-0105);
- tsconfig strictness stays on, every `computed` a template iterates declares its
  type (Stryker widens an inferred one, ADR-0061), and every CSS token read is
  declared, with a dark value and no fallback;
- requirements match imports; pylint and mypy read the package the other tools
  measure, and no suppression lacks a reason;
- every `*Error` is raisable, and only the `__main__` guard calls `sys.exit`;
- the demo's stand-in model listing takes every argument the server hands the real
  one, since nothing imports `demo/`;
- no test is switched off, nothing sleeps but `tests/test_server.py`, and the
  environment changes only through `monkeypatch`;
- no test binds by name a failure `providers` defines: `test_providers.py` reloads
  it, and an `except` built after the reload misses the class bound before, which
  only another order shows;
- every module logs under the package's name in deferred form, leaving stdout to
  the report.

`tests/test_logging_contract.py` checks that the ten heuristics that take something
away log how many at INFO and which at DEBUG, and that the six removing whole
products call `record` while the four that blank do not (ADR-0055).

### Architecture tests

`tests/test_architecture.py` asserts the import graph with
[ArchUnitPython](https://github.com/LukasNiessen/ArchUnitPython) (ADR-0047), in
forty-six rules:

- no cycles, and no imports from `tests/`, `integration/`, `browser/`,
  `benchmark/`, `demo/` or `scripts/`;
- no subprocesses but Playwright's Chromium;
- no async; threading only in `fetch`, `providers`, `server`, `deployment` and
  `screenshots`;
- downward-only layers (entry points, web, orchestration, pipeline, paying, seams,
  settings, domain);
- one module per seam (`ap2`, model clients, search libraries, the HTML parser,
  Playwright, `argparse`), and HTTP only in `fetch`, `providers`, `rails` and
  `search`;
- optional installs (the AP2 SDK and its signing stack, Playwright) imported only
  inside the functions using them, and, where they cannot be imported, every
  module loading and both doors printing help;
- `tempfile`/`hashlib` only in `cache`, `decimal` only in `money`;
- env reads only in `config`, the three tables, `cache` and `mandates`;
- no clock in `search` or `fetch`, which are handed a `wait` (ADR-0053);
- stdlib network modules only in `server`, which imports nothing third-party;
- the two doors don't import each other;
- `providers` and `rails` are read only by `config` and the doors; `search_web`
  and `enrich` are imported only by `agent`, where the suite patches them;
- `server` names no step, product, cart or history: every payload is `api`'s;
- `screenshots` is known only to `server` and `api`, `bounds` only to the doors;
- `chat.py` knows nothing of products, of the seams only `journal` names the
  domain, and `money.py` is a leaf;
- `words.py` reaches only `money` (ADR-0106), `bounds.py` only `money` and
  `words`;
- pipeline steps don't chain each other, read no env, files, clocks or randomness,
  never read the journal, and with `agent` declare no pydantic schema;
- decision modules never reach the model, fetch or search, and neither
  `extraction` nor `providers` knows the answer cache exists.

Every rule sets `ignore_type_checking_imports=True`: an import under
`if TYPE_CHECKING:` never runs. A negated rule over nothing passes, so helpers
naming modules check each exists, and a forty-seventh test puts every module in
exactly one layer. Edges inside a layer are skipped, hence own rules for the two
doors, the seams under the journal and the domain under `money.py`. Every rule
also skips edges onto `__init__.py` (how `from buy_agent import mandates` is
drawn), so a forty-eighth test reads those imports with `ast` and holds them to
`_THROUGH_THE_PACKAGE`, each an edge the layer table names.

Two of those rules and five convention tests are [ArchUnit](https://www.archunit.org)
rules from [adamw7/tools](https://github.com/adamw7/tools): no process, no socket,
`*Error` raisable, only the guard exits, no disabled test, no sleeping,
`monkeypatch` only.

### Windows

`ci.yml` runs on Linux for pushes and pull requests, adding Windows on the Saturday
04:09 UTC schedule and `workflow_dispatch`, `fail-fast` off (ADR-0020, ADR-0037),
with a concurrency group naming the event. Dispatch a branch touching paths,
encodings, sockets, MIME types or `start.ps1`.

### The PowerShell scripts

`scripts/start.ps1` reads provider, model and address from one `AgentConfig()`,
starts only Ollama, and installs the AP2 SDK (by `mandates.INSTALL`) only when the
paying variables are set. `tests/test_start_script.py` parses it through
`tests/start_script_probe.ps1`, dot-sources its functions, runs every program
through `Run` against a stubbed clock and web request, and reads back JSON;
`tests/test_setup_scripts.py` does the same for `scripts/setup.ps1` and
`scripts/preflight.ps1`. `tests/test_conventions.py` holds what `setup.ps1`
installs to `ci.yml` (ADR-0067); `preflight.ps1` checks what `ci.yml` runs, since
each job runs it (ADR-0091). Both setting-up scripts install
`requirements-ap2-deps.txt` with `$PYYAML_FORCE_LIBYAML` at `0`, so PyYAML needs no
compiler where it has no wheel; runners have one, so a convention test holds it.

## Integration tests

The unit tests raise Ollama's errors themselves, so the claims about Ollama -- a
schema-compiled grammar makes `"N/A"` impossible (ADR-0004), `reasoning=False` and
`num_ctx=16384` let a thinking model answer (ADR-0019), a stopped server raises raw
`httpx` errors -- are checked in `integration/` on a CPU-sized model (ADR-0026):

```powershell
ollama pull qwen3:0.6b
python -m pytest integration
```

The model is real; the web is `benchmark/corpus.py`'s ten pages, condensed by the
real `fetch.condense` on the real budgets, so the prompt is production-sized. One
session-scoped pipeline run serves 24 of the 31 tests; the other seven ask Ollama
themselves (a listing, a query, and what a stopped server or an unpulled model
raises). Of the 24, eleven score the run as the benchmark does, twelve assert what
holds whatever the model said (every name, figure, quote and link is in the
sources, currencies travel with prices, nothing repeats, the ranking is ordered),
and a smoke test checks something was extracted. Only the two about quotes can pass
with nothing to check: `qwen3:0.6b` quotes one product on a good night, none on a
bad one, so the scorecard's `quotes` floor is 0 and what it quotes is held to
`faithful`'s. The session ends printing the scorecard, query and per-question
times, pass or fail, in `python -m benchmark`'s words (ADR-0072), then each product
as the model extracted it, sentinels and all, before grounding -- so a night with
no figures shows whether the model gave none or grounding took them.

| Variable | Effect |
| --- | --- |
| `BUY_AGENT_TEST_MODEL` | Test another tag instead of `qwen3:0.6b` |
| `BUY_AGENT_REQUIRE_OLLAMA` | Fail where Ollama is absent, instead of skipping |
| `BUY_AGENT_SCORECARD` | Also write the scorecard here, as `python -m benchmark --json` does |

`.github/workflows/integration.yml` sets the second and third, runs at
`41 3 * * *` and on demand, never on a pull request, capped at **five minutes**. It
uploads the `scorecard` artifact, green or red, shown on every run's summary.
Ollama and the model are deliberately unpinned: noticing a release that changes
decoding is half the job.

## The browser tests

The unit suites run components in jsdom and handlers over loopback, but never the
*build*: what Angular wrote, under the server's CSP. `browser/` does (ADR-0087):

```powershell
cd ui; npm run build; cd ..
python -m pytest browser
```

Each test serves the build through `create_server` on a loopback port, agent stood
in, and opens it in Playwright's headless Chromium (the library
`requirements-screenshots.txt` pins and the browser `screenshots.INSTALL` names,
both installed by `scripts/setup.ps1`). A test fails on any error the page reports,
the one place a refused inline script, handler or stylesheet shows. One checks
`styles.css`'s tokens apply; one runs a search through the event stream, holds the
cards to the run's order and opens the folded log; one fails a search and reads the
`failure` event's words on the page. Each was checked against its breakage
(`inlineCritical` on, `.js` or `.css` served as `text/plain`, the failure sent as
`error`), all of which every unit test passed.

Like `integration/`, it is outside `testpaths`, so a bare `pytest` never reaches it
and `tests/` starts no browser. Without a build or browser it skips; `ci.yml`'s
`browser` job sets `BUY_AGENT_REQUIRE_BROWSER`, failing instead. That job waits for
`ui` and opens the build it kept, on Linux every push and pull request, on Windows
weekly. Nothing sleeps: tests wait with Playwright's `expect`.

## The benchmark

The live tests ask whether the promises held; `benchmark/` asks whether a change
made things *better*, and which local model does best, scoring runs against a key
(ADR-0036, ADR-0070):

```powershell
python -m benchmark --scripted perfect          # no model, no network: 1.000 on every case
python -m benchmark --scripted sloppy           # the same, wrong in the ways small models are
python -m benchmark --model qwen3:0.6b --model llama3.2:3b   # two models, every case
python -m benchmark --all-models --case espresso             # all Ollama holds, one case
python -m benchmark -v --json standings.json    # the provider's own model, keeping the numbers
python -m benchmark --baseline standings.json   # ...and later, what moved since
python -m benchmark.server                      # the same comparison, as a page
```

### The cases

A case is one use of the agent: a request, the pages its search returns, the key to
what they print, what a refined query owes the request, and a perfect and a sloppy
script (`benchmark/cases.py`). Nothing touches the web: every contender reads the
same pages, through the real `fetch.condense`.

| Case | Request | What it asks of a model |
| --- | --- | --- |
| `headphones` | comfortable noise cancelling headphones for flights, under $350 | Ten pages pricing several products each, a euro listing, a headline and a shop's name, one product under two names. The nightly's corpus. |
| `laptops` | a gaming laptop light enough to carry to lectures, under $1,500 | Prices in the thousands beside spec sheets, a monthly payment, a student price, "$150 cheaper", a Canadian listing |
| `espresso` | espresso machine for a small kitchen, under 400 euros | Decimal commas and dotted thousands, an American review in dollars, cashback and accessories |

Each key (`benchmark/answers.py` for the first, the case's module for the others)
records per product the **sets** of `(price, currency)` and `(rating,
review_count)` the pages print, so any printed figure counts and a mispairing does
not (ADR-0022), and the **verdicts** the pages pass on it, line by line, so a quote
counts only as one of them (ADR-0073). A reported name matches an entry by its
words, as grounding does, except that two names each carrying a model number the
other lacks are two products: "WH-1000XM4" is not the XM5. `benchmark/scoring.py`
scores eight shares in `[0, 1]`:

| Metric | What it counts |
| --- | --- |
| `identified` | Slots filled with a product that is really there |
| `genuine` | Reported entries that are a real product, not a shop and not a repeat |
| `figures` | Price, rating and review count reported *and* printed for that product |
| `attribution` | The other half: figures printed for somebody else |
| `links` | Products pointed at a page that is about them (ADR-0017) |
| `quotes` | Products a page judges, carrying one of the verdicts it passed on them (ADR-0024) |
| `faithful` | The other half: quotes that are not, word for word, a verdict on that product |
| `order` | Pairs ranked in the order the key's figures give -- the figures the run reported, where the key accepts them |

Pairs are shown half by half, so a scorecard tells reporting nothing from reporting
nonsense. The score weighs each pair by the weighted harmonic mean of its halves
(`scoring.PAIRS`), counts a share with nothing to count as 0, and pays `order` only
above the half a shuffle gets (`scoring.CHANCE`), so silence and luck earn nothing
(ADR-0074). The scorecard's `weighed as` line shows what each part came to.

`integration/test_benchmark.py` fails a metric under `benchmark.scoring.FLOORS`, on
`headphones` alone. The floors are a **tripwire, not a target**: raise one only in
its own commit, quoting runs. `order`'s 0.25 is still below a shuffle's half; the
nightly's kept scorecards (ADR-0072) are the runs to quote when it is raised.

`benchmark/query.py` scores the query apart: each constraint the request states
kept (a case lists the spellings that keep it), no brand or figure the shopper did
not give, twenty words or fewer. A garbled query is one failed check, since the
agent then searches with the request.

### Comparing models

A contender is a model on a server, reached through its provider row as a run
reaches one, or a scripted answer, run over each case and timed per question. An
answer the server cannot read scores 0 for that case; a model that cannot be asked
(not running, not pulled, too slow) is reported in the server's words and its other
cases skipped. Standings rank by cases run, then mean score, query and time.
`python -m benchmark` prints each scorecard, then the standings, and exits 0 only
when every run finished and cleared every floor.

Every run is kept on a board, `$BUY_AGENT_CACHE_DIR/benchmark/board.json`, read
afresh by both doors, so last week's model stands beside today's; `--no-save` keeps
a run off it, a run whose case's pages or key changed is left out, and **Clear the
board** forgets all. A run records what it was scored under
(`benchmark/pipeline.py`): a fingerprint of the code between pages and scorecard
(docstrings and comments aside), the settings reaching the model, and its server's
digest for the tag. One under other code or settings is kept, ranked and marked
**stale**, and a row spanning two builds says so (ADR-0075). Every module
`BuyAgent.run` reaches is in `pipeline.MODULES` or in
`tests/test_benchmark_compare.py`'s `OUTSIDE_THE_FINGERPRINT`, saying why it moves
no score. `--json` writes the standings as the page reads them; `--baseline FILE`
sets each run beside the same contender's run of the case in such a file, metric by
metric, which the board, keeping only the latest, cannot.

`python -m benchmark.server` serves the page on `http://127.0.0.1:8100`: pick a
server, tick its models (an embedding model is shown, not tickable) and the cases,
and read the standings as runs finish. One comparison runs at a time and outlives
the tab; **Stop** ends it at the next step. The page is static files in
`benchmark/web/`, no build, behind the shop's handler, admitted and answered as the
shop is (ADR-0018).

### Keeping the keys honest

`tests/test_benchmark_cases.py` reads every key back off its condensed pages, no
model: every figure printed, every page an entry lists mentioning it and every page
mentioning it listed, every verdict a line of a page about its product, every line
the opinion sweep takes given to a product or listed as about nobody, each
`PERFECT` scoring exactly 1.000, each `SLOPPY` hitting its pinned counts. **Editing
a case's pages means re-running it.** `tests/test_benchmark.py` holds the scorer's
rules, among them which names it may take from the pipeline it scores and that the
key takes none that decide anything (ADR-0073); `tests/test_benchmark_compare.py`
the comparison, board and command line; `tests/test_benchmark_server.py` the page:
its routes, and a script that loads nothing inline, writes no markup and reads only
fields a payload carries.

## Mutation testing

[mutmut](https://github.com/boxed/mutmut) runs over `buy_agent/` in
`.github/workflows/mutation.yml` every Saturday at 05:17 and on demand, never on a
pull request (ADR-0016). It fails under 75% and sits near 84%; many survivors are
equivalent (help text, log wording). Settings, `also_copy` included, are in
`setup.cfg`:

```powershell
pip install -r requirements-mutation.txt
python -m mutmut run                        # a couple of minutes; results cached
python -m mutmut results --all true > mutation-results.txt
python scripts/mutation_report.py mutation-results.txt
python -m mutmut browse                     # or read them one mutant at a time
```

A run tests a copy in `mutants/` (git-ignored) whose modules are wrapped in
mutmut's trampoline. So tests reading source use `conftest.SOURCE_ROOT`, files read
from outside the package go in `also_copy`, and no test reads a declaration such as
`__kwdefaults__` off a function object, which the trampoline strips.

### The front end's own run

[Stryker](https://stryker-mutator.io/) runs over `ui/src/app` in
`.github/workflows/mutation-ui.yml` at `23 6 * * 6` and on demand (ADR-0061),
running the real `ng test` per mutant: 1410 mutants, three hours on four cores.

```powershell
cd ui
npx stryker run                     # ~3 hours; reports/mutation/ is the output
cd ..
python scripts/mutation_report.py ui/reports/mutation/mutation.json
```

The workflow splits it by file into shards, a runner each, and a `Report` job adds
them up as one run (ADR-0085): `search-form` (704 mutants), `app` (388) and `rest`
(318), about an hour and a half. With `$env:STRYKER_SHARD` set to a shard's name,
`npx stryker run` mutates that shard alone into `reports/mutation/<shard>.json`;
the report script takes every shard's file at once, names any missing, and refuses
a file two shards both reported.

`ui/stryker.config.mjs` says what is mutated, what is excluded by name
(`agent.types.ts`, `testing.ts`, `app.config.ts`) and how the run splits.
`ui/tsconfig.mutation.json` turns off only the template checks, declaring no
`compilerOptions`. `scripts/mutation_report.py` holds one `Tool` row per tester,
with its statuses and floor.

## The dependency audit

Renovate keeps pins fresh; `.github/workflows/audit.yml` asks whether what is
pinned is known broken today, nightly at `47 2 * * *` and on demand (ADR-0062):

```powershell
pip install -r requirements-audit.txt
python -m pip_audit -r requirements.txt -r requirements-dev.txt `
  -r requirements-mutation.txt -r requirements-ap2-deps.txt `
  -r requirements-audit.txt
cd ui; npm audit --audit-level=high
zizmor --config .github/zizmor.yml .github/workflows    # from the root
```

`requirements-dev.txt` installs under `-c requirements-lock.txt`, so the audit
resolves what the image ships. zizmor reads the workflows: a checkout leaving its
token on disk, a cache a release reads, an action a moved tag or known advisory
reaches; `.github/zizmor.yml` names its one exception, automerge's `workflow_run`,
and why. `.github/workflows/codeql.yml` runs CodeQL's `security-extended` queries
over Python and TypeScript every Sunday at `23 3 * * 0`. Neither runs on a pull
request, so neither makes one wait (ADR-0092).

`requirements-ap2.txt` is exempt: installed `--no-deps`, its metadata pins describe
nothing installed. A convention test fails a list nothing reads and an exemption
naming a missing file. pip-audit has no severity threshold; npm uses `high`, its
lockfile being mostly build-time transitives. On pull requests,
`actions/dependency-review-action` checks only what the change adds, at `high`. An
unfixable advisory is suppressed with `--ignore-vuln` and a sentence why, never
`|| true`.

A fix a parent package has not picked up is an exact pin in `ui/package.json`'s
`overrides`, listed here with what removes it. None now: the last, `vite` 8.3.5 for
the `launch-editor` advisories (GHSA-r825-w8mm-5pxw and two others), went when
`@angular/build` 22.2.5 pinned 8.3.5 itself.

## Merging

`.github/workflows/automerge.yml` wakes when `ci.yml` or `audit.yml` finishes on a
pull request, and squash-merges once the latest run of each in its `REQUIRED` list
succeeded on the head commit (ADR-0086). Forks, drafts and PRs labelled
`no-automerge` are left alone. One touching `.github/workflows/` merges only with
the `AUTOMERGE_TOKEN` secret (a token with the `workflows` scope); without it, the
merge is followed by a dispatched `ci.yml` run on main, so `release.yml` finds a
passing run there.
