# Architecture decisions

Why this codebase is shaped the way it is, one decision per file, in the order
they were written down. `docs/architecture.md` shows *what* the system is;
these say *why*, and what was rejected on the way.

Most of them are reactions to the same constraint: the model is a small one,
running on the shopper's own machine, and it cannot be trusted with judgement.

| # | Decision | Status |
| --- | --- | --- |
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions in ADRs | Accepted |
| [0002](0002-fixed-pipeline-not-a-tool-loop.md) | Fix the pipeline instead of letting the model drive a tool loop | Accepted |
| [0003](0003-local-ollama-no-api-keys.md) | Run against a local Ollama model, with no accounts or API keys | Accepted |
| [0004](0004-json-schema-and-sentinels.md) | Constrain both LLM calls with a JSON schema, and use sentinels rather than nullable fields | Accepted |
| [0005](0005-fetch-and-condense-pages.md) | Extract from fetched pages, condensed to their priced lines, not from search snippets | Accepted |
| [0006](0006-ground-every-figure.md) | Ground every product and every figure against the sources before ranking | Accepted |
| [0007](0007-rank-in-python-missing-scores-neutral.md) | Rank in Python, and score missing data neutral rather than zero | Superseded by [ADR-0096](0096-score-an-unknown-price-as-the-dearest-one.md) |
| [0008](0008-post-extraction-order-and-shared-vocabulary.md) | Clean, then ground, then deduplicate -- over one shared word list | Accepted |
| [0009](0009-three-failure-modes.md) | Raise exactly three failure modes, and list them in three places | Accepted |
| [0010](0010-stdlib-http-server.md) | Serve the web tier from the standard library | Accepted |
| [0011](0011-stream-a-run-as-sse.md) | Stream a run as Server-Sent Events, and name the terminal failure `failure` | Accepted |
| [0012](0012-the-browser-decides-nothing.md) | The browser decides nothing | Accepted |
| [0013](0013-ui-as-a-separate-angular-workspace.md) | Keep the UI a separate Angular workspace with its own toolchain | Accepted |
| [0014](0014-conventions-tests-over-coverage.md) | Guard cross-module conventions with a test that reads the declarations | Accepted |
| [0015](0015-package-the-web-tier-as-a-container.md) | Package the web tier as a container, with Ollama left outside it | Accepted |
| [0016](0016-mutation-testing-weekly-not-per-push.md) | Check the tests with mutation testing, weekly rather than on every push | Accepted |
| [0017](0017-attribute-links-to-the-page-that-mentions-them.md) | Attribute a product's link to the searched page that mentions it | Accepted |
| [0018](0018-guard-the-loopback-server-against-other-pages.md) | Guard the loopback server against the other pages in the browser | Accepted |
| [0019](0019-default-to-a-thinking-model.md) | Default to a thinking model, and default the settings it needs to answer | Accepted |
| [0020](0020-test-on-windows-as-well-as-linux.md) | Run both suites on Windows as well as Linux | Superseded by [ADR-0037](0037-run-windows-weekly-rather-than-on-every-push.md) |
| [0021](0021-carry-no-exports-the-pipeline-does-not-use.md) | Carry no exports the pipeline does not use | Accepted |
| [0022](0022-merge-figures-in-groups.md) | Merge a listing's figures in groups, never field by field | Accepted |
| [0023](0023-one-script-starts-everything.md) | Start the whole stack from one script, and give it nothing to decide | Accepted |
| [0024](0024-read-and-quote-what-the-sources-say.md) | Read what the sources say about a product, and quote it word for word | Accepted |
| [0025](0025-check-a-quote-against-the-page-it-came-from.md) | Check a quote against the page it came from, not against all of them | Accepted |
| [0026](0026-integration-tests-against-a-tiny-cpu-model.md) | Test against a real model nightly, on one small enough to run on a CPU | Accepted |
| [0027](0027-let-the-shopper-name-the-sources.md) | Let the shopper name the sources, and search nothing else | Accepted |
| [0028](0028-serve-the-model-from-ollama-or-vllm.md) | Serve the model from Ollama or from vLLM, behind one provider seam | Accepted |
| [0029](0029-one-table-per-model-server.md) | Keep everything about a model server in one table row | Accepted |
| [0030](0030-publish-a-release-as-an-archive-and-an-image.md) | Publish a release as a runnable archive and a container image | Accepted |
| [0031](0031-check-the-shape-of-a-region.md) | Check a region's shape, and name it when a search finds nothing | Accepted |
| [0032](0032-say-which-models-can-answer-a-prompt.md) | Ask Ollama what each model can do, and mark the ones that cannot answer | Accepted |
| [0033](0033-let-the-form-refuse-what-the-server-would.md) | Let the form refuse a value the server would, and mark the field | Accepted |
| [0034](0034-stop-the-run-when-nobody-is-reading-it.md) | Stop the run when nobody is reading it, and say where it stops | Accepted |
| [0035](0035-re-sort-a-finished-run-without-running-it-again.md) | Re-sort a finished run without running it again | Accepted |
| [0036](0036-score-the-agent-against-a-fixed-answer-key.md) | Score the agent against a fixed answer key, beside the invariants | Accepted |
| [0037](0037-run-windows-weekly-rather-than-on-every-push.md) | Run the Windows half of CI weekly rather than on every push | Accepted |
| [0038](0038-own-the-model-call-instead-of-a-framework.md) | Call each model server's own client, and drop LangChain | Superseded by [ADR-0088](0088-speak-ollamas-api-over-httpx.md) |
| [0039](0039-enforce-the-shoppers-bounds-in-python.md) | Let the shopper set bounds, and enforce them after grounding | Accepted |
| [0040](0040-cache-the-page-text-on-disk.md) | Cache the page text on disk, and cache the text rather than the excerpt | Accepted |
| [0041](0041-report-what-a-score-is-made-of.md) | Report what a score is made of, and name the parts that were assumed | Accepted |
| [0042](0042-keep-the-page-a-quote-came-from.md) | Keep the page a quote came from, and link it | Accepted |
| [0043](0043-compare-prices-only-within-one-currency.md) | Compare prices only within one currency, and convert nothing | Accepted |
| [0044](0044-remember-a-deterministic-model-answer.md) | Remember a deterministic model answer on disk, beside the pages | Accepted |
| [0045](0045-report-the-weights-a-score-was-blended-by.md) | Report the weights a score was blended by | Accepted |
| [0046](0046-pay-on-the-shoppers-behalf-with-ap2.md) | Pay on the shopper's behalf, with AP2 mandates and a rail table | Accepted |
| [0047](0047-check-the-import-graph-with-archunit.md) | Check the import graph against the rules already written down | Accepted |
| [0048](0048-lint-the-package-with-pylint.md) | Lint the package with pylint, and write down every answer | Accepted |
| [0049](0049-load-the-optional-pylint-checkers.md) | Load the optional pylint checkers that state a rule already held | Accepted |
| [0050](0050-widen-the-default-context-window.md) | Widen the default context window to hold the answer as well as the prompt | Accepted |
| [0051](0051-bound-the-wait-on-a-model-call.md) | Bound the wait on a model call, and ask once | Accepted |
| [0052](0052-cap-the-cache-by-size-as-well-as-age.md) | Cap the cache by size as well as age | Accepted |
| [0053](0053-ask-again-when-a-server-says-to-come-back.md) | Ask again when a server says to come back, with a clock that is handed in | Accepted |
| [0054](0054-hold-the-currency-tables-in-one-module.md) | Hold every currency table in one module | Accepted |
| [0055](0055-report-what-a-run-took-out.md) | Report what a run took out | Accepted |
| [0056](0056-let-the-shopper-name-the-currency.md) | Let the shopper name the currency a run is counted in | Accepted |
| [0057](0057-a-search-backend-is-a-row-in-a-table.md) | Make a search backend a row in a table, beside a provider and a rail | Accepted |
| [0058](0058-keep-every-listing-a-product-was-priced-at.md) | Keep every listing a product was priced at, and pay the one being bought | Accepted |
| [0059](0059-notice-a-bound-in-the-request-and-offer-it.md) | Notice a bound in the request, and offer it rather than enforcing it | Superseded by [ADR-0094](0094-apply-a-bound-the-request-states-where-the-shopper-sees-it.md) |
| [0060](0060-keep-a-run-journal-beside-the-cache-not-in-it.md) | Keep a run journal beside the cache, not in it | Accepted |
| [0061](0061-mutation-test-the-front-end-through-its-own-builder.md) | Mutation-test the front end, through the builder it is already tested with | Accepted |
| [0062](0062-audit-both-dependency-lists-on-a-schedule.md) | Audit both dependency lists on a schedule, and review what a pull request adds | Accepted |
| [0063](0063-type-check-the-package-with-mypy.md) | Type-check the package, which was annotated and read by nothing | Accepted |
| [0064](0064-measure-the-two-trees-beside-the-package.md) | Measure the two trees beside the package, without widening what three tools read | Accepted |
| [0065](0065-photograph-each-products-page-from-a-server-bound-to-this-machine.md) | Photograph each product's page, from a server bound to this machine | Superseded by [ADR-0087](0087-open-the-build-in-a-browser-before-a-merge.md) |
| [0066](0066-lint-the-ui-templates-included.md) | Lint the UI, templates included, the way pylint reads the package | Accepted |
| [0067](0067-script-the-contributor-setup-and-the-gate.md) | Script a contributor's setup and the gate, and check every text file out with LF | Superseded by [ADR-0091](0091-pin-each-toolchain-once-and-let-ci-run-the-gate-script.md) |
| [0068](0068-reach-a-litellm-proxy-as-a-third-model-server.md) | Reach a LiteLLM proxy as a third model server, and never its SDK | Accepted |
| [0069](0069-scan-and-attest-what-a-release-publishes.md) | Scan and attest what a release publishes | Accepted |
| [0070](0070-compare-local-models-and-give-the-comparison-a-page.md) | Compare local models over several cases, and give the comparison a page of its own | Accepted |
| [0071](0071-build-the-cli-flags-off-the-options-table.md) | Build the CLI's flags off the options table | Accepted |
| [0072](0072-print-and-keep-the-nightlys-scorecard-pass-or-fail.md) | Print and keep the nightly's scorecard, pass or fail | Accepted |
| [0073](0073-hold-the-scorer-to-the-model-number-and-the-verdicts-on-each-product.md) | Hold the scorer to a product's model number and to the verdicts passed on it | Accepted |
| [0074](0074-pay-the-score-nothing-for-silence-or-for-luck.md) | Pay the score nothing for silence or for luck | Accepted |
| [0075](0075-say-what-a-kept-run-was-scored-under-and-compare-it-with-a-baseline.md) | Say what a kept run was scored under, and compare it with a baseline | Accepted |
| [0076](0076-run-the-python-suite-across-processes-and-keep-mypys-cache.md) | Run the Python suite across processes, and keep mypy's cache | Accepted |
| [0077](0077-keep-the-shoppers-bounds-out-of-what-the-form-remembers.md) | Keep the shopper's bounds out of what the form remembers | Accepted |
| [0078](0078-read-what-a-page-declares-as-lines-it-prints.md) | Read what a page declares as lines it prints | Accepted |
| [0079](0079-ground-a-listings-stock-and-condition-with-its-price.md) | Ground a listing's stock and condition with its price | Accepted |
| [0080](0080-tell-the-shopper-whether-a-price-alert-was-met.md) | Tell the shopper whether a price alert was met | Accepted |
| [0081](0081-reach-tensorrt-llm-as-a-fourth-model-server.md) | Reach TensorRT-LLM as a fourth model server, through vLLM's client | Accepted |
| [0082](0082-package-only-a-commit-ci-passed.md) | Package only a commit CI passed, under a license both packages carry | Accepted |
| [0083](0083-say-which-build-is-running.md) | Say which build is running, from a stamp a release writes | Accepted |
| [0084](0084-say-which-model-a-run-asked-and-where-its-time-went.md) | Say which model a run asked and where its time went | Accepted |
| [0085](0085-split-the-front-ends-mutation-run-by-file.md) | Split the front end's mutation run by file, a runner to each shard | Accepted |
| [0086](0086-merge-a-pull-request-once-its-head-is-green.md) | Merge a pull request once its head is green | Accepted |
| [0087](0087-open-the-build-in-a-browser-before-a-merge.md) | Open the build in a browser before a merge | Superseded by [ADR-0105](0105-install-only-the-headless-shell-for-the-browser-job.md) |
| [0088](0088-speak-ollamas-api-over-httpx.md) | Speak Ollama's API over httpx, and drop its client | Accepted |
| [0089](0089-ask-for-one-product-at-least-and-leave-stock-to-the-schema.md) | Ask for one product at least, and leave stock to the schema | Accepted |
| [0090](0090-keep-a-quote-only-where-a-page-judges-the-product-it-is-filed-under.md) | Keep a quote only where a page judges the product it is filed under | Accepted |
| [0091](0091-pin-each-toolchain-once-and-let-ci-run-the-gate-script.md) | Pin each toolchain once, and let CI run the gate script | Accepted |
| [0092](0092-deploy-the-server-for-more-than-one-machine.md) | Deploy the server for more than one machine | Accepted |
| [0093](0093-run-on-kubernetes-what-compose-runs.md) | Run on Kubernetes what compose runs | Accepted |
| [0094](0094-apply-a-bound-the-request-states-where-the-shopper-sees-it.md) | Apply a bound the request states, where the shopper sees it and can undo it | Accepted |
| [0095](0095-rank-a-listing-no-page-has-in-stock-after-every-other.md) | Rank a listing no page has in stock after every other | Accepted |
| [0096](0096-score-an-unknown-price-as-the-dearest-one.md) | Score an unknown price as the dearest one | Accepted |
| [0097](0097-rank-what-a-limit-could-not-check-after-what-it-could.md) | Rank what a limit could not check after what it could, and say why | Accepted |
| [0098](0098-name-the-lock-so-the-dependency-graph-can-read-it.md) | Name the lock so the dependency graph can read it | Accepted |
| [0099](0099-hold-a-names-model-numbers-to-the-page.md) | Hold a name's model numbers to the page, beside the coverage bar | Superseded by [ADR-0100](0100-read-a-model-number-run-together-either-way.md) |
| [0100](0100-read-a-model-number-run-together-either-way.md) | Read a model number run together either way, beside the coverage bar | Accepted |
| [0101](0101-end-the-extraction-prompt-by-asking-for-the-figures.md) | End the extraction prompt by asking for the figures | Accepted |
| [0102](0102-drop-a-product-whose-name-gives-only-other-years.md) | Drop a product whose name gives only years the request does not | Accepted |
| [0103](0103-name-each-action-by-its-major-tag.md) | Name each action by its major tag, and each image by its digest | Accepted |
| [0104](0104-photograph-only-the-public-web.md) | Photograph only the public web, as fetching reads it | Accepted |
| [0105](0105-install-only-the-headless-shell-for-the-browser-job.md) | Install only the headless shell for the browser job | Accepted |
| [0106](0106-read-a-request-and-its-pages-in-any-language.md) | Read a request and its pages in any language | Accepted |
| [0107](0107-show-what-a-run-worked-with-beside-its-results.md) | Show what a run worked with beside its results | Accepted |
| [0108](0108-group-the-settings-alike-at-both-doors.md) | Group the settings alike at both doors | Accepted |
| [0109](0109-say-which-step-a-streamed-run-is-on.md) | Say which step a streamed run is on | Accepted |

ADR-0002 onwards are retrospective: they record decisions that were already in
the code when the log was started, so their dates are when they were written
down rather than when they were made.

## Adding one

Copy [`0000-template.md`](0000-template.md) to the next free number, write it,
and add the row above. Three rules, from [ADR-0001](0001-record-architecture-decisions.md):

- **Numbers are never reused**, and an accepted record is never rewritten to say
  something different. A decision that changes gets a new ADR, and the old one is
  marked `Superseded by ADR-NNNN`. Typos and broken links are fine to fix.
- **Write the consequences honestly**, including the ones that hurt. The
  obligations are the useful part -- what a future change must not break, and
  which other file has to be edited in step.
- **Not every change is a decision.** An ADR is for a choice that constrains
  later work. How a function is written is not one.

`tests/test_conventions.py` checks that this index and the directory agree, and
that each record has its `Status` and its sections.
