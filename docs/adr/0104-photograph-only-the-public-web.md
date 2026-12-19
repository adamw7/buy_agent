# ADR-0104: Photograph only the public web, as fetching reads it

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

[ADR-0092](0092-deploy-the-server-for-more-than-one-machine.md) keeps fetching on the
public web: `fetch` refuses a private address, for the first URL and every redirect,
and `CLAUDE.md` adds that any new reader of a web URL goes through the same check. The
camera
([ADR-0065](0065-photograph-each-products-page-from-a-server-bound-to-this-machine.md))
is such a reader and did not. `api.screenshot` checked only that the address was
`http` or `https` with a host, and the browser went wherever the page led.

A search hit can name a private address: an engine indexes what it is shown, and a page
can point anywhere. Fetching refuses that hit, but the hit stays a result, and
`attribute_sources` links a product to the first result naming it, which can be that
hit by its title and snippet alone. The card then asked for a picture of
`http://192.168.1.1/`, and a loopback server's Chromium, on the shopper's network,
opened the router's page and drew it on the card. A public page could do the same
through an image, a frame or a redirect.

The camera runs only on a loopback bind, for the page served from it, so whoever sees
the picture could open the link themselves. That narrows who gets the picture, not
whether a page found on the web gets to have this machine open its network.

Two modules could not share `fetch.on_the_public_web` where it was: only `agent.py` may
import `fetch`, where the suite patches it, and `screenshots.py` knows nothing of the
package.

## Decision

**Which address a page may be read from is decided once, in `addresses.py`**, a domain
module of pure functions with no I/O: `on_the_public_web(host)` (moved from `fetch`,
unchanged), `public_page(url)` for what may be fetched, linked to and photographed, and
`stays_on_the_public_web(url)` for what a page may ask for while it draws itself, which
also lets through `data:`, `blob:` and `about:`, since they reach no address.

**A picture is taken only of a page on the public web, and only of what it drew from
there.**

- `api.screenshot` refuses an address `public_page` does not admit, 400, before the
  browser is asked.
- `screenshots.Chromium` is handed `admits` and routes every request a page makes
  through it: one it refuses is aborted before it goes. `api.public_camera` builds the
  server's camera with `stays_on_the_public_web`, so the seam keeps knowing nothing of
  the package.
- Playwright never routes a redirect, only the request that led to it. A redirect
  `admits` refuses is heard of through the page's `request` event, and the picture is
  refused (a 502): it may show what the redirect reached.

## Consequences

A card no longer shows a page on the shopper's own network, however the link or the
page it opens reaches for one.

What it costs:

- **A redirect off the public web is requested before it is refused.** The picture
  never leaves the server, but the request has gone, as it would from the shopper's own
  browser following the card's link. Routing a redirect would mean fetching every
  request outside the browser, which changes what a shop serves it.
- **A public name resolving to a private address is not caught**, as ADR-0092 says of
  fetching: nothing here resolves names.
- **A page that draws with something on a private address** is photographed without
  it, as it would look from outside the shopper's network.

The obligations:

- **Every reader of a web URL asks `addresses`**: `fetch` for the first URL and each
  redirect, the camera for each request and redirect. A new reader goes through it
  too, and a new kind of address is decided there, tested in `tests/test_addresses.py`.
- **`screenshots.py` is told what it may reach and knows no rule itself**
  (`tests/test_architecture.py`), so `Chromium` and `Camera` take what they need
  (`admits=`, `launch=`), and `tests/test_screenshots.py` drives both with stand-ins.
- **`server.py` names no domain module**, so the camera is built in `api.py`
  (`public_camera`), which `server.camera_for` returns.
