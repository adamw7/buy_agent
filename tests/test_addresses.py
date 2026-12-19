"""Which addresses a page may be read from: the public web, and nothing behind it
(ADR-0092, ADR-0104)."""

from __future__ import annotations

import pytest

from buy_agent.addresses import on_the_public_web, public_page, stays_on_the_public_web

# -- a host --------------------------------------------------------------------


@pytest.mark.parametrize(
    "host",
    ["shop.example", "www.amazon.co.uk", "8.8.8.8", "2606:4700:4700::1111", "bad.cafe",
     "xn--bcher-kva.example", "shop.example.", "64:ff9b::808:808"],
)
def test_a_page_on_the_public_web_is_fetched(host: str) -> None:
    assert on_the_public_web(host)


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1",
        "::ffff:127.0.0.1", "fd00::1", "0.0.0.0", "localhost", "LOCALHOST.",
        "ollama", "searxng", "app.localhost", "printer.local", "metadata.google.internal",
        "nas.lan", "router.home.arpa", "wiki.intranet", "2130706433", "0x7f.1",
        "0177.0.0.1", "127.1", "",
        # NAT64's prefix is global, and the gateway behind it connects to what it holds.
        "64:ff9b::7f00:1", "64:ff9b::a00:5", "64:ff9b::169.254.169.254",
        # The IPv4-compatible form, which ``is_global`` reads as IPv6 and passes.
        "::127.0.0.1", "::a00:5", "::169.254.169.254", "::",
    ],
)
def test_an_address_behind_the_public_web_is_not(host: str) -> None:
    """A search result names a page anybody can open; one naming this machine, its
    network or the cloud's metadata service is a page somebody wants this server to
    read for them -- however the address is spelt."""
    assert not on_the_public_web(host)


# -- a page, and what it draws with (ADR-0104) ------------------------------------


@pytest.mark.parametrize(
    "url", ["https://shop.example/xm5", "http://shop.example/xm5", "HTTPS://Shop.Example/"]
)
def test_a_page_on_the_public_web_is_a_page(url: str) -> None:
    """Plenty of shops still answer on plain http, and the card links to them."""
    assert public_page(url)
    assert stays_on_the_public_web(url)


@pytest.mark.parametrize(
    "url",
    [
        # A search hit's link, which fetching refused and the card still carried.
        "http://192.168.1.1/",
        "http://localhost:11434/api/tags",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]:8000/",
        # This machine's own disk, which a browser that will draw anything draws too.
        "file:///etc/passwd",
        "javascript:alert(1)",
        "chrome://settings",
        "https://",
        "http://[shop.example/xm5",
        "",
    ],
)
def test_an_address_off_the_public_web_is_neither(url: str) -> None:
    assert not public_page(url)
    assert not stays_on_the_public_web(url)


@pytest.mark.parametrize(
    "url", ["data:image/png;base64,iVBORw0K", "blob:https://shop.example/1f2e", "about:blank"]
)
def test_what_a_page_draws_from_itself_reaches_no_address_and_is_no_page(url: str) -> None:
    """An inline image or a blob a page made goes nowhere, so a page may draw with it;
    it is still nothing to link to or photograph."""
    assert stays_on_the_public_web(url)
    assert not public_page(url)


@pytest.mark.parametrize(
    ("url", "admitted"),
    [("wss://shop.example/live", True), ("ws://localhost:8000/", False)],
)
def test_a_socket_a_page_opens_is_asked_as_its_host_is(url: str, admitted: bool) -> None:
    assert stays_on_the_public_web(url) is admitted
    assert not public_page(url)
