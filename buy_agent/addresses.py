"""Which addresses a page may be read from: the public web, never this machine or its
network (ADR-0092, ADR-0104). Decided from the address alone; no I/O."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

#: Names only a private network answers to, beside a name of one label (``ollama``):
#: a search result is a page on the public web, and these never are (ADR-0092).
_PRIVATE_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet")
#: A label an address may be spelt in that ``ipaddress`` does not read: ``0x7f``, ``0177``.
_NUMERIC_LABEL = re.compile(r"0x[0-9a-f]*|[0-9]+", re.IGNORECASE)
#: NAT64's well-known prefix (RFC 6052): a gateway connects to the IPv4 address in its last
#: 32 bits, which ``is_global`` never reads -- it judges the prefix, which is global.
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
#: The deprecated IPv4-compatible form (RFC 4291), ``::127.0.0.1``: ``is_global`` judges
#: it as IPv6 and passes it, so it is read as the IPv4 address it spells. Holds ``::``
#: and ``::1`` too, which read as 0.0.0.0 and 0.0.0.1, neither global.
_IPV4_COMPATIBLE = ipaddress.IPv6Network("::/96")

#: What a page is written in: what a card links to and a picture is taken of.
_PAGE_SCHEMES = frozenset({"http", "https"})
#: What a page may also ask for over the network as it draws itself.
_NETWORK_SCHEMES = _PAGE_SCHEMES | {"ws", "wss"}
#: What a page draws from itself, which reaches no address: an inline image, a blob it
#: made, an empty frame.
_LOCAL_SCHEMES = frozenset({"data", "blob", "about"})


def on_the_public_web(host: str) -> bool:
    """Whether a host could be a page on the public web: not an address on a private
    network or this machine, however it is spelt, and not a name only one answers to. A
    public name resolving to a private address is not caught here (ADR-0092)."""
    name = host.strip().rstrip(".").lower()
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        pass
    else:
        if address in _NAT64 or address in _IPV4_COMPATIBLE:
            address = ipaddress.IPv4Address(int(address) & 0xFFFF_FFFF)
        return address.is_global
    labels = name.split(".")
    if len(labels) < 2 or name.endswith(_PRIVATE_SUFFIXES) or name == "localhost":
        return False
    # ``0x7f.1`` and ``2130706433`` are 127.0.0.1 to a resolver, if not to ``ipaddress``.
    return not all(_NUMERIC_LABEL.fullmatch(label) for label in labels)


def public_page(url: str) -> bool:
    """Whether ``url`` is a web page on the public web: http or https, with a host
    :func:`on_the_public_web` admits. Not a ``file:`` URL, which would show this
    machine's disk, nor an unparseable one (ADR-0065, ADR-0104)."""
    return _on_the_public_web_in(url, _PAGE_SCHEMES)


def stays_on_the_public_web(url: str) -> bool:
    """Whether a page drawing itself may ask for ``url``: an address on the public web,
    or what reaches no address at all (``data:``, ``blob:``). Anything else -- a private
    address, a ``file:`` URL, a scheme of its own -- is refused (ADR-0104)."""
    return _on_the_public_web_in(url, _NETWORK_SCHEMES, unless=_LOCAL_SCHEMES)


def _on_the_public_web_in(
    url: str, schemes: frozenset[str], *, unless: frozenset[str] = frozenset()
) -> bool:
    """Whether ``url`` is written in one of ``schemes`` with a host on the public web,
    or in one of ``unless``, which reach no host."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme in unless:
        return True
    return parts.scheme in schemes and bool(host) and on_the_public_web(host or "")
