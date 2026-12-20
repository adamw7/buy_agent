"""The HTTP layer: routing, status codes, the event stream and the static app."""

from __future__ import annotations

import errno
import json
import logging
import mimetypes
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import queue
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import pytest

import buy_agent.providers as providers_module
import buy_agent.server as server_module
from buy_agent.agent import DOING, every_step_passes
from buy_agent.api import Sealer, results_payload
from buy_agent.deployment import Policy
from buy_agent.models import Product, nothing_recorded
from tests.conftest import Photographer, payable_product, ranked_product
from buy_agent.providers import VLLM
from buy_agent.screenshots import INSTALL, Camera, ScreenshotError
from buy_agent.server import (
    _LOOPBACK_HOSTS,
    _MAX_BODY_BYTES,
    _SECURITY_HEADERS,
    BuyAgentHandler,
    Server,
    _Step,
    _bound_host,
    _family_for,
    _relay,
    _workspace_for,
    allowed_hosts_for,
    build_parser,
    camera_for,
    create_server,
    main,
)

#: What the live servers here seal a run's products with, so a test can seal its own.
SEALER = Sealer(b"the tests' own seal")


def sealed(body: dict[str, Any]) -> dict[str, Any]:
    """A re-sort or payment body carrying the seal the server would have handed out."""
    products = [Product.model_validate(entry) for entry in body["products"]]
    return {**body, "seal": SEALER.seal(products)}


RANKED = [
    ranked_product(Product(name="Sony WH-1000XM5", price=328.0, rating=4.7), score=0.9, rank=1),
    ranked_product(Product(name="Anker Q30", price=79.0), score=0.7, rank=2),
]


class StubAgent:
    """Stands in for BuyAgent: logs a line, then answers with whatever it was given."""

    captured: dict[str, Any] = {}
    result: Any = RANKED
    #: Seconds to spend saying nothing, standing in for the extraction step.
    delay: float = 0.0

    def __init__(self, config):
        StubAgent.captured["config"] = config

    def run(
        self,
        request,
        *,
        sort_by="score",
        checkpoint=every_step_passes,
        record=nothing_recorded,
    ):
        StubAgent.captured["request"] = request
        StubAgent.captured["sort_by"] = sort_by
        logging.getLogger("buy_agent.stub").info("Searching for %s", request)
        time.sleep(StubAgent.delay)
        # A second line on the far side of the delay: with two runs overlapping,
        # this is the one produced while both of them have a queue attached.
        logging.getLogger("buy_agent.stub").info("Ranking what came back for %s", request)
        # Where the real pipeline asks whether anyone is still reading.
        checkpoint("extract")
        StubAgent.captured["reached"] = "extract"
        if isinstance(StubAgent.result, BaseException):
            raise StubAgent.result
        return StubAgent.result


@pytest.fixture
def server(tmp_path: Path) -> Iterator[str]:
    """A live server on a loopback port, with the agent stubbed out."""
    StubAgent.captured = {}
    StubAgent.result = RANKED
    StubAgent.delay = 0.0
    with serving(tmp_path) as base:
        yield base


def unbuilt_workspace(tmp_path: Path) -> Path:
    """A ``--ui-dir`` shaped like a real one: an Angular workspace with no build in it."""
    workspace = tmp_path / "ui"
    workspace.mkdir()
    (workspace / "package.json").write_text("{}", encoding="utf-8")
    build = workspace / "dist" / "ui" / "browser"
    build.parent.mkdir(parents=True)
    return build


@contextmanager
def serving(
    ui_dir: Path,
    allowed_hosts: frozenset[str] | None = _LOOPBACK_HOSTS,
    camera: Any = None,
    policy: Policy | None = None,
) -> Iterator[str]:
    """Run a server on a loopback port for the duration of the block."""
    with served(ui_dir, allowed_hosts, camera, policy) as (base, _httpd):
        yield base


@contextmanager
def served(
    ui_dir: Path,
    allowed_hosts: frozenset[str] | None = _LOOPBACK_HOSTS,
    camera: Any = None,
    policy: Policy | None = None,
) -> Iterator[tuple[str, Server]]:
    """:func:`serving`, with the server itself, for a test that reads its traffic."""
    httpd = create_server(
        "127.0.0.1",
        0,
        ui_dir=ui_dir,
        agent_factory=StubAgent,
        allowed_hosts=allowed_hosts,
        camera=camera,
        policy=policy or Policy(sealer=SEALER),
    )
    # 0.01 rather than the default 0.5s poll: otherwise shutdown costs half a
    # second per test.
    thread = threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    host, port = httpd.server_address[:2]
    try:
        yield f"http://{host}:{port}", httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def get(url: str) -> tuple[int, Any]:
    return _call(urllib.request.Request(url))


def content_type(url: str) -> str:
    with urllib.request.urlopen(url, timeout=10) as response:
        return response.headers.get("Content-Type", "")


def post(url: str, payload: Any) -> tuple[int, Any]:
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return _call(
        urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
    )


def _call(request: urllib.request.Request) -> tuple[int, Any]:
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, _decode(response)
    except urllib.error.HTTPError as error:
        return error.code, _decode(error)


def _decode(response) -> Any:
    raw = response.read()
    if "json" in response.headers.get("Content-Type", ""):
        return json.loads(raw)
    return raw.decode("utf-8", "replace")


def raw(base: str, request: bytes) -> str:
    """Send a request urllib refuses to build, and read the whole reply."""
    parsed = urlparse(base)
    with socket.create_connection((parsed.hostname, parsed.port), timeout=10) as sock:
        sock.sendall(request)
        reply = b""
        while b"\r\n\r\n" not in reply:
            chunk = sock.recv(4096)
            if not chunk:
                return reply.decode("utf-8", "replace")
            reply += chunk
        head, _, body = reply.partition(b"\r\n\r\n")
        declared = re.search(rb"Content-Length: (\d+)", head, re.IGNORECASE)
        expected = int(declared.group(1)) if declared else 0
        while len(body) < expected:
            chunk = sock.recv(4096)
            if not chunk:
                break
            body += chunk
    return (head + b"\r\n\r\n" + body).decode("utf-8", "replace")


def smuggled(base: str, request: bytes, expected: str, note: str) -> None:
    """Send a request whose body this server will never read, and check it stopped."""
    parsed = urlparse(base)
    with socket.create_connection((parsed.hostname, parsed.port), timeout=10) as sock:
        sock.sendall(request)
        text = read_all(sock).decode("utf-8", "replace")

    assert expected in text.splitlines()[0]
    assert "Connection: close" in text
    assert text.count("HTTP/1.1 ") == 1, note


def ask(base: str, path: str = "/api/config", **headers: str) -> str:
    """Send a GET with exactly the headers given, and read the whole reply."""
    sent = {"Host": urlparse(base).netloc, "Connection": "close"}
    sent |= {name.replace("_", "-"): value for name, value in headers.items()}
    lines = [f"GET {path} HTTP/1.1", *(f"{k}: {v}" for k, v in sent.items())]
    return raw(base, ("\r\n".join(lines) + "\r\n\r\n").encode())


def until(ready, timeout: float = 5.0) -> bool:
    """Wait for something a worker thread does, without sleeping a fixed guess."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ready():
            return True
        time.sleep(0.01)
    return False


def events(url: str) -> list[tuple[str, Any]]:
    """Read a Server-Sent Events response into ``(event, data)`` pairs."""
    collected: list[tuple[str, Any]] = []
    with urllib.request.urlopen(url, timeout=30) as response:
        assert response.headers["Content-Type"] == "text/event-stream"
        name = None
        for line in response:
            text = line.decode("utf-8").rstrip("\n")
            if text.startswith("event: "):
                name = text.removeprefix("event: ")
            elif text.startswith("data: ") and name:
                collected.append((name, json.loads(text.removeprefix("data: "))))
                name = None
    return collected


# -- the JSON API --------------------------------------------------------------


def test_sources_says_what_is_wrong_with_a_field_without_running_anything(
    server: str,
) -> None:
    """The one endpoint that starts nothing: it reads the field the way a run
    would and answers, so the page never opens a stream to be told (ADR-0033)."""
    status, payload = get(f"{server}/api/sources?sources=Marques+Brownlee")

    assert status == 200
    assert payload["sources"] == "Marques Brownlee"
    assert "does not name a source" in payload["error"]
    assert "request" not in StubAgent.captured


def test_sources_with_nothing_to_check_is_the_whole_web(server: str) -> None:
    status, payload = get(f"{server}/api/sources")

    assert status == 200
    assert payload == {"sources": "", "error": ""}


def test_bounds_answers_what_the_request_asks_for_in_words(server: str) -> None:
    """The second endpoint that starts nothing, and the only one that answers with a
    value rather than a verdict (ADR-0094)."""
    status, payload = get(f"{server}/api/bounds?request=headphones+under+%24200")

    assert status == 200
    assert payload["request"] == "headphones under $200"
    assert [bound["bound"] for bound in payload["noticed"]] == ["max_price"]
    assert "request" not in StubAgent.captured


def test_bounds_with_nothing_to_read_answers_nothing(server: str) -> None:
    status, payload = get(f"{server}/api/bounds")

    assert status == 200
    assert payload == {"request": "", "noticed": []}


def test_search_options_reach_the_agents_config(server: str) -> None:
    post(
        f"{server}/api/search",
        {"request": "espresso machine", "model": "qwen2.5", "top": 5, "sort_by": "price"},
    )
    assert StubAgent.captured["config"].model == "qwen2.5"
    assert StubAgent.captured["config"].top_n == 5
    assert StubAgent.captured["sort_by"] == "price"


def test_a_body_that_is_not_an_object_is_rejected(server: str) -> None:
    status, payload = post(f"{server}/api/search", ["headphones"])
    assert status == 400


def test_a_body_nested_past_what_the_decoder_follows_is_the_clients_mistake(
    server: str, caplog
) -> None:
    """``json`` raises ``RecursionError`` there, not ``ValueError``, so it reached the
    catch-all: a 500 saying "Unexpected failure", with a traceback in the log, for a
    body this server can read no more of than one that is not JSON at all. As deep as
    the cap allows: 3.14 decodes by the stack it has, and decodes 30,000 levels."""
    body = b"[" * _MAX_BODY_BYTES

    with caplog.at_level(logging.ERROR, logger="buy_agent"):
        status, payload = post(f"{server}/api/search", body)

    assert status == 400
    assert payload["error"].startswith("Body is not valid JSON")
    assert not caplog.records, "a refused body is no failure of the server's"


def test_head_does_not_start_a_search(server: str) -> None:
    """A monitor probing the stream endpoint must not spend a minute of Ollama. Read off
    the raw reply, since a HEAD answered 200 raises nothing for an ``except`` to check
    -- and the run it started would be in a thread nothing here waits for."""
    reply = raw(
        server,
        b"HEAD /api/search/stream?request=x HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Connection: close\r\n\r\n",
    )

    assert "405" in reply.splitlines()[0]
    assert "request" not in StubAgent.captured


def test_models_falls_back_to_the_address_that_provider_serves_on(server: str) -> None:
    """A page that named a provider and no address wants that provider's own, not
    the other one's port -- 11434 answered by nothing is not "vLLM is down"."""
    status, payload = get(f"{server}/api/models?provider=vllm")

    assert status == 200
    assert payload["base_url"] == VLLM.base_url


def test_models_reports_a_provider_nothing_can_serve(server: str) -> None:
    """Rather than a 500: the pill above the form is already where a server that
    cannot be asked is explained, and this is one more reason it cannot be."""
    status, payload = get(f"{server}/api/models?provider=llama.cpp")

    assert status == 200
    assert payload["reachable"] is False
    assert "llama.cpp" in payload["detail"]


def test_models_does_not_ask_this_server_for_a_model(server: str, monkeypatch) -> None:
    """Served on port 8000 the page is at vLLM's own default address, so picking vLLM
    filled in this very server: asked, it answered with the page, which read as a vLLM
    that was not running -- "Start it with: vllm serve", a command that then cannot bind
    the port this server holds. The address is what is wrong, and the hint says so."""
    asked: list[str] = []
    monkeypatch.setattr(providers_module.httpx, "get", lambda url, **_: asked.append(url))
    own = f"{server.replace('127.0.0.1', 'localhost')}/v1"
    query = urlencode({"provider": "vllm", "base_url": own})

    status, payload = get(f"{server}/api/models?{query}")

    assert status == 200
    assert payload["reachable"] is False
    assert payload["models"] == [], "the picker reads a list, empty or not"
    assert (payload["label"], payload["base_url"]) == ("vLLM", own)
    assert payload["hint"].startswith(f"{own} is this page's own address, not vLLM's")
    assert "vLLM address" in payload["hint"], "the form's name for the box"
    assert not asked, "nothing was asked: what answers there is this page"


def test_a_head_request_answers_like_a_get_without_the_body(server: str) -> None:
    """Only the stream refuses HEAD; everything else answers headers and no body."""
    request = urllib.request.Request(f"{server}/api/config", method="HEAD")

    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.status == 200
        assert response.headers["Content-Type"] == "application/json; charset=utf-8"
        assert int(response.headers["Content-Length"]) > 0


def test_nothing_follows_the_headers_of_an_answer_to_head(server: str) -> None:
    """Read off the socket: ``http.client`` drops whatever follows a HEAD's headers, so
    the test above could not see a body sent anyway -- which a client keeping the
    connection open would read as the start of its next answer."""
    parsed = urlparse(server)
    with socket.create_connection((parsed.hostname, parsed.port), timeout=10) as sock:
        sock.sendall(
            b"HEAD /api/config HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
        )
        reply = read_all(sock)

    head, _, after = reply.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 200")
    assert after == b""


def test_a_body_over_the_cap_is_refused_without_being_read(server: str) -> None:
    """The length is enough to refuse on; reading 100 KB to then reject it is not."""
    reply = raw(
        server,
        b"POST /api/search HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 100000\r\n\r\n{}",
    )

    assert "413" in reply.splitlines()[0]
    assert reply.endswith('"error": "Request body is too large.", "field": null}')


def test_a_body_exactly_at_the_cap_is_read(server: str) -> None:
    """The cap is the most a body may be, not the first size refused: a finished run
    posted back for a re-sort can be large, and one byte of padding should not tip it."""
    seal = SEALER.seal([]).encode()
    shell = b'{"products": [], "seal": "' + seal + b'", "x": ""}'
    body = shell[:-2] + b"x" * (_MAX_BODY_BYTES - len(shell)) + b'"}'
    assert len(body) == _MAX_BODY_BYTES

    status, answer = post(f"{server}/api/rank", body)

    assert status == 200
    assert answer["products"] == []


def test_a_content_length_that_is_not_a_number_is_the_clients_mistake(server: str) -> None:
    reply = raw(
        server, b"POST /api/search HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: lots\r\n\r\n"
    )

    assert "400" in reply.splitlines()[0]
    assert "Content-Length is not a number" in reply


def test_a_request_with_no_body_is_read_as_an_empty_object(server: str) -> None:
    """A missing body is no options at all, rather than a body that failed to parse."""
    StubAgent.result = ValueError("Nothing to shop for: the request is empty.")

    reply = raw(
        server, b"POST /api/search HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\n\r\n"
    )

    assert "400" in reply.splitlines()[0]
    assert "Nothing to shop for" in reply
    assert "JSON" not in reply, "an absent body is not a malformed one"
    assert StubAgent.captured["request"] == ""


def test_a_post_with_no_length_header_at_all_is_read_as_an_empty_object(
    server: str,
) -> None:
    """The header absent, rather than present and zero -- which is what a client that
    meant to send nothing actually sends."""
    StubAgent.result = ValueError("Nothing to shop for: the request is empty.")

    reply = raw(server, b"POST /api/search HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")

    assert "400" in reply.splitlines()[0]
    assert "Nothing to shop for" in reply


# -- who is allowed to ask -----------------------------------------------------


def test_a_refusal_names_the_header_that_decided_it(server: str, caplog) -> None:
    """Origin is the value a reader reaches for, and on this path there is none."""
    with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
        assert "403" in ask(server, Sec_Fetch_Site="cross-site").splitlines()[0]

    assert "origin None" in caplog.text
    assert "fetch site 'cross-site'" in caplog.text


def test_a_refusal_names_the_host_when_the_host_is_what_decided_it(
    server: str, caplog
) -> None:
    """The other header a refusal can turn on, and the one a reader least expects."""
    with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
        assert "403" in ask(server, Host="attacker.example").splitlines()[0]

    assert "host 'attacker.example'" in caplog.text


def test_a_refusal_says_what_was_asked_for(server: str, caplog) -> None:
    """One line per refused request, and a run of them is a scan."""
    with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
        ask(server, "/api/models?provider=ollama", Sec_Fetch_Site="cross-site")

    assert "Refused a GET /api/models?provider=ollama" in caplog.text


def test_an_origin_that_will_not_parse_is_refused_rather_than_dropped(server: str) -> None:
    """``_refused`` runs before ``do_GET``'s catch-all, so a parse failing there closed
    the connection with nothing said. No browser sends one, so it is refused."""
    reply = ask(server, Origin="http://[::1")

    assert reply.startswith("HTTP/1.1 403"), reply or "the connection closed unanswered"


@pytest.mark.parametrize("method", ["GET", "HEAD", "POST"])
def test_a_target_that_will_not_parse_is_refused_rather_than_dropped(
    server: str, method: str
) -> None:
    """Each ``do_*`` parsed its target before its catch-all, so an absolute-form one with
    an unclosed bracket raised there and the connection closed with nothing said."""
    reply = raw(
        server,
        f"{method} http://[x/ HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\n\r\n".encode(),
    )

    assert reply.startswith("HTTP/1.1 400"), reply or "the connection closed unanswered"
    assert "Connection: close" in reply


def test_a_request_line_the_base_class_refuses_keeps_its_refusal(server: str) -> None:
    """Only a request line ``BaseHTTPRequestHandler`` read is checked further; one it
    could not read is answered as it answers one: with no version to answer in, a bare
    error page."""
    reply = raw(server, b"GET / HTTP/one\r\n\r\n")

    assert "Error code: 400" in reply, reply or "the connection closed unanswered"


def test_head_is_guarded_like_the_others(server: str) -> None:
    """It answers by way of do_GET, so a guard only on GET would still run it."""
    reply = raw(
        server,
        b"HEAD /api/config HTTP/1.1\r\nHost: evil.example\r\nConnection: close\r\n\r\n",
    )

    assert "403" in reply.splitlines()[0]


def test_the_stream_is_a_200_no_proxy_holds_back_or_rewrites(server: str) -> None:
    """``no-transform`` is what keeps a compressing proxy from buffering the stream until
    the run is over, which is the whole of the progress panel gone."""
    with urllib.request.urlopen(f"{server}/api/search/stream?request=x", timeout=30) as response:
        status, cache = response.status, response.headers["Cache-Control"]
        response.read()

    assert status == 200
    assert cache == "no-cache, no-transform"


def test_a_chunked_body_does_not_desync_the_connection(server: str) -> None:
    """The fourth way, and the one that needs no Content-Length at all."""
    smuggled(
        server,
        b"POST /api/search HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Transfer-Encoding: chunked\r\n\r\n"
        b"27\r\nGET /api/config HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n0\r\n\r\n",
        "411",
        "the smuggled request was answered",
    )


def test_a_chunked_request_never_reaches_the_agent(server: str) -> None:
    """Refused before the run, not after: the options in it were never read."""
    StubAgent.captured.clear()

    reply = raw(
        server,
        b"POST /api/search HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
    )

    assert "411" in reply.splitlines()[0]
    assert "Send a body with a Content-Length; chunked is not read here." in reply, (
        "411 alone is a client author guessing which of the two framings to use"
    )
    assert StubAgent.captured == {}


def test_a_body_posted_to_no_endpoint_does_not_desync_the_connection(server: str) -> None:
    """The one POST answered before its body is read: a 404 for a path nothing serves."""
    smuggled(
        server,
        b"POST /api/nope HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 45\r\n\r\n"
        b"GET /api/config HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
        "404",
        "the smuggled request was answered",
    )


def test_a_negative_content_length_does_not_desync_the_connection(server: str) -> None:
    """The third way to declare a body this loop will never read."""
    smuggled(
        server,
        b"POST /api/search HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: -1\r\n\r\n"
        b"GET /api/config HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
        "400",
        "the smuggled request was answered",
    )


def read_all(sock: socket.socket) -> bytes:
    """Read a reply to the end, so closing the socket sends a FIN and not a reset."""
    reply = b""
    while chunk := sock.recv(4096):
        reply += chunk
    return reply


def wait_until(settled: Callable[[], bool], limit: float = 5.0) -> bool:
    """Poll until the condition holds, or give up."""
    deadline = time.monotonic() + limit
    while not settled() and time.monotonic() < deadline:
        time.sleep(0.02)
    return settled()


def test_a_handler_does_not_wait_on_a_stalled_client_for_ever(
    server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A body announced and never sent parks the thread reading it."""
    monkeypatch.setattr(BuyAgentHandler, "timeout", 0.5)
    before = threading.active_count()
    parsed = urlparse(server)

    with socket.create_connection((parsed.hostname, parsed.port), timeout=10) as sock:
        sock.sendall(
            b"POST /api/search HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Length: 500\r\n\r\n{"
        )
        assert wait_until(lambda: threading.active_count() > before), (
            "nothing is holding the connection"
        )
        reply = sock.recv(4096).decode("utf-8", "replace")

    # Answered rather than dropped, and answered as itself: without the clause
    # that names it, the timeout reached ``do_POST``'s catch-all and was logged
    # as an unexpected failure over a traceback.
    assert "408" in reply.splitlines()[0]
    assert "Connection: close" in reply

    assert wait_until(lambda: threading.active_count() == before), (
        "the handler thread was never reclaimed"
    )


def test_a_path_that_cannot_name_a_file_is_answered_not_dropped(tmp_path: Path) -> None:
    """An encoded NUL cannot name a file, and it is answered rather than dropped."""
    (tmp_path / "index.html").write_text("<app-root></app-root>", encoding="utf-8")

    with serving(tmp_path) as base:
        reply = ask(base, "/main%00.js")

    assert "200" in reply.splitlines()[0]
    assert "<app-root>" in reply


def test_a_server_told_to_answer_any_host_does(tmp_path: Path) -> None:
    """What a bind to a public interface gets, since its name is not ours to guess."""
    (tmp_path / "index.html").write_text("<app-root></app-root>", encoding="utf-8")

    with serving(tmp_path, allowed_hosts=None) as base:
        assert "200" in ask(base, "/", Host="buy.lan").splitlines()[0]
        assert "403" in ask(base, "/", Host="buy.lan", Sec_Fetch_Site="cross-site").splitlines()[0]


def test_the_apps_own_page_is_answered_whatever_the_server_is_called(tmp_path: Path) -> None:
    """A public bind is reached by a name that is not loopback, and it still works."""
    (tmp_path / "index.html").write_text("<app-root></app-root>", encoding="utf-8")

    with serving(tmp_path, allowed_hosts=frozenset({"buy.lan"})) as base:
        own = ask(base, "/api/config", Host="buy.lan:8000", Origin="http://buy.lan:8000")
        assert "200" in own.splitlines()[0]
        # The same page name, on a host this server does not answer to.
        borrowed = ask(base, "/api/config", Host="buy.lan:8000", Origin="http://evil.example")
        assert "403" in borrowed.splitlines()[0]


def test_an_address_typed_at_the_command_line_is_read_without_its_brackets() -> None:
    """``--host`` is not a ``Host`` header: an address bar brackets an IPv6 literal and a
    command line does not, so the colons in a bare ``::1`` are the address rather than a
    port separator."""
    assert _bound_host("127.0.0.1") == "127.0.0.1"
    assert _bound_host("buy.lan:8000") == "buy.lan"
    assert _bound_host("::1") == "::1"
    assert _bound_host("::") == "::"
    assert _bound_host("[::1]") == "::1"
    assert _bound_host(" LOCALHOST ") == "localhost"
    assert _bound_host("") == ""


def test_a_request_sending_no_host_is_refused_by_a_server_that_names_one(
    tmp_path: Path,
) -> None:
    """The other half of that, over the wire: urllib will not build a request without a
    ``Host``, so this one is spoken by hand."""
    (tmp_path / "index.html").write_text("<app-root></app-root>", encoding="utf-8")

    with serving(tmp_path, allowed_hosts=allowed_hosts_for("0.0.0.0", ["::1"])) as base:
        assert "403" in raw(base, b"GET /api/config HTTP/1.0\r\n\r\n").splitlines()[0]


def test_an_ipv6_address_is_bound_on_the_family_it_needs() -> None:
    """``ThreadingHTTPServer`` is ``AF_INET`` and nothing else, so every IPv6 bind failed
    outright -- including the ``::1`` ``browsable_url`` is written to print."""
    assert _family_for("127.0.0.1") is socket.AF_INET
    assert _family_for("0.0.0.0") is socket.AF_INET
    assert _family_for("::1") is socket.AF_INET6
    assert _family_for("::") is socket.AF_INET6


# -- the event stream ----------------------------------------------------------


def test_the_stream_relays_progress_then_the_result(server: str) -> None:
    stream = events(f"{server}/api/search/stream?request=headphones&top=2")
    kinds = [name for name, _ in stream]
    assert kinds[-1] == "result"
    assert "log" in kinds

    logs = [data for name, data in stream if name == "log"]
    assert any("Searching for headphones" in entry["message"] for entry in logs)
    assert {"time", "level", "logger", "message"} == set(logs[0])


def test_the_stream_says_which_step_is_starting_among_its_lines(server: str) -> None:
    """Extraction logs nothing for minutes, so the page says what the run is doing
    (ADR-0109): the time before the agent's first step, then each step it announces,
    in the order it reached them among the lines, in the words the benchmark uses."""
    stream = events(f"{server}/api/search/stream?request=headphones")
    names = [name for name, _ in stream]
    steps = [data for name, data in stream if name == "step"]

    assert steps == [
        {"step": "query", "doing": DOING["query"]},
        {"step": "extract", "doing": DOING["extract"]},
    ]
    assert names[0] == "step", "the query is refined before anything is logged"
    assert names.index("step", 1) > names.index("log"), "the stub logs before extracting"
    assert names[-1] == "result"


def test_a_step_nobody_named_is_said_by_its_name() -> None:
    assert _Step("polish").payload() == {"step": "polish", "doing": "polish"}


def test_a_run_refused_before_it_starts_announces_no_step(server: str) -> None:
    stream = events(f"{server}/api/search/stream?request=x&results=nope")
    assert [name for name, _ in stream] == ["failure"]


def test_the_stream_passes_options_through_the_query_string(server: str) -> None:
    events(f"{server}/api/search/stream?request=espresso&model=qwen2.5&fetch=false")
    assert StubAgent.captured["config"].model == "qwen2.5"
    assert StubAgent.captured["config"].fetch_pages is False


def test_a_bad_option_ends_the_stream_before_the_agent_runs(server: str) -> None:
    name, data = events(f"{server}/api/search/stream?request=x&results=nope")[-1]
    assert (name, data["status"]) == ("failure", 400)
    assert "request" not in StubAgent.captured


@pytest.mark.parametrize("stream", [False, True], ids=["post", "stream"])
def test_a_run_at_this_server_s_own_address_is_refused_at_that_box(
    server: str, stream: bool
) -> None:
    """The run half of the same mistake: asked of this server, the chat call is a 404
    and the run failed with "Could not reach vLLM ... Start it with: vllm serve"."""
    options = {"request": "headphones", "provider": "vllm", "base_url": f"{server}/v1"}

    if stream:
        name, data = events(f"{server}/api/search/stream?{urlencode(options)}")[-1]
        status = data["status"]
        assert name == "failure"
    else:
        status, data = post(f"{server}/api/search", options)

    assert status == 400
    assert data["field"] == "base_url"
    assert data["error"].startswith(
        f"{options['base_url']} is this page's own address, not vLLM's"
    ), "which address, and whose it was meant to be"
    assert "request" not in StubAgent.captured, "nothing was run for a setting like this"


def test_a_tensorrt_llm_at_this_server_s_own_address_is_refused_too(
    server: str, monkeypatch
) -> None:
    """``trtllm-serve`` defaults to port 8000 as vLLM does, so the same mistake is one
    pick of the provider away, and is named for the server that was meant."""
    asked: list[str] = []
    monkeypatch.setattr(providers_module.httpx, "get", lambda url, **_: asked.append(url))
    own = f"{server}/v1"

    query = urlencode({"provider": "trtllm", "base_url": own})

    status, payload = get(f"{server}/api/models?{query}")
    run_status, run = post(
        f"{server}/api/search", {"request": "headphones", "provider": "trtllm", "base_url": own}
    )

    assert status == 200
    assert (payload["reachable"], payload["label"]) == (False, "TensorRT-LLM")
    assert payload["hint"].startswith(f"{own} is this page's own address, not TensorRT-LLM's")
    assert (run_status, run["field"]) == (400, "base_url")
    assert not asked, "nothing was asked: what answers there is this page"
    assert "request" not in StubAgent.captured


@pytest.mark.parametrize(
    ("address", "host", "port", "reaches"),
    [
        ("http://localhost:8000/v1", "127.0.0.1", 8000, True),
        ("http://127.0.0.1:8000/v1", "127.0.0.1", 8000, True),
        ("http://[::1]:8000/v1", "::1", 8000, True),
        ("http://localhost:8000/v1", "0.0.0.0", 8000, True),
        # A host is a name in any case: --host LocalHost binds what localhost names.
        ("http://localhost:8000/v1", "LocalHost", 8000, True),
        ("http://192.168.1.5:8000/v1", "192.168.1.5", 8000, True),
        ("http://localhost", "127.0.0.1", 80, True),
        ("https://localhost/v1", "127.0.0.1", 443, True),
        ("http://localhost:8001/v1", "127.0.0.1", 8000, False),
        ("http://localhost:8000/v1", "192.168.1.5", 8000, False),
        ("http://gpu-box:8000/v1", "127.0.0.1", 8000, False),
        ("http://localhost:99999/v1", "127.0.0.1", 8000, False),
        ("http://[::1:8000/v1", "::1", 8000, False),
    ],
)
def test_an_address_reaches_this_server_on_its_port_and_a_host_bound_to_it(
    address: str, host: str, port: int, reaches: bool
) -> None:
    """Loopback names reach a loopback or wildcard bind and nothing else; a bind to one
    interface is reached by that interface's own address."""
    assert server_module._reaches(address, host, port) is reaches


def test_an_unexpected_failure_still_ends_the_stream(server: str, caplog) -> None:
    """The stream reports; it never leaves the browser waiting on a dead run. What went
    wrong is the log's, under the reference the reader is given (ADR-0092)."""
    StubAgent.result = RuntimeError("something nobody predicted")
    with caplog.at_level(logging.ERROR, logger="buy_agent.server"):
        name, data = events(f"{server}/api/search/stream?request=headphones")[-1]
    assert (name, data["status"]) == ("failure", 500)
    assert "something nobody predicted" not in data["error"]
    assert data["reference"] in data["error"]
    assert data["reference"] in caplog.text
    assert "something nobody predicted" in caplog.text


@pytest.mark.parametrize(
    ("length", "expected"),
    [(b"100000", "413"), (b"lots", "400")],
)
def test_a_rejected_body_ends_the_connection_rather_than_desyncing_it(
    server: str, length: bytes, expected: str
) -> None:
    """A body refused unread would otherwise be parsed as the next request."""
    smuggled(
        server,
        b"POST /api/search HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: "
        + length
        + b"\r\n\r\n{}",
        expected,
        "the leftover body was parsed as a request",
    )


def test_a_quiet_run_is_kept_alive_with_pings(server: str, monkeypatch) -> None:
    """Extraction is slow and logs nothing, so a real run goes quiet for a minute."""
    monkeypatch.setattr("buy_agent.server._KEEPALIVE_SECONDS", 0.05)
    StubAgent.delay = 0.4

    collected = events(f"{server}/api/search/stream?request=kettle")
    names = [name for name, _ in collected]

    assert ("ping", {}) in collected, "a quiet stream sent nothing for 0.4s"
    assert names[-1] == "result", "a ping is never the last word"
    assert "failure" not in names, "a quiet stretch is not a failure"
    # And the stream goes on relaying afterwards.
    after_the_first_ping = names[names.index("ping") :]
    assert "log" in after_the_first_ping, "the progress stopped at the first ping"


def test_a_stream_nobody_is_reading_is_abandoned(server: str, monkeypatch, caplog) -> None:
    """A frame that cannot be written is the only notice the loop gets."""
    monkeypatch.setattr(BuyAgentHandler, "_send_event", lambda self, event, data: False)

    with caplog.at_level(logging.INFO, logger="buy_agent.server"):
        with urllib.request.urlopen(
            f"{server}/api/search/stream?request=kettle", timeout=10
        ) as response:
            assert response.read() == b"", "nothing more is written to a dead socket"

    assert "Client disconnected" in caplog.text


def test_a_stream_nobody_is_reading_stops_the_run(server: str, monkeypatch, caplog) -> None:
    """Stop means stop, at the next step boundary the pipeline reaches (ADR-0034)."""
    monkeypatch.setattr(BuyAgentHandler, "_send_event", lambda self, event, data: False)
    StubAgent.delay = 0.3

    with caplog.at_level(logging.INFO, logger="buy_agent"):
        with urllib.request.urlopen(
            f"{server}/api/search/stream?request=kettle", timeout=10
        ) as response:
            response.read()
        assert until(lambda: "Run stopped before extract" in caplog.text), caplog.text

    assert "reached" not in StubAgent.captured, "the step after the boundary still ran"


def test_writing_to_a_closed_connection_is_reported_rather_than_raised() -> None:
    """``_send_event`` returning False is the only signal the loop has."""

    class BrokenPipe:
        def write(self, _data):
            raise BrokenPipeError("client went away")

        def flush(self):
            raise BrokenPipeError("client went away")

    handler = BuyAgentHandler.__new__(BuyAgentHandler)
    handler.wfile = BrokenPipe()

    assert handler._send_event("log", {"message": "hello"}) is False


# -- the built app -------------------------------------------------------------


def test_an_unbuilt_ui_says_it_to_a_browser_as_a_page(tmp_path: Path) -> None:
    """The one client that matters here, and the one that cannot read JSON."""
    with serving(unbuilt_workspace(tmp_path)) as server:
        status, headers, body = picture(f"{server}/", Accept="text/html,*/*;q=0.8")
    page = body.decode("utf-8")

    assert status == 503
    assert headers["Content-Type"] == "text/html; charset=utf-8", "a page a browser draws"
    assert page.startswith("<!doctype html>")
    assert "npm install &amp;&amp; npm run build" in page
    # No script and nothing from another origin: the CSP that goes out with it is
    # the app's own, and a page it refuses to draw says nothing to anybody.
    assert "<script" not in page


def test_a_ui_dir_with_no_workspace_above_it_is_not_told_to_build(tmp_path: Path) -> None:
    """A remedy nobody can follow is worse than none."""
    assert _workspace_for(tmp_path) is None

    with serving(tmp_path) as server:
        status, payload = get(f"{server}/")

    assert status == 503
    said = payload["error"]
    assert str(tmp_path) in said
    assert "--ui-dir" in said
    assert "npm" not in said, f"nothing to run npm in, so nothing said about npm: {said}"


def test_a_hashed_file_is_kept_for_good_and_the_page_is_asked_about_again(
    tmp_path: Path,
) -> None:
    """``index.html`` names the hashed files, so it is the one that must never go stale."""
    (tmp_path / "index.html").write_text("<app-root></app-root>", encoding="utf-8")
    for name in ("main-AC2JNJ6W.js", "styles-5JQDSYP3.css", "main.js", "favicon.ico"):
        (tmp_path / name).write_text("x", encoding="utf-8")

    def cache_control(path: str) -> str:
        with urllib.request.urlopen(f"{base}{path}", timeout=10) as response:
            return response.headers.get("Cache-Control", "")

    with serving(tmp_path) as base:
        assert "immutable" in cache_control("/main-AC2JNJ6W.js")
        assert "immutable" in cache_control("/styles-5JQDSYP3.css")
        # A development build names its files without a hash, and keeping one of
        # those for a year is a page running last week's code.
        assert cache_control("/main.js") == "no-cache"
        assert cache_control("/favicon.ico") == "no-cache"
        assert cache_control("/") == "no-cache"
        assert cache_control("/results/3") == "no-cache"


def test_an_extension_only_the_platform_knows_is_served_as_the_platform_says(
    tmp_path: Path,
) -> None:
    """Past the table, the type ``mimetypes`` guesses -- which is its first answer, the
    second being an encoding and not a type at all. Asked here too rather than written
    down, the platform being what it reads on Windows."""
    guessed = mimetypes.guess_type("manual.pdf")[0]
    assert guessed, "this platform knows no type for a PDF; pick another extension"
    (tmp_path / "index.html").write_text("<app-root></app-root>", encoding="utf-8")
    (tmp_path / "manual.pdf").write_bytes(b"%PDF-1.7")

    with serving(tmp_path) as base:
        assert content_type(f"{base}/manual.pdf") == guessed


def test_an_extension_the_table_does_not_know_still_gets_served(tmp_path: Path) -> None:
    """The table covers what ng build emits; anything else falls back rather than 404s."""
    (tmp_path / "index.html").write_text("<app-root></app-root>", encoding="utf-8")
    # An extension mimetypes has no opinion on either, so the last resort answers.
    (tmp_path / "app.zzz").write_bytes(b"\x00\x01")

    with serving(tmp_path) as base:
        assert content_type(f"{base}/app.zzz") == "application/octet-stream"


# -- the command line ----------------------------------------------------------


def test_the_parser_defaults_to_loopback_port_8000() -> None:
    args = build_parser().parse_args([])
    assert (args.host, args.port) == ("127.0.0.1", 8000)
    assert args.ui_dir.name == "browser"


def _refusing(reason: int):
    """A ``create_server`` that fails the way a real bind fails: with an errno."""

    def refuse(*args, **kwargs):
        raise OSError(reason, os.strerror(reason))

    return refuse


def test_the_port_a_model_server_also_wants_is_named_in_the_refusal(
    monkeypatch, caplog
) -> None:
    """vLLM's own default is http://localhost:8000/v1 and this server's default
    port is 8000, so the two collide on exactly the machine that runs both --
    and "Address already in use" says nothing about a model server."""
    monkeypatch.setattr("buy_agent.server.create_server", _refusing(errno.EADDRINUSE))

    with caplog.at_level(logging.ERROR, logger="buy_agent.server"):
        main(["--port", "8000"])

    assert "vLLM" in caplog.text
    assert "--port 8001" in caplog.text
    said = OSError(errno.EADDRINUSE, os.strerror(errno.EADDRINUSE))
    assert f"Could not listen on 127.0.0.1:8000 ({said})" in caplog.text, (
        "and first, which address it was and what the socket said"
    )


def test_a_port_nobody_else_claims_is_refused_without_the_aside(monkeypatch, caplog) -> None:
    monkeypatch.setattr("buy_agent.server.create_server", _refusing(errno.EADDRINUSE))

    with caplog.at_level(logging.ERROR, logger="buy_agent.server"):
        main(["--port", "8123"])

    assert "vLLM" not in caplog.text


def test_a_bind_that_failed_for_another_reason_is_not_told_to_change_port(
    monkeypatch, caplog
) -> None:
    """The aside is a remedy for one failure and was printed for every one. A --host
    that names nothing fails the same bind with the same port in the message, and
    "serve the UI somewhere else: --port 8001" sent the reader to change the half
    that was right -- the reading providers._answered_by already makes about a hint
    naming a model when the address is what is wrong."""
    monkeypatch.setattr("buy_agent.server.create_server", _refusing(errno.EADDRNOTAVAIL))

    with caplog.at_level(logging.ERROR, logger="buy_agent.server"):
        assert main(["--port", "8000"]) == 1

    assert "vLLM" not in caplog.text
    assert "--port 8001" not in caplog.text


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ("99999", "between 0 and 65535"),
        ("-1", "between 0 and 65535"),
        ("0.5", "a whole number"),
    ],
)
def test_a_port_no_socket_could_take_is_a_usage_error(given: str, says: str, capsys) -> None:
    """The rule ``api._bounded`` holds every number the agent takes to. Left
    unbounded, the number went as far as ``socket.bind``, whose ``OverflowError`` is
    not the ``OSError`` main() reports a refused bind with -- so a mistyped port was
    the one thing this file's catch-alls exist to prevent: a traceback."""
    with pytest.raises(SystemExit) as exit_code:
        main(["--port", given])

    assert exit_code.value.code == 2
    assert says in capsys.readouterr().err


@pytest.mark.parametrize("given", [0, 65535])
def test_both_ends_of_the_port_range_are_ports(
    given: int, monkeypatch, tmp_path: Path
) -> None:
    """The range is inclusive: 0 asks the system for any free port, and 65535 is the
    last there is."""
    bound: list[int] = []

    def create(host: str, port: int, **_: object) -> FakeHttpd:
        bound.append(port)
        return FakeHttpd()

    monkeypatch.setattr("buy_agent.server.create_server", create)

    assert main(["--port", str(given), "--ui-dir", str(tmp_path)]) == 0
    assert bound == [given]


class FakeHttpd:
    """Stands in for the socket server, so main() can be driven without binding one."""

    server_address = ("127.0.0.1", 8000)

    def __init__(self, on_serve=None) -> None:
        self.on_serve = on_serve
        self.closed = False

    def serve_forever(self) -> None:
        if self.on_serve:
            raise self.on_serve

    def server_close(self) -> None:
        self.closed = True

    def drain(self) -> None:
        self.drained = True


def test_an_unbuilt_ui_is_warned_about_at_startup(monkeypatch, tmp_path: Path, caplog) -> None:
    """The API still works, so this is a warning and not a refusal to start."""
    monkeypatch.setattr("buy_agent.server.create_server", lambda *a, **k: FakeHttpd())

    with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
        main(["--ui-dir", str(unbuilt_workspace(tmp_path))])

    assert "npm run build" in caplog.text


def test_a_public_bind_with_no_named_host_is_warned_about(
    monkeypatch, tmp_path: Path, caplog
) -> None:
    """Binding 0.0.0.0 turns the rebinding check off, so it is said out loud."""
    monkeypatch.setattr("buy_agent.server.create_server", lambda *a, **k: FakeHttpd())

    with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
        main(["--host", "0.0.0.0", "--ui-dir", str(tmp_path)])

    assert "--allowed-host" in caplog.text


def test_naming_the_host_turns_the_check_back_on(monkeypatch, tmp_path: Path, caplog) -> None:
    captured: dict[str, Any] = {}

    def remember(*args: Any, **kwargs: Any) -> FakeHttpd:
        captured.update(kwargs)
        return FakeHttpd()

    monkeypatch.setattr("buy_agent.server.create_server", remember)

    with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
        main(["--host", "0.0.0.0", "--allowed-host", "buy.lan", "--ui-dir", str(tmp_path)])

    assert captured["allowed_hosts"] == frozenset({"buy.lan"})
    assert "--allowed-host" not in caplog.text


@pytest.mark.parametrize(
    ("bind", "expected"),
    [
        ("127.0.0.1", "http://127.0.0.1:8000"),
        # An address to listen on rather than one to visit, and a browser given it
        # has nowhere to go; ::1 needs the brackets an address bar reads it by.
        ("0.0.0.0", "http://127.0.0.1:8000"),
        ("::", "http://[::1]:8000"),
        ("::1", "http://[::1]:8000"),
    ],
)
def test_the_url_it_prints_is_one_a_browser_can_open(
    monkeypatch, tmp_path: Path, caplog, bind: str, expected: str
) -> None:
    class Bound(FakeHttpd):
        server_address = (bind, 8000)

    monkeypatch.setattr("buy_agent.server.create_server", lambda *a, **k: Bound())

    with caplog.at_level(logging.INFO, logger="buy_agent.server"):
        main(["--host", bind, "--ui-dir", str(tmp_path)])

    assert expected in caplog.text


def test_a_built_ui_is_not_warned_about(monkeypatch, tmp_path: Path, caplog) -> None:
    monkeypatch.setattr("buy_agent.server.create_server", lambda *a, **k: FakeHttpd())
    (tmp_path / "index.html").write_text("<app-root></app-root>", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
        main(["--ui-dir", str(tmp_path)])

    # Both halves: this directory is no Angular workspace, so the remedy an unbuilt one
    # is told would not have said "npm run build" in the first place.
    assert "No built UI" not in caplog.text
    assert "npm run build" not in caplog.text


def test_the_server_is_built_where_the_command_line_says(
    monkeypatch, tmp_path: Path
) -> None:
    """The address, the port and the build, as given -- and the camera is decided by
    the same address the socket is bound to (ADR-0065)."""
    built: dict[str, Any] = {}
    cameras_asked: list[str] = []

    def remember(*args: Any, **kwargs: Any) -> FakeHttpd:
        built.update(args=args, **kwargs)
        return FakeHttpd()

    monkeypatch.setattr(server_module, "create_server", remember)
    monkeypatch.setattr(server_module, "camera_for", lambda host: cameras_asked.append(host))

    main(["--host", "127.0.0.2", "--port", "8123", "--ui-dir", str(tmp_path)])

    assert built["args"] == ("127.0.0.2", 8123)
    assert built["ui_dir"] == tmp_path
    assert cameras_asked == ["127.0.0.2"]


@pytest.mark.parametrize(
    ("flags", "verbose"),
    [([], False), (["--verbose"], True), (["-v"], True)],
    ids=["quiet", "verbose", "short"],
)
def test_the_server_is_as_talkative_as_it_was_asked_to_be(
    monkeypatch, tmp_path: Path, flags: list[str], verbose: bool
) -> None:
    """``-v`` too, as the CLI spells it."""
    configured: list[bool] = []
    monkeypatch.setattr(server_module, "create_server", lambda *a, **k: FakeHttpd())
    monkeypatch.setattr(
        server_module, "configure_logging", lambda *, verbose, **_: configured.append(verbose)
    )

    main(["--ui-dir", str(tmp_path), *flags])

    assert configured == [verbose]


def test_an_ipv6_bind_is_announced_at_an_address_a_browser_takes(
    monkeypatch, tmp_path: Path, caplog
) -> None:
    """An IPv6 socket's address is four fields, not two, and the URL wants brackets."""
    httpd = FakeHttpd()
    httpd.server_address = ("::1", 8000, 0, 0)  # type: ignore[assignment]
    monkeypatch.setattr(server_module, "create_server", lambda *a, **k: httpd)

    with caplog.at_level(logging.INFO, logger="buy_agent.server"):
        assert main(["--host", "::1", "--ui-dir", str(tmp_path)]) == 0

    assert "buy_agent UI on http://[::1]:8000" in caplog.text


def test_the_log_relay_is_taken_off_the_package_logger_on_the_way_out(
    monkeypatch, tmp_path: Path
) -> None:
    """It is installed for the streams' benefit; leaving it on leaks every later run."""
    monkeypatch.setattr("buy_agent.server.create_server", lambda *a, **k: FakeHttpd())
    package_logger = logging.getLogger("buy_agent")

    main(["--ui-dir", str(tmp_path)])

    assert _relay not in package_logger.handlers


def test_a_relayed_line_is_timed_when_it_was_logged_and_not_when_it_was_sent() -> None:
    """The panel reads the gaps between lines, so the time is the record's own: a line
    that waited in the queue behind a slow write keeps the moment it was logged."""
    sink: queue.Queue[Any] = queue.Queue()
    logged = time.time() - 3 * 3600 - 17
    record = logging.LogRecord("buy_agent.agent", logging.INFO, __file__, 1, "x", None, None)
    record.created = logged

    def run() -> None:
        _relay.attach(sink)
        try:
            _relay.emit(record)
        finally:
            _relay.detach()

    worker = threading.Thread(target=run)
    worker.start()
    worker.join(timeout=10)

    assert sink.get_nowait()["time"] == time.strftime("%H:%M:%S", time.localtime(logged))


def test_a_relay_whose_reader_has_gone_does_not_break_the_run(monkeypatch, caplog) -> None:
    """The stream is a bystander: a broken relay must not take the search down."""
    handled: list[str] = []

    class RefusingQueue:
        def put(self, _item):
            raise RuntimeError("nobody is reading this")

    monkeypatch.setattr(
        type(_relay), "handleError", lambda self, record: handled.append(record.getMessage())
    )
    package_logger = logging.getLogger("buy_agent")
    package_logger.addHandler(_relay)
    _relay.attach(RefusingQueue())
    try:
        with caplog.at_level(logging.INFO, logger="buy_agent"):
            logging.getLogger("buy_agent.stub").info("still working")
    finally:
        _relay.detach()
        package_logger.removeHandler(_relay)

    assert handled == ["still working"], "the failure was reported, not raised"


def test_a_body_nobody_is_left_to_read_is_not_an_error() -> None:
    """The client closing mid-response is ordinary, not something to raise over."""

    class BrokenPipe:
        def write(self, _data):
            raise BrokenPipeError("client went away")

    handler = BuyAgentHandler.__new__(BuyAgentHandler)
    handler.command = "GET"
    handler.close_connection = False
    handler.wfile = BrokenPipe()
    handler.send_response = lambda *_a: None
    handler.send_header = lambda *_a: None
    handler.end_headers = lambda: None

    handler._send_bytes(200, b"body", "text/plain")


def test_the_server_refuses_to_start_on_a_provider_nothing_can_serve(
    monkeypatch, caplog
) -> None:
    """Fail where the shell that set it is still on screen."""
    monkeypatch.setattr(server_module, "DEFAULT_PROVIDER", "olama")

    with caplog.at_level(logging.ERROR):
        assert main([]) == 1

    assert "olama" in caplog.text
    assert "ollama, vllm" in caplog.text, "the servers that do exist are the whole message"


def test_the_server_refuses_to_start_on_a_rail_nothing_can_pay_through(
    monkeypatch, caplog
) -> None:
    """The rail's half of the check above, and there for the same reason."""
    monkeypatch.setattr(server_module, "DEFAULT_RAIL", "dryrun")

    with caplog.at_level(logging.ERROR):
        assert main([]) == 1

    assert "dryrun" in caplog.text
    assert "dry-run, http" in caplog.text, "the rails that do exist are the whole message"


def test_a_client_that_left_before_the_headers_never_starts_a_search() -> None:
    """A run takes a minute; there is no point spending one on a dead connection."""

    def gone(*_args):
        raise BrokenPipeError("client went away")

    def never(_config):
        raise AssertionError("the agent was built for a client that had already gone")

    handler = BuyAgentHandler.__new__(BuyAgentHandler)
    handler.agent_factory = never
    handler.send_response = gone

    handler._stream_search({"request": "kettle"})


# -- paying --------------------------------------------------------------------


PAYABLE_PRODUCT = {
    "name": "Sony WH-1000XM5",
    "price": 329.99,
    "currency": "USD",
    "seller": "AudioSite",
    "url": "https://audiosite.example/xm5",
}

PAY_BODY = {
    "products": [PAYABLE_PRODUCT],
    "rank": 1,
    "approved": {"title": "Sony WH-1000XM5", "price": 329.99, "currency": "USD"},
}


def test_an_approval_that_does_not_match_is_a_409(server: str) -> None:
    body = {**PAY_BODY, "approved": {**PAY_BODY["approved"], "price": 1.0}}

    status, answer = post(f"{server}/api/pay", sealed(body))

    assert status == 409
    assert answer["field"] == "approved"


# -- a picture of the page a card links to (ADR-0065) ---------------------------

SHOP = "https://audiosite.example/xm5"


def picture(url: str, **headers: str) -> tuple[int, dict[str, str], bytes]:
    """A GET read as bytes: a JPEG decoded as text is not the JPEG that was sent."""
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def screenshot_of(base: str, address: str) -> str:
    return f"{base}/api/screenshot?{urlencode({'url': address})}"


def test_a_card_is_sent_a_picture_of_its_page(tmp_path: Path) -> None:
    """An ``<img>`` asks for it, so what comes back is the JPEG itself -- with every
    header the rest of this server's answers carry, and a lifetime a browser keeps it for
    so the next run of the same search draws its cards at once."""
    camera = Photographer()
    with serving(tmp_path, camera=camera) as base:
        status, headers, body = picture(screenshot_of(base, SHOP))

    assert status == 200
    assert headers["Content-Type"] == "image/jpeg"
    assert headers["Cache-Control"] == "private, max-age=3600"
    assert body == f"jpeg of {SHOP}".encode()
    assert camera.asked == [SHOP]
    for name, value in _SECURITY_HEADERS:
        assert headers[name] == value


def test_the_form_is_told_this_server_takes_screenshots(tmp_path: Path) -> None:
    with serving(tmp_path, camera=Photographer()) as base:
        _status, with_camera = get(f"{base}/api/config")
    with serving(tmp_path) as base:
        _status, without = get(f"{base}/api/config")

    assert with_camera["screenshots"] is True
    assert without["screenshots"] is False


def test_a_picture_asked_for_without_an_address_is_refused(tmp_path: Path) -> None:
    """The ``<img>`` always names one, so a request without is somebody else's, and is
    answered as a bad request rather than pointed at nothing."""
    camera = Photographer()
    with serving(tmp_path, camera=camera) as base:
        status, answer = get(f"{base}/api/screenshot")

    assert status == 400
    assert answer["error"] == "Not a page on the public web to photograph: ''"
    assert camera.asked == []


def test_a_server_with_no_camera_answers_in_json(server: str) -> None:
    status, answer = get(screenshot_of(server, SHOP))

    assert status == 404
    assert "no screenshots" in answer["error"]


@pytest.mark.parametrize(
    "address",
    ["file:///etc/passwd", "http://[audiosite.example/xm5", "http://192.168.1.1/"],
    ids=["file", "unclosed bracket", "the router"],
)
def test_a_picture_of_something_not_a_page_on_the_public_web_is_refused(
    tmp_path: Path, address: str
) -> None:
    """An address that will not parse is no web page either, rather than a 500."""
    camera = Photographer()
    with serving(tmp_path, camera=camera) as base:
        status, answer = get(screenshot_of(base, address))

    assert status == 400
    assert "Not a page on the public web" in answer["error"]
    assert camera.asked == []


def test_a_page_that_would_not_be_photographed_is_a_502(tmp_path: Path) -> None:
    camera = Photographer(ScreenshotError(f"Could not photograph {SHOP}: Timeout 15000ms"))
    with serving(tmp_path, camera=camera) as base:
        status, answer = get(screenshot_of(base, SHOP))

    assert status == 502
    assert "Timeout" in answer["error"]


def test_a_picture_is_guarded_like_every_other_request(tmp_path: Path) -> None:
    """``_refused`` runs at the top of ``do_GET``: a page on another site cannot point
    this server's browser anywhere, which is the rule that makes a camera safe to have."""
    camera = Photographer()
    with serving(tmp_path, camera=camera) as base:
        status, _headers, _body = picture(screenshot_of(base, SHOP), **{"Sec-Fetch-Site": "cross-site"})

    assert status == 403
    assert camera.asked == []


def test_a_server_without_playwright_has_no_camera_and_says_how_to_get_one(
    monkeypatch, caplog
) -> None:
    monkeypatch.setattr(server_module, "available", lambda: False)

    with caplog.at_level(logging.INFO, logger="buy_agent.server"):
        assert camera_for("127.0.0.1") is None

    assert INSTALL in caplog.text


@pytest.mark.parametrize("bind", ["0.0.0.0", "192.168.1.20", "::"])
def test_a_server_the_network_can_reach_takes_no_pictures(monkeypatch, caplog, bind: str) -> None:
    """Bound anywhere but here, anybody who can reach the port could have the browser
    photograph the router's page and hand the picture back."""
    monkeypatch.setattr(server_module, "available", lambda: True)

    with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
        assert camera_for(bind) is None

    assert "Screenshots are off" in caplog.text


@pytest.mark.parametrize("bind", ["127.0.0.1", "localhost", "::1"])
def test_a_server_bound_to_this_machine_has_a_camera(monkeypatch, bind: str) -> None:
    monkeypatch.setattr(server_module, "available", lambda: True)

    camera = camera_for(bind)

    assert isinstance(camera, Camera)


def test_the_camera_is_handed_to_the_server_and_let_go_on_the_way_out(
    monkeypatch, tmp_path: Path
) -> None:
    """Closed with the socket, rather than left to the process exiting under a browser."""
    camera = Photographer()
    captured: dict[str, Any] = {}

    def remember(*args: Any, **kwargs: Any) -> FakeHttpd:
        captured.update(kwargs)
        return FakeHttpd()

    monkeypatch.setattr(server_module, "camera_for", lambda host: camera)
    monkeypatch.setattr(server_module, "create_server", remember)

    assert main(["--ui-dir", str(tmp_path)]) == 0
    assert captured["camera"] is camera
    assert camera.closed


# -- the price alert and a listing's standing, over the wire (ADR-0079, ADR-0080) -


#: ``RANKED`` with the currency printed: a bare price never meets an alert (ADR-0046).
PRICED = [
    ranked_product(
        Product(name="Sony WH-1000XM5", price=328.0, currency="USD", rating=4.7),
        score=0.9,
        rank=1,
    ),
    ranked_product(Product(name="Anker Q30", price=79.0, currency="USD"), score=0.7, rank=2),
]


def test_a_search_given_a_price_alert_answers_whether_it_was_met(server: str) -> None:
    StubAgent.result = PRICED

    status, payload = post(f"{server}/api/search", {"request": "headphones", "alert_below": 100})

    assert status == 200
    assert StubAgent.captured["config"].alert_below == 100
    assert payload["alert"]["met"] == ["Anker Q30"]
    assert payload["count"] == 2, "told, never applied"


def test_a_search_given_no_alert_answers_null(server: str) -> None:
    _status, payload = post(f"{server}/api/search", {"request": "headphones"})

    assert payload["alert"] is None


def test_an_alert_out_of_range_is_refused_on_its_box_before_the_run(server: str) -> None:
    status, payload = post(f"{server}/api/search", {"request": "headphones", "alert_below": 0})

    assert (status, payload["field"]) == (400, "alert_below")
    assert "request" not in StubAgent.captured


def test_the_stream_carries_the_alert_in_its_result(server: str) -> None:
    StubAgent.result = PRICED

    name, data = events(f"{server}/api/search/stream?request=headphones&alert_below=50")[-1]

    assert name == "result"
    assert data["alert"]["met"] == []
    assert "the cheapest is Anker Q30 at 79.00 USD" in data["alert"]["detail"]


def test_a_re_sort_over_the_wire_carries_the_standing_back(server: str) -> None:
    """The products travel in the body (ADR-0035), so their standing must survive the
    round trip, or a re-sorted card would lose its "Out of stock"."""
    gone = payable_product(name="Bose QC", availability="out of stock")
    products = results_payload([ranked_product(gone, score=0.5, rank=1)])

    status, payload = post(
        f"{server}/api/rank", sealed({"products": products, "sort_by": "price"})
    )

    assert status == 200
    assert payload["products"][0]["availability"] == "out of stock"
    assert payload["products"][0]["listing_label"] == "Out of stock"
    assert "out of stock" in payload["products"][0]["cannot_pay"]
    assert payload["alert"] is None


def test_a_re_sort_with_a_standing_it_does_not_know_is_refused(server: str) -> None:
    products = results_payload(RANKED)
    products[0]["condition"] = "mint"

    status, payload = post(f"{server}/api/rank", {"products": products})

    assert (status, payload["field"]) == (400, "products")


def test_paying_for_an_out_of_stock_listing_is_refused_on_the_products(server: str) -> None:
    gone = payable_product(availability="out of stock")
    products = results_payload([ranked_product(gone, score=0.9, rank=1)])

    status, payload = post(
        f"{server}/api/pay",
        sealed(
            {
                "products": products,
                "rank": 1,
                "approved": {"title": gone.name, "price": gone.price, "currency": "USD"},
            }
        ),
    )

    assert (status, payload["field"]) == (400, "products")
    assert "out of stock" in payload["error"]


# -- deployed for more than one machine (ADR-0092) -------------------------------

TOKEN = "a token long enough to keep"


def asked(
    url: str, payload: Any = None, **headers: str
) -> tuple[int, dict[str, str], Any]:
    """A GET, or a POST of ``payload``, with headers of the test's choosing."""
    data = None if payload is None else json.dumps(payload).encode()
    if data is not None:
        headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, dict(response.headers), _decode(response)
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), _decode(error)


def test_a_token_is_asked_of_the_page_and_the_api_and_a_browser_is_told_how(
    tmp_path: Path,
) -> None:
    """The page too: a browser asks its reader on the first answer and then sends the
    password with every request after it, the stream's included."""
    (tmp_path / "index.html").write_text("<app-root></app-root>", encoding="utf-8")
    with serving(tmp_path, policy=Policy(token=TOKEN, sealer=SEALER)) as base:
        page = asked(f"{base}/")
        config = asked(f"{base}/api/config")
        given = asked(f"{base}/api/config", Authorization=f"Bearer {TOKEN}")
        wrong = asked(f"{base}/api/config", Authorization="Bearer guess")

    assert page[0] == config[0] == wrong[0] == 401
    assert config[1]["WWW-Authenticate"] == 'Basic realm="buy_agent", charset="UTF-8"'
    assert "access token" in config[2]["error"]
    assert given[0] == 200


def test_a_posted_body_is_refused_unread_without_the_token(tmp_path: Path) -> None:
    with serving(tmp_path, policy=Policy(token=TOKEN, sealer=SEALER)) as base:
        smuggled(
            base,
            b"POST /api/search HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2\r\n\r\n{}",
            "401",
            "the refused body was parsed as a request",
        )


def test_the_probes_need_no_token_and_no_page(tmp_path: Path, monkeypatch) -> None:
    """An orchestrator's probe carries neither, and asks by whatever address it has."""
    monkeypatch.setattr(
        server_module, "installed_models", lambda *_a, **_k: {"reachable": True, "label": "x"}
    )
    with serving(tmp_path, policy=Policy(token=TOKEN, sealer=SEALER)) as base:
        alive = asked(f"{base}/healthz", Host="10.1.2.3:8000")
        ready = asked(f"{base}/readyz", Host="10.1.2.3:8000", Origin="https://elsewhere.example")

    assert alive[0] == 200
    assert alive[2]["status"] == "ok"
    assert ready[:1] == (200,)
    assert ready[2] == {"ready": True}


def test_a_server_whose_model_server_is_down_is_not_ready(server: str, monkeypatch) -> None:
    listed: list[tuple[Any, ...]] = []

    def listing(*args: Any, **_kwargs: Any) -> dict[str, Any]:
        listed.append(args)
        return {"reachable": False, "label": "Ollama"}

    monkeypatch.setattr(server_module, "installed_models", listing)

    status, _headers, answer = asked(f"{server}/readyz")

    assert status == 503
    assert answer == {"ready": False, "reason": "Ollama is not answering."}
    assert listed == [(server_module.DEFAULT_PROVIDER, "")], "the one it was started with"


def test_a_stopping_server_is_not_ready_and_closes_each_connection(tmp_path: Path) -> None:
    with served(tmp_path) as (base, httpd):
        httpd.traffic.draining = True
        status, headers, answer = asked(f"{base}/readyz")

    assert status == 503
    assert answer["reason"] == "This server is shutting down."
    assert headers["Connection"] == "close"


def test_the_metrics_are_answered_to_any_host_and_behind_the_token(tmp_path: Path) -> None:
    with serving(tmp_path, policy=Policy(token=TOKEN, sealer=SEALER)) as base:
        refused = asked(f"{base}/metrics", Host="10.1.2.3:8000")
        given = asked(f"{base}/metrics", Host="10.1.2.3:8000", Authorization=f"Bearer {TOKEN}")

    assert refused[0] == 401
    assert given[0] == 200
    assert given[1]["Content-Type"].startswith("text/plain; version=0.0.4")
    assert 'buy_agent_requests_total{code="4xx"} 1' in given[2]


def test_a_run_past_the_cap_is_a_503_that_says_when_to_come_back(tmp_path: Path) -> None:
    StubAgent.captured = {}
    with served(tmp_path, policy=Policy(max_runs=1, sealer=SEALER)) as (base, httpd):
        assert httpd.traffic.admit_run() is None, "a run already going"
        status, headers, answer = asked(f"{base}/api/search", {"request": "headphones"})
        _, _, metrics = asked(f"{base}/metrics")

    assert status == 503
    assert headers["Retry-After"] == "30"
    assert "already running 1 search" in answer["error"]
    assert "request" not in StubAgent.captured, "nothing was run"
    assert 'buy_agent_runs_total{outcome="refused"} 1' in metrics


def test_each_run_is_counted_by_how_it_ended(server: str) -> None:
    post(f"{server}/api/search", {"request": "headphones"})
    StubAgent.result = RuntimeError("boom")
    post(f"{server}/api/search", {"request": "headphones"})

    _, _, metrics = asked(f"{server}/metrics")

    assert 'buy_agent_runs_total{outcome="finished"} 1' in metrics
    assert 'buy_agent_runs_total{outcome="failed"} 1' in metrics
    assert "buy_agent_runs_in_flight 0" in metrics


def test_a_run_comes_back_sealed_and_its_seal_re_sorts_it(server: str) -> None:
    """The round trip the page makes, through JSON both ways: the products as the run
    answered them, and the seal it handed out with them."""
    _, ran = post(f"{server}/api/search", {"request": "headphones"})

    status, again = post(
        f"{server}/api/rank",
        {"products": ran["products"], "sort_by": "price", "seal": ran["seal"]},
    )

    assert ran["seal"] == SEALER.seal([entry.product for entry in RANKED])
    assert status == 200
    assert again["seal"] == ran["seal"], "the same set, in another order"


@pytest.mark.parametrize("path", ["/api/rank", "/api/pay"])
def test_products_the_server_never_sealed_are_refused(server: str, path: str) -> None:
    """A client could otherwise pay, within whatever a mandate allows, for a product it
    made up: the products travel in the body (ADR-0035)."""
    body = {**PAY_BODY, "seal": SEALER.seal([])}

    status, answer = post(f"{server}{path}", body)

    assert (status, answer["field"]) == (409, "products")
    assert "Search again" in answer["error"]


@pytest.fixture
def fixed(tmp_path: Path) -> Iterator[str]:
    """A server other machines reach: it asks only what it was started with."""
    StubAgent.captured = {}
    StubAgent.result = RANKED
    StubAgent.delay = 0.0
    with serving(tmp_path, policy=Policy(fixed_addresses=True, sealer=SEALER)) as base:
        yield base


def test_a_reachable_server_asks_no_model_server_it_was_not_started_with(fixed: str) -> None:
    status, answer = post(
        f"{fixed}/api/search", {"request": "headphones", "base_url": "http://10.0.0.5:11434"}
    )

    assert (status, answer["field"]) == (400, "base_url")
    assert "asks only the Ollama it was started with" in answer["error"]
    assert "request" not in StubAgent.captured


def test_its_own_model_server_is_asked_however_it_is_written(fixed: str) -> None:
    own = providers_module.OLLAMA.base_url

    status, _answer = post(f"{fixed}/api/search", {"request": "headphones", "base_url": own + "/"})

    assert status == 200


def test_a_reachable_server_lists_no_model_server_it_was_not_started_with(
    fixed: str, monkeypatch
) -> None:
    monkeypatch.setattr(
        providers_module.httpx, "get", lambda *_a, **_k: pytest.fail("an address was asked")
    )

    status, answer = get(f"{fixed}/api/models?provider=ollama&base_url=http://10.0.0.5:11434")

    assert status == 200
    assert answer["reachable"] is False
    assert "asks only the Ollama it was started with" in answer["hint"]


def test_a_reachable_server_pays_no_merchant_it_was_not_started_with(fixed: str) -> None:
    body = sealed({**PAY_BODY, "rail": "http", "merchant_url": "http://10.0.0.5/pay"})

    status, answer = post(f"{fixed}/api/pay", body)

    assert (status, answer["field"]) == (400, "merchant_url")
    assert "it was started with none" in answer["error"]


def test_its_own_merchant_is_paid_through(fixed: str) -> None:
    """Past the address, the payment is ``pay_now``'s, approval check and all."""
    body = sealed({**PAY_BODY, "approved": {**PAY_BODY["approved"], "price": 1.0}})

    status, answer = post(f"{fixed}/api/pay", body)

    assert (status, answer["field"]) == (409, "approved")


def test_behind_a_proxy_the_host_is_the_one_the_browser_addressed(tmp_path: Path) -> None:
    """The proxy's own address reaches the socket; the name the page was opened at is
    in the header the proxy sets."""
    named = frozenset({"shop.example"})
    behind = Policy(behind_proxy=True, sealer=SEALER)
    with serving(tmp_path, allowed_hosts=named, policy=behind) as base:
        forwarded = asked(f"{base}/api/config", **{"X-Forwarded-Host": "shop.example, proxy"})
        posted = asked(
            f"{base}/api/rank",
            {"products": [], "seal": SEALER.seal([])},
            Origin="https://shop.example",
            **{"X-Forwarded-Host": "shop.example"},
        )
        direct = asked(f"{base}/api/config")
    with serving(tmp_path, allowed_hosts=named) as base:
        unproxied = asked(f"{base}/api/config", **{"X-Forwarded-Host": "shop.example"})

    assert (forwarded[0], posted[0]) == (200, 200)
    assert direct[0] == 403
    assert unproxied[0] == 403, "anyone can write the header where no proxy does"


def test_the_access_log_says_who_asked_what_and_how_it_went(tmp_path: Path, caplog) -> None:
    logging_policy = Policy(access_log=True, behind_proxy=True, sealer=SEALER)
    with caplog.at_level(logging.INFO, logger="buy_agent.access"):
        with serving(tmp_path, policy=logging_policy) as base:
            status, headers, _ = asked(
                f"{base}/api/config?secret=1",
                **{"X-Request-Id": "abc-123", "X-Forwarded-For": "203.0.113.9, 10.0.0.1"},
            )
            made = asked(f"{base}/api/config")[1]["X-Request-Id"]

    lines = [record for record in caplog.records if record.name == "buy_agent.access"]
    assert status == 200
    assert headers["X-Request-Id"] == "abc-123"
    assert len(made) == 32
    assert '203.0.113.9 "GET /api/config" 200' in lines[0].getMessage()
    assert "abc-123" in lines[0].getMessage()
    assert "secret" not in lines[0].getMessage(), "a query can hold what the shopper typed"
    assert (lines[0].status, lines[0].path, lines[0].request_id) == (  # type: ignore[attr-defined]
        200, "/api/config", "abc-123"
    )


def test_no_access_log_unless_asked(server: str, caplog) -> None:
    with caplog.at_level(logging.INFO, logger="buy_agent.access"):
        get(f"{server}/api/config")

    assert not [record for record in caplog.records if record.name == "buy_agent.access"]


def test_the_stream_tells_a_proxy_not_to_hold_it_back(server: str) -> None:
    reply = raw(server, b"GET /api/search/stream?request=x HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")

    assert "X-Accel-Buffering: no" in reply


def test_a_connection_past_the_cap_is_closed_unanswered(server: str, monkeypatch) -> None:
    monkeypatch.setattr("buy_agent.deployment.MAX_CONNECTIONS", 0)

    try:
        reply = raw(server, b"GET /api/config HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
    except (ConnectionAbortedError, ConnectionResetError):
        # A socket closed with the request still unread may be reset rather than
        # ended, and Windows then aborts the read (WinError 10053) instead of
        # answering it with nothing.
        reply = ""

    assert reply == ""


def test_a_stop_waits_for_the_request_in_flight(tmp_path: Path, caplog) -> None:
    StubAgent.captured = {}
    StubAgent.result = RANKED
    StubAgent.delay = 0.3
    answers: list[int] = []
    with served(tmp_path) as (base, httpd):
        asking = threading.Thread(
            target=lambda: answers.append(post(f"{base}/api/search", {"request": "x"})[0])
        )
        asking.start()
        while not httpd.traffic.runs:
            time.sleep(0.01)
        with caplog.at_level(logging.INFO, logger="buy_agent.server"):
            httpd.drain(10)
        asking.join()

    assert answers == [200]
    assert "Finishing 1 request(s) in flight" in caplog.text
    assert "unanswered" not in caplog.text


def test_a_stop_gives_up_at_its_deadline_and_says_so(tmp_path: Path, caplog) -> None:
    httpd = create_server("127.0.0.1", 0, ui_dir=tmp_path)
    httpd.traffic.begin()
    try:
        with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
            httpd.drain(0)
    finally:
        httpd.server_close()

    assert "Stopped with 1 request(s) still unanswered" in caplog.text


def test_a_second_ctrl_c_stops_the_wait(tmp_path: Path, caplog, monkeypatch) -> None:
    httpd = create_server("127.0.0.1", 0, ui_dir=tmp_path)
    httpd.traffic.begin()

    def interrupted(_seconds: float) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(httpd.traffic, "drain", interrupted)
    try:
        with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
            httpd.drain()
    finally:
        httpd.server_close()

    assert "Stopped with 1 request(s) still unanswered" in caplog.text


def test_sigterm_stops_the_server_cleanly(caplog) -> None:
    """What ``docker stop`` and an orchestrator send: 0, having drained."""
    httpd = FakeHttpd(on_serve=server_module.Terminated())

    with caplog.at_level(logging.INFO, logger="buy_agent.server"):
        assert server_module.serve_until_interrupted(httpd) == 0  # type: ignore[arg-type]

    assert httpd.closed and httpd.drained
    assert "Asked to stop." in caplog.text


def test_ctrl_c_drains_too(caplog) -> None:
    httpd = FakeHttpd(on_serve=KeyboardInterrupt())

    assert server_module.serve_until_interrupted(httpd) == 130  # type: ignore[arg-type]

    assert httpd.drained


@pytest.fixture
def started(monkeypatch, tmp_path: Path) -> dict[str, Any]:
    """What ``main`` builds the server with, without binding one."""
    built: dict[str, Any] = {"cameras": []}

    def remember(*args: Any, **kwargs: Any) -> FakeHttpd:
        built.update(args=args, **kwargs)
        return FakeHttpd()

    monkeypatch.setattr(server_module, "create_server", remember)
    monkeypatch.setattr(server_module, "camera_for", lambda host: built["cameras"].append(host))
    built["ui_dir"] = ["--ui-dir", str(tmp_path)]
    return built


def test_the_server_is_deployed_from_its_environment(monkeypatch, started) -> None:
    """An image's command line is the one place an operator cannot reach."""
    monkeypatch.setenv("BUY_AGENT_HOST", "localhost")
    monkeypatch.setenv("BUY_AGENT_PORT", "8123")
    monkeypatch.setenv("BUY_AGENT_ALLOWED_HOSTS", "a.example, b.example")
    monkeypatch.setenv("BUY_AGENT_MAX_RUNS", "2")
    monkeypatch.setenv("BUY_AGENT_ACCESS_LOG", "yes")

    assert main([*started["ui_dir"], "--allowed-host", "c.example"]) == 0

    assert started["args"] == ("localhost", 8123)
    assert started["allowed_hosts"] == _LOOPBACK_HOSTS | {"a.example", "b.example", "c.example"}
    policy = started["policy"]
    assert (policy.max_runs, policy.access_log, policy.behind_proxy) == (2, True, False)
    assert policy.fixed_addresses is False, "loopback, and nobody's proxy"


def test_a_public_bind_asks_only_its_own_addresses_and_warns_without_a_token(
    started, caplog
) -> None:
    with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
        main([*started["ui_dir"], "--host", "0.0.0.0"])

    assert started["policy"].fixed_addresses is True
    assert "no $BUY_AGENT_API_TOKEN" in caplog.text


def test_a_token_is_asked_for_and_keys_the_seal(monkeypatch, started, caplog) -> None:
    """Keyed off the token, replicas behind one address agree on a run's seal."""
    monkeypatch.setenv("BUY_AGENT_API_TOKEN", TOKEN)

    with caplog.at_level(logging.WARNING, logger="buy_agent.server"):
        main([*started["ui_dir"], "--host", "0.0.0.0"])

    policy = started["policy"]
    assert policy.token == TOKEN
    assert policy.sealer == Sealer.keyed_by(TOKEN)
    assert "API_TOKEN" not in caplog.text


def test_a_token_too_short_to_keep_anybody_out_is_refused(monkeypatch, started, caplog) -> None:
    monkeypatch.setenv("BUY_AGENT_API_TOKEN", "hunter2")

    with caplog.at_level(logging.ERROR, logger="buy_agent.server"):
        assert main(started["ui_dir"]) == 1

    assert "$BUY_AGENT_API_TOKEN is 7 characters long" in caplog.text
    assert "args" not in started, "nothing was bound"


def test_behind_a_proxy_it_takes_no_pictures_and_asks_only_its_own(started) -> None:
    """A loopback bind behind a proxy is anybody's, and so would its camera be."""
    main([*started["ui_dir"], "--behind-proxy"])

    assert started["cameras"] == []
    assert started["camera"] is None
    assert (started["policy"].behind_proxy, started["policy"].fixed_addresses) == (True, True)


def test_json_lines_are_asked_for_by_the_environment(monkeypatch, started) -> None:
    configured: list[dict[str, Any]] = []
    monkeypatch.setenv("BUY_AGENT_LOG_FORMAT", "json")
    monkeypatch.setattr(server_module, "configure_logging", lambda **kwargs: configured.append(kwargs))

    main(started["ui_dir"])

    assert configured == [{"verbose": False, "json_lines": True}]


@pytest.mark.parametrize(
    ("variable", "value", "says"),
    [
        ("BUY_AGENT_LOG_FORMAT", "yaml", "must be one of text, json; got 'yaml'"),
        ("BUY_AGENT_MAX_RUNS", "0", "must be between 1 and 64; got 0"),
        ("BUY_AGENT_MAX_RUNS", "lots", "must be a whole number; got 'lots'"),
        ("BUY_AGENT_PORT", "http", "must be a whole number; got 'http'"),
        # Kubernetes' service link for a Service named buy-agent (ADR-0093).
        (
            "BUY_AGENT_PORT",
            "tcp://10.43.53.197:8000",
            "got 'tcp://10.43.53.197:8000', which Kubernetes sets for a Service named "
            "buy-agent: set enableServiceLinks: false on the pod",
        ),
    ],
)
def test_a_misspelt_variable_is_a_usage_error(
    monkeypatch, capsys, variable: str, value: str, says: str
) -> None:
    """argparse reads a string default as if it were typed, refusal and all."""
    monkeypatch.setenv(variable, value)

    with pytest.raises(SystemExit) as exit_code:
        main([])

    assert exit_code.value.code == 2
    assert says in capsys.readouterr().err


def test_a_stop_with_nothing_in_flight_says_nothing(tmp_path: Path, caplog) -> None:
    httpd = create_server("127.0.0.1", 0, ui_dir=tmp_path)
    try:
        with caplog.at_level(logging.INFO, logger="buy_agent.server"):
            httpd.drain()
    finally:
        httpd.server_close()

    assert caplog.text == ""
    assert httpd.traffic.draining
