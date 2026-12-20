import { TestBed } from '@angular/core/testing';
import { afterEach, vi } from 'vitest';

import { accessibilityProblems } from '../a11y';
import { ProgressLog, duration, logFilename, transcript } from './progress-log';
import type { LogLine } from '../agent.types';

const LINES: LogLine[] = [
  {
    time: '18:12:17',
    level: 'INFO',
    logger: 'buy_agent.agent',
    message: 'Refined search query: kettle price',
  },
  {
    time: '18:12:20',
    level: 'WARNING',
    logger: 'buy_agent.fetch',
    message: 'Got usable page text from 8 of 10',
  },
];

async function render(
  lines: LogLine[],
  running = false,
  failure: string | null = null,
  doing: string | null = null,
): Promise<HTMLElement> {
  const fixture = TestBed.createComponent(ProgressLog);
  fixture.componentRef.setInput('lines', lines);
  fixture.componentRef.setInput('running', running);
  fixture.componentRef.setInput('failure', failure);
  fixture.componentRef.setInput('doing', doing);
  await fixture.whenStable();
  return fixture.nativeElement as HTMLElement;
}

/**
 * Catch the download instead of performing it. jsdom has neither object URLs nor navigation, so the
 * two ends of the browser's save-a-file dance are stubbed: what the test wants is the blob that
 * went in and the name the link asked for.
 */
function interceptDownload(): { saved: () => HTMLAnchorElement; blobs: Blob[] } {
  const blobs: Blob[] = [];
  const links: HTMLAnchorElement[] = [];
  const revoked: string[] = [];

  vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => {
    blobs.push(blob as Blob);
    return `blob:log-${blobs.length}`;
  });
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation((href) => void revoked.push(href));
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    links.push(this);
  });

  return {
    blobs,
    saved: () => {
      // Still holding the URL: it is given back a turn later, not in the one the click happened in,
      // where revoking it can cancel the transfer.
      expect(revoked).toEqual([]);
      return links[links.length - 1];
    },
  };
}

describe('ProgressLog', () => {
  it('shows the agent lines with the package prefix trimmed off', async () => {
    const log = await render(LINES);
    const rows = log.querySelectorAll('.line');
    expect(rows).toHaveLength(2);
    expect(rows[0].querySelector('.source')!.textContent!.trim()).toBe('agent');
    expect(rows[0].textContent).toContain('Refined search query');
  });

  it('marks the levels that mean something went sideways', async () => {
    const rows = (await render(LINES)).querySelectorAll('.line');
    expect(rows[0].classList).not.toContain('warn');
    expect(rows[1].classList).toContain('warn');
  });

  it('names those levels as well as colouring them', async () => {
    /* One of the two promises no rule of axe's states, which is why it is
       asserted here instead: a colour is nothing at all to a reader who cannot
       see it, and the level was the whole of what the colour was saying. The
       file this panel hands over has had the level in every line all along. */
    const rows = (await render(LINES)).querySelectorAll('.line');
    expect(rows[0].querySelector('.level')).toBeNull();
    expect(rows[1].querySelector('.level')!.textContent).toBe('WARNING');
  });

  it('is a panel an assistive technology can follow and read', async () => {
    /* A run takes a minute and this panel is the only thing saying it is still
       going, so the lines land in a live region rather than only on the screen. */
    const log = await render(LINES, false, 'Could not reach Ollama');
    const region = log.querySelector('.scroller')!;

    expect(region.getAttribute('role')).toBe('log');
    expect(region.getAttribute('aria-live')).toBe('polite');
    expect(await accessibilityProblems(log)).toEqual([]);
  });

  it('says it is working before the first line arrives', async () => {
    const log = await render([], true);
    expect(log.textContent).toContain('working');
    expect(log.querySelector('.idle')).not.toBeNull();
  });

  it("says which step is under way in Python's words, in place of working", async () => {
    // Extraction logs nothing for minutes: the pill is what says the run is on it.
    const log = await render(LINES, true, null, 'reading out the products');
    const pill = log.querySelector('.pill.working')!;
    expect(pill.textContent).toContain('reading out the products · ');
    expect(pill.textContent).not.toContain('working');
  });

  it('says nothing of the step once the run is over', async () => {
    const log = await render(LINES, false, null, 'ranking');
    expect(log.querySelector('.pill')!.textContent).not.toContain('ranking');
  });

  it('holds the height it will grow to while a run is going, and only then', async () => {
    /* So the page can scroll it into view whole from its first line: growing a line
       at a time, it crept back under the fold newest lines first. jsdom lays nothing
       out, so what is asserted is the state the stylesheet sizes it by. */
    expect((await render(LINES, true)).querySelector('.log')!.classList).toContain('running');
    expect((await render(LINES)).querySelector('.log')!.classList).not.toContain('running');
  });

  it('folds once the run has found something, leaving the results under the form', async () => {
    /* A real run logs dozens of lines into a 260px panel, which stayed open over the
       results it had finished finding; on a phone it filled the screen. */
    const fixture = TestBed.createComponent(ProgressLog);
    fixture.componentRef.setInput('lines', LINES);
    fixture.componentRef.setInput('found', true);
    await fixture.whenStable();
    const log = fixture.nativeElement as HTMLElement;
    const lines = log.querySelector<HTMLElement>('[role="log"]')!;
    const toggle = log.querySelector<HTMLButtonElement>('.toggle')!;

    expect(lines.hidden).toBe(true);
    expect(log.querySelector('.log')!.classList).toContain('folded');
    // Still counted, so the fold says what is in it.
    expect(log.querySelector('.pill')!.textContent).toContain('2 lines');
    expect(toggle.textContent).toContain('Show log');
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(toggle.getAttribute('aria-controls')).toBe(lines.id);

    toggle.click();
    await fixture.whenStable();
    expect(lines.hidden).toBe(false);
    expect(toggle.textContent).toContain('Hide log');
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(await accessibilityProblems(log)).toEqual([]);

    // Opened is the reader's: the same run's results coming back re-sorted leave it.
    fixture.componentRef.setInput('found', true);
    await fixture.whenStable();
    expect(lines.hidden).toBe(false);

    // The next run starts open again, and folds again once it finds something.
    fixture.componentRef.setInput('found', false);
    await fixture.whenStable();
    expect(lines.hidden).toBe(false);
    expect(log.querySelector('.toggle')).toBeNull();
    fixture.componentRef.setInput('found', true);
    await fixture.whenStable();
    expect(lines.hidden).toBe(true);
  });

  it('stays open, with nothing to fold it, where the run found nothing', async () => {
    /* Its lines are what say which step left nothing. */
    const log = await render(LINES);
    expect(log.querySelector<HTMLElement>('[role="log"]')!.hidden).toBe(false);
    expect(log.querySelector('.toggle')).toBeNull();
  });

  it('counts the lines once the run is over', async () => {
    expect((await render(LINES)).querySelector('.pill')!.textContent).toContain('2 lines');
  });

  it('counts the wait out while the slow step is saying nothing', async () => {
    /* Extraction logs nothing at all for as long as it takes, so without this
       the panel is a frozen list of lines under a pulsing dot -- with no way to
       tell a model still thinking from one that has stopped answering. */
    // The clock and the ticker only: Angular's own scheduler runs on timeouts
    // and microtasks, and freezing those hangs `whenStable` rather than the run.
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] });
    try {
      const fixture = TestBed.createComponent(ProgressLog);
      fixture.componentRef.setInput('lines', LINES);
      fixture.componentRef.setInput('running', true);
      await fixture.whenStable();
      const page = fixture.nativeElement as HTMLElement;

      expect(page.querySelector('.pill')!.textContent).toContain('working · 0s');

      await vi.advanceTimersByTimeAsync(75_000);
      await fixture.whenStable();
      expect(page.querySelector('.pill')!.textContent).toContain('working · 1m 15s');

      // Stopped, the clock stops with it and the total stays on the panel: how
      // long a run took is the question the next one is planned against.
      fixture.componentRef.setInput('running', false);
      await fixture.whenStable();
      await vi.advanceTimersByTimeAsync(30_000);
      await fixture.whenStable();
      expect(page.querySelector('.pill')!.textContent).toContain('2 lines · 1m 15s');
    } finally {
      vi.useRealTimers();
    }
  });

  it('counts one line in the singular', async () => {
    /* The reading this pill gets whenever a run is refused before it starts: one
       line in the panel, and the header beside it already says "4 models" and
       "1 model" correctly. */
    expect((await render(LINES.slice(0, 1))).querySelector('.pill')!.textContent).toContain(
      '1 line',
    );
    expect((await render(LINES)).querySelector('.pill')!.textContent).toContain('2 lines');
    expect((await render([])).querySelector('.pill')!.textContent).toContain('0 lines');
  });

  it('stops its clock when the panel goes away', async () => {
    /* A ticker that outlives the component it was drawing ticks for the life of
       the tab -- and this one is started again by every run. */
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] });
    try {
      const fixture = TestBed.createComponent(ProgressLog);
      fixture.componentRef.setInput('lines', LINES);
      fixture.componentRef.setInput('running', true);
      await fixture.whenStable();
      expect(vi.getTimerCount()).toBe(1);

      fixture.destroy();
      // A frame first: jsdom's `requestAnimationFrame` is a `setInterval`, and
      // Angular queues a frame on its way out of a view, so counting every timer
      // here counts that one too. Letting it run leaves the ticker as the only
      // thing that could still be pending -- which is what this is about.
      await vi.advanceTimersByTimeAsync(1_000);
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it('says a wait the way somebody waiting would', () => {
    expect(duration(0)).toBe('0s');
    expect(duration(8_400)).toBe('8s');
    expect(duration(59_600)).toBe('1m 0s');
    expect(duration(134_000)).toBe('2m 14s');
    // A clock corrected mid-run is the only way this goes backwards, and a
    // negative wait is not a thing to put on screen.
    expect(duration(-5_000)).toBe('0s');
  });

  it('stops promising a first step once the run is over', async () => {
    /* A run refused before it starts -- a region the server will not take --
       logs nothing at all, and "Waiting for the first step…" under the banner
       explaining that says something is still coming. Nothing is. */
    expect((await render([], true)).querySelector('.idle')!.textContent).toContain(
      'Waiting for the first step',
    );
    expect((await render([], false)).querySelector('.idle')!.textContent).toContain(
      'ended before it logged anything',
    );
  });

  it('shows the time Python logged each line at', async () => {
    const rows = (await render(LINES)).querySelectorAll('.line');
    expect(rows[0].querySelector('.at')!.textContent!.trim()).toBe('18:12:17');
    expect(rows[1].querySelector('.at')!.textContent!.trim()).toBe('18:12:20');
  });
});

describe('ProgressLog scrolling', () => {
  /** Give the panel a real overflow, which jsdom lays nothing out to produce. */
  function measure(element: HTMLElement, scrollTop: number): void {
    for (const [name, value] of Object.entries({
      scrollHeight: 900,
      clientHeight: 300,
    })) {
      Object.defineProperty(element, name, { value, configurable: true });
    }
    let position = scrollTop;
    Object.defineProperty(element, 'scrollTop', {
      configurable: true,
      get: () => position,
      set: (value: number) => void (position = value),
    });
  }

  async function panel(): Promise<{ scroller: HTMLElement; add: () => Promise<void> }> {
    const fixture = TestBed.createComponent(ProgressLog);
    fixture.componentRef.setInput('lines', LINES);
    fixture.componentRef.setInput('running', true);
    await fixture.whenStable();
    const scroller = (fixture.nativeElement as HTMLElement).querySelector<HTMLElement>(
      '.scroller',
    )!;
    return {
      scroller,
      add: async () => {
        fixture.componentRef.setInput('lines', [
          ...LINES,
          { time: '18:12:24', level: 'INFO', logger: 'buy_agent', message: 'Extracting' },
        ]);
        await fixture.whenStable();
      },
    };
  }

  it('follows the tail while the reader is at the bottom', async () => {
    const { scroller, add } = await panel();
    measure(scroller, 600); // 900 - 300: the end
    scroller.dispatchEvent(new Event('scroll'));

    await add();

    expect(scroller.scrollTop).toBe(900);
  });

  it('leaves the view alone once the reader has scrolled up', async () => {
    const { scroller, add } = await panel();
    measure(scroller, 120); // reading something further back
    scroller.dispatchEvent(new Event('scroll'));

    await add();

    expect(scroller.scrollTop).toBe(120);
  });

  it('picks the tail back up when the reader returns to the bottom', async () => {
    const { scroller, add } = await panel();
    measure(scroller, 120);
    scroller.dispatchEvent(new Event('scroll'));
    scroller.scrollTop = 600;
    scroller.dispatchEvent(new Event('scroll'));

    await add();

    expect(scroller.scrollTop).toBe(900);
  });

  it('measures the panel after the new lines are in it', async () => {
    // The one thing `measure` above cannot say, its height being a constant: a browser's grows as
    // lines land in it.
    const fixture = TestBed.createComponent(ProgressLog);
    fixture.componentRef.setInput('lines', LINES);
    fixture.componentRef.setInput('running', true);
    await fixture.whenStable();
    const scroller = (fixture.nativeElement as HTMLElement).querySelector<HTMLElement>(
      '.scroller',
    )!;

    const ROW = 30;
    Object.defineProperty(scroller, 'clientHeight', { value: 30, configurable: true });
    Object.defineProperty(scroller, 'scrollHeight', {
      configurable: true,
      get: () => scroller.querySelectorAll('.line').length * ROW,
    });
    let position = LINES.length * ROW - 30;
    Object.defineProperty(scroller, 'scrollTop', {
      configurable: true,
      get: () => position,
      set: (value: number) => void (position = value),
    });
    scroller.dispatchEvent(new Event('scroll'));

    fixture.componentRef.setInput('lines', [
      ...LINES,
      { time: '18:12:24', level: 'INFO', logger: 'buy_agent', message: 'Extracting' },
      { time: '18:12:25', level: 'INFO', logger: 'buy_agent', message: 'Extracted 10' },
    ]);
    await fixture.whenStable();

    expect(scroller.scrollTop).toBe(4 * ROW);
  });
});

describe('ProgressLog download', () => {
  afterEach(() => vi.restoreAllMocks());

  it('offers the log as a file only once the run has failed', async () => {
    expect((await render(LINES)).querySelector('.save')).toBeNull();
    expect(
      (await render(LINES, false, 'Ollama is not running')).querySelector('.save'),
    ).not.toBeNull();
  });

  it('saves the lines and the error that ended the run', async () => {
    const download = interceptDownload();
    const log = await render(LINES, false, 'Ollama is not running');

    log.querySelector<HTMLButtonElement>('.save')!.click();

    const text = await download.blobs[0].text();
    expect(text).toContain('Refined search query: kettle price');
    expect(text).toContain('buy_agent.fetch');
    expect(text).toContain('FAILED: Ollama is not running');
    expect(download.saved().download).toMatch(/^buy-agent-log-\d{8}-\d{6}\.txt$/);
  });

  it('keeps the whole logger name, which the panel trims', () => {
    const written = transcript(LINES, null, new Date('2026-08-25T14:03:11Z'));
    expect(written).toContain('buy_agent run — 2026-08-25T14:03:11.000Z');
    expect(written).toContain('WARNING  buy_agent.fetch');
    expect(written).not.toContain('FAILED');
  });

  it('times every line, which is what says where a slow run went', () => {
    const written = transcript(LINES, null, new Date('2026-08-25T14:03:11Z'));
    expect(written).toContain('18:12:17 INFO');
    expect(written).toContain('18:12:20 WARNING');
  });

  it('says so rather than writing an empty file when a run failed before logging', () => {
    const written = transcript([], 'Could not reach Ollama', new Date());
    expect(written).toContain('(the run produced no log lines)');
    expect(written).toContain('FAILED: Could not reach Ollama');
  });

  it('names the file after the moment it was taken', () => {
    expect(logFilename(new Date('2026-08-25T14:03:11.500Z'))).toBe(
      'buy-agent-log-20260825-140311.txt',
    );
  });
});
