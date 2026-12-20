"""Rules that hold between modules, where no single module's tests can protect them."""

from __future__ import annotations

import argparse
import ast
import builtins
import fnmatch
import inspect
import json
import os
import re
import shlex
import sys
from configparser import ConfigParser
from functools import cache
from importlib.metadata import packages_distributions
from pathlib import Path, PurePosixPath
from typing import get_args

import pytest

from buy_agent.__main__ import SECTIONS, build_parser
from buy_agent.__main__ import main as cli_main
from buy_agent.agent import BuyAgent, ModelCall, PageRead, RunDetails
from buy_agent.api import (
    BACKEND_OPTIONS,
    LIMITS,
    OPTIONS,
    PAY_STATUS,
    PROVIDER_OPTIONS,
    RAIL_OPTIONS,
    SORT_OPTIONS,
    _STATUS,
    ApiError,
    bounds_payload,
    defaults_payload,
    limits_payload,
    model_payload,
    parse_options,
    pay_now,
    product_payload,
    rank_again,
    results_payload,
    run_search,
    sources_payload,
)
from buy_agent.bounds import Bound
from buy_agent.chat import Usage
from buy_agent.config import AgentConfig, parse_currency, parse_region
from buy_agent.journal import Change
import buy_agent.fetch as fetch_module
import buy_agent.mandates as mandates_module
import buy_agent.money as money
import buy_agent.providers as providers_module
import buy_agent.screenshots as screenshots_module
from buy_agent.payment import PaymentError
from buy_agent.providers import PROVIDERS, InstalledModel, provider_options
from buy_agent.rails import RAILS, rail_options
from buy_agent.search import BACKENDS, backend_options
from buy_agent.models import Offer, Product, Removal
from tests.conftest import SOURCE_ROOT, needs_ap2, payable_product, ranked_product, said
import buy_agent.models as models_module
from buy_agent.ranking import ORDERINGS, SortBy
from buy_agent.deployment import DRAIN_SECONDS
import buy_agent.server as server_module
from buy_agent.server import DEFAULT_UI_DIR
from buy_agent.server import build_parser as build_server_parser
import browser
import integration
from integration import LIVE_TIMEOUT_SECONDS, REQUIRE_ENV_VAR, SCORECARD_ENV_VAR, TINY_MODEL
from scripts.mutation_report import MUTMUT, STRYKER, Tool, tool_for

_ROOT = Path(__file__).resolve().parents[1]

#: The package these rules are read off, which is the one under ``_ROOT`` every
#: day but Saturday: a mutation run copies the tree to mutants/ and puts every
#: mutant of every module into the copy at once, and what is written down here is
#: what the code says rather than what one mutant of it would (``SOURCE_ROOT``).
_PACKAGE = SOURCE_ROOT / "buy_agent"

_TYPES_TS = _ROOT / "ui" / "src" / "app" / "agent.types.ts"
_FORM_TS = _ROOT / "ui" / "src" / "app" / "search-form" / "search-form.ts"
_FORM_HTML = _ROOT / "ui" / "src" / "app" / "search-form" / "search-form.html"

RANKED = ranked_product(
    Product(
        name="Sony WH-1000XM5",
        price=328.0,
        rating=4.7,
        # Quoted, so the payload these tests read carries an opinion to mirror.
        opinions=said("the noise cancelling is uncanny", page="https://audio.example/xm5"),
        # Priced by two pages, for the same reason: an offer to mirror (ADR-0058).
        offers=[
            Offer(price=328.0, seller="AudioSite", url="https://audio.example/xm5"),
            Offer(price=349.0, url="https://shop.example/xm5"),
        ],
    ),
    score=0.9,
    rank=1,
)


def caught_by_main() -> set[str]:
    """The exception names ``__main__.main`` lists in the ``except`` tuple around its
    ``run_agent``."""
    tree = ast.parse((_PACKAGE / "__main__.py").read_text(encoding="utf-8"))
    main = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    )
    guarding_the_run = next(
        node
        for node in ast.walk(main)
        if isinstance(node, ast.Try)
        and any(
            isinstance(call.func, ast.Name) and call.func.id == "run_agent"
            for call in ast.walk(node)
            if isinstance(call, ast.Call)
        )
    )
    caught: set[str] = set()
    for handler in guarding_the_run.handlers:
        named = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        caught.update(node.id for node in named if isinstance(node, ast.Name))
    return caught - {"KeyboardInterrupt"}


def documented_raises() -> set[str]:
    """The exception names ``BuyAgent.run`` promises in its docstring."""
    body = inspect.cleandoc(BuyAgent.run.__doc__ or "").partition("Raises:")[2]
    return set(re.findall(r"^\s+(\w+):", body, re.MULTILINE))


def ts_interface(name: str) -> list[str]:
    """The field names of one exported TypeScript interface, in declaration order."""
    source = _TYPES_TS.read_text(encoding="utf-8")
    match = re.search(rf"export interface {name} \{{(.*?)\n\}}", source, re.DOTALL)
    assert match, f"no interface {name} in {_TYPES_TS.name}"
    return re.findall(r"^\s+(\w+)\??:", match.group(1), re.MULTILINE)


def ini_values(path: Path, section: str, key: str) -> list[str]:
    """One whitespace-separated setting, from an ini file neither tool exports."""
    parser = ConfigParser()
    parser.read(path, encoding="utf-8")
    return parser.get(section, key).split()


def cron(workflow: Path) -> tuple[str, str, str, str, str]:
    """The five fields of a workflow's schedule: minute, hour, day, month, weekday."""
    match = re.search(r'^\s+- cron: "([^"]+)"$', workflow.read_text(encoding="utf-8"), re.M)
    assert match, f"no cron schedule in {workflow.name}"
    minute, hour, day_of_month, month, day_of_week = match.group(1).split()
    return minute, hour, day_of_month, month, day_of_week


# -- the three failure modes ---------------------------------------------------


def test_the_agent_the_cli_and_the_api_agree_on_the_failure_modes() -> None:
    """A failure mode missing from any one of the three reaches someone raw."""
    by_status = {kind.__name__ for kind in _STATUS}

    assert by_status == caught_by_main(), "api._STATUS and __main__.main disagree"
    assert by_status == documented_raises(), "BuyAgent.run's docstring disagrees"


@pytest.mark.parametrize("kind", list(_STATUS), ids=lambda kind: kind.__name__)
def test_every_failure_mode_has_a_status_that_is_not_a_server_error(kind: type) -> None:
    """A 5xx in the 500 sense means "we crashed"; these are all understood failures."""
    assert _STATUS[kind] in {400, 502, 503}


@pytest.mark.parametrize("kind", list(_STATUS), ids=lambda kind: kind.__name__)
def test_run_search_gives_each_failure_mode_its_own_status(kind: type) -> None:
    """Parametrized over the live mapping, so a fourth entry is exercised too."""

    def failing_agent(_config):
        class Agent:
            def run(self, request, *, sort_by="score", checkpoint=None, record=None):
                raise kind("no")

        return Agent()

    with pytest.raises(ApiError) as excinfo:
        run_search("headphones", AgentConfig(), agent_factory=failing_agent)

    assert excinfo.value.status == _STATUS[kind]


# -- the model servers ---------------------------------------------------------


def test_every_provider_is_offered_everywhere_it_can_be_asked_for() -> None:
    """Three doors onto one registry -- the flag, the API's check, and the rows the form
    builds its picker from."""
    names = set(PROVIDERS)
    cli = {action.dest: action for action in build_parser()._actions}["provider"]

    assert set(PROVIDER_OPTIONS) == names
    assert set(cli.choices) == names
    assert {option["name"] for option in defaults_payload()["provider_options"]} == names


def test_a_provider_option_is_mirrored_field_for_field_in_typescript() -> None:
    """The form reads these to fill the model and the server fields in, so a key
    added on the Python side and forgotten here is an undefined in the box."""
    assert set(ts_interface("ProviderOption")) == set(provider_options()[0])


# -- the search backends -------------------------------------------------------


def test_every_backend_is_offered_everywhere_it_can_be_asked_for() -> None:
    """The third table onto three doors (ADR-0057), for the reason the other two are:
    a backend missing from one of them is one the other two will hand to a config
    that then refuses it."""
    names = set(BACKENDS)
    cli = {action.dest: action for action in build_parser()._actions}["backend"]

    assert set(BACKEND_OPTIONS) == names
    assert set(cli.choices) == names
    assert {option["name"] for option in defaults_payload()["backend_options"]} == names


def test_a_backend_option_is_mirrored_field_for_field_in_typescript() -> None:
    """The picker reads these to say where a backend is asked and what it is missing,
    so a key added in Python and forgotten here is an undefined in that sentence."""
    assert set(ts_interface("BackendOption")) == set(backend_options()[0])


def test_no_backend_row_carries_its_key_to_a_browser() -> None:
    """``backend_options()`` is a payload, and a key is read on the row and nowhere
    else -- the rule ``$VLLM_API_KEY`` already holds (ADR-0057)."""
    assert all("api_key" not in row for row in backend_options())


def test_every_currency_a_run_may_be_counted_in_is_one_both_doors_take() -> None:
    """The picker is built off ``money``'s own table, so a code offered there and
    refused by ``parse_currency`` would be a form that cannot be submitted (ADR-0056).
    """
    offered = defaults_payload()["currency_options"]
    cli = {action.dest: action for action in build_parser()._actions}["currency"]

    assert set(offered) == set(money.CODES)
    for code in offered:
        assert parse_currency(code) == code
        assert parse_options({"currency": code})[0].currency == code
        assert cli.type(code) == code


def test_the_cli_names_every_currency_it_would_take() -> None:
    """The form has a picker over ``money``'s table and the CLI has ``--help``, which
    is its only documentation. Every other flag whose value comes from a closed set
    names that set -- ``--provider``, ``--backend``, ``--rail`` and ``--sort-by``
    through argparse's own ``choices``. This one cannot carry ``choices``, a spelling
    being folded on the way in (``$`` and ``usd`` are both USD, and neither is a
    choice), so the set goes in the help instead. Left out, the only way to read it
    was to name a code that does not work and be refused with the list (ADR-0056).
    """
    cli = {action.dest: action for action in build_parser()._actions}["currency"]
    named = cli.help or ""

    for code in money.CODES:
        assert code in named, (
            f"--currency takes {code!r} and --help does not name it; the form's "
            f"picker offers every code in money.CODES and the CLI has only this"
        )


@pytest.mark.parametrize("typo", ["XXX", "dollarydoos", "¥"])
def test_both_front_doors_refuse_the_same_currencies(typo: str) -> None:
    """The rule ``region`` holds for a shape, held here for a code: checked on one
    door only is a CLI that counts on what the API refuses (ADR-0056)."""
    with pytest.raises(ApiError):
        parse_options({"currency": typo})
    with pytest.raises(SystemExit):
        cli_main(["headphones", "--currency", typo])


# -- the sort criteria ---------------------------------------------------------


def test_every_sort_criterion_is_offered_everywhere_it_can_be_asked_for() -> None:
    """``rank_products`` has a branch per criterion; all three doors must match it."""
    criteria = set(get_args(SortBy))
    cli = {action.dest: action for action in build_parser()._actions}["sort_by"]

    assert set(SORT_OPTIONS) == criteria
    assert set(cli.choices) == criteria
    assert set(defaults_payload()["sort_options"]) == criteria
    assert set(re.findall(r"'(\w+)'", _typescript_sort_union())) == criteria


def _typescript_sort_union() -> str:
    source = _TYPES_TS.read_text(encoding="utf-8")
    match = re.search(r"export type SortBy = ([^;]+);", source)
    assert match, "no SortBy union in agent.types.ts"
    return match.group(1)


@pytest.mark.parametrize("union", ["Availability", "Condition"])
def test_a_listings_standing_is_spelled_the_same_in_typescript(union: str) -> None:
    """The card colours "out of stock" by comparing the payload against these words
    (ADR-0079): a value renamed on one side only is a card that never marks it."""
    source = _TYPES_TS.read_text(encoding="utf-8")
    match = re.search(rf"export type {union} = ([^;]+);", source)
    assert match, f"no {union} union in agent.types.ts"
    python = set(get_args(getattr(models_module, union)))

    assert set(re.findall(r"'([^']+)'", match.group(1))) == python


def test_the_limits_a_product_can_be_unchecked_by_are_spelled_the_same_in_typescript() -> None:
    """``unchecked`` names settings (ADR-0097): a limit renamed on one side only is a
    mark the page reads as something else -- and each is a box the form draws."""
    source = _TYPES_TS.read_text(encoding="utf-8")
    match = re.search(r"export type LimitName = ([^;]+);", source)
    assert match, "no LimitName union in agent.types.ts"
    python = set(get_args(models_module.Limit))

    assert set(re.findall(r"'([^']+)'", match.group(1))) == python
    assert python <= set(limits_payload())


def test_both_doors_say_which_end_of_each_criterion_comes_first() -> None:
    """In the words the report's heading uses. A criterion's name does not carry its
    direction -- ``price`` is cheapest first here and could as well be dearest -- so
    the form's two pickers list ``sort_labels`` rather than the names, and
    ``--sort-by`` spells the same phrases out where ``choices`` shows only the names.
    """
    cli = {action.dest: action for action in build_parser()._actions}["sort_by"]
    explained = " ".join((cli.help or "").split())
    labels = defaults_payload()["sort_labels"]

    for criterion, phrase in ORDERINGS.items():
        assert f"{criterion} for {phrase}" in explained, (
            f"--sort-by offers {criterion!r} without saying it means {phrase!r}"
        )
        assert labels[criterion].lower() == phrase, (
            f"the form lists {criterion!r} as {labels[criterion]!r}; the report says "
            f"{phrase!r}"
        )


# -- the ranges a request is held to -------------------------------------------


@pytest.mark.parametrize("key", sorted(limits_payload()))
def test_both_front_doors_refuse_text_in_a_number_in_the_same_words(
    key: str, capsys
) -> None:
    """Worded at each door on its own, the form was told "must be a number" and the
    terminal "invalid float value" -- the name of the converter that failed, which
    is what argparse says when a ``type`` raises ``ValueError``."""
    with pytest.raises(ApiError) as refused:
        parse_options({key: "many"})
    with pytest.raises(SystemExit):
        cli_main(["headphones", f"--{key.replace('_', '-')}", "many"])

    said = str(refused.value).removeprefix(f"{key} ").rstrip(".")
    assert said in capsys.readouterr().err


def test_a_run_of_the_defaults_is_inside_every_range() -> None:
    """A default the front ends would refuse is one nobody can accept either."""
    defaults = AgentConfig()

    for field, (minimum, maximum) in LIMITS.items():
        value = getattr(defaults, field)
        assert value is None or minimum <= value <= maximum, field


def test_the_form_is_shipped_a_range_for_every_number_it_holds_to_one() -> None:
    """The other half of the rule above, across the language boundary."""
    source = _FORM_TS.read_text(encoding="utf-8")
    match = re.search(r"numberFields: NumberField\[\] = \[(.*?)\n  \];", source, re.DOTALL)
    assert match, "no table of number fields in search-form.ts"

    assert set(re.findall(r"field\('(\w+)'", match.group(1))) == set(limits_payload())


def test_every_number_the_form_bounds_is_one_the_defaults_name() -> None:
    """The other thing a number box needs from the server, under the same key."""
    assert set(limits_payload()) <= set(defaults_payload())


def test_the_form_takes_its_bounds_from_the_server_rather_than_the_markup() -> None:
    """A `min="1" max="50"` written into the template is a second copy of
    ``api.LIMITS`` -- one no test of either suite would see go stale, since
    both ends stay perfectly valid while they disagree."""
    written = re.findall(r'\b(?:min|max)="[^"]*"', _FORM_HTML.read_text(encoding="utf-8"))

    assert written == [], "bind these from the limits the server ships"


def test_the_form_groups_its_settings_as_the_help_does() -> None:
    """The Settings panel and ``--help`` title their groups alike, in one order, so a
    setting found at one door is found under the same heading at the other."""
    legends = re.findall(r"<legend>([^<]*)</legend>", _FORM_HTML.read_text(encoding="utf-8"))

    assert legends == [title for title, _ in SECTIONS]


def test_every_key_a_refusal_can_name_is_one_the_form_sends() -> None:
    """A refusal names the request key its value arrived under, and the page marks the box
    that key came from."""
    keys = {option.key for option in OPTIONS} | _keys_read_by(parse_options)

    # ``request`` is the one thing that is not an option, and ``sources`` is the
    # one option that has no row in that table -- it is a list, which ``_read``
    # would render as a Python repr.
    assert keys | {"request", "sources"} == set(ts_interface("SearchOptions"))


def _keys_read_by(reader) -> set[str]:
    """The request keys a reading function names, read off its ``_read`` calls."""
    parsed = ast.parse(inspect.getsource(reader))
    return {
        call.args[1].value
        for call in ast.walk(parsed)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "_read"
        and isinstance(call.args[1], ast.Constant)
    }


# -- the shape a region is held to ---------------------------------------------


@pytest.mark.parametrize("typo", ["us_en", "en", "us-en-x", "united states"])
def test_both_front_doors_refuse_the_same_regions(typo: str) -> None:
    """The other half of the rule ``LIMITS`` carries for the numbers: a shape checked on
    one door only is a CLI that searches on what the API refuses -- and this one fails
    by returning nothing, so it would look like the web."""
    with pytest.raises(ApiError):
        parse_options({"region": typo})
    with pytest.raises(SystemExit):
        cli_main(["headphones", "--region", typo])


def test_the_default_region_is_one_both_front_doors_take() -> None:
    """A default the doors refuse is one nobody could ask for either."""
    region = AgentConfig().region

    assert parse_region(region) == region
    assert parse_options({"region": region})[0].region == region


# -- the currencies a price may be read in -------------------------------------


#: A currency code, which is what everything downstream of the extraction compares
#: prices by.
_ISO_CODE = re.compile(r"[A-Z]{3}")


def _scanned() -> list[str]:
    """Every spelling that makes :mod:`buy_agent.fetch` keep a price line -- all three
    halves of the scan, since a half left out here is one nothing holds to the rule."""
    return [*money.SIGNS, *money.WORDS, *money.SCANNED_CODES]


@pytest.mark.parametrize("spelling", _scanned())
def test_every_currency_a_price_is_read_in_is_one_the_run_can_place(spelling: str) -> None:
    """A price kept off a page has to be one the run can then do something with."""
    placed = money.code_for(spelling)

    if spelling in money.UNPLACEABLE:
        assert placed == spelling, "an ambiguous sign is left as written, never guessed"
    else:
        assert placed is not None and _ISO_CODE.fullmatch(placed), (
            f"{spelling!r} is read as a price and placed as {placed!r}"
        )


@pytest.mark.parametrize(
    "spelling", sorted((money.ALIASES.keys() | money.CODES) - money.UNSCANNED)
)
def test_every_currency_the_run_can_place_is_one_a_price_is_read_in(spelling: str) -> None:
    """The same rule the other way round, which is the direction that was wrong."""
    assert fetch_module.quotes_a_figure(f"it sells for {spelling}99") or (
        fetch_module.quotes_a_figure(f"it sells for 99 {spelling}")
    ), f"{spelling!r} is a currency this run can place and no price is ever read in"


@pytest.mark.parametrize("sign", sorted(money.SIGNS))
def test_a_sign_is_read_on_either_side_of_the_figure(sign: str) -> None:
    """The rule above says a currency is read; this says a price is written two ways
    and both are one. "€129" is English and "129,99 €" is most of the continent, and
    the second read as prose left every price on such a shop out of the excerpt -- the
    failure ``zł`` was until ADR-0054 merged the tables, one sweep further along."""
    for line in (f"it sells for {sign}99", f"it sells for 99 {sign}"):
        assert fetch_module.quotes_a_figure(line), f"{line!r} does not read as a price"


def test_the_unplaceable_signs_are_ones_a_price_is_actually_read_in() -> None:
    """One exemption read the other way, so it cannot outlive its reason: a sign
    dropped from the scan leaves a row excusing nothing."""
    assert money.UNPLACEABLE <= set(_scanned())


def test_the_unscanned_spellings_are_ones_the_run_can_still_place() -> None:
    """The other exemption, the same way."""
    assert money.UNSCANNED <= money.ALIASES.keys()
    for spelling in money.UNSCANNED:
        assert _ISO_CODE.fullmatch(money.code_for(spelling) or "")


# -- the payloads the browser is typed against ---------------------------------


def test_the_form_defaults_are_mirrored_field_for_field_in_typescript() -> None:
    """A default added in api.py and forgotten here is an undefined in the form."""
    assert set(ts_interface("AgentDefaults")) == set(defaults_payload())


def test_a_shipped_range_is_mirrored_field_for_field_in_typescript() -> None:
    """The form holds its number fields to these, so a half-read range is a field
    with one end and no other."""
    assert set(ts_interface("Limit")) == set(limits_payload()["results"])


def test_the_sources_check_is_mirrored_field_for_field_in_typescript() -> None:
    """The answer names the spec it was about as well as what is wrong with it, and a form
    that read only the second would mark a field for text it no longer holds."""
    assert set(ts_interface("SourcesCheck")) == set(sources_payload(""))


def test_a_ranked_product_is_mirrored_field_for_field_in_typescript() -> None:
    assert set(ts_interface("RankedProduct")) == set(product_payload(RANKED))


def test_a_quoted_opinion_is_mirrored_field_for_field_in_typescript() -> None:
    """The card links each quote to the page that printed it, so a field added in
    Python and forgotten here is an undefined in an ``href`` (ADR-0042)."""
    quoted = product_payload(RANKED)["opinions"]
    assert quoted, "the fixture has to carry a quote for this to check anything"

    assert set(ts_interface("Opinion")) == set(quoted[0])


def test_an_offer_is_mirrored_field_for_field_in_typescript() -> None:
    """The card lists what each page priced this at, so a field added in Python and
    forgotten here is an undefined beside an amount (ADR-0058)."""
    priced = product_payload(RANKED)["offers"]
    assert priced, "the fixture has to carry an offer for this to check anything"

    assert set(ts_interface("Offer")) == set(priced[0])


def test_a_score_s_parts_are_mirrored_field_for_field_in_typescript() -> None:
    """The card draws one share per criterion and marks the assumed ones, so a part added
    in Python and forgotten here is an undefined in a percentage (ADR-0041)."""
    assert set(ts_interface("ScoreParts")) == set(product_payload(RANKED)["breakdown"])


def test_the_weights_a_run_reports_are_mirrored_field_for_field_in_typescript() -> None:
    """The card draws each criterion's weight beside its share, since three shares under a
    total they do not add up to read as parts of it."""
    ran = run_search("headphones", AgentConfig(), agent_factory=lambda _config: _StubAgent())

    assert set(ts_interface("ScoreWeights")) == set(ran["weights"])


def test_an_installed_model_is_mirrored_field_for_field_in_typescript() -> None:
    """The picker reads these to decide what to mark, so a field added on the
    Python side and forgotten here is an undefined deciding a dropdown entry."""
    assert set(ts_interface("InstalledModel")) == set(
        model_payload(InstalledModel("gemma4:12b", completion=True))
    )


def test_a_finished_run_is_mirrored_field_for_field_in_typescript() -> None:
    payload = run_search(
        "headphones", AgentConfig(), agent_factory=lambda _config: _StubAgent()
    )

    assert set(ts_interface("SearchResult")) == set(payload)


def test_what_a_run_worked_with_is_mirrored_field_for_field_in_typescript() -> None:
    """The page shows the model, the context each answer took, the pages and the time
    (ADR-0107); a field added in Python and forgotten here is a figure nobody sees."""
    details = RunDetails.starting(AgentConfig(), opened=True)
    details.calls.append(ModelCall("extract", 1.0, Usage(4_312, 208)))
    details.pages.append(PageRead("Review", "https://example.com/r", True, 1_200))
    details.steps["extract"] = 1.0
    shown = details.payload()

    assert set(ts_interface("RunDetails")) == set(shown)
    assert set(ts_interface("ModelCall")) == set(shown["calls"][0])
    assert set(ts_interface("PageRead")) == set(shown["pages"][0])
    assert set(ts_interface("StepTime")) == set(shown["steps"][0])


def test_a_re_sort_answers_the_shape_a_finished_run_answers_with() -> None:
    """The page shows a re-sorted run through the same view it showed the run
    through, so the two payloads are one shape or the second is a view's worth of
    fields quietly going undefined (ADR-0035)."""
    ran = run_search("headphones", AgentConfig(), agent_factory=lambda _config: _StubAgent())
    reordered = rank_again({"request": "headphones", "products": results_payload([RANKED])})

    assert set(reordered) == set(ran)


def test_a_change_is_mirrored_field_for_field_in_typescript() -> None:
    """The panel shows what moved since the last run of this search, and a field the
    browser cannot read is a sentence nobody is given (ADR-0060)."""
    moved = Change(name="Sage", movement="steady", detail="329.00 USD, unchanged.")

    assert set(ts_interface("Change")) == set(moved.model_dump())


def test_what_the_request_asks_for_is_mirrored_field_for_field_in_typescript() -> None:
    """Applied and shown, so the form reads both halves: the request it was about, and
    each bound with the shopper's words and Python's own sentence (ADR-0094)."""
    answer = bounds_payload("headphones under $200")
    assert answer["noticed"], "the request has to ask for something to check anything"

    assert set(ts_interface("BoundsCheck")) == set(answer)
    assert set(ts_interface("NoticedBound")) == set(answer["noticed"][0])


def test_every_bound_the_request_can_ask_for_is_one_the_form_draws_a_box_for() -> None:
    """A bound noticed with no box to fill is a reading nobody is shown (ADR-0094),
    and the box is what the ranges and the placeholders hang off."""
    assert set(get_args(Bound)) <= set(limits_payload())


def test_a_removal_is_mirrored_field_for_field_in_typescript() -> None:
    """A run says why it is short, and a field the browser cannot read is a reason
    nobody is given (ADR-0055)."""
    ran = run_search("headphones", AgentConfig(), agent_factory=lambda _config: _StubAgent())

    assert ran["dropped"], "the stub took something away and the payload lost it"
    assert set(ts_interface("Removal")) == set(ran["dropped"][0])


def test_a_re_sort_request_is_mirrored_field_for_field_in_typescript() -> None:
    """The other direction of the same rule as ``SearchOptions``: a key the
    browser never sends is a default nothing can move, and one it sends that
    nothing reads is a setting that quietly does nothing."""
    # ``products`` is the one key that does not go through ``_read`` -- it is a
    # list, which that helper would render as a Python repr.
    assert _keys_read_by(rank_again) | {"products"} == set(ts_interface("RankOptions"))


def test_a_run_leaves_the_process_in_one_shape_however_it_leaves() -> None:
    """``--json``, the API's answer and the page's Download results button hand over the
    same document, because all three are ``results_payload``."""
    written = ast.parse((_PACKAGE / "__main__.py").read_text(encoding="utf-8"))
    called = {
        node.func.id
        for node in ast.walk(written)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }

    assert "results_payload" in called, "--json must not shape a run of its own"


class _StubAgent:
    """Answers with one ranked product, so run_search's own keys can be read off --
    and takes one away, so the keys of a removal can be read off the same payload."""

    def run(self, request, *, sort_by="score", checkpoint=None, record=None):
        if record is not None:
            record(Removal(name="A headline", step="clean", reason="Not a product."))
        return [RANKED]


# -- the decision log ----------------------------------------------------------

_ADR = _ROOT / "docs" / "adr"
_ADR_INDEX = _ADR / "README.md"
_ADR_SECTIONS = ("## Context", "## Decision", "## Consequences")
_ADR_ROW = re.compile(r"^\| \[(\d{4})\]\((\d{4}-[a-z0-9-]+\.md)\) \| (.+?) \| (.+?) \|$", re.M)


def adr_files() -> list[Path]:
    """Every accepted record, template excluded, in numbered order."""
    return sorted(path for path in _ADR.glob("[0-9][0-9][0-9][0-9]-*.md") if path.stem[:4] != "0000")


def adr_heading(path: Path) -> tuple[str, str]:
    """One record's number and title, read off its ``# ADR-NNNN: Title`` line."""
    first = path.read_text(encoding="utf-8").splitlines()[0]
    match = re.fullmatch(r"# ADR-(\d{4}): (.+)", first)
    assert match, f"{path.name} does not open with '# ADR-NNNN: Title'"
    return match.group(1), match.group(2)


def adr_status(path: Path) -> str:
    """One record's status, from its ``- **Status:**`` line."""
    match = re.search(r"^- \*\*Status:\*\* (.+)$", path.read_text(encoding="utf-8"), re.M)
    assert match, f"{path.name} has no Status line"
    return match.group(1)


def test_the_adr_index_lists_every_record_and_nothing_else() -> None:
    """An unindexed decision is one nobody reading docs/adr/ will find."""
    indexed = [row[1] for row in _ADR_ROW.findall(_ADR_INDEX.read_text(encoding="utf-8"))]

    assert indexed == [path.name for path in adr_files()]


@pytest.mark.parametrize("row", _ADR_ROW.findall(_ADR_INDEX.read_text(encoding="utf-8")))
def test_each_index_row_says_what_the_record_says(row: tuple[str, str, str, str]) -> None:
    """Title and status live in two places; the index is the one that goes stale."""
    number, filename, title, status = row
    path = _ADR / filename

    assert filename.startswith(f"{number}-"), f"row {number} links to {filename}"
    assert adr_heading(path) == (number, title)
    assert adr_status(path) == status


@pytest.mark.parametrize("path", adr_files(), ids=lambda path: path.stem[:4])
def test_every_record_has_a_status_a_date_and_the_three_sections(path: Path) -> None:
    """The shape ADR-0001 asks for: context, the decision, and its consequences."""
    text = path.read_text(encoding="utf-8")

    assert adr_heading(path)[0] == path.stem[:4], "the heading and the filename disagree"
    assert re.search(r"^- \*\*Date:\*\* \d{4}-\d{2}-\d{2}$", text, re.M), "no ISO date"
    assert re.fullmatch(r"Accepted|Proposed|Superseded by \[ADR-\d{4}\]\(.+\)", adr_status(path))
    for section in _ADR_SECTIONS:
        assert f"\n{section}\n" in text, f"{path.name} has no {section} section"


@pytest.mark.parametrize("path", adr_files(), ids=lambda path: path.stem[:4])
def test_every_record_a_record_points_at_exists(path: Path) -> None:
    """Records supersede and cite each other by number; a dangling one reads as a gap."""
    numbers = {other.stem[:4] for other in adr_files()}

    assert set(re.findall(r"ADR-(\d{4})", path.read_text(encoding="utf-8"))) <= numbers


# -- the dependency list -------------------------------------------------------

_REQUIREMENTS = _ROOT / "requirements.txt"

#: The two files paying is installed from.
_AP2_REQUIREMENTS = (_ROOT / "requirements-ap2.txt", _ROOT / "requirements-ap2-deps.txt")

#: The file screenshots are installed from (ADR-0065).
_SCREENSHOT_REQUIREMENTS = _ROOT / "requirements-screenshots.txt"

#: Every file an optional install is made from: pinned somewhere, imported by the package,
#: and absent from a checkout that never asked for it.
_OPTIONAL_REQUIREMENTS = (*_AP2_REQUIREMENTS, _SCREENSHOT_REQUIREMENTS)


def distribution(name: str) -> str:
    """A package name as pip and ``importlib.metadata`` spell it between them."""
    return re.sub(r"[-_.]+", "-", name).lower()


def pinned_in(path: Path) -> set[str]:
    """The distributions one requirements file names, its comments taken out."""
    names = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        # A `-r other.txt` line names a file rather than a package.
        if not line or line.startswith("-"):
            continue
        names.add(distribution(re.split(r"[<>=!~;@\[ ]", line, maxsplit=1)[0].strip()))
    return names


def distributions_the_package_imports() -> set[str]:
    """Every installed distribution ``buy_agent`` has an ``import`` for."""
    installed = packages_distributions()
    found: set[str] = set()
    for path in sorted(_PACKAGE.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            else:
                continue
            for module in modules:
                found.update(distribution(dist) for dist in installed.get(module.split(".")[0], ()))
    return found


def test_every_runtime_dependency_is_one_the_package_imports() -> None:
    """A pin nothing imports is weight in the image and a surface to patch."""
    pinned = pinned_in(_REQUIREMENTS)
    optional = set().union(*(pinned_in(path) for path in _OPTIONAL_REQUIREMENTS))
    imported = distributions_the_package_imports()

    assert not pinned - imported, "pinned in requirements.txt and imported by nothing"
    assert not imported - pinned - optional, "imported by the package and pinned nowhere"


# -- the container image -------------------------------------------------------

_DOCKERFILE = _ROOT / "Dockerfile"
_DOCKERIGNORE = _ROOT / ".dockerignore"
_GITIGNORE = _ROOT / ".gitignore"
_CI = _ROOT / ".github" / "workflows" / "ci.yml"
_MUTATION = _ROOT / ".github" / "workflows" / "mutation.yml"
_MUTATION_UI = _ROOT / ".github" / "workflows" / "mutation-ui.yml"
_INTEGRATION = _ROOT / ".github" / "workflows" / "integration.yml"
_AUDIT = _ROOT / ".github" / "workflows" / "audit.yml"
_MUTMUT = _ROOT / "setup.cfg"
_COVERAGERC = _ROOT / ".coveragerc"
_PYTEST_INI = _ROOT / "pytest.ini"
_PYLINTRC = _ROOT / ".pylintrc"


def dockerfile() -> str:
    return _DOCKERFILE.read_text(encoding="utf-8")


def base_image_tag(image: str) -> str:
    """The tag one stage's ``FROM <image>:<tag>`` pins, e.g. ``3.13-slim``, built on
    whichever platform the line names."""
    match = re.search(rf"^FROM (?:--platform=\S+ )?{image}:(\S+)", dockerfile(), re.M)
    assert match, f"no stage builds on {image} in the Dockerfile"
    return match.group(1)


#: The one file each toolchain's version is written in, read by every workflow and
#: script that sets one up or checks it (ADR-0091).
_PINS = {"python": _ROOT / ".python-version", "node": _ROOT / ".nvmrc"}


def pinned(toolchain: str) -> str:
    """The version a pin file holds, e.g. ``3.15`` for ``python``."""
    return _PINS[toolchain].read_text(encoding="utf-8").strip()


def server_default(dest: str) -> object:
    """One default `buy_agent.server`'s parser fills in, read off the parser itself."""
    return {action.dest: action for action in build_server_parser()._actions}[dest].default


def test_the_image_is_built_on_the_pinned_toolchains() -> None:
    """The one copy of each pin the pin files cannot be: ``FROM`` takes no file. An image
    built on another Python or another Node is running code no job has run."""
    for toolchain in _PINS:
        assert base_image_tag(toolchain).partition("-")[0] == pinned(toolchain), toolchain


def test_the_image_puts_the_built_ui_where_the_server_looks() -> None:
    """Copied anywhere else, the container serves the 503 that says to build the UI."""
    match = re.search(r"^COPY --from=ui \S+ \./(\S+?)/?$", dockerfile(), re.M)
    assert match, "the runtime stage copies nothing from the ui stage"

    assert match.group(1) == DEFAULT_UI_DIR.relative_to(_ROOT).as_posix()
    assert re.search(r"^WORKDIR /app$", dockerfile(), re.M), "the copy is relative to /app"


def test_the_image_publishes_the_port_it_binds_on_every_interface() -> None:
    """Loopback inside a container is the container's own: a published port would
    reach nothing, and an EXPOSE of another port would document a lie."""
    assert re.search(rf"^EXPOSE {server_default('port')}$", dockerfile(), re.M)
    # A variable, not a flag, so `docker run -e` can change it (ADR-0092).
    assert re.search(r"^ENV BUY_AGENT_HOST=0\.0\.0\.0$", dockerfile(), re.M), (
        "the image binds loopback"
    )
    assert "--host" not in dockerfile(), "a flag would outrank the variable"


def test_the_image_installs_the_runtime_dependencies_only() -> None:
    """pytest and coverage in an image are weight, and a wider surface to patch. And
    exactly the lock, nothing resolved on the day (ADR-0092)."""
    assert "requirements-dev.txt" not in dockerfile()
    assert re.search(
        r"^RUN pip install .*--no-deps -r requirements-lock\.txt( && pip check)?$", dockerfile(), re.M
    )


_LOCK = _ROOT / "requirements-lock.txt"
#: ``name==version``, before any marker or comment.
_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)", re.M)


def pins(path: Path) -> dict[str, str]:
    """Every exact pin a requirements file holds, by normalised name."""
    return {
        re.sub(r"[-_.]+", "-", name).lower(): version
        for name, version in _PIN.findall(path.read_text(encoding="utf-8"))
    }


def test_the_lock_pins_what_requirements_txt_pins() -> None:
    """The image installs the lock and CI installs under it, so a pin moved in
    requirements.txt and not in the lock is a version nothing tests and nothing ships.
    Regenerate it with the command its header names (ADR-0092)."""
    direct = pins(_ROOT / "requirements.txt")
    locked = pins(_LOCK)

    assert direct, "requirements.txt pins nothing"
    assert {name: locked.get(name) for name in direct} == direct
    command = _LOCK.read_text(encoding="utf-8").splitlines()[1]
    assert "pip compile requirements.txt" in command, "the header names how to regenerate it"


def test_renovate_can_read_the_lock_s_header() -> None:
    """Renovate regenerates the lock by running the command its header names, and
    skips a lock whose header its pip-compile manager cannot parse -- so a bump moves
    the pin in requirements.txt alone, which pip then cannot install under the lock
    (#368). That parser wants long options, each value joined by ``=``:
    ``--python-version 3.15`` is refused, and so is ``-o``."""
    header = _LOCK.read_text(encoding="utf-8").splitlines()[1]
    command = shlex.split(header.removeprefix("#"))

    assert command[:3] == ["uv", "pip", "compile"]
    arguments = command[3:]
    assert [arg for arg in arguments if not arg.startswith("-")] == ["requirements.txt"]
    assert all(arg.startswith("--") for arg in arguments if arg.startswith("-")), header
    assert f"--output-file={_LOCK.name}" in arguments


def test_renovate_regenerates_the_locks_it_moves_a_pin_under() -> None:
    """The runner Renovate is run from sets ``updateLockFiles: false`` for every
    repository, which Renovate reads as ``skipArtifactsUpdate`` and obeys at debug
    level: no lock regenerated and no artifact error posted, so #368 and #374 each
    reached CI as a pin pip could not install. This repository turns it back on."""
    config = (_ROOT / "renovate.json5").read_text(encoding="utf-8")

    assert re.search(r"^  skipArtifactsUpdate: false,$", config, re.M)


_COMPOSE = _ROOT / "compose.yaml"


def test_compose_gives_a_stopping_server_room_to_finish() -> None:
    """Docker's own ten seconds would kill a drain the server gives twenty-five."""
    match = re.search(r"^\s+stop_grace_period: (\d+)s$", _COMPOSE.read_text(encoding="utf-8"), re.M)
    assert match, "compose.yaml gives the server Docker's default to stop in"

    assert int(match.group(1)) > DRAIN_SECONDS


def test_compose_will_not_start_a_reachable_server_without_a_token() -> None:
    """It publishes the port on every interface; ``:?`` refuses to start it unset."""
    assert "BUY_AGENT_API_TOKEN: ${BUY_AGENT_API_TOKEN:?" in _COMPOSE.read_text(encoding="utf-8")


def test_compose_s_search_engine_answers_in_the_shape_its_row_asks_for() -> None:
    """SearXNG answers HTML only unless told otherwise, and the ``searxng`` row asks for
    JSON (ADR-0057): every search would fail as one the engine refused."""
    settings = (_ROOT / "deploy" / "searxng" / "settings.yml").read_text(encoding="utf-8")
    compose = _COMPOSE.read_text(encoding="utf-8")

    assert re.search(r"^  formats:\n(?:    - \w+\n)*    - json$", settings, re.M)
    assert "./deploy/searxng/settings.yml:" in compose
    assert "BUY_AGENT_BACKEND: searxng" in compose


# -- the same on Kubernetes (ADR-0093) -----------------------------------------

_KUSTOMIZATION = _ROOT / "deploy" / "kustomization.yaml"
_MANIFESTS = _ROOT / "deploy" / "k8s"
_WEB_TIER = _MANIFESTS / "buy-agent.yaml"


def manifests() -> dict[str, str]:
    """Every manifest the kustomization applies, by its path under ``deploy/``."""
    kustomization = _KUSTOMIZATION.read_text(encoding="utf-8")
    listed = re.search(r"^resources:\n((?:  - \S+\n)+)", kustomization, re.M)
    assert listed, "deploy/kustomization.yaml applies nothing"
    paths = re.findall(r"  - (\S+)", listed.group(1))
    return {path: (_ROOT / "deploy" / path).read_text(encoding="utf-8") for path in paths}


def test_the_kustomization_applies_every_manifest_beside_it() -> None:
    """A file left out is a resource nobody applies, and the rest refer to it by name."""
    applied = {f"k8s/{path.name}" for path in _MANIFESTS.glob("*.yaml")}

    assert set(manifests()) == applied


def test_kubernetes_gives_a_stopping_server_room_to_finish() -> None:
    """The kubelet kills a pod its grace period after SIGTERM; the drain must end first."""
    match = re.search(
        r"^\s+terminationGracePeriodSeconds: (\d+)$", _WEB_TIER.read_text(encoding="utf-8"), re.M
    )
    assert match, "the web tier takes whatever grace period the cluster defaults to"

    assert int(match.group(1)) > DRAIN_SECONDS


def test_no_pod_is_told_where_the_services_beside_it_are() -> None:
    """A Service named buy-agent sets ``$BUY_AGENT_PORT`` to ``tcp://<address>:8000`` in
    every pod of its namespace, which the server refuses as its port (ADR-0093)."""
    for path, manifest in manifests().items():
        pods = len(re.findall(r"^\s+containers:$", manifest, re.M))

        assert len(re.findall(r"^\s+enableServiceLinks: false$", manifest, re.M)) == pods, path


def test_kubernetes_will_not_start_a_reachable_server_without_a_token() -> None:
    """A required key of a Secret: the pod waits for it rather than serving without."""
    manifest = _WEB_TIER.read_text(encoding="utf-8")

    assert re.search(
        r"- name: BUY_AGENT_API_TOKEN\n\s+valueFrom:\n\s+secretKeyRef:\n", manifest
    ), "the token is not read off a Secret"
    assert "optional: true" not in manifest


def test_kubernetes_probes_the_paths_the_server_answers_without_a_token() -> None:
    """Any other path asks for the token, and a probe sends none."""
    manifest = _WEB_TIER.read_text(encoding="utf-8")

    for probe, path in (
        ("livenessProbe", server_module._LIVENESS),
        ("readinessProbe", server_module._READINESS),
    ):
        asked = rf"^\s+{probe}:\n(?:\s+#.*\n)*\s+httpGet:\n\s+path: {path}$"

        assert re.search(asked, manifest, re.M), probe


def test_kubernetes_runs_the_image_as_the_user_it_was_built_for() -> None:
    """``runAsNonRoot`` refuses an image whose ``USER`` is a name, since a name cannot be
    checked; the pod's user owns the cache volume, and runs the model puller too."""
    built = re.search(r"^RUN useradd --create-home --uid (\d+) ", dockerfile(), re.M)
    user = re.search(r"^USER (\d+):(\d+)$", dockerfile(), re.M)
    assert built and user, "the image names its user, not its number"
    manifest = _WEB_TIER.read_text(encoding="utf-8")

    assert user.group(1) == built.group(1)
    for key, number in (("runAsUser", 1), ("runAsGroup", 2), ("fsGroup", 2)):
        assert re.search(rf"^\s+{key}: {user.group(number)}$", manifest, re.M), key
    assert re.search(r"^\s+runAsNonRoot: true$", manifest, re.M)


def test_kubernetes_mounts_the_cache_where_the_image_keeps_it() -> None:
    """Its root is read-only, so a cache anywhere else is a write that fails every run."""
    cache = re.search(r"^ENV BUY_AGENT_CACHE_DIR=(\S+)$", dockerfile(), re.M)
    assert cache, "the image sets no cache directory"
    manifest = _WEB_TIER.read_text(encoding="utf-8")

    assert re.search(rf"^\s+mountPath: {re.escape(cache.group(1))}$", manifest, re.M)
    assert re.search(r"^\s+readOnlyRootFilesystem: true$", manifest, re.M)


def test_kubernetes_runs_the_images_compose_runs() -> None:
    """Renovate moves each by digest in both, so they agree unless one is edited by hand."""
    pinned = r"image: (\S+@sha256:[0-9a-f]{64})"
    compose = set(re.findall(pinned, _COMPOSE.read_text(encoding="utf-8")))
    cluster = {image for text in manifests().values() for image in re.findall(pinned, text)}
    config = (_ROOT / "renovate.json5").read_text(encoding="utf-8")

    assert compose == cluster
    assert "'kubernetes'," in config
    assert "managerFilePatterns: ['/(^|/)deploy/k8s/.+\\\\.yaml$/']" in config


def test_kubernetes_search_engine_answers_in_the_shape_its_row_asks_for() -> None:
    """The settings compose mounts, generated into the ConfigMap the pod mounts."""
    kustomization = _KUSTOMIZATION.read_text(encoding="utf-8")

    assert "- settings.yml=searxng/settings.yml" in kustomization
    assert "- BUY_AGENT_BACKEND=searxng" in kustomization


def test_every_install_of_the_tools_is_held_to_the_lock() -> None:
    """``requirements-dev.txt`` is what CI, the setup script and the session hook all
    install, so constraining it there holds every one of them to what the image runs."""
    lines = (_ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()

    assert "-c requirements-lock.txt" in lines


# -- what the build is shown ---------------------------------------------------


def ignore_lines(path: Path) -> list[str]:
    """Every pattern one ignore file declares, its comments and blanks taken out."""
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def ignore_patterns(path: Path) -> set[str]:
    """The same, spelled so two ignore files can be compared."""
    return {line.rstrip("/").removeprefix("**/").removeprefix("/") for line in ignore_lines(path)}


def test_the_build_context_leaves_out_what_working_here_leaves_behind() -> None:
    """`.dockerignore` says it is read off `.gitignore`; this is that sentence."""
    missing = ignore_patterns(_GITIGNORE) - ignore_patterns(_DOCKERIGNORE)

    assert not missing, f"git leaves these behind, the build context takes them: {sorted(missing)}"


def context_copies() -> list[str]:
    """What the image copies out of the build context, off the ``COPY`` lines."""
    sources = [
        source
        for line in dockerfile().splitlines()
        if line.startswith("COPY ") and not line.startswith("COPY --from=")
        for source in line.split()[1:-1]
    ]
    assert sources, "the image copies nothing out of the build context"
    return sources


def _matches(pattern: list[str], segments: list[str]) -> bool:
    """Whether one pattern, split on ``/``, matches a path split the same way.

    ``**`` stands for any number of segments and is read wherever it appears, since
    the ignore files write it at the front (``**/__pycache__/``) and the Stryker
    config in the middle (``src/app/**/*.ts``)."""
    if not pattern:
        return not segments
    if pattern[0] == "**":
        return any(_matches(pattern[1:], segments[at:]) for at in range(len(segments) + 1))
    return bool(segments) and fnmatch.fnmatchcase(segments[0], pattern[0]) and _matches(
        pattern[1:], segments[1:]
    )


def excluded_from_the_build_context(path: str) -> str | None:
    """The `.dockerignore` pattern keeping ``path`` out, or None for one it lets in."""
    segments = path.strip("/").split("/")
    for pattern in ignore_lines(_DOCKERIGNORE):
        parts = pattern.rstrip("/").split("/")
        if any(_matches(parts, segments[:depth]) for depth in range(1, len(segments) + 1)):
            return pattern
    return None


def test_the_build_context_holds_everything_the_image_copies() -> None:
    """The same file read the other way, where being wrong stops the build outright."""
    for source in context_copies():
        pattern = excluded_from_the_build_context(source)

        assert pattern is None, f"the image copies {source}, dropped by {pattern!r}"


def test_every_top_level_directory_is_either_copied_or_left_out() -> None:
    """The hole the two above leave between them. Neither says anything about a
    directory nobody has written a line about, so `demo/` -- a video the size of the
    rest of this put together -- stayed out of the context because somebody remembered
    to name it, and the next directory like it is the same bet. This is the tripwire
    rather than a fix: everything here is accounted for today.

    Directories only, and the working tree's rather than the tracked set's, since asking
    git means spawning it from a test that has no business doing so. A stray directory
    failing here is the right answer -- it really would be uploaded whole -- while a
    stray file is a few kilobytes and is what the documented commands leave behind
    (`--json score.json`, `> top.txt`), which is a failure on one machine and nowhere
    else.
    """
    copied = {source.strip("/").split("/")[0] for source in context_copies()}

    for entry in sorted(path.name for path in _ROOT.iterdir() if path.is_dir()):
        assert entry in copied or excluded_from_the_build_context(f"{entry}/"), (
            f"{entry}/ is uploaded whole with the build context: copy it in the "
            f"Dockerfile or name it in .dockerignore"
        )


# -- the two runners -----------------------------------------------------------

#: A runner label names its platform first: ``windows-latest``, ``ubuntu-latest``.
_PLATFORMS = ("windows", "ubuntu")

#: The events Windows is run for, and the only ones a job may name (ADR-0037).
_WEEKLY_EVENTS = frozenset({"schedule", "workflow_dispatch"})

#: ``os: ${{ fromJSON(<condition> && '<weekly>' || '<merge>') }}``, one line per job.
_MATRIX = re.compile(
    r"^\s+os: \$\{\{ fromJSON\((?P<condition>.+?)"
    r" && '(?P<weekly>\[.*?\])' \|\| '(?P<merge>\[.*?\])'\) \}\}$",
    re.M,
)


def ci_matrices() -> list[re.Match[str]]:
    """The runner matrix each job in ci.yml picks, as the halves it picks between."""
    found = list(_MATRIX.finditer(_CI.read_text(encoding="utf-8")))
    assert found, "no job in ci.yml names the runners it uses"
    return found


def runner_platforms(runners: str) -> set[str]:
    """The platforms one branch of a matrix expression names, off its JSON array."""
    return {label.split("-")[0] for label in json.loads(runners)}


def test_every_job_runs_on_windows_as_well_as_linux() -> None:
    """This project is written on Windows and its jobs run on Linux, so either one alone
    is a platform nobody checks against."""
    for matrix in ci_matrices():
        assert runner_platforms(matrix["weekly"]).issuperset(_PLATFORMS), matrix[0]


def test_no_job_holds_a_merge_up_for_windows() -> None:
    """The other half of ADR-0037: a push and a pull request are gated on Linux alone."""
    for matrix in ci_matrices():
        assert runner_platforms(matrix["merge"]) == {"ubuntu"}, matrix[0]


def test_windows_runs_on_the_schedule_and_on_a_manual_run() -> None:
    """Weekly, and on demand: a manual run is how a branch that touched a path, an
    encoding or a socket asks for Windows before it is merged rather than after."""
    triggers = re.search(r"^on:\n(?:[ -].*\n|\n)*", _CI.read_text(encoding="utf-8"), re.M)
    assert triggers, "ci.yml says nothing about when it runs"

    for matrix in ci_matrices():
        named = set(re.findall(r"github\.event_name == '(\w+)'", matrix["condition"]))

        assert named == _WEEKLY_EVENTS, matrix[0]
        for event in named:
            assert re.search(rf"^  {event}:", triggers.group(0), re.M), event


def test_the_windows_run_is_scheduled_for_saturdays() -> None:
    """The day docs/testing.md and CLAUDE.md both name, and the day the mutation run
    already uses -- cron counts from Sunday, so Saturday is 6. Off the hour, where
    scheduled runs do not queue behind everyone else's, and off the mutation run's
    own minute so the two weekly jobs are not waiting on the same runners."""
    minute, hour, day_of_month, month, day_of_week = cron(_CI)

    assert (day_of_week, day_of_month, month) == ("6", "*", "*")
    assert minute != "0", "the top of the hour is where scheduled runs queue"
    assert (hour, minute) != cron(_MUTATION)[1::-1], "both weekly runs at one time"


def workflows() -> list[Path]:
    """Every workflow in ``.github/workflows``, found rather than listed."""
    found = sorted((_ROOT / ".github" / "workflows").glob("*.yml"))
    assert found, "no workflows; this section has outlived its rule"
    return found


#: Each toolchain's setup action, and the input that hands it a pin file.
_SETUPS = {"python": "actions/setup-python", "node": "actions/setup-node"}


@pytest.mark.parametrize("workflow", workflows(), ids=lambda path: path.stem)
def test_every_workflow_sets_up_the_toolchains_the_pin_files_name(workflow: Path) -> None:
    """One Python and one Node across the repository, each written down once (ADR-0091).
    `release.yml` packages the build it ships, so on another Node it would publish an
    app assembled by a compiler nothing has tested against; and a version written into
    a workflow is the copy the next bump misses."""
    source = workflow.read_text(encoding="utf-8")

    for toolchain, action in _SETUPS.items():
        reading = f"{toolchain}-version-file: {_PINS[toolchain].name}\n"
        assert source.count(reading) == source.count(f"uses: {action}@"), (
            f"{workflow.name} sets {toolchain} up without reading {_PINS[toolchain].name}"
        )
        assert not re.search(rf"^\s+{toolchain}-version:", source, re.M), (
            f"{workflow.name} writes a {toolchain} version down"
        )


def test_every_action_is_named_by_its_major_tag() -> None:
    """`@v4`, never a digest or an exact release, and no version comment beside it: a
    pin Renovate or a hand left would be the one action not moving with the rest
    (ADR-0103). Across every workflow at once, since one (automerge) uses none."""
    named = {
        (workflow.name, action)
        for workflow in workflows()
        for action in re.findall(
            r"^\s+(?:- )?uses: (.+)$", workflow.read_text(encoding="utf-8"), re.M
        )
    }

    assert named, "no workflow uses an action; this test has outlived its rule"
    for workflow, action in sorted(named):
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@v\d+", action), (
            f"{workflow} names {action!r}, not owner/name@vN"
        )


def test_renovate_pins_images_and_not_actions() -> None:
    """An image tag moved under the build changes what ships; an action's major tag is
    meant to move (ADR-0103)."""
    config = (_ROOT / "renovate.json5").read_text(encoding="utf-8")

    assert "'docker:pinDigests'," in config
    assert "pinGitHubActionDigests" not in config


#: ``pip install [--flag ...] -r <file>``, wherever a workflow runs one.
_PIP_INSTALL = re.compile(r"pip install (?:-[-\w]+ )*-r (\S+)")


def requirements_including(named: list[str]) -> set[str]:
    """Those requirements files and every file they include: an ``-r`` line is read by
    whatever is handed the file, whether or not whoever named it wrote that one down
    too. Both readers here are that: pip installing a list, and pip-audit resolving
    one (ADR-0062)."""
    found: set[str] = set()
    pending = list(named)
    while pending:
        name = pending.pop()
        if name in found:
            continue
        found.add(name)
        pending += [
            line.removeprefix("-r").strip()
            for line in (_ROOT / name).read_text(encoding="utf-8").splitlines()
            if line.startswith("-r ")
        ]
    return found


def requirements_installed_by(workflow: Path) -> set[str]:
    """Every requirements file a workflow hands pip, and every file those include."""
    return requirements_including(_PIP_INSTALL.findall(workflow.read_text(encoding="utf-8")))


def cache_key_files(workflow: Path) -> set[str]:
    """Every path the workflow's ``cache-dependency-path`` settings name, written as one
    value or as a block of them."""
    lines = workflow.read_text(encoding="utf-8").splitlines()
    named: set[str] = set()

    for index, line in enumerate(lines):
        setting = line.strip()
        if not setting.startswith("cache-dependency-path:"):
            continue
        value = setting.removeprefix("cache-dependency-path:").strip()
        if value != "|":
            named.add(value)
            continue
        indent = len(line) - len(line.lstrip())
        for entry in lines[index + 1 :]:
            if not entry.strip() or len(entry) - len(entry.lstrip()) <= indent:
                break
            named.add(entry.strip())
    return named


@pytest.mark.parametrize("workflow", workflows(), ids=lambda path: path.stem)
def test_every_pip_cache_is_keyed_on_every_file_it_installs_from(workflow: Path) -> None:
    """A key naming fewer files than the job installs is a cache that goes on being
    restored after one of the others has moved -- so it silently stops covering that
    step, which is the case Renovate makes: it bumps one of these files at a time. Not
    a correctness problem either way, pip resolving against the files themselves.

    Per workflow rather than per job, which is as far as reading this without a YAML
    parser goes: a key in one job naming another job's file would pass. Both keys are
    on the same step as the toolchain they cache for, so that is a shape nothing here
    is close to."""
    installed = requirements_installed_by(workflow)
    keyed = cache_key_files(workflow)

    # A workflow that publishes caches nothing (ADR-0092), so it has no key to keep.
    if "cache: pip" not in workflow.read_text(encoding="utf-8"):
        return
    assert installed and keyed, f"{workflow.name} caches pip and neither reads"
    assert not installed - keyed, (
        f"{workflow.name} installs {sorted(installed - keyed)} and keys its pip cache "
        f"on {sorted(keyed)}"
    )


@pytest.mark.parametrize("workflow", workflows(), ids=lambda path: path.stem)
def test_every_workflow_starts_from_a_read_only_token(workflow: Path) -> None:
    """A workflow that declares nothing is handed whatever the repository's default is,
    which is a setting nothing in here can see and which grants write on plenty of
    repositories."""
    source = workflow.read_text(encoding="utf-8")
    match = re.search(r"^permissions:\n((?:  \w[^\n]*\n)+)", source, re.M)
    assert match, f"{workflow.name} declares no top-level permissions"

    assert match.group(1).strip() == "contents: read", (
        f"{workflow.name}'s floor is not read-only; widen a job, not the workflow"
    )


def action_versions(workflow: Path) -> dict[str, str]:
    """The ref each ``uses: owner/action@ref`` step of a workflow pins, a digest pin's
    ``# v7`` comment aside."""
    steps = re.findall(
        r"uses: (\S+?)@(\S+)(?:\s+#.*)?$", workflow.read_text(encoding="utf-8"), re.M
    )
    versions: dict[str, str] = {}

    for action, ref in steps:
        assert versions.setdefault(action, ref) == ref, f"{workflow.name} pins two {action}"
    return versions


def test_every_workflow_pins_the_same_version_of_a_shared_action() -> None:
    """`actions/checkout` and `actions/setup-python` are used by all three workflows, and
    an update that reached only one of them is invisible: each file is valid on its own
    and every job goes green."""
    pinned: dict[str, dict[str, str]] = {}
    for workflow in workflows():
        for action, ref in action_versions(workflow).items():
            pinned.setdefault(action, {})[workflow.name] = ref

    shared = {action: refs for action, refs in pinned.items() if len(refs) > 1}
    assert shared, "no action is used twice; this test has outlived its rule"
    for action, refs in shared.items():
        assert len(set(refs.values())) == 1, (action, refs)


# -- the nightly audit ---------------------------------------------------------

#: The one dependency list the nightly audit does not read, left out for the reason
#: it is installed `--no-deps`: resolved, it answers for the SDK's own metadata pins
#: -- a `cryptography`, a `jwcrypto` and a `pytest` nothing here installs -- rather
#: than for anything this project has, and the SDK itself is a git commit no advisory
#: database has a row for. What paying signs with is the file beside it, and that one
#: is audited (ADR-0046, ADR-0062).
_UNAUDITED = ("requirements-ap2.txt",)

#: ``-r <file>``, wherever the audit names one: the lists it reads, and the one it
#: installs the auditor from, which is audited like everything else.
_AUDITED = re.compile(r"-r (\S+)")


def dependency_lists() -> list[str]:
    """Every requirements file at the top of the tree, found rather than listed."""
    found = sorted(path.name for path in _ROOT.glob("requirements*.txt"))
    assert found, "no requirements files; this section has outlived its rule"
    return found


def audited_lists() -> set[str]:
    """Every list the audit resolves, includes and all."""
    named = _AUDITED.findall(_AUDIT.read_text(encoding="utf-8"))
    assert named, f"{_AUDIT.name} reads no requirements file"

    for name in named:
        assert (_ROOT / name).exists(), f"{_AUDIT.name} names {name}, which is not there"
    return requirements_including(named)


def audit_job(name: str) -> str:
    """One job of the audit workflow, from its name to the next job's."""
    match = re.search(
        rf"^  {name}:$(.*?)(?=^  \w+:$|\Z)", _AUDIT.read_text(encoding="utf-8"), re.M | re.S
    )
    assert match, f"{_AUDIT.name} has no {name} job"
    return match.group(1)


def test_every_dependency_list_is_audited_or_named() -> None:
    """A pin is held against the advisories only if something reads the file it is in,
    and a list nothing reads is exactly what `requirements-ap2-deps.txt` was to
    Renovate until its pattern was widened -- four majors of the library that signs
    mandates, gone by unseen (ADR-0062)."""
    audited = audited_lists()

    for name in dependency_lists():
        assert name in audited or name in _UNAUDITED, (
            f"{name} is neither audited by {_AUDIT.name} nor named here with its reason"
        )


def test_the_list_the_audit_leaves_out_is_one_that_is_there() -> None:
    """The other side of that, and the rule `.dockerignore` and `money.UNPLACEABLE`
    already keep: an exemption naming a file since renamed is a list nobody reads and
    a reason nobody can date, and an exemption for a file now audited anyway is a
    paragraph arguing against what the workflow does."""
    audited = audited_lists()

    for name in _UNAUDITED:
        assert (_ROOT / name).exists(), f"{name} is exempt from the audit and is not there"
        assert name not in audited, f"{name} is exempt from the audit and audited"


def test_the_two_audits_agree_on_what_is_bad_enough_to_fail() -> None:
    """One decision written twice, in two tools that read none of each other's
    configuration: the tree a pull request adds to and the tree standing there tonight
    are judged by the same line. `high` is where it sits and why is ADR-0062's --
    moving it is a commit of its own, the way moving a floor is."""
    source = _AUDIT.read_text(encoding="utf-8")
    nightly = re.search(r"npm audit --audit-level=(\w+)$", source, re.M)
    per_pull_request = re.search(r"^\s+fail-on-severity: (\w+)$", source, re.M)

    assert nightly and per_pull_request, f"{_AUDIT.name} no longer runs both halves"
    assert nightly.group(1) == per_pull_request.group(1), (
        f"{_AUDIT.name} fails a nightly run at {nightly.group(1)} and a pull request "
        f"at {per_pull_request.group(1)}"
    )


def test_the_whole_tree_audit_is_never_a_gate_on_a_pull_request() -> None:
    """Like the nightly run and the two mutation runs, and for a reason of its own: an
    advisory published since the branch was cut is not that branch's to answer for, and
    a merge failed over one is how the `|| true` ADR-0016 names gets written."""
    assert "if: github.event_name != 'pull_request'" in audit_job("audit")


def test_what_a_pull_request_adds_is_the_half_that_gates_it() -> None:
    """And the converse: the review reads what the branch *adds* to either list, which
    is this repository's own change and so the one thing here worth stopping a merge
    over (ADR-0062)."""
    review = audit_job("review")

    assert "if: github.event_name == 'pull_request'" in review
    assert "actions/dependency-review-action@" in review, "the per-PR half reviews nothing"


def test_the_audit_runs_nightly_and_off_the_hour() -> None:
    """Nightly rather than weekly, unlike the two mutation runs: those ask about code,
    which changes when somebody here pushes, and this asks about a database, which
    changes when somebody else publishes."""
    minute, _hour, day_of_month, month, day_of_week = cron(_AUDIT)

    assert (day_of_week, day_of_month, month) == ("*", "*", "*")
    assert minute != "0", "the top of the hour is where scheduled runs queue"


# -- the startup script --------------------------------------------------------

_START = _ROOT / "scripts" / "start.ps1"


def start_script() -> str:
    return _START.read_text(encoding="utf-8")


def test_the_startup_script_opens_the_page_the_server_binds() -> None:
    """It ends by launching a browser at a literal URL."""
    match = re.search(r"^\$url = '(\S+)'$", start_script(), re.M)
    assert match, "the startup script names no URL to open"

    assert match.group(1) == f"http://{server_default('host')}:{server_default('port')}"


def test_the_startup_script_asks_python_for_the_model_and_the_server() -> None:
    """An ``AgentConfig`` already answers to $BUY_AGENT_PROVIDER, $OLLAMA_MODEL,
    $OLLAMA_HOST, $VLLM_MODEL and $VLLM_HOST, so a tag or a URL copied into the script
    is a second default that goes stale silently: the script would pull one model and
    the run would ask for another, or it would wait on a server nothing intends to use."""
    source = start_script()

    assert "from buy_agent.config import AgentConfig" in source
    for server in PROVIDERS.values():
        for value in (server.model, server.base_url):
            assert value not in source, f"{value} is the provider table's to say"


def test_every_hand_written_list_of_the_servers_variables_names_every_row() -> None:
    """The container presets each server's address, and the startup script, the CLI's
    help and the container's docs list each server's pair by hand. A row added to
    ``PROVIDERS`` and forgotten in one of them is a server the container cannot reach
    or a variable nobody is told about (ADR-0068, ADR-0081)."""
    docker_docs = (_ROOT / "docs" / "docker.md").read_text(encoding="utf-8")
    for name in PROVIDERS:
        prefix = name.upper()
        assert f"{prefix}_HOST=http://host.docker.internal:" in dockerfile(), (
            f"the Dockerfile presets no ${prefix}_HOST"
        )
        assert f"`{prefix}_HOST`" in docker_docs, f"docs/docker.md names no {prefix}_HOST"
        assert f"{prefix}_" in start_script(), f"scripts/start.ps1 names no {prefix}_ pair"


def test_the_startup_script_looks_for_the_build_the_server_serves() -> None:
    """It skips the Angular build when one is already there, and the server answers with a
    503 telling you to build the UI when ``DEFAULT_UI_DIR`` is empty."""
    match = re.search(r"^\$built = Join-Path \$root '(\S+)'$", start_script(), re.M)
    assert match, "the startup script probes nothing before rebuilding the UI"

    probed = PurePosixPath(match.group(1).replace("\\", "/"))
    assert probed.parent.as_posix() == DEFAULT_UI_DIR.relative_to(_ROOT).as_posix()
    assert probed.name == "index.html", "a build is a directory; a page is what proves it"


#: The flags the startup script adds to every pip command of its own and
#: ``mandates.INSTALL`` does not: one quietens a step whose output is noise
#: beside the rest of the console, the other a message about pip itself.
_PIP_NOISE = {"--quiet", "--disable-pip-version-check"}


def pip_installs(source: str) -> list[list[str]]:
    """Every ``pip install`` a PowerShell script here runs, as its own argument list."""
    blocks = re.findall(r"Run \$python @\((.*?)\)", source, re.S)
    quoted = [re.findall(r"'([^']*)'", block) for block in blocks]
    return [
        [word for word in call[3:] if word not in _PIP_NOISE]
        for call in quoted
        if call[:3] == ["-m", "pip", "install"]
    ]


def test_the_startup_script_installs_the_ap2_sdk_the_way_mandates_says_to() -> None:
    """``mandates.INSTALL`` is the one line this project tells anybody to type when paying
    will not import, and it is two commands rather than one because ``--no-deps`` is
    not a per-line option: applied to the file naming the SDK it skips a pydantic pin
    that collides with this project's, and applied to the file naming what the SDK
    imports it leaves ``cryptography`` without ``cffi`` and nothing able to sign."""
    wanted = [command.split()[2:] for command in mandates_module.INSTALL.split(" && ")]
    ran = pip_installs(start_script())

    assert wanted, "mandates.INSTALL no longer names anything to install"
    for command in wanted:
        assert command in ran, f"the startup script never runs: pip install {' '.join(command)}"


def test_the_startup_script_asks_python_whether_paying_is_available() -> None:
    """``mandates.available()`` is what both front doors ask before offering to pay, so it
    is what the script reports too."""
    assert "from buy_agent.mandates import available" in start_script()


def environment_settings_the_package_reads() -> set[str]:
    """Every ``$BUY_AGENT_*`` the package actually reads: those named where they are
    read, plus the two ``mandates`` holds as constants because a secret's variable is
    quoted in the sentence about it as often as it is read."""
    named = {
        name
        for module in sorted(_PACKAGE.glob("*.py"))
        for name in re.findall(
            r'os\.(?:getenv|environ(?:\.get)?)\(\s*"(BUY_AGENT_[A-Z0-9_]+)"',
            module.read_text(encoding="utf-8"),
        )
    }
    return named | {mandates_module.KEY_PATH, mandates_module.MANDATE_PATH}


def test_the_startup_script_names_settings_that_exist() -> None:
    """It reads the environment for one thing only -- whether this machine means to
    pay, which is what decides the optional install -- and a variable misspelled
    there is not an error: it is a run that quietly decides paying was not wanted,
    every time, with the console saying to set the name it is already set to."""
    named = set(re.findall(r"\$env:(BUY_AGENT_[A-Z0-9_]+)", start_script()))

    assert named, "the startup script names no setting of this project's at all"
    assert named <= environment_settings_the_package_reads()


# -- the session hook ----------------------------------------------------------

_HOOK = _ROOT / ".claude" / "hooks" / "session-start.sh"


def session_hook() -> str:
    return _HOOK.read_text(encoding="utf-8")


def hook_pip_installs() -> list[list[str]]:
    """Every ``pip install`` the session hook runs, as its own argument list."""
    return [
        [
            word.replace('"', "").replace("$root/", "")
            for word in call.split()
            if word not in _PIP_NOISE
        ]
        for call in re.findall(r"-m pip install ([^;>]+)", session_hook())
    ]


def test_the_session_hook_installs_the_ap2_sdk_the_way_mandates_says_to() -> None:
    """The rule `scripts/start.ps1` is held to, for the same reason and one shell over."""
    wanted = [command.split()[2:] for command in mandates_module.INSTALL.split(" && ")]
    ran = hook_pip_installs()

    assert wanted, "mandates.INSTALL no longer names anything to install"
    for command in wanted:
        assert command in ran, f"the session hook never runs: pip install {' '.join(command)}"


def test_the_session_hook_installs_requirements_files_that_are_there() -> None:
    """Every file it hands pip, including the dev requirements the suite itself needs."""
    named = [
        word
        for call in hook_pip_installs()
        for previous, word in zip(call, call[1:])
        if previous == "-r"
    ]

    assert "requirements-dev.txt" in named, "the session hook installs no dev requirements"
    for name in named:
        assert (_ROOT / name).is_file(), f"the session hook installs a file that is not there: {name}"


def ui_installs_in_ci() -> list[str]:
    """The npm verb each of ci.yml's install steps runs in ``ui/``."""
    installs = re.findall(
        r"^      - name: Install.*\n        run: npm (\S+)$", _CI.read_text(encoding="utf-8"), re.M
    )

    assert installs, "ci.yml installs the UI with no npm command; this rule has moved"
    return installs


def test_the_session_hook_installs_the_ui_the_way_ci_does() -> None:
    """``npm install`` under the pinned Node's npm rewrote the lockfile, so every session
    opened on a diff in a file nobody touched -- and restoring it made the lockfile newer
    than the install marker, so the next resume installed and rewrote it again."""
    runs = re.findall(r'cd "\$root/ui" && npm (\S+)', session_hook())

    assert runs, "the session hook runs no npm command in ui/; this rule has moved"
    assert set(runs) == set(ui_installs_in_ci())


# -- the contributor's scripts -------------------------------------------------

_SETUP = _ROOT / "scripts" / "setup.ps1"
_PREFLIGHT = _ROOT / "scripts" / "preflight.ps1"


def setup_script() -> str:
    return _SETUP.read_text(encoding="utf-8")


def ci_pip_installs() -> list[list[str]]:
    """Every ``pip install`` ci.yml runs, one-line ``run:`` and block alike."""
    return [
        line.split()
        for line in re.findall(
            r"^\s+(?:run: )?pip install (.+)$", _CI.read_text(encoding="utf-8"), re.M
        )
    ]


def test_the_setup_script_installs_what_ci_installs() -> None:
    """It claims to set a checkout up for the gate, and the gate is what ci.yml's Python
    job installs: the dev requirements and the AP2 SDK, the second of which a checkout
    set up by README's own steps used to go without -- 74 tests skipped and a coverage
    floor nobody could reach, on a checkout CI would pass (ADR-0067)."""
    wanted = ci_pip_installs()
    ran = pip_installs(setup_script())

    assert wanted, "ci.yml installs nothing with pip; this rule has outlived itself"
    for command in wanted:
        assert command in ran, f"the setup script never runs: pip install {' '.join(command)}"


def test_the_setup_script_installs_the_ap2_sdk_the_way_mandates_says_to() -> None:
    """The rule `scripts/start.ps1` and the session hook are held to, for the same reason."""
    ran = pip_installs(setup_script())

    for command in mandates_module.INSTALL.split(" && "):
        assert command.split()[2:] in ran, f"the setup script never runs: {command}"


@pytest.mark.parametrize("path", (_START, _SETUP), ids=lambda path: path.name)
def test_the_ap2_install_asks_for_no_c_compiler(path: Path) -> None:
    """PyYAML, which only `sd-jwt` needs, can have no wheel yet for the Python
    ``.python-version`` pins, and pip then builds its C extension: a failed install on a
    Windows machine with no compiler, where a runner has one and CI stays green. The
    variable builds it as pure Python, and goes again, the caller's shell being this
    process."""
    assert re.search(
        r"\$env:PYYAML_FORCE_LIBYAML = '0'\s+try \{\s+Run \$python @\("
        r".*?'requirements-ap2-deps\.txt'.*?"
        r"\} finally \{.*?Remove-Item Env:\\PYYAML_FORCE_LIBYAML",
        path.read_text(encoding="utf-8"),
        re.S,
    ), f"{path.name} installs requirements-ap2-deps.txt asking for a C compiler"


def test_the_setup_script_asks_python_whether_paying_is_available() -> None:
    """pip exits 0 for an install of the SDK that cannot be imported, so the setup asks
    the question both front doors ask rather than trusting the exit code."""
    assert "from buy_agent.mandates import available" in setup_script()


def test_the_setup_script_installs_the_ui_the_way_ci_does() -> None:
    """``npm ci`` installs the lockfile as written; ``npm install`` may rewrite it, which
    is a first-day diff in a file nobody meant to touch."""
    for verb in ui_installs_in_ci():
        assert f"Run 'npm' @('{verb}'" in setup_script(), f"the setup script never runs npm {verb}"


#: What checks a toolchain on somebody's machine, and so needs its version as it runs.
_CHECKS_A_TOOLCHAIN = (_START, _SETUP, _HOOK)

#: Where a person is told which Python and which Node to have.
_NAMES_A_TOOLCHAIN = (
    *_CHECKS_A_TOOLCHAIN,
    _ROOT / ".claude" / "skills" / "preflight" / "SKILL.md",
    _ROOT / "README.md",
    _ROOT / "CLAUDE.md",
)


@pytest.mark.parametrize("path", _CHECKS_A_TOOLCHAIN, ids=lambda path: path.name)
def test_every_script_that_checks_a_toolchain_reads_its_pin_file(path: Path) -> None:
    """The script names the version it wants and compares it with the one it finds, so it
    reads the version where every workflow does (ADR-0091): PowerShell names the file as a
    literal, and the hook hands it to its ``pinned``."""
    source = path.read_text(encoding="utf-8")

    for pin in _PINS.values():
        read = f"'{pin.name}'" if path.suffix == ".ps1" else f"pinned {pin.name}"
        assert read in source, f"{path.name} never reads {pin.name}"


@pytest.mark.parametrize("path", _NAMES_A_TOOLCHAIN, ids=lambda path: path.name)
def test_nothing_that_names_a_toolchain_writes_its_version_down(path: Path) -> None:
    """A version copied into a script or a page is one the next bump misses: it goes on
    naming a toolchain no job has run (ADR-0091). Python's is matched as a person writes
    it, since ``3.15`` alone is a fragment of other numbers."""
    written = path.read_text(encoding="utf-8")

    assert f"Python {pinned('python')}" not in written
    assert pinned("node") not in written


def preflight_steps() -> list[str]:
    """Every step ``scripts/preflight.ps1`` runs, as a person would type it."""
    source = _PREFLIGHT.read_text(encoding="utf-8")
    return [
        f"{program} {' '.join(re.findall(r"'([^']*)'", step))}"
        for program, block in re.findall(r"^\s+Job '(\w+)' .*?@\((.*?)^\s+\)$", source, re.M | re.S)
        for step in re.findall(r"^\s+, @\((.*)\)$", block, re.M)
    ]


def preflight_jobs() -> list[str]:
    """The jobs ``scripts/preflight.ps1`` takes for ``-Only``, in its own order."""
    match = re.search(r"\[ValidateSet\(([^)]*)\)\]", _PREFLIGHT.read_text(encoding="utf-8"))
    assert match, "preflight.ps1 no longer names the jobs it runs"
    return re.findall(r"'(\w+)'", match.group(1))


#: How a job of ci.yml runs its checks: the preflight script, told which job it is.
_GATE = re.compile(r"\S*scripts/preflight\.ps1 -Only (\w+)")

#: What ci.yml may run beside it: the installs that put the script's tools in place.
_INSTALL = re.compile(r"pip install |npm ci$|python -m playwright install ")


def commands_run_by(text: str) -> list[str]:
    """Every command a workflow hands a shell, one-line ``run:`` and block alike."""
    one_line = re.findall(r"^\s+run: (?!\|$)(.+)$", text, re.M)
    blocks = re.findall(r"^( +)run: \|\n((?:\1  .*\n)+)", text, re.M)
    return one_line + [line.strip() for _, block in blocks for line in block.splitlines()]


def test_ci_runs_its_checks_through_the_preflight_script() -> None:
    """Each job of ci.yml hands the script its own ``-Only``, and the three are every job
    the script has, in its order: a check is written once, there, so the gate a
    contributor runs is the one a pull request meets rather than a copy held to it
    (ADR-0091)."""
    handed = [_GATE.findall(job) for job in workflow_jobs(_CI).values()]

    assert handed == [[job] for job in preflight_jobs()]


def test_ci_runs_nothing_beside_the_script_but_what_installs_its_tools() -> None:
    """A check run outside the script is the copy ADR-0091 removed: a red pull request
    that a green local gate cannot reproduce."""
    commands = commands_run_by(_CI.read_text(encoding="utf-8"))

    assert commands, "ci.yml runs nothing; this rule has outlived it"
    for command in commands:
        assert _GATE.fullmatch(command) or _INSTALL.match(command), (
            f"ci.yml runs {command!r} outside scripts/preflight.ps1"
        )


def test_the_preflight_skill_runs_the_preflight_script() -> None:
    """The skill and the script are one gate, and the script is the half a person runs."""
    written = (_SKILLS / "preflight" / "SKILL.md").read_text(encoding="utf-8")

    assert "scripts/preflight.ps1" in written


# -- line endings --------------------------------------------------------------

_GITATTRIBUTES = _ROOT / ".gitattributes"


def gitattributes() -> list[str]:
    return [line.strip() for line in _GITATTRIBUTES.read_text(encoding="utf-8").splitlines()]


def test_every_text_file_is_checked_out_with_lf() -> None:
    """Git for Windows checks text out with CRLF unless told otherwise, and Prettier then
    reads every file in ui/src as misformatted -- on the platform this project is
    developed on and on none of the runners, so nothing but a new joiner noticed."""
    assert "* text=auto eol=lf" in gitattributes()


def opens_with_a_nul(path: Path) -> bool:
    """Whether a NUL byte is in the file's first 8 KiB, read without the rest: ``demo/``
    alone holds twenty megabytes of recordings."""
    with path.open("rb") as handle:
        return b"\0" in handle.read(8192)


def test_every_binary_file_in_the_tree_is_marked_binary() -> None:
    """``text=auto`` guesses, and a guess that reads an image as text rewrites its bytes on
    the way out. Found by looking for a NUL byte, which no text file here holds --
    outside the interpreter's own cache, which is ignored rather than checked out."""
    found = {
        path.suffix
        for directory in ("docs", "demo", "ui/public", "ui/src")
        for path in (_ROOT / directory).rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and opens_with_a_nul(path)
    }

    assert found, "no binary file in the tree; this rule has outlived itself"
    for suffix in found:
        assert f"*{suffix} binary" in gitattributes(), f"*{suffix} is left to a guess"


# -- the nightly integration run -----------------------------------------------

#: The five minutes `.github/workflows/integration.yml` gives itself, which
#: docs/testing.md, the README and CLAUDE.md all quote.
_NIGHTLY_BUDGET_MINUTES = 5

#: Where the live tests live.
_LIVE_TESTS = Path(integration.__file__).resolve().parent


def integration_workflow() -> str:
    return _INTEGRATION.read_text(encoding="utf-8")


def test_a_normal_run_cannot_collect_the_tests_that_need_ollama() -> None:
    """The whole reason ``integration/`` is a directory and not a marker."""
    testpaths = ini_values(_PYTEST_INI, "pytest", "testpaths")

    assert testpaths, "pytest.ini names no testpaths, so a bare run collects everything"
    for path in testpaths:
        assert not _LIVE_TESTS.is_relative_to(_ROOT / path), path


def test_only_the_gate_asks_for_workers() -> None:
    """`-n 3 --cov` is written on the gate's command line (ADR-0076) and not in
    `pytest.ini`, which every run reads: the live tests share one run of a real model
    per session, which three workers would make three, and a single test or a mutant
    would pay for three workers starting up to run one."""
    addopts = ini_values(_PYTEST_INI, "pytest", "addopts")
    asked = [option for option in addopts if re.match(r"-n|--numprocesses|--dist|--cov", option)]

    assert not asked, f"pytest.ini asks every run for {asked}; the gate's command line may"


def test_the_nightly_run_runs_the_tests_a_normal_run_leaves_out() -> None:
    """...which is the other half of it: outside ``testpaths``, they are collected
    only by being named, so a workflow that ran a bare ``pytest`` would go green
    having run the unit suite a second time and the live tests never."""
    named = _LIVE_TESTS.relative_to(_ROOT).as_posix()

    assert re.search(rf"^\s+run: python -m pytest {named}$", integration_workflow(), re.M)


def test_the_nightly_run_pulls_the_model_the_live_tests_ask_for() -> None:
    """Two names for one model, in a workflow and in a package that never import each
    other."""
    assert re.search(
        rf"^\s+run: ollama pull {re.escape(TINY_MODEL)}$", integration_workflow(), re.M
    )


def test_the_nightly_run_refuses_to_pass_by_skipping() -> None:
    """A live test whose model is absent skips, which is right on a developer's machine
    and worthless on a schedule: an Ollama that failed to install would give a green
    nightly job that checked nothing at all."""
    assert re.search(rf'^\s+{REQUIRE_ENV_VAR}: "1"$', integration_workflow(), re.M)


def test_the_nightly_run_keeps_its_scorecard_pass_or_fail() -> None:
    """The one scheduled score of a real model is the evidence a change to a prompt is
    argued from (ADR-0036), and it used to be printed only by a floor it missed and kept
    nowhere at all (ADR-0072). The file the live tests write is the file uploaded, and
    a green night uploads it as a red one does."""
    named = re.search(rf"^\s+{SCORECARD_ENV_VAR}: (\S+)$", integration_workflow(), re.M)
    assert named, "the nightly names no file for its scorecard"
    steps = re.split(r"^\s+- name: ", integration_workflow(), flags=re.M)
    uploads = [step for step in steps if "uses: actions/upload-artifact@" in step]

    path = re.compile(rf"^\s+path: {re.escape(named.group(1))}$", re.M)
    kept = [step for step in uploads if path.search(step)]
    assert kept, f"nothing uploads {named.group(1)}"
    assert all(re.search(r"^\s+if: always\(\)$", step, re.M) for step in kept)


def test_the_nightly_run_is_nightly_and_capped() -> None:
    """Every day, off the hour, and bounded."""
    minute, _hour, day_of_month, month, day_of_week = cron(_INTEGRATION)

    assert (day_of_week, day_of_month, month) == ("*", "*", "*")
    assert minute != "0", "the top of the hour is where scheduled runs queue"
    assert re.search(
        rf"^\s+timeout-minutes: {_NIGHTLY_BUDGET_MINUTES}$", integration_workflow(), re.M
    )


def test_a_stopped_model_fails_a_live_test_before_it_fails_the_job() -> None:
    """The live tests' own cap, held against the two numbers it sits between."""
    unit_cap = int(ini_values(_PYTEST_INI, "pytest", "timeout")[0])

    assert unit_cap < LIVE_TIMEOUT_SECONDS < _NIGHTLY_BUDGET_MINUTES * 60


def test_the_nightly_run_is_never_a_gate_on_a_pull_request() -> None:
    """Like the mutation run and for the same reason: it takes minutes where the suite
    takes seconds, and it depends on a third party's install script and a model tag
    that can be re-pulled under it."""
    for workflow in (_INTEGRATION, _MUTATION, _MUTATION_UI):
        assert "pull_request" not in workflow.read_text(encoding="utf-8"), workflow.name


# -- the browser tests ---------------------------------------------------------

_BROWSER_TESTS = Path(browser.__file__).resolve().parent


def test_a_normal_run_cannot_collect_the_tests_that_open_a_browser() -> None:
    """`tests/` starts no browser, and a bare ``pytest`` stays the seconds it is
    (ADR-0087): the browser tests are a directory beside it, as the live tests are."""
    testpaths = ini_values(_PYTEST_INI, "pytest", "testpaths")

    assert testpaths, "pytest.ini names no testpaths, so a bare run collects everything"
    for path in testpaths:
        assert not _BROWSER_TESTS.is_relative_to(_ROOT / path), path


def browser_job() -> str:
    jobs = workflow_jobs(_CI)
    assert "browser" in jobs, "ci.yml has no browser job; this section has outlived it"
    return jobs["browser"]


def test_ci_runs_the_browser_tests_a_normal_run_leaves_out() -> None:
    """Collected only by being named, so a gate running a bare ``pytest`` for its browser
    job would be the unit suite again and the page never opened."""
    named = _BROWSER_TESTS.relative_to(_ROOT).as_posix()

    assert _GATE.findall(browser_job()) == ["browser"]
    assert f"python -m pytest {named}" in preflight_steps()


def test_the_browser_job_refuses_to_pass_by_skipping() -> None:
    """A browser test with no Chromium skips, which is right on a developer's machine
    and worthless in CI: a failed install would be a green job that opened nothing."""
    assert re.search(rf'^\s+{browser.REQUIRE_ENV_VAR}: "1"$', browser_job(), re.M)


def test_the_browser_job_installs_the_browser_a_person_is_told_to() -> None:
    """The commands `screenshots.INSTALL` names, word for word: ``--with-deps`` cost the
    job 22 seconds of fonts on Linux and 140 of Media Foundation on Windows, none of which
    the headless shell needs, and a runner missing a library it does need fails the job
    rather than skipping it (ADR-0105)."""
    ran = commands_run_by(browser_job())

    for command in screenshots_module.INSTALL.split(" && "):
        assert command in ran, f"the browser job never runs: {command}"
    assert not [command for command in ran if "--with-deps" in command]


def test_the_browser_job_opens_the_build_the_ui_job_tested() -> None:
    """Not a build of its own: the one whose specs, lint and type check just passed,
    put where the server serves it from."""
    kept = re.search(
        r"uses: actions/upload-artifact@\S+\n\s+with:\n\s+name: (.+)\n\s+path: (\S+)$",
        workflow_jobs(_CI)["ui"],
        re.M,
    )
    opened = re.search(
        r"uses: actions/download-artifact@\S+\n\s+with:\n\s+name: (.+)\n\s+path: (\S+)$",
        browser_job(),
        re.M,
    )
    assert kept, "the ui job keeps no build"
    assert opened, "the browser job fetches no build"
    assert re.search(r"^    needs: ui$", browser_job(), re.M), "it may start before the build"
    served = DEFAULT_UI_DIR.relative_to(_ROOT).as_posix()
    assert kept.groups() == opened.groups() == (kept.group(1), served)


# -- the release ---------------------------------------------------------------

_RELEASE = _ROOT / ".github" / "workflows" / "release.yml"


def release_workflow() -> str:
    return _RELEASE.read_text(encoding="utf-8")


def test_the_release_archive_carries_the_built_ui_where_the_server_looks() -> None:
    """The `Dockerfile`'s agreement again, in a third place and with a slower failure: an
    archive whose UI landed anywhere else unpacks perfectly, installs perfectly, and
    serves the 503 that says to build a UI its downloader has no Node to build."""
    match = re.search(r"^\s+UI_DIST: (\S+)$", release_workflow(), re.M)
    assert match, "the release workflow names no destination for the UI build"

    assert match.group(1) == DEFAULT_UI_DIR.relative_to(_ROOT).as_posix()


def test_the_release_packages_the_tag_it_uploads_to() -> None:
    """Both jobs check out ``$TAG`` -- the release's own tag, or the one a manual re-run
    names -- and not the branch the workflow file happens to sit on."""
    source = release_workflow()
    checkouts = len(re.findall(r"^\s+- uses: actions/checkout@", source, re.M))

    assert checkouts, "the release workflow checks nothing out"
    assert source.count("ref: ${{ env.TAG }}") == checkouts


def workflow_jobs(workflow: Path) -> dict[str, str]:
    """Each job of one workflow by its id, as the text between it and the next."""
    source = workflow.read_text(encoding="utf-8")
    _, found, jobs = source.partition("\njobs:\n")
    assert found, f"{workflow.name} has no jobs"
    parts = re.split(r"^  ([\w-]+):\n", jobs, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


#: What attesting provenance needs: a token naming the run, and the right to file
#: what it signs. Nothing else in this repository needs either.
_ATTESTING = ("id-token: write", "attestations: write")


def test_only_a_job_that_attests_can_mint_a_token_naming_the_run() -> None:
    """`id-token: write` lets a job prove to anyone that it is this workflow at this
    commit, which is exactly what an attestation is for and exactly what nothing
    else should be able to borrow (ADR-0069)."""
    attesting = 0
    for workflow in workflows():
        for job, body in workflow_jobs(workflow).items():
            attests = "uses: actions/attest-build-provenance@" in body
            attesting += attests
            for grant in _ATTESTING:
                assert (grant in body) == attests, f"{workflow.name}: {job} and {grant!r}"

    assert attesting, "nothing attests; this test has outlived its rule"


#: How an image leaves for the registry: pushed after a build, or by the build itself.
_PUSH = re.compile(r"docker push|docker buildx build --push")


def test_everything_a_release_publishes_is_attested() -> None:
    """The archive and the image are what leaves the repository; a job that uploads
    or pushes one without attesting it publishes something nobody can trace to the
    run that made it."""
    for job, body in workflow_jobs(_RELEASE).items():
        if "gh release upload" in body or _PUSH.search(body):
            assert "uses: actions/attest-build-provenance@" in body, job


def test_the_image_is_scanned_and_listed_before_it_is_pushed() -> None:
    """A scan after the push reports on an image already published, which is a red
    job and a bad image in the registry rather than one or the other."""
    image = workflow_jobs(_RELEASE)["image"]
    pushed = _PUSH.search(image)
    assert pushed, "the image job pushes nothing"
    push = pushed.start()

    for step in ("uses: anchore/scan-action@", "uses: anchore/sbom-action@"):
        assert step in image, f"the image job has no {step}"
        assert image.index(step) < push, f"{step} comes after the push"


def test_the_scan_fails_a_release_only_on_what_it_could_fix() -> None:
    """A rebuild on the moving base tag is a release's one remedy, so a finding with
    no fix would fail every release until Debian ships one -- a gate that is always
    red is a gate nobody reads. The Python packages are pip-audit's (ADR-0062)."""
    image = workflow_jobs(_RELEASE)["image"]

    assert "severity-cutoff: high" in image
    assert 'only-fixed: "true"' in image
    match = re.search(r"config: (\S+)", image)
    assert match, "the scan reads no config"
    assert "type: python" in (_ROOT / match.group(1)).read_text(encoding="utf-8")


def test_nothing_is_published_from_a_commit_ci_has_not_passed() -> None:
    """Neither packaging job runs the suites, and a tag can name any commit; `tested`
    is what asks CI about it, so a job that publishes without needing it is the gap
    ADR-0082 closed, one job over."""
    jobs = workflow_jobs(_RELEASE)
    gate = jobs.get("tested")
    assert gate, "the release asks nothing of CI"
    assert "actions/workflows/ci.yml/runs?head_sha=" in gate
    assert "status=success" in gate

    publishing = [
        job for job, body in jobs.items() if "gh release upload" in body or "docker push" in body
    ]
    assert publishing, "the release publishes nothing; this test has outlived its rule"
    for job in publishing:
        assert re.search(r"^    needs: tested$", jobs[job], re.M), job


def test_both_packages_carry_the_license() -> None:
    """Code published with no license is code nobody may use (ADR-0082): the archive
    copies `LICENSE` beside the package, and the image copies it in and declares it."""
    assert (_ROOT / "LICENSE").is_file()

    archive = workflow_jobs(_RELEASE)["archive"]
    assert re.search(r'^\s+cp [^\n]*\bLICENSE\b[^\n]*"dist/\$name/"$', archive, re.M)
    assert "LICENSE" in context_copies()
    assert excluded_from_the_build_context("LICENSE") is None
    assert 'LABEL org.opencontainers.image.licenses="MIT"' in dockerfile()


# -- the suites themselves -----------------------------------------------------

#: Both suites, as directories: everything under them is a module pytest imports
#: whole, which is what the rule below is about.
_UNIT_TESTS = _ROOT / "tests"


def shadowed_names(source: Path) -> list[str]:
    """Every top-level name ``source`` binds twice, the second hiding the first."""
    tree = ast.parse(source.read_text(encoding="utf-8"))
    defined: list[str] = [
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    return sorted({name for name in defined if defined.count(name) > 1})


def test_no_test_is_hidden_by_another_of_the_same_name() -> None:
    """A test module is imported like any other, so a second ``def`` of a name replaces
    the first and pytest collects only what is left."""
    for suite in (_UNIT_TESTS, _LIVE_TESTS):
        for module in sorted(suite.rglob("*.py")):
            shadowed = shadowed_names(module)
            assert not shadowed, f"{module.relative_to(_ROOT)} defines {shadowed} twice"


#: The one test module allowed to sleep, and the reason the rule below is not
#: "nobody sleeps": three server tests need a run to still be going while a
#: second request arrives, which is a wall clock and nothing else.
_MAY_SLEEP = "test_server.py"


def suite_modules() -> list[Path]:
    """Every module of the Python suites, found rather than listed."""
    found = sorted(
        module
        for suite in (_UNIT_TESTS, _LIVE_TESTS, _BROWSER_TESTS)
        for module in suite.rglob("*.py")
    )
    assert found, "no test modules; this section has outlived its rules"
    return found


def attribute_calls(tree: ast.AST, receiver: str, methods: set[str]) -> list[ast.Call]:
    """Every ``receiver.method(...)`` in one parsed module."""
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in methods
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == receiver
    ]


def test_no_test_is_switched_off_where_nobody_will_look() -> None:
    """A skip that asks no question is a test nobody is running and nobody is told about."""
    for module in suite_modules():
        tree = ast.parse(module.read_text(encoding="utf-8"))
        off = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and node.attr in {"skip", "xfail"}
            and isinstance(node.value, ast.Attribute)
            and node.value.attr == "mark"
        ]
        assert not off, (
            f"{module.relative_to(_ROOT)}:{off[0]} switches a test off outright; "
            "skipif names what is missing instead"
        )


def test_nothing_in_the_suite_sleeps_but_the_one_that_has_to() -> None:
    """The suite takes about eight seconds and every second of that is somebody's wait."""
    for module in suite_modules():
        tree = ast.parse(module.read_text(encoding="utf-8"))
        slept = [call.lineno for call in attribute_calls(tree, "time", {"sleep"})]
        assert not slept or module.name == _MAY_SLEEP, (
            f"{module.relative_to(_ROOT)}:{slept[0]} sleeps; only {_MAY_SLEEP} may"
        )


def names_the_environment(node: ast.AST) -> bool:
    """Whether ``node`` is ``os.environ`` under either of its two spellings."""
    return (isinstance(node, ast.Attribute) and node.attr == "environ") or (
        isinstance(node, ast.Name) and node.id == "environ"
    )


def environment_writes(tree: ast.AST) -> list[int]:
    """Every line of one module that changes the process environment itself."""
    changed = {"pop", "update", "clear", "setdefault"}
    lines: list[int] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and (
                (node.func.attr in changed and names_the_environment(node.func.value))
                or node.func.attr in {"putenv", "unsetenv"}
            )
        ):
            lines.append(node.lineno)
        targets = (
            node.targets
            if isinstance(node, (ast.Assign, ast.Delete))
            else [node.target]
            if isinstance(node, ast.AugAssign)
            else []
        )
        lines += [
            node.lineno
            for target in targets
            if isinstance(target, ast.Subscript) and names_the_environment(target.value)
        ]
    return sorted(lines)


def test_a_test_changes_the_environment_through_the_fixture_that_undoes_it() -> None:
    """``os.environ`` is one dictionary for the whole process, so a test that writes it
    directly writes it for every test after it."""
    for module in suite_modules():
        tree = ast.parse(module.read_text(encoding="utf-8"))
        written = environment_writes(tree)
        assert not written, (
            f"{module.relative_to(_ROOT)}:{written[0]} writes the environment itself; "
            "monkeypatch is what puts it back"
        )


#: The two trees the suite imports from that no floor measures, each with the reason,
#: and read from both sides below so neither the exemption nor the tree it names can
#: outlive the other.
_UNMEASURED = {
    "tests": "is the suite doing the measuring",
    "integration": "is the other suite: outside `testpaths`, so a bare `pytest` never "
                   "reaches it, and run nightly against a real model",
    "browser": "is the third suite: outside `testpaths` too, and run by ci.yml's browser "
               "job against the build the ui job tested (ADR-0087)",
}


def trees_the_suite_imports() -> set[str]:
    """Every directory at the top of the tree that a file in `tests/` imports from.

    Read off the source rather than off ``sys.modules``, so the answer is the same
    whether the whole suite ran or this one test did.
    """
    names: set[str] = set()
    for path in sorted((_ROOT / "tests").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                names.add(node.module.split(".")[0])
    return {name for name in names if (_ROOT / name).is_dir()}


def test_the_floor_measures_every_tree_the_suite_tests() -> None:
    """`benchmark/` is the answer key the live suite is scored against (ADR-0036) and
    `scripts/mutation_report.py` decides whether the Saturday run passes: both are
    tested for the reason anything that decides an answer is tested here, and a floor
    over the package alone left a test deleted from either of them a green run
    (ADR-0064). So the rule is every tree and not those two: a third one imported
    tomorrow is a failing test rather than somebody's memory."""
    measured = ini_values(_COVERAGERC, "run", "source") + ini_values(
        _COVERAGERC, "run", "source_dirs"
    )
    trees = trees_the_suite_imports()

    assert trees, "the suite imports from no tree at all; this rule has outlived it"
    for tree in sorted(trees - set(_UNMEASURED)):
        assert tree in measured, f"the suite tests {tree}/ and no floor measures it"
    for tree, reason in _UNMEASURED.items():
        assert tree in trees, f"nothing imports {tree}/, which {reason}"
        assert tree not in measured, f"{tree}/ is measured now; the reason it is not has gone stale"


def test_the_floor_measures_the_package_through_the_setting_three_tools_read() -> None:
    """The two trees above are measured through `source_dirs` and not `source`, which is
    what keeps the three rules below able to read one setting and mean the package:
    a tree added to `source` is a tree pylint, mypy and mutmut are then held to as
    well, and mutating the answer key is a different question from mutating the code
    it scores (ADR-0064)."""
    assert ini_values(_COVERAGERC, "run", "source") == ["buy_agent"]


# -- the Saturday mutation run -------------------------------------------------

# mutmut copies these two into the tree it tests without being asked, as it does
# the package it is mutating; everything else the suite reaches for has to be
# named in ``also_copy``.
_COPIED_ANYWAY = ("tests", "setup.cfg")


def test_the_mutation_run_mutates_the_package_coverage_names() -> None:
    """Coverage says which lines ran; mutation testing says whether anything would have
    noticed had they run differently. It follows `source` and deliberately not the
    trees measured beside it: mutating `benchmark/` would mutate the answer key rather
    than the code being scored, which is the other question entirely (ADR-0064)."""
    mutated = ini_values(_MUTMUT, "mutmut", "source_paths")

    assert mutated == ini_values(_COVERAGERC, "run", "source")
    assert not set(mutated) & set(ini_values(_COVERAGERC, "run", "source_dirs"))


def test_the_mutation_run_is_scheduled_for_saturdays() -> None:
    """Weekly and off the hour, as docs/testing.md and CLAUDE.md both say: cron counts
    days from Sunday, so Saturday is 6, and a run that quietly moved to another
    day would leave the two of them describing a schedule that is not this one."""
    minute, _hour, day_of_month, month, day_of_week = cron(_MUTATION)

    assert (day_of_week, day_of_month, month) == ("6", "*", "*")
    assert minute != "0", "the top of the hour is where scheduled runs queue"


# -- the Saturday mutation run, the front end's half ---------------------------

#: What Stryker is configured by, and what the instrumented sources compile under.
_STRYKER = _ROOT / "ui" / "stryker.config.mjs"
_MUTATION_TSCONFIG = _ROOT / "ui" / "tsconfig.mutation.json"

#: Where the two runs' results are read from, per workflow: `scripts/mutation_report.py
#: <results>`, wherever a workflow runs one.
_REPORTED = re.compile(r"scripts/mutation_report\.py (\S+)")


def stryker_setting(name: str, opening: str, closing: str) -> str:
    """One setting out of the Stryker config, which is JavaScript and carries the
    prose that JSON has no room for -- so it is read the way the ignore files and
    the workflows are, off the source rather than through a parser."""
    written = _STRYKER.read_text(encoding="utf-8")
    match = re.search(rf"^  {name}: \{opening}(.*?)\{closing}", written, re.S | re.M)
    assert match, f"the Stryker config sets no {name}"
    return match.group(1)


def stryker_globs() -> tuple[list[str], list[str]]:
    """What a run mutates and what it leaves out, as the two halves of ``mutate``."""
    globs = re.findall(r"'([^']+)'", stryker_setting("mutate", "[", "]"))
    assert globs, "the Stryker config mutates nothing"
    return (
        [glob for glob in globs if not glob.startswith("!")],
        [glob.removeprefix("!") for glob in globs if glob.startswith("!")],
    )


def mutated_by_stryker(spelled: str) -> bool:
    """Whether one path, written as the config writes one, is a file a run mutates."""
    included, excluded = stryker_globs()
    segments = spelled.split("/")
    return any(_matches(glob.split("/"), segments) for glob in included) and not any(
        _matches(glob.split("/"), segments) for glob in excluded
    )


def test_the_front_end_has_its_own_mutation_run_and_its_own_slot() -> None:
    """ADR-0016's rule for the other half, on the day CLAUDE.md and docs/testing.md
    both name: cron counts days from Sunday, so Saturday is 6, and off the hour
    where runs queued at :00 can start an hour late."""
    minute, _hour, day_of_month, month, day_of_week = cron(_MUTATION_UI)

    assert (day_of_week, day_of_month, month) == ("6", "*", "*")
    assert minute != "0", "the top of the hour is where scheduled runs queue"


def test_no_two_scheduled_runs_are_waiting_on_the_same_runners() -> None:
    """Five schedules now, and the reason each is off the hour is the reason no two
    of them are at the same time: a run of the front end's is three runners' worth of
    `ng test` for an hour and a half, and a job queueing behind it reports that much
    late (ADR-0061, ADR-0085)."""
    scheduled = {
        workflow.name: cron(workflow)[1::-1]
        for workflow in workflows()
        if "- cron:" in workflow.read_text(encoding="utf-8")
    }

    assert len(set(scheduled.values())) == len(scheduled), scheduled


def test_every_source_the_front_end_ships_is_mutated_or_named() -> None:
    """A run narrowed to the component somebody was working on is a score about that
    component reported as the front end's, so what is left out is left out by name:
    the payloads written down as types, the ones the specs are written against, and
    what `main.ts` boots the app with."""
    _included, excluded = stryker_globs()

    for path in sorted((_ROOT / "ui" / "src" / "app").rglob("*.ts")):
        spelled = path.relative_to(_ROOT / "ui").as_posix()

        assert mutated_by_stryker(spelled) or any(
            _matches(glob.split("/"), spelled.split("/")) for glob in excluded
        ), f"{spelled} is neither mutated nor named in ui/stryker.config.mjs"


def test_every_file_the_mutation_run_leaves_out_is_one_that_is_there() -> None:
    """The other side of that: an exclusion naming a file since renamed quietly puts
    that file back into the run, and a weekly job is the worst place to find out."""
    _included, excluded = stryker_globs()
    named = [glob for glob in excluded if "*" not in glob]

    assert named, "nothing is left out by name; this rule has outlived itself"
    for glob in named:
        assert (_ROOT / "ui" / glob).is_file(), f"{glob} is left out of the run and is not there"


#: One shard of the front end's run and the files it names, as ``SHARDS`` writes it:
#: ``  'search-form': ['src/app/search-form/search-form.ts'],``.
_SHARD = re.compile(r"^  '?([\w-]+)'?: \[([^\]]*)\],$", re.M)


def stryker_shards() -> dict[str, list[str]]:
    """The shards the config splits the run into and the files each names, ending with
    the one that takes every other file and names none (ADR-0085)."""
    written = _STRYKER.read_text(encoding="utf-8")
    named = re.search(r"^const SHARDS = \{\n(.*?)^\};$", written, re.S | re.M)
    rest = re.search(r"^const REST = '([\w-]+)';$", written, re.M)
    assert named and rest, "the Stryker config does not split the run into shards"

    shards = {
        shard: re.findall(r"'([^']+)'", files) for shard, files in _SHARD.findall(named.group(1))
    }
    assert shards, "the Stryker config names no shard but the rest"
    return {**shards, rest.group(1): []}


def reported_results(workflow: Path) -> list[str]:
    """Every results file a workflow hands the report script, a continued line and all."""
    joined = workflow.read_text(encoding="utf-8").replace("\\\n", " ")
    match = re.search(r"scripts/mutation_report\.py ([^|\n]+)", joined)
    assert match, f"{workflow.name} publishes no report"
    return match.group(1).split()


def test_each_shard_of_the_front_end_s_run_is_a_job_and_a_results_file() -> None:
    """A run split into shards, a runner each, is only the front end's run while every
    shard has its job and the report reads every shard's results back (ADR-0085): one
    with no job leaves its files unmutated, and one the report never opens is a score
    nobody hears about -- either way the floor is held over less than it says."""
    shards = list(stryker_shards())
    workflow = _MUTATION_UI.read_text(encoding="utf-8")
    config = _STRYKER.read_text(encoding="utf-8")
    matrix = re.search(r"^\s+shard: \[([^\]]*)\]$", workflow, re.M)
    named = re.search(r"jsonReporter: \{ fileName: `([^`]+)` \}", config)
    assert matrix, f"{_MUTATION_UI.name} runs no job per shard"
    assert named and "${name}" in named.group(1), "a shard's results are not named after it"

    jobs = [shard.strip() for shard in matrix.group(1).split(",")]
    assert jobs == shards, f"{_MUTATION_UI.name} runs {jobs}, and the config splits into {shards}"
    results = [f"ui/{named.group(1).replace('${name}', shard)}" for shard in shards]
    assert reported_results(_MUTATION_UI) == results, f"the report does not read {results}"


def test_every_file_a_shard_names_is_one_the_whole_run_mutates_once() -> None:
    """A shard narrows the run and never widens it: each file it names is there, is one
    the whole run mutates, and is named by no other shard. The last shard takes every
    file the others do not, so none is left out -- and the report refuses a file two
    shards both reported rather than count it twice."""
    named = [path for files in stryker_shards().values() for path in files]

    assert len(named) == len(set(named)), "a file is named by two shards"
    for path in named:
        assert (_ROOT / "ui" / path).is_file(), f"{path} is named by a shard and is not there"
        assert mutated_by_stryker(path), f"{path} is named by a shard and not mutated by the run"


def test_the_mutation_run_compiles_the_front_end_with_the_checks_the_build_uses() -> None:
    """`npm run build` is what holds the shipped code to `strict` and
    `noUncheckedIndexedAccess`, and the run's own tsconfig relaxes the *templates*
    alone -- Stryker's instrumentation widens the types a template reads, and the
    mutated TypeScript is let off by the `@ts-nocheck` it carries. A
    `compilerOptions` block here would be the one place those two settings could be
    turned off without the test above noticing, on the half of the project that is
    mutated once a week and compiled on every push."""
    written = _MUTATION_TSCONFIG.read_text(encoding="utf-8")

    assert '"extends": "./tsconfig.spec.json"' in written, "the run compiles the specs"
    assert '"compilerOptions"' not in written, (
        "ui/tsconfig.mutation.json sets compilerOptions, so a mutation run can check "
        "less of the front end than the build does"
    )


#: A list a template iterates by calling it, and a `computed` a component declares,
#: with the `<` of a type argument when it is given one.
_ITERATED = re.compile(r"@for \(\w+ of (\w+)\(\);")
_COMPUTED = re.compile(r"readonly (\w+) = computed(<?)")


def test_every_list_a_template_iterates_declares_its_type() -> None:
    """The relaxed templates above are not relaxed everywhere: a `@for`'s `track` is
    checked all the same. A `computed` whose type is inferred is inferred off the
    instrumented body, where Stryker has swapped a `map` callback for `() => undefined`,
    so `track option.name` read a list of `... | undefined` and the Saturday run died
    compiling before its first test. A declared type is read off the declaration, which
    `@ts-nocheck` leaves alone -- and this is checked on every push, where the run
    itself is weekly."""
    iterated = 0
    for template in sorted((_ROOT / "ui" / "src" / "app").rglob("*.html")):
        component = template.with_suffix(".ts").read_text(encoding="utf-8")
        declared = dict(_COMPUTED.findall(component))
        for name in _ITERATED.findall(template.read_text(encoding="utf-8")):
            if name in declared:
                iterated += 1
                assert declared[name], (
                    f"{template.name} iterates {name}(), a computed with no declared type"
                )

    assert iterated, "no template iterates a computed; this test has outlived its rule"


@pytest.mark.parametrize(
    ("workflow", "tool"),
    [(_MUTATION, MUTMUT), (_MUTATION_UI, STRYKER)],
    ids=lambda value: getattr(value, "name", str(value)),
)
def test_each_mutation_run_is_reported_by_the_script_that_reads_it(
    workflow: Path, tool: Tool
) -> None:
    """One report and two readers, which is only one report while each workflow hands
    the script the file its own tester wrote: the reader, and with it the floor, is
    picked off what the results file is called."""
    reported = _REPORTED.findall(workflow.read_text(encoding="utf-8"))

    assert reported, f"{workflow.name} publishes no report"
    for results in reported:
        assert tool_for(Path(results)) is tool, f"{workflow.name} hands {results} to {tool.name}"


def test_nothing_but_the_report_fails_a_front_end_mutation_run() -> None:
    """Stryker holds a floor of its own, which would be a second one: a run can then
    fail with no report published, which is the half ADR-0016 says is the deliverable."""
    assert "break: null" in stryker_setting("thresholds", "{", "}")


#: The one test module that reloads a module of the package under test.
_RELOADS = _ROOT / "tests" / "test_providers.py"


def names_imported_from(source: Path, module: str) -> list[str]:
    """Every name ``source`` binds at import time out of ``module``."""
    tree = ast.parse(source.read_text(encoding="utf-8"))
    return [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == module
        for alias in node.names
    ]


def test_the_module_that_reloads_providers_binds_nothing_a_reload_replaces() -> None:
    """The suite must not care what order it runs in, and this is the one place it could."""
    imported = names_imported_from(_RELOADS, "buy_agent.providers")

    assert "importlib.reload(providers_module)" in _RELOADS.read_text(encoding="utf-8"), (
        "the module no longer reloads providers; this rule has moved"
    )
    for name in imported:
        attribute = getattr(providers_module, name)
        assert inspect.isfunction(attribute), (
            f"{name} is imported by name into the module that reloads providers, and a"
            " reload replaces it -- read it off the module instead"
        )


def test_no_test_binds_a_failure_a_reload_replaces() -> None:
    """A failure is caught by identity: one bound before the reload is raised past the
    ``except`` of a row built after it, which only an order other than the file's shows."""
    for source in sorted((_ROOT / "tests").glob("*.py")):
        for name in names_imported_from(source, "buy_agent.providers"):
            attribute = getattr(providers_module, name)
            assert not (isinstance(attribute, type) and issubclass(attribute, BaseException)), (
                f"{source.name} imports {name} by name, and a reload of providers replaces"
                " it -- read it off the module, or off the module under test, instead"
            )


def files_read() -> list[Path]:
    """The paths these tests open, off the ``_NAME`` constants declared above."""
    return [
        value
        for name, value in globals().items()
        if name.startswith("_")
        and isinstance(value, Path)
        and value != _ROOT
        and value.is_relative_to(_ROOT)
    ]


def files_imported() -> list[Path]:
    """Every module the suite has imported from a file in this repository."""
    mutated = [_ROOT / name for name in ini_values(_MUTMUT, "mutmut", "source_paths")]
    files = (getattr(module, "__file__", None) for module in list(sys.modules.values()))
    return [
        path
        for path in map(Path, filter(None, files))
        if path.is_relative_to(_ROOT)
        and "site-packages" not in path.parts
        and not any(path.is_relative_to(package) for package in mutated)
    ]


def files_named_at_the_root() -> list[Path]:
    """Every file at the top of the repository whose name these tests say out loud."""
    at_the_root = {path.name: path for path in _ROOT.iterdir() if path.is_file()}
    return [
        at_the_root[node.value]
        for path in sorted((_ROOT / "tests").glob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant) and node.value in at_the_root
    ]


def files_the_skills_name() -> list[Path]:
    """Every path a skill in `.claude/skills` points at, as this suite resolves it."""
    return [
        _ROOT / token
        for skill in skills()
        for token in paths_a_skill_names(skill)
        if "/" in token
    ]


def dependency_lists_reached() -> list[Path]:
    """Every requirements file at the top of the tree. The suite opens some of them by a
    name no test writes down -- the one a workflow, the session hook or another list's
    ``-r`` line gave it -- which none of the four above can see, and which is how the
    audit's own list went uncopied and the Saturday run died at its baseline. It is
    every list and not a guess at which: `test_every_dependency_list_is_audited_or_named`
    holds each one to being resolved by the audit, which opens it, or exempt by a name
    written here."""
    return [_ROOT / name for name in dependency_lists()]


def test_a_mutation_run_copies_everything_the_tests_reach_for() -> None:
    """A mutation run tests a copy of the tree under mutants/, and this suite both reads
    files rather than importing them and imports from outside the package being
    mutated."""
    also_copy = (
        ini_values(_MUTMUT, "mutmut", "also_copy")
        + list(_COPIED_ANYWAY)
        # The package being mutated is the one thing a run cannot be missing.
        + ini_values(_MUTMUT, "mutmut", "source_paths")
    )
    copied = [_ROOT / name for name in also_copy]
    needed = (
        files_read()
        + files_imported()
        + files_named_at_the_root()
        + files_the_skills_name()
        + dependency_lists_reached()
    )

    assert needed, "the suite reads and imports nothing; this test has outlived its rule"
    for path in needed:
        assert any(path.is_relative_to(destination) for destination in copied), path


#: What mutmut's trampoline does not carry over. A function of the copied package is a
#: wrapper holding every mutant of itself, so the defaults written under its ``def`` are
#: nowhere on the object the suite imports.
_NOT_ON_A_TRAMPOLINE = {"__defaults__", "__kwdefaults__"}


def test_no_test_reads_a_declaration_off_a_function_object() -> None:
    """The suite runs against that copy once a week and against the real package every
    other day, so a default read off the function object passes every pull request and
    kills the Saturday run at its baseline, before a single mutant has been tried. What
    a function was declared with is asked of a run that was told nothing instead."""
    for module in suite_modules():
        tree = ast.parse(module.read_text(encoding="utf-8"))
        read = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr in _NOT_ON_A_TRAMPOLINE
        ]
        assert not read, (
            f"{module.relative_to(_ROOT)}:{read[0]} reads a declaration off a function "
            "object, which mutmut's trampoline does not carry; ask a run instead"
        )


# -- the recorded demo ---------------------------------------------------------

#: The demo's server, which swaps stand-ins of its own in for the package's and which
#: nothing imports (CLAUDE.md): read, it is the only way the suite sees it at all.
_DEMO_SERVER = _ROOT / "demo" / "server.py"


def function_named(tree: ast.Module, name: str) -> ast.FunctionDef:
    """The one function called ``name`` in ``tree``, however deep it is defined."""
    found = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == name
    ]
    assert len(found) == 1, f"{len(found)} functions called {name}; this rule has moved"
    return found[0]


def test_the_demos_model_list_takes_everything_the_server_hands_the_real_one() -> None:
    """``demo/server.py`` puts a list of its own where ``server.installed_models`` was,
    and the day the server began passing it ``unaskable`` nothing failed but the demo:
    every listing a ``TypeError`` and a 500, and the header reading "Ollama
    unreachable" over every run it was there to record."""
    demo = ast.parse(_DEMO_SERVER.read_text(encoding="utf-8"))
    replacing = [
        node.value.id
        for node in ast.walk(demo)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Name)
        and any(
            isinstance(target, ast.Attribute) and target.attr == "installed_models"
            for target in node.targets
        )
    ]
    assert replacing, "the demo no longer replaces installed_models; this rule has moved"
    stand_in = function_named(demo, replacing[0]).args
    positional = [*stand_in.posonlyargs, *stand_in.args]
    by_name = {arg.arg for arg in (*stand_in.args, *stand_in.kwonlyargs)}

    server = ast.parse((_PACKAGE / "server.py").read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(server)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "installed_models"
    ]
    assert calls, "the server no longer lists models through installed_models"
    for call in calls:
        assert stand_in.vararg or len(call.args) <= len(positional), (
            f"the server passes {len(call.args)} arguments by position, and the demo's "
            f"{replacing[0]} takes {len(positional)}"
        )
        passed = {keyword.arg for keyword in call.keywords if keyword.arg is not None}
        assert stand_in.kwarg or passed <= by_name, (
            f"the demo's {replacing[0]} takes no {sorted(passed - by_name)}, which the "
            "server passes the real listing"
        )


# -- paying --------------------------------------------------------------------


def test_every_rail_is_offered_everywhere_it_can_be_asked_for() -> None:
    """The same three doors onto one registry the providers have, for the same
    reason: a rail missing from one of them is one the other two will happily
    hand to a config that then refuses it."""
    names = set(RAILS)
    cli = {action.dest: action for action in build_parser()._actions}["rail"]

    assert set(RAIL_OPTIONS) == names
    assert set(cli.choices) == names
    assert {option["name"] for option in defaults_payload()["rail_options"]} == names


def test_a_rail_option_is_mirrored_field_for_field_in_typescript() -> None:
    """The form reads these to fill the address field in and to say whether
    anybody is about to be charged, so a key added in Python and forgotten here
    is an undefined deciding that sentence."""
    assert set(ts_interface("RailOption")) == set(rail_options()[0])


_PAYABLE = payable_product()


@needs_ap2
def test_a_receipt_is_mirrored_field_for_field_in_typescript() -> None:
    """The card draws what came of a payment, so a field added in Python and
    forgotten here is an undefined on a receipt."""
    receipt = pay_now(
        {
            "products": [_PAYABLE.model_dump()],
            "approved": {"title": _PAYABLE.name, "price": _PAYABLE.price, "currency": "USD"},
        }
    )["receipt"]

    assert set(ts_interface("Receipt")) == set(receipt)


def test_every_key_a_payment_reads_is_one_the_page_sends() -> None:
    """``PayOptions`` is what the browser posts; a key ``pay_now`` reads and the page
    never sends is a refusal for a box that is not there (ADR-0033)."""
    sent = set(ts_interface("PayOptions")) | set(ts_interface("SearchOptions"))

    assert _keys_read_by(pay_now) <= sent


def test_the_payment_failures_the_cli_catches_are_the_ones_the_api_maps() -> None:
    """A payment fails at its own door, not the run's -- so these are their own table
    rather than three more rows in ``_STATUS``."""
    # One name on the CLI side, because every payment failure is a
    # ``PaymentError`` -- ``RailUnreachableError`` is a subclass, which is the
    # whole point of it: the API can answer 502 for the one failure that is
    # nothing to do with the request, and the CLI still catches both.
    assert _payment_handlers() == {"PaymentError"}
    assert all(issubclass(kind, PaymentError) for kind in PAY_STATUS)


def test_every_payment_failure_has_a_status_that_is_not_a_server_error() -> None:
    """A 5xx in the 500 sense means "we crashed"; these are understood failures."""
    assert set(PAY_STATUS.values()) <= {400, 409, 502, 503}


def test_the_payment_statuses_are_ordered_subclass_first() -> None:
    """``pay_now`` takes the first row an exception is an instance of, so a
    parent listed above its subclass would swallow it."""
    kinds = list(PAY_STATUS)
    for index, kind in enumerate(kinds):
        assert not any(issubclass(kind, earlier) for earlier in kinds[:index]), (
            f"{kind.__name__} sits below a parent that would match it first"
        )


def _payment_handlers() -> set[str]:
    """What ``main`` catches around the payment, read off the source."""
    tree = ast.parse((_PACKAGE / "__main__.py").read_text(encoding="utf-8"))
    bought = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "_bought"
    )
    caught: set[str] = set()
    for guard in (node for node in ast.walk(bought) if isinstance(node, ast.Try)):
        for handler in guard.handlers:
            named = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
            caught.update(node.id for node in named if isinstance(node, ast.Name))
    return caught


def test_only_the_mandates_module_imports_the_ap2_sdk() -> None:
    """The seam rule this project applies to a model server and a search backend, applied
    to the protocol: everything above `mandates` deals in carts and receipts."""
    importers = {
        path.name
        for path in _PACKAGE.glob("*.py")
        if re.search(r"^\s*(from ap2|import ap2)", path.read_text(encoding="utf-8"), re.M)
    }

    assert importers == {"mandates.py"}


def test_the_journal_setting_is_offered_at_both_doors() -> None:
    """The rule `.claude/skills/add-option` writes down, checked for the setting the
    run journal adds: a flag, a request key, and a default the form is seeded from
    (ADR-0060)."""
    assert "journal" in {action.dest for action in build_parser()._actions}
    assert "journal" in defaults_payload()
    assert "journal" in ts_interface("SearchOptions")


def test_the_payment_settings_are_offered_at_both_doors() -> None:
    """The rule `.claude/skills/add-option` writes down, checked for the four settings
    paying adds: a flag, a request key, and a default the form is seeded from."""
    flags = {action.dest for action in build_parser()._actions}
    defaults = defaults_payload()

    for field, key in (("pay", "pay"), ("rail", "rail"), ("merchant_url", "merchant_url"),
                       ("spend_limit", "spend_limit")):
        assert field in flags, f"--{field.replace('_', '-')} is missing from the CLI"
        assert key in defaults, f"{key} is missing from the form's defaults"
        assert key in ts_interface("SearchOptions"), f"{key} is missing from SearchOptions"


# -- the skills ----------------------------------------------------------------

_SKILLS = _ROOT / ".claude" / "skills"

#: What a path in a skill's prose looks like: a directory, or a file of a kind
#: this project has. Anything else in backticks is an identifier or a command.
_PATH_SUFFIXES = (
    ".md", ".py", ".ts", ".html", ".css", ".json", ".yml", ".cfg", ".ini",
    ".ps1", ".mjs", ".png", ".txt", ".sh",
)

#: Placeholders a skill writes into a path it is telling somebody to create:
#: `docs/adr/NNNN-slug.md` names no file and is not meant to.
_PLACEHOLDERS = ("NNNN", "<", "*", "[")


def skills() -> list[Path]:
    """Every skill in `.claude/skills`, found rather than listed."""
    found = sorted(_SKILLS.glob("*/SKILL.md"))
    assert found, "no skills; this section has outlived its rule"
    return found


def skill_body(path: Path) -> str:
    """A skill's prose, with its fenced code blocks removed."""
    return re.sub(r"^```.*?^```", "", path.read_text(encoding="utf-8"), flags=re.M | re.S)


def frontmatter(path: Path) -> dict[str, str]:
    """The `key: value` lines of a skill's YAML header."""
    header = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    assert header, f"{path} has no frontmatter"
    return dict(
        re.findall(r"^([a-z-]+): (.+)$", header.group(1), re.M),
    )


def quoted(text: str) -> list[str]:
    """Everything in backticks, which is how these files name a thing in the code."""
    return re.findall(r"`([^`\n]+)`", text)


def paths_a_skill_names(path: Path) -> list[str]:
    """Every file and directory a skill points at, written the way it writes it."""
    return [
        token
        for token in quoted(skill_body(path))
        if " " not in token
        and not any(mark in token for mark in _PLACEHOLDERS)
        and (token.endswith("/") or token.endswith(_PATH_SUFFIXES))
    ]


#: Directories a walk of this repository has no business entering: a virtual environment
#: and an npm tree are somebody else's files, and the rest are this project's own
#: output -- ``.pytest_cache`` among them, which holds the node ids of the run before
#: this one and would vouch for a test somebody has since renamed away.
_NOT_THE_REPOSITORY = frozenset(
    {
        ".git", ".venv", "node_modules", "mutants", "__pycache__", ".angular", "dist",
        ".pytest_cache", ".stryker-tmp",
    }
)


@cache
def repo_filenames() -> frozenset[str]:
    """The name of every file this repository keeps, for a skill that names one
    without its directory (`api.py`, `agent.ts`) because the section it sits in
    already said where."""
    found: set[str] = set()
    for _, subdirectories, files in os.walk(_ROOT):
        subdirectories[:] = [name for name in subdirectories if name not in _NOT_THE_REPOSITORY]
        found.update(files)
    return frozenset(found)


@cache
def suite_test_names() -> frozenset[str]:
    """Every test the Python suite defines, by name."""
    found = frozenset(
        name
        for path in (_ROOT / "tests").glob("test_*.py")
        for name in re.findall(r"^def (test_\w+)", path.read_text(encoding="utf-8"), re.M)
    )
    assert found, "no tests found; this section cannot check what a skill names"
    return found


#: What a skill's prose is read against when it names something that is not a file: the
#: source this repository keeps, minus the trees ``_NOT_THE_REPOSITORY`` prunes.
_CODE_SUFFIXES = (".py", ".ts", ".html", ".json", ".yml", ".cfg", ".ini", ".ps1", ".mjs", ".sh")


@cache
def names_in_the_code() -> frozenset[str]:
    """Every word this project's own source spells."""
    found: set[str] = set()
    for directory, subdirectories, files in os.walk(SOURCE_ROOT):
        subdirectories[:] = [name for name in subdirectories if name not in _NOT_THE_REPOSITORY]
        for name in files:
            if name.endswith(_CODE_SUFFIXES):
                text = (Path(directory) / name).read_text(encoding="utf-8")
                found.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text))
    assert found, "no source found; this section cannot check what a skill names"
    return frozenset(found)


def names_a_skill_names(path: Path) -> list[str]:
    """Every function, field and table a skill points at, as it writes them."""
    return [
        token.removesuffix("()")
        for token in quoted(skill_body(path))
        if re.fullmatch(r"_?[A-Za-z][A-Za-z0-9_]*(\(\))?", token)
    ]


@pytest.mark.parametrize("path", skills(), ids=lambda path: path.parent.name)
def test_every_skill_is_named_after_the_directory_it_is_in(path: Path) -> None:
    """A skill is invoked by the name in its frontmatter and edited by its path, so a
    mismatch is a file somebody corrects while the thing that runs goes on saying what
    it said."""
    header = frontmatter(path)

    assert header.get("name") == path.parent.name, path
    assert len(header.get("description", "")) > 40, f"{path} barely describes itself"


@pytest.mark.parametrize("path", skills(), ids=lambda path: path.parent.name)
def test_every_file_a_skill_names_exists(path: Path) -> None:
    """A skill is a checklist over files, and a renamed file turns one step of it into a
    search for something that is not there."""
    names = repo_filenames()

    for token in paths_a_skill_names(path):
        if "/" in token:
            assert (_ROOT / token).exists(), f"{path.parent.name} names {token}, which is gone"
        else:
            assert token in names, f"{path.parent.name} names {token}, which is gone"


@pytest.mark.parametrize("path", skills(), ids=lambda path: path.parent.name)
def test_every_test_a_skill_names_exists(path: Path) -> None:
    """The step a skill ends on is usually "and this test will fail if you skipped it"."""
    body = skill_body(path)
    names = suite_test_names()

    # Not a module: `tests/test_conventions.py` is a path, checked as one above.
    for named in re.findall(r"\btest_[a-z_]+\b(?!\.)", body):
        assert named in names, f"{path.parent.name} names {named}, which no longer exists"
    for selector in re.findall(r"-k (\w+)", body):
        assert any(selector in name for name in names), (
            f"{path.parent.name} selects tests with -k {selector}, which now matches none"
        )


@pytest.mark.parametrize("path", skills(), ids=lambda path: path.parent.name)
def test_every_name_a_skill_names_is_one_the_code_spells(path: Path) -> None:
    """A step reads "edit this function", and the reader greps for it."""
    spelled = names_in_the_code()

    for name in names_a_skill_names(path):
        assert name in spelled, f"{path.parent.name} names {name}, which the code does not"


@pytest.mark.parametrize("path", skills(), ids=lambda path: path.parent.name)
def test_every_record_a_skill_points_at_exists(path: Path) -> None:
    """A skill cites a record for the argument behind a step it is asking for, the
    way a record cites another -- and a number that resolves to nothing is worse
    here than there, since a reader following it is mid-change."""
    numbers = {record.stem[:4] for record in adr_files()}

    cited = set(re.findall(r"ADR-(\d{4})", path.read_text(encoding="utf-8")))
    assert cited <= numbers, (
        f"{path.parent.name} cites {sorted(cited - numbers)}, which no record answers to"
    )


def test_the_option_skill_names_the_tables_a_new_setting_joins() -> None:
    """The form declares one table of number boxes and one of remembered settings, and
    `.claude/skills/add-option` is a walk through both."""
    form = _FORM_TS.read_text(encoding="utf-8")
    body = skill_body(_SKILLS / "add-option" / "SKILL.md")

    declarations = (r"readonly (\w+): NumberField\[\]", r"readonly (\w+): Record<string, Setting>")
    for pattern in declarations:
        match = re.search(pattern, form)
        assert match, f"the form no longer declares {pattern}; this rule has moved"
        assert f"`{match.group(1)}`" in body, (
            f"add-option does not name the form's {match.group(1)} table"
        )


def test_the_preflight_skill_runs_what_ci_runs() -> None:
    """`.claude/skills/preflight` claims to be the CI gate, locally, and says what each of
    the script's steps is for."""
    written = (_SKILLS / "preflight" / "SKILL.md").read_text(encoding="utf-8")

    for command in preflight_steps():
        assert command in written, f"preflight does not name `{command}`, which the gate runs"


def test_every_skill_is_one_the_project_documents() -> None:
    """CLAUDE.md introduces `.claude/skills/` by naming what is in it, which is where
    anybody reads about them before there is a reason to invoke one."""
    described = (_ROOT / "CLAUDE.md").read_text(encoding="utf-8")

    for path in skills():
        assert f"`{path.parent.name}`" in described, f"CLAUDE.md does not name {path.parent.name}"


# -- what the run says, and where it says it -----------------------------------

#: The methods a logger answers to.
_LEVELS = ("debug", "info", "warning", "error", "exception", "critical", "warn")

#: The one whose message is its *second* argument, the first being the level.
_LEVEL_FIRST = "log"


def package_modules() -> list[Path]:
    """Every module in the package, found rather than listed."""
    found = sorted(_PACKAGE.glob("*.py"))
    assert found, "no package modules; this section has outlived its rule"
    return found


@cache
def module_tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def logging_calls(path: Path) -> list[ast.Call]:
    """Every ``logger.<level>(...)`` in one module."""
    return [
        node
        for node in ast.walk(module_tree(path))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in (*_LEVELS, _LEVEL_FIRST)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "logger"
    ]


def module_logger(path: Path) -> ast.Call | None:
    """What a module's own ``logger = ...`` was got from, if it has one."""
    for node in module_tree(path).body:
        if (
            isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "logger"
                for target in node.targets
            )
            and isinstance(node.value, ast.Call)
        ):
            return node.value
    return None


def names_attribute(node: ast.AST, attribute: str) -> bool:
    return any(
        isinstance(child, ast.Attribute) and child.attr == attribute
        for child in ast.walk(node)
    )


@pytest.mark.parametrize("path", package_modules(), ids=lambda path: path.name)
def test_every_module_logs_under_the_package_name(path: Path) -> None:
    """Every line a run writes has to reach the ``buy_agent`` logger."""
    got_from = module_logger(path)
    if got_from is None:
        assert not logging_calls(path), f"{path.name} logs without a logger of its own"
        return

    assert names_attribute(got_from, "getLogger"), f"{path.name}'s logger is not one"
    named = got_from.args[0] if got_from.args else None
    assert (isinstance(named, ast.Name) and named.id == "__name__") or (
        isinstance(named, ast.Constant) and named.value == "buy_agent"
    ), f"{path.name} names its logger something outside the package"


@pytest.mark.parametrize("path", package_modules(), ids=lambda path: path.name)
def test_every_log_line_leaves_its_formatting_to_the_logger(path: Path) -> None:
    """A message is a format string with its arguments beside it, never an f-string."""
    for call in logging_calls(path):
        assert call.args, f"{path.name}:{call.lineno} logs nothing"
        message = call.args[1] if call.func.attr == _LEVEL_FIRST else call.args[0]
        if isinstance(message, ast.Name) and any(
            isinstance(argument, ast.Starred) for argument in call.args
        ):
            # A message passed on with its own ``*args`` behind it -- which is
            # ``_report``, the one function whose whole job is to hand a caller's line to
            # the logger with the mark on it.
            continue
        assert isinstance(message, ast.Constant) and isinstance(message.value, str), (
            f"{path.name}:{call.lineno} formats its own message"
        )


@pytest.mark.parametrize("path", package_modules(), ids=lambda path: path.name)
def test_nothing_but_the_report_handler_writes_to_stdout(path: Path) -> None:
    """stdout is the report's, and a ``> top.txt`` catches whatever else lands there."""
    for node in ast.walk(module_tree(path)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id != "print", f"{path.name}:{node.lineno} prints"
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "stdout"
            and isinstance(node.value, ast.Name)
            and node.value.id == "sys"
        ):
            assert path.name == "logging_setup.py", (
                f"{path.name}:{node.lineno} names the stream the report is redirected off"
            )


@pytest.mark.parametrize("path", package_modules(), ids=lambda path: path.name)
def test_only_the_report_marks_a_record_as_the_report(path: Path) -> None:
    """``extra={"report": True}`` is what sends a line to stdout instead of stderr."""
    for call in logging_calls(path):
        marked = [keyword for keyword in call.keywords if keyword.arg == "extra"]
        assert not marked or path.name == "logging_setup.py", (
            f"{path.name}:{call.lineno} marks a record itself"
        )


@pytest.mark.parametrize("path", package_modules(), ids=lambda path: path.name)
def test_only_the_logging_module_configures_logging(path: Path) -> None:
    """One function decides how loud a process is, and it is not a library's call."""
    if path.name == "logging_setup.py":
        return

    tree = module_tree(path)
    assert not names_attribute(tree, "basicConfig"), f"{path.name} configures logging"


@pytest.mark.parametrize("entry_point", ["__main__.py", "server.py"])
def test_every_entry_point_wires_its_verbose_flag_to_the_level(entry_point: str) -> None:
    """``-v`` is a flag on two parsers and a level in one function, and the wiring between
    them is a line each that nothing else would miss."""
    tree = module_tree(_PACKAGE / entry_point)
    main = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    )
    configured = [
        node
        for node in ast.walk(main)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "configure_logging"
    ]

    assert configured, f"{entry_point} never configures logging"
    assert any(
        keyword.arg == "verbose" and names_attribute(keyword.value, "verbose")
        for call in configured
        for keyword in call.keywords
    ), f"{entry_point} has a --verbose flag that changes nothing"


# -- what a failure is called, and how a run ends ------------------------------


def declared_classes() -> dict[str, tuple[str, ...]]:
    """Every class the package declares, against the names it derives from."""
    declared: dict[str, tuple[str, ...]] = {}
    for path in package_modules():
        for node in ast.walk(module_tree(path)):
            if isinstance(node, ast.ClassDef):
                declared[node.name] = tuple(
                    base.id for base in node.bases if isinstance(base, ast.Name)
                )
    return declared


def raisable(
    name: str, declared: dict[str, tuple[str, ...]], seen: tuple[str, ...] = ()
) -> bool:
    """Whether ``name`` reaches ``BaseException`` through what the package declares."""
    builtin = getattr(builtins, name, None)
    if isinstance(builtin, type) and issubclass(builtin, BaseException):
        return True
    if name in seen or name not in declared:
        return False
    return any(raisable(base, declared, (*seen, name)) for base in declared[name])


def test_every_type_named_for_a_failure_is_one() -> None:
    """A name ending in ``Error`` is this package's one promise about a type made in the
    name itself: that it can be raised."""
    declared = declared_classes()
    misnamed = [
        name
        for name in declared
        if name.endswith("Error") and not raisable(name, declared)
    ]

    assert not misnamed, f"named for a failure without being one: {misnamed}"


def names_a_stop(raised: ast.expr | None) -> bool:
    """Whether a ``raise`` names ``SystemExit``, called or bare."""
    named = raised.func if isinstance(raised, ast.Call) else raised
    return isinstance(named, ast.Name) and named.id == "SystemExit"


def guarded_lines(tree: ast.Module) -> range | None:
    """The lines of ``if __name__ == "__main__":``, if a module has that guard."""
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__"
        ):
            return range(node.lineno, (node.body[-1].end_lineno or node.lineno) + 1)
    return None


@pytest.mark.parametrize("path", package_modules(), ids=lambda path: path.name)
def test_nothing_but_the_guard_ends_the_process(path: Path) -> None:
    """A run answers with a code; it does not spend one."""
    tree = module_tree(path)
    guard = guarded_lines(tree)
    ending = [
        node.lineno
        for node in ast.walk(tree)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"exit", "_exit"}
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in {"sys", "os"}
        )
        or (isinstance(node, ast.Raise) and names_a_stop(node.exc))
    ]

    for line in ending:
        assert guard is not None and line in guard, (
            f"{path.name}:{line} ends the process outside the __main__ guard"
        )


# -- the linter ----------------------------------------------------------------

#: ``python -m pylint <target>``, wherever a workflow or a skill runs it.
_PYLINT_RUN = re.compile(r"python -m pylint ([\w/ .-]+)")

#: A suppression written into the package: ``# pylint: disable=`` or its
#: ``disable-next`` form, whatever it goes on to name.
_SUPPRESSION = re.compile(r"^\s*#\s*pylint:\s*disable(-next)?=")

#: A pylint message named by its code -- ``W0718`` -- rather than by its name.
_MESSAGE_CODE = re.compile(r"^[CEFIRW]\d{4},?$")


def test_the_linter_checks_what_coverage_measures() -> None:
    """Three tools now read the same package, and each says so in its own file:
    `.coveragerc` names it in `source`, `setup.cfg` mutates it, and the gate lints it.
    `source` and not what `.coveragerc` measures, which is wider by the two trees
    beside the package (ADR-0064)."""
    linted = _PYLINT_RUN.findall("\n".join(preflight_steps()))

    assert linted, "the gate no longer runs pylint; this rule has outlived it"
    for target in linted:
        assert target.split() == ini_values(_COVERAGERC, "run", "source")


def test_the_linter_is_configured_where_it_is_run_from() -> None:
    """pylint reads `.pylintrc` out of the working directory, and every command that runs
    it here runs from the repository root -- so the file has to be at the root and not
    beside the package."""
    assert _PYLINTRC.exists(), "the linter's settings are gone; ci.yml still runs it"

    settings = ini_values(_PYLINTRC, "MESSAGES CONTROL", "disable")
    assert settings, "nothing is turned off, so the reasons for it went with the file"


def test_the_linter_is_configured_in_the_spelling_it_demands() -> None:
    """`use-symbolic-message-instead` is on, so every pragma in the package names its
    check as a name and never as a code."""
    for key in ("enable", "disable"):
        for message in ini_values(_PYLINTRC, "MESSAGES CONTROL", key):
            assert not _MESSAGE_CODE.match(message), (
                f".pylintrc {key}s {message}, which says nothing about what it is"
            )


def test_every_message_the_linter_is_told_to_print_fails_the_run() -> None:
    """The messages `.pylintrc` enables are informational, and pylint's exit code ignores
    those unless `fail-on` names them: `useless-suppression` printed a stale pragma in
    `server.py` under a green run, which ADR-0048 says fails it."""
    enabled = {name.strip(",") for name in ini_values(_PYLINTRC, "MESSAGES CONTROL", "enable")}
    failing = {name.strip(",") for name in ini_values(_PYLINTRC, "MAIN", "fail-on")}

    assert "useless-suppression" in enabled, "the check this holds the run to is gone"
    assert enabled <= failing, f"printed and passed: {', '.join(sorted(enabled - failing))}"


@pytest.mark.parametrize("path", package_modules(), ids=lambda path: path.name)
def test_every_suppression_says_why(path: Path) -> None:
    """The rule every heuristic in this package already follows, applied to the linter's
    own: a suppression takes a check away, so it says what for."""
    lines = path.read_text(encoding="utf-8").splitlines()

    for number, line in enumerate(lines):
        if not _SUPPRESSION.match(line):
            continue
        above = lines[number - 1].strip() if number else ""
        assert above.startswith("#") and not _SUPPRESSION.match(above), (
            f"{path.name}:{number + 1} suppresses a check and says nothing about why"
        )


# -- the type checker ----------------------------------------------------------

#: ``python -m mypy <target>``, wherever a workflow or a skill runs it.
_MYPY_RUN = re.compile(r"python -m mypy ([\w/ .-]+)")

#: One ``[mypy-<package>.*]`` section of ``setup.cfg``, as the only spelling mypy has for
#: "this library ships no stubs".
_MYPY_MODULE = re.compile(r"^mypy-([\w.]+?)(?:\.\*)?$")


def setup_cfg() -> ConfigParser:
    """``setup.cfg`` read whole, which is not what ``ini_values`` reads: mypy's keys
    differ per section and a missing one is the question rather than an error."""
    parser = ConfigParser()
    parser.read(_MUTMUT, encoding="utf-8")
    return parser


def unreadable_to_mypy() -> set[str]:
    """The libraries ``setup.cfg`` tells mypy it cannot read, by their top-level name."""
    parser = setup_cfg()
    named = ((name, _MYPY_MODULE.match(name)) for name in parser.sections())
    return {
        match.group(1).split(".")[0]
        for name, match in named
        if match and parser.getboolean(name, "ignore_missing_imports", fallback=False)
    }


def unreadable_to_pylint() -> set[str]:
    """The same libraries as `.pylintrc` names them: the ones it is told to ignore, and
    the C extension it is told to import instead of reading. Two settings because the
    tool can import one of them and not the others, which is a difference about pylint
    and not about the libraries."""
    ignored = ini_values(_PYLINTRC, "MAIN", "ignored-modules")
    extensions = ini_values(_PYLINTRC, "MAIN", "extension-pkg-allow-list")
    return {name.rstrip(",").split(".")[0] for name in ignored + extensions}


def test_the_type_checker_checks_what_the_linter_lints() -> None:
    """A fourth tool reads the same package, and says so in its own file: `.coveragerc`
    names it in `source`, `setup.cfg` mutates it, and the gate lints *and* checks it."""
    checked = _MYPY_RUN.findall("\n".join(preflight_steps()))

    assert checked, "the gate no longer runs mypy; this rule has outlived it (ADR-0063)"
    for target in checked:
        assert target.split() == ini_values(_COVERAGERC, "run", "source")


def test_the_type_checker_keeps_the_check_it_was_added_for() -> None:
    """`warn_unused_ignores` is `useless-suppression` one tool over, and it is what makes
    a `# type: ignore` written for a checker nothing ran fail rather than sit there --
    which is the line ADR-0063 was noticed through."""
    settings = setup_cfg()

    assert settings.has_section("mypy"), (
        "setup.cfg no longer configures mypy; ci.yml still runs it"
    )
    assert settings.getboolean("mypy", "warn_unused_ignores", fallback=False), (
        "warn_unused_ignores is off, so a stale ignore is invisible again (ADR-0063)"
    )


def test_mypy_and_pylint_name_the_same_unreadable_libraries() -> None:
    """One decision written in two vocabularies (ADR-0063): the AP2 SDK, the two
    libraries it signs with and the C extension `fetch.py` parses pages with ship
    nothing either tool can read. Held from both sides, so neither list can outlive the
    other -- a library added to one file only is a check that is red on the machines
    that have the library and a check that is silent on the ones that do not."""
    assert unreadable_to_mypy() == unreadable_to_pylint()


def mypy_cache_key_files() -> set[str]:
    """Every file the key of ci.yml's ``.mypy_cache`` step hashes."""
    step = re.search(
        r"^\s+path: \.mypy_cache\n\s+key: (.+)$", _CI.read_text(encoding="utf-8"), re.M
    )
    assert step, "ci.yml keeps no mypy cache; this rule has outlived it (ADR-0076)"
    hashed = re.search(r"hashFiles\(([^)]*)\)", step.group(1))
    assert hashed, "the mypy cache's key hashes no file, so it is never replaced"
    return set(re.findall(r"'([^']+)'", hashed.group(1)))


def test_mypys_cache_is_keyed_on_everything_that_moves_its_answers() -> None:
    """mypy checks each cached entry against the file it was made from, so a key naming
    too little never changes an answer -- it keeps a cache restored after a pin or a
    setting has moved, and every run then re-analyses whatever moved, which is the nine
    seconds the cache is there to save (ADR-0076). Renovate moves one pin at a time. What
    the job running mypy installs, which Playwright for the browser job is not (ADR-0087)."""
    keyed = mypy_cache_key_files()
    # The job whose gate is the script's Python one, which runs mypy.
    (checking,) = [job for job in workflow_jobs(_CI).values() if _GATE.findall(job) == ["python"]]
    installed = requirements_including(_PIP_INSTALL.findall(checking))

    assert not installed - keyed, (
        f"ci.yml installs {sorted(installed - keyed)} and keys mypy's cache on {sorted(keyed)}"
    )
    assert _MUTMUT.name in keyed, f"mypy's settings live in {_MUTMUT.name}, which the key omits"


#: Flags this project's own messages may name whatever door they arrive at, because they
#: are not this CLI's: ``--max-model-len`` and ``--api-key`` are typed at ``vllm serve``,
#: ``--no-deps`` at ``pip``.
_OTHER_PROGRAMS_FLAGS = frozenset({"--max-model-len", "--api-key", "--no-deps"})

#: The two modules handed an ``argv``, and so the two allowed to name the flags
#: they parse. Everything below them is read at *both* doors.
_ARGV_MODULES = frozenset({"__main__.py", "server.py"})

_FLAG = re.compile(r"--[a-z][a-z0-9-]*")


def _cli_flags() -> set[str]:
    """Every flag the two parsers offer, read off the parsers rather than listed."""
    flags: set[str] = set()
    for parser in (build_parser(), build_server_parser()):
        for action in parser._actions:  # pylint: disable=protected-access
            flags.update(option for option in action.option_strings if option.startswith("--"))
    return flags - _OTHER_PROGRAMS_FLAGS


def _spoken_strings(tree: ast.Module) -> list[ast.Constant]:
    """Every string literal in a module that is not a docstring."""
    docstrings = {
        ast.get_docstring(node, clean=False)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    }
    spoken = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value not in docstrings:
                spoken.append(node)
    return spoken


def test_no_sentence_below_the_two_doors_tells_a_reader_to_type_a_flag() -> None:
    """A hint the browser shows must not name a command line it does not have."""
    flags = _cli_flags()
    assert "--num-ctx" in flags and "--merchant-url" in flags, "the parsers were read"

    for module in package_modules():
        if module.name in _ARGV_MODULES:
            continue
        for node in _spoken_strings(module_tree(module)):
            named = sorted(set(_FLAG.findall(node.value)) & flags)
            assert not named, (
                f"{module.name}:{node.lineno} tells the reader to type {named[0]}, "
                f"which the browser has no command line for; name the setting instead"
            )


def test_every_sort_criterion_has_an_ordering_the_report_can_name() -> None:
    """A fourth criterion needs a phrase, or the report raises a ``KeyError`` on it."""
    assert set(ORDERINGS) == set(get_args(SortBy)), (
        "every criterion --sort-by offers has a phrase, and no phrase names one it "
        "does not"
    )
    for criterion, phrase in ORDERINGS.items():
        assert "first" in phrase, (
            f"{criterion!r} reads {phrase!r}; a criterion names a direction, since "
            '"by price" does not say cheapest from dearest'
        )


#: Flags whose default is the absence of the flag rather than a value: a switch is off
#: until it is given, and a repeatable one collects nothing until it is.
def _takes_a_value(action: argparse.Action) -> bool:
    return action.nargs != 0 and not isinstance(action, argparse._AppendAction)


@pytest.mark.parametrize(
    "parser",
    [pytest.param(build_parser(), id="cli"), pytest.param(build_server_parser(), id="server")],
)
def test_every_flag_that_takes_a_value_names_the_default_it_has(
    parser: argparse.ArgumentParser,
) -> None:
    """``--help`` is the CLI's only documentation, so a default left out is a fact with
    nowhere else to be read."""
    for action in parser._actions:  # pylint: disable=protected-access
        if not action.option_strings or isinstance(action, argparse._HelpAction):
            continue
        if not _takes_a_value(action) or action.default is None:
            continue
        assert "default" in (action.help or ""), (
            f"{action.option_strings[0]} takes a value and defaults to "
            f"{action.default!r} without saying so in its help"
        )


@pytest.mark.parametrize(
    "parser",
    [pytest.param(build_parser(), id="cli"), pytest.param(build_server_parser(), id="server")],
)
def test_every_switch_that_is_already_on_names_that_default(
    parser: argparse.ArgumentParser,
) -> None:
    """A switch that is off until it is given needs no default written down -- leaving
    it off is what turns it off. One that is *on* is the other thing: ``--no-fetch`` is
    the only spelling of it, and a reader who has never seen the flag has nothing to
    tell them the pages are read unless they say otherwise."""
    for action in parser._actions:  # pylint: disable=protected-access
        if not action.option_strings or isinstance(action, argparse._HelpAction):
            continue
        if _takes_a_value(action) or action.default is not True:
            continue
        assert "default" in (action.help or ""), (
            f"{action.option_strings[0]} is on unless it is given and does not say "
            f"so in its help"
        )


#: How wide argparse wraps its own help to on a terminal that does not say: the
#: formatter takes ``shutil.get_terminal_size().columns`` and subtracts two, and 80 is
#: what that falls back to.
_HELP_WIDTH = 78


@pytest.mark.parametrize(
    "parser",
    [pytest.param(build_parser(), id="cli"), pytest.param(build_server_parser(), id="server")],
)
def test_the_help_text_argparse_prints_raw_is_wrapped_by_hand(
    parser: argparse.ArgumentParser,
) -> None:
    """``RawDescriptionHelpFormatter`` is how the exit codes keep their own layout, and
    the price of it is that every other line in those two blocks is printed exactly as
    written. A sentence left as one long line is the one part of ``--help`` a terminal
    breaks mid-word, which is why this is held here rather than remembered."""
    for block, text in (("description", parser.description), ("epilog", parser.epilog)):
        for line in (text or "").splitlines():
            assert len(line) <= _HELP_WIDTH, (
                f"{parser.prog}'s {block} has a {len(line)}-character line, which "
                f"argparse prints as written: wrap it at {_HELP_WIDTH}"
            )


@pytest.mark.parametrize("columns", [60, 70, 80, 90, 100, 120])
@pytest.mark.parametrize(
    "parser",
    [pytest.param(build_parser(), id="cli"), pytest.param(build_server_parser(), id="server")],
)
def test_the_help_never_breaks_a_word_at_its_hyphen(
    parser: argparse.ArgumentParser, columns: int, monkeypatch
) -> None:
    """``textwrap`` breaks at a hyphen unless told not to, and that is where every flag
    here has one: at 80 columns ``--no-cpu-only`` came out as ``--no-`` ending one
    line and ``cpu-only`` starting the next, and every width split one of its own --
    ``--max-price``, ``--allowed-host``, the ``dry-run`` a reader would type. A flag
    broken across two lines is one nobody can copy."""
    monkeypatch.setenv("COLUMNS", str(columns))

    for line in parser.format_help().splitlines():
        assert not re.search(r"\w-$", line), (
            f"{parser.prog} --help at {columns} columns breaks a word at its hyphen: "
            f"{line.strip()!r}"
        )


# -- the front end's own checks ------------------------------------------------

_UI_TSCONFIG = _ROOT / "ui" / "tsconfig.json"
_UI_APP_TSCONFIG = _ROOT / "ui" / "tsconfig.app.json"

#: What the UI is compiled under, and which of the two files each is set in.
#: ``strict`` is the family (``strictNullChecks`` and ``noImplicitAny`` among them) and
#: is shared, so the specs are held to it too. ``noUncheckedIndexedAccess`` is the
#: member ``strict`` leaves out and this app needs -- every lookup a component makes is
#: by a key that came off a payload (``limits()[number.key]``,
#: ``receipts()[product.name]``), and typed as a hit a miss makes the ``?? null``
#: written for it read as one that can be deleted. It sits on the *app* alone, since a
#: test indexing past the end of a list it just built is a failing assertion on the
#: next line rather than something a user is shown, and the ``!`` per subscript it
#: would take 66 times over in the specs says nothing about the code that ships.
#: ``strictTemplates`` is the other half of that same promise and is shared: ``strict``
#: checks the TypeScript a component is written in and this checks the *bindings*, which
#: is where the payload actually lands -- an input handed a type it cannot hold, a
#: ``$event`` typed as ``any``, a signal read with the wrong arity. Every label the
#: browser shows comes down from Python (``price_label``, ``cannot_pay``,
#: ``offers_label``), so a binding is the one place one of those can be misused with no
#: ``.ts`` file saying so.
_COMPILER_CHECKS = (
    (_UI_TSCONFIG, "strict"),
    (_UI_TSCONFIG, "strictTemplates"),
    (_UI_APP_TSCONFIG, "noUncheckedIndexedAccess"),
)


@pytest.mark.parametrize(
    ("path", "option"), _COMPILER_CHECKS, ids=[option for _, option in _COMPILER_CHECKS]
)
def test_the_ui_is_compiled_with_its_checks_on(path: Path, option: str) -> None:
    """`npm run build` is half the UI's gate -- a template error is invisible to the
    unit tests -- but *how much* it checks is a setting and not a property of the build.
    Turned off, `agent.types.ts` stops being a promise the components are held to: the
    nullable halves of a payload (an `Opinion.url` off a result with no page, a
    `pay_currency` on a bare price) are assignable to everything, and the mirror the
    tests above keep between Python and TypeScript goes on passing while the components
    stop reading it. Read with a regex rather than `json`, these files carrying the
    comments JSON has no room for."""
    written = path.read_text(encoding="utf-8")

    assert re.search(rf'"{option}":\s*true', written), (
        f"{path.name} no longer sets {option}, so the build checks less than the "
        f"types say"
    )


_UI_STYLES = _ROOT / "ui" / "src" / "styles.css"
_UI_APP = _ROOT / "ui" / "src" / "app"

#: A custom property read, and what follows its name: ``)`` or a fallback's comma.
_TOKEN_READ = re.compile(r"var\(\s*(--[\w-]+)\s*([,)])")
_TOKEN_DECLARED = re.compile(r"(--[\w-]+)\s*:\s*([^;]+);")
_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.S)

#: Where the dark scheme's own values start in `styles.css`.
_DARK_SCHEME = "@media (prefers-color-scheme: dark)"


def stylesheets() -> list[Path]:
    """Every stylesheet the UI ships: the global one and each component's."""
    return [_UI_STYLES, *sorted(_UI_APP.rglob("*.css"))]


def tokens_declared(css: str) -> dict[str, str]:
    """The custom properties a stylesheet declares, by name, comments left out."""
    return dict(_TOKEN_DECLARED.findall(_CSS_COMMENT.sub("", css)))


@pytest.mark.parametrize("path", stylesheets(), ids=lambda path: path.name)
def test_every_token_a_stylesheet_reads_is_one_the_page_declares(path: Path) -> None:
    """The payment block read `--raised`, `--line` and `--muted`, which nothing declares,
    each with a light-scheme colour after the comma -- so it looked right in the only
    scheme anybody opened it in, and in the dark one the cart a person approves and the
    receipt after it were pale text on a near-white box. A fallback is a colour written
    for one scheme, which is why none is allowed: a token `styles.css` declares needs
    none, and one it does not is the mistake the comma hides. A property a stylesheet
    declares for itself (`--log-height`) is its own to read."""
    written = _CSS_COMMENT.sub("", path.read_text(encoding="utf-8"))
    declared = tokens_declared(_UI_STYLES.read_text(encoding="utf-8")) | tokens_declared(
        written
    )

    for token, after in _TOKEN_READ.findall(written):
        assert token in declared, f"{path.name} reads {token}, which nothing declares"
        assert after == ")", (
            f"{path.name} gives {token} a fallback, a colour for one scheme only"
        )


def test_every_colour_the_page_declares_has_a_dark_value_too() -> None:
    """The other half of that: a colour token declared for the light scheme alone is the
    same near-white box, reached through a name that *is* declared."""
    light, _, dark = _UI_STYLES.read_text(encoding="utf-8").partition(_DARK_SCHEME)
    colours = {
        token
        for token, value in tokens_declared(light).items()
        if re.search(r"#[0-9a-f]{3,8}\b|rgb\(", value, re.I)
    }

    assert dark, f"styles.css no longer has a {_DARK_SCHEME} block"
    assert colours, "styles.css declares no colours; this test has outlived its rule"
    assert colours <= set(tokens_declared(dark)), (
        f"{sorted(colours - set(tokens_declared(dark)))} have no dark value"
    )


# -- the C4 diagrams -----------------------------------------------------------

#: A node's label in a Mermaid diagram -- ``agent("...")``, ``user(["..."])``,
#: ``store[("...")]`` -- and never an arrow's, which is written ``|"..."|``.
_MERMAID_NODE = re.compile(r'\b\w+(?:\(\[|\[\(|\()"([^"]*)"')

#: Where a component the diagrams name may be: a module of either Python package, or
#: a file or component folder of the UI.
_COMPONENT_HOMES = (
    SOURCE_ROOT / "buy_agent",
    SOURCE_ROOT / "benchmark",
    SOURCE_ROOT / "ui" / "src" / "app",
)


def c4_nodes() -> list[str]:
    """The label of every node the diagrams in ``docs/architecture.md`` draw."""
    text = (SOURCE_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    nodes = [
        label
        for block in re.findall(r"```mermaid\n(.*?)```", text, re.S)
        for label in _MERMAID_NODE.findall(block)
    ]
    assert nodes, "no diagram found; this section has outlived its rule"
    return nodes


def test_every_module_of_the_package_is_drawn_in_the_c4_diagrams() -> None:
    """``CLAUDE.md``: "Keep ``docs/architecture.md`` (C4) in step when a responsibility
    or boundary moves" -- which only a reader comparing the two would notice going
    undone. A module is a component of its own, or named in the box that holds it, as
    ``structured.py`` is in Fetch's and ``alerts.py`` in the report's; a module named
    in no box is a responsibility the diagrams have lost."""
    nodes = "\n".join(c4_nodes())
    undrawn = sorted(
        path.name
        for path in _PACKAGE.glob("*.py")
        if path.name != "__init__.py"
        and not re.search(rf"(?<![\w.]){re.escape(path.name)}", nodes)
    )

    assert not undrawn, f"named in no box of docs/architecture.md: {undrawn}"


def test_every_component_the_c4_diagrams_name_is_there() -> None:
    """The other way about: a renamed or deleted module leaves its box naming a file
    that renders as well as ever and that nobody can open."""
    named = {
        name.replace("<br/>", "").strip()
        for label in c4_nodes()
        for names in re.findall(r"\[Component: ([^\]]+)\]", label)
        for name in names.split(",")
    }
    missing = sorted(
        name for name in named if not any((home / name).exists() for home in _COMPONENT_HOMES)
    )

    assert named, "no component found; this rule has outlived the diagrams"
    assert not missing, f"docs/architecture.md draws components that are not there: {missing}"


# -- the prose -----------------------------------------------------------------

#: A Markdown link, as every file here writes one: ``[the tour](README.md#what-this-is)``.
_MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")

#: Link targets that name no file of this repository: somebody else's page and an
#: address. A placeholder is the third and is ``_PLACEHOLDERS``, shared with the rule
#: about the paths a skill names -- `docs/adr/NNNN-slug.md` is a file the reader is
#: being told to create, in the ADR template and in `add-adr` alike.
_SOMEBODY_ELSES = ("http://", "https://", "mailto:")


def markdown_files() -> list[Path]:
    """Every Markdown file this repository keeps, found rather than listed.

    Off ``SOURCE_ROOT`` and not ``_ROOT``: a mutation run tests a copy of the tree
    that carries only what `setup.cfg` names, and what is asserted here is the prose
    as written rather than how much of it a copy was given.
    """
    found: list[Path] = []
    for directory, subdirectories, files in os.walk(SOURCE_ROOT):
        subdirectories[:] = [name for name in subdirectories if name not in _NOT_THE_REPOSITORY]
        found += [Path(directory) / name for name in files if name.endswith(".md")]
    assert found, "no prose found; this section has outlived its rule"
    return sorted(found)


@pytest.mark.parametrize(
    "path", markdown_files(), ids=lambda path: str(path.relative_to(SOURCE_ROOT))
)
def test_every_link_in_the_prose_points_at_something_that_is_there(path: Path) -> None:
    """The decision log already holds its own cross-references to records that exist,
    and the skills their paths -- this is that rule for the other half of what is
    written down here, which is where a reader starts: `README.md` hands off to
    `docs/`, `CLAUDE.md` to the records behind each rule, `docs/testing.md` to both
    suites. A renamed file leaves every one of those valid Markdown and every one of
    them a dead end, and nothing else in either suite would see it: the link still
    renders, and only somebody following it finds out."""
    for target in _MARKDOWN_LINK.findall(path.read_text(encoding="utf-8")):
        if target.startswith(_SOMEBODY_ELSES) or any(mark in target for mark in _PLACEHOLDERS):
            continue
        # A link to a heading of this same file names no path at all.
        named = target.partition("#")[0]
        if named:
            assert (path.parent / named).exists(), (
                f"{path.relative_to(SOURCE_ROOT)} points at {target}, which is not there"
            )
