# ADR-0105: Install only the headless shell for the browser job

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

[ADR-0087](0087-open-the-build-in-a-browser-before-a-merge.md) put the build in a real
Chromium before every merge, in a third job of `ci.yml` that installs the headless shell
`screenshots.INSTALL` names "with `--with-deps` for the libraries a Linux runner lacks".
Everything else it decided still stands. That clause is what has changed.

The jobs' own logs say what `--with-deps` does on today's runners. On Linux, every
library the headless shell links against is already on the image ("already the newest
version", for each one), because the image carries Google Chrome. What the flag adds is
an `apt-get update`, nine font packages (Japanese, Chinese, Thai, Unifont, X11's
Cyrillic) and a point release of pango, then man-db's triggers: 10 to 27 seconds of the
step, against 4 for the browser itself. On Windows it enables the Media Foundation
feature, which took 2 minutes 20 seconds of a 2 minute 24 second step; the browser
took 4. The tests read one CSS custom property and the page's text. They play no media
and need no font beyond the one the page asks for.

The browser job is the last link of the chain a pull request waits on, `ui` then
`browser`, which was 30 to 50 seconds longer than the Python job running beside it. On a
weekly or dispatched run, Windows' Media Foundation made the browser job alone longer
than every other job together.

## Decision

**The browser job runs `screenshots.INSTALL`'s commands as written**, the ones a person
is told to run: `python -m playwright install --only-shell chromium`, with no
`--with-deps`, on both runners.

What stands of ADR-0087: `browser/` opens the build in a real Chromium behind the real
server and its policy; it sits outside `testpaths`; `ci.yml` runs it in a `browser` job
on every push and pull request, after the `ui` job, opening the build that job kept;
Windows joins weekly; `BUY_AGENT_REQUIRE_BROWSER` turns a missing build or browser into
a failure; the preflight script runs it after the UI's steps.

Considered and not done:

- **Caching the browser** (`ms-playwright`, keyed on the Playwright pin). Downloading it
  is four seconds on either runner, about what restoring a cache costs.
- **Starting the browser job beside the `ui` job**, building the UI itself. It would
  take the job's own setup, about 25 seconds, off the critical path, but the page tested
  would no longer be the one whose specs, lint and type check just passed, which is the
  point ADR-0087 makes of waiting.
- **Looking `python` up in the preflight script as a program**
  (`Get-Command -CommandType Application`), to spare PowerShell a search of every module
  on a fresh runner. The gap before the script's first check was 1 to 7 seconds before
  and after, in jobs that look nothing up as much as in those that do: it is PowerShell
  starting cold on Linux, and the lookup is not part of it.

## Consequences

On one dispatched run of each runner, the Chromium step fell from 10-27 seconds to 4 on
Linux and from 144 to 7 on Windows. The Linux browser job fell from 43-59 seconds to 36.
The whole weekly run, Windows included, fell from 4 minutes 35 seconds to 2 minutes 30.

What it costs: an image that drops a library the headless shell links against fails the
browser job, where the flag would have installed it. That failure is loud, since
`BUY_AGENT_REQUIRE_BROWSER` refuses to skip, and is fixed by installing that library,
not by bringing back every font.

What it obliges:

- **The browser job's install is `screenshots.INSTALL`'s**, so CI installs what the
  camera's own message, the setup script and README tell a person to, and no more
  (`test_the_browser_job_installs_the_browser_a_person_is_told_to`).
- The rest of ADR-0087's obligations carry over unchanged, held by the tests it names.
