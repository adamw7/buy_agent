"""A picture of the page a product card links to (ADR-0065): the only module
importing Playwright. Its sync objects belong to their thread, so one worker owns a
headless Chromium, launched on first use and closed when idle, and request threads
queue jobs for it."""

from __future__ import annotations

import logging
import queue
import threading
from concurrent.futures import Future
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)

INSTALL = (
    "pip install -r requirements-screenshots.txt && "
    "python -m playwright install --only-shell chromium"
)

VIEWPORT = {"width": 1280, "height": 800}
#: A 640 x 400 picture: twice the card's size, for high-density screens.
SCALE = 0.5
QUALITY = 70
LOAD_SECONDS = 15.0
#: Further time to finish loading before shooting whatever is drawn.
SETTLE_SECONDS = 3.0
IDLE_SECONDS = 60.0
#: Queued jobs included: ten pages with room to spare.
WAIT_SECONDS = 240.0

#: Shops refuse "HeadlessChrome"; duplicated from ``fetch``, as this seam imports nothing.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)


class ScreenshotError(Exception):
    """A picture that could not be taken, and why."""


class Browser(Protocol):
    """What the camera needs."""

    def shoot(self, url: str) -> bytes: ...

    def close(self) -> None: ...


def _sync_api() -> Any:
    try:
        # Deferred: the library is optional, and importing it is the check.
        # pylint: disable-next=import-outside-toplevel
        from playwright import sync_api
    except ImportError as exc:
        raise ScreenshotError(
            f"Screenshots need Playwright, which is not installed. Install it with:  {INSTALL}"
        ) from exc
    return sync_api


def available() -> bool:
    """Whether Playwright is installed (the browser is found out at launch)."""
    try:
        _sync_api()
    except ScreenshotError:
        return False
    return True


def _first_line(exc: Exception) -> str:
    """A Playwright error without its call log."""
    return (str(exc).strip().splitlines() or [type(exc).__name__])[0]


class Chromium:
    """Playwright's headless Chromium, for the one thread that launched it. ``admits``
    says which addresses a page may reach (ADR-0104): this seam knows none itself."""

    def __init__(self, *, admits: Callable[[str], bool]) -> None:
        self._admits = admits
        api = _sync_api()
        self._error: type[Exception] = api.Error
        self._timeout: type[Exception] = api.TimeoutError
        self._playwright = api.sync_playwright().start()
        try:
            self._browser = self._playwright.chromium.launch()
            self._context = self._browser.new_context(
                viewport=VIEWPORT, device_scale_factor=SCALE, user_agent=USER_AGENT
            )
            # Every request a page makes, its own address first, is asked before it goes.
            self._context.route("**/*", self._only_admitted)
        except self._error as exc:
            self._playwright.stop()
            raise ScreenshotError(
                f"Could not start a browser to take screenshots with ({_first_line(exc)}). "
                f"If it is not installed:  {INSTALL}"
            ) from exc

    def shoot(self, url: str) -> bytes:
        page = self._context.new_page()
        # A redirect is never routed, so where one led is only heard of, and then the
        # picture is refused: it may show what it reached (ADR-0104).
        strayed: list[str] = []
        page.on("request", partial(self._note_redirect, strayed))
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=LOAD_SECONDS * 1000)
            # An error page would misrepresent a link that works in a real browser.
            if response is not None and response.status >= 400:
                raise ScreenshotError(f"{url} answered {response.status}")
            try:
                page.wait_for_load_state("load", timeout=SETTLE_SECONDS * 1000)
            except self._timeout:
                logger.debug("%s was still loading; photographing what it has drawn", url)
            picture: bytes = page.screenshot(type="jpeg", quality=QUALITY)
            if strayed:
                raise ScreenshotError(f"{url} led to {strayed[0]}, which it may not reach")
            return picture
        except self._error as exc:
            raise ScreenshotError(f"Could not photograph {url}: {_first_line(exc)}") from exc
        finally:
            page.close()

    def _only_admitted(self, route: Any) -> None:
        """A request ``admits`` refuses never goes; any other goes as it was."""
        if self._admits(route.request.url):
            route.continue_()
        else:
            logger.debug("Refused %s to a page being photographed", route.request.url)
            route.abort("blockedbyclient")

    def _note_redirect(self, strayed: list[str], request: Any) -> None:
        """Note a redirect ``admits`` refuses, which routing never asked about."""
        if request.redirected_from is not None and not self._admits(request.url):
            strayed.append(request.url)

    def close(self) -> None:
        try:
            self._browser.close()
        finally:
            self._playwright.stop()


class _Job(NamedTuple):
    """One picture asked for, and where the thread waiting on it is told."""

    url: str
    picture: Future[bytes]


class Camera:
    """Takes pictures of pages, one at a time, in the browser ``launch`` starts: a
    :class:`Chromium` told what it may reach, or a test's stand-in."""

    def __init__(
        self,
        *,
        launch: Callable[[], Browser],
        idle: float = IDLE_SECONDS,
        wait: float = WAIT_SECONDS,
    ) -> None:
        self._launch = launch
        self._idle = idle
        self._wait = wait
        self._jobs: queue.Queue[_Job | None] = queue.Queue()
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None

    def shoot(self, url: str) -> bytes:
        """A JPEG of the page at ``url``, after any queued ahead of it."""
        job = _Job(url, Future())
        with self._lock:
            self._jobs.put(job)
            if self._worker is None:
                self._worker = threading.Thread(
                    target=self._work, name="buy_agent-camera", daemon=True
                )
                self._worker.start()
        try:
            return job.picture.result(timeout=self._wait)
        except TimeoutError as exc:
            raise ScreenshotError(f"No picture of {url} after {self._wait:.0f} seconds") from exc

    def close(self) -> None:
        with self._lock:
            worker = self._worker
            if worker is None:
                return
            self._jobs.put(None)
        worker.join(timeout=self._wait)

    def _work(self) -> None:
        browser: Browser | None = None
        try:
            while (job := self._next()) is not None:
                browser = self._take(job, browser)
        finally:
            with self._lock:
                # Also on an unplanned exit, so the next job starts a new worker.
                if self._worker is threading.current_thread():
                    self._worker = None
            if browser is not None:
                _let_go(browser)

    def _next(self) -> _Job | None:
        """The next job, or ``None`` once idle: decided under :meth:`shoot`'s lock, so
        no job lands on a queue nobody reads."""
        try:
            return self._jobs.get(timeout=self._idle)
        except queue.Empty:
            with self._lock:
                try:
                    return self._jobs.get_nowait()
                except queue.Empty:
                    self._worker = None
                    return None

    def _take(self, job: _Job, browser: Browser | None) -> Browser | None:
        """Answer one job; return the browser to keep using."""
        try:
            if browser is None:
                browser = self._launch()
            job.picture.set_result(browser.shoot(job.url))
        except ScreenshotError as exc:
            logger.debug("%s", exc)
            job.picture.set_exception(exc)
        # An unexpected failure: discard this browser; the next job launches another.
        # pylint: disable-next=broad-exception-caught
        except Exception as exc:
            logger.warning("The screenshot browser failed: %s", _first_line(exc))
            failure = ScreenshotError(f"Could not photograph {job.url}: {_first_line(exc)}")
            job.picture.set_exception(failure)
            if browser is not None:
                _let_go(browser)
            return None
        return browser


def _let_go(browser: Browser) -> None:
    try:
        browser.close()
    # A crashed browser has nothing to close; log and move on.
    # pylint: disable-next=broad-exception-caught
    except Exception as exc:
        logger.debug("Closing the screenshot browser failed: %s", _first_line(exc))
