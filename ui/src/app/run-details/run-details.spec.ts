import { TestBed } from '@angular/core/testing';

import { accessibilityProblems } from '../a11y';
import type { RunDetails } from '../agent.types';
import { runDetails } from '../testing';
import { RunDetailsPanel } from './run-details';

async function render(details: RunDetails, open = false): Promise<HTMLElement> {
  const fixture = TestBed.createComponent(RunDetailsPanel);
  fixture.componentRef.setInput('run', details);
  await fixture.whenStable();
  const element = fixture.nativeElement as HTMLElement;
  if (open) {
    element.querySelector('details')!.open = true;
  }
  return element;
}

const text = (element: Element | null): string =>
  (element?.textContent ?? '').replace(/\s+/g, ' ').trim();

/** Each fact's term and what it says, as the reader meets them. */
const facts = (panel: HTMLElement): Record<string, string> =>
  Object.fromEntries(
    [...panel.querySelectorAll('.facts dt')].map((term) => [
      text(term),
      text(term.nextElementSibling),
    ]),
  );

describe('RunDetailsPanel', () => {
  it("shows Python's one line folded, and the rest a click away", async () => {
    const panel = await render(runDetails());

    expect(panel.querySelector('details')!.open).toBe(false);
    expect(text(panel.querySelector('.glance'))).toBe(
      'gemma4:12b on Ollama · 330 of 16,384 context tokens · 1 of 2 pages read · 39.6 s',
    );
  });

  it('names the model, the server and its address, the window, the search and the time', async () => {
    expect(facts(await render(runDetails()))).toEqual({
      Model: 'gemma4:12b on Ollama at http://localhost:11434',
      'Context window': '16,384 tokens',
      Searched: '“electric kettle” through DuckDuckGo, region us-en',
      Pages: '1 of 2 read beyond their snippet',
      Time: '39.6 s (query 1.4 s, extract 38.2 s)',
    });
  });

  it('names only the server for a model it was handed, at no address', async () => {
    /* A model handed in is its caller's to name (ADR-0084). */
    const panel = await render(runDetails({ model: null, base_url: null }));

    expect(facts(panel)['Model']).toBe('Ollama');
  });

  it("draws each call's share of the window beside Python's sentence", async () => {
    const calls = (await render(runDetails())).querySelectorAll('.calls li');

    const meter = calls[0]!.querySelector('meter')!;
    expect(meter.value).toBeCloseTo(0.0201);
    expect(meter.getAttribute('aria-label')).toBe('query: share of the context window used');
    expect(text(calls[0]!)).toContain(
      '312 tokens read, 18 written: 330 of a 16,384-token context window',
    );
  });

  it('draws no share nobody counted, and says nobody did', async () => {
    const extract = (await render(runDetails())).querySelectorAll('.calls li')[1]!;

    expect(extract.querySelector('meter')).toBeNull();
    expect(text(extract)).toContain('The server did not count its tokens.');
  });

  it('lists each page the model read, linked where it has an address', async () => {
    const pages = (await render(runDetails())).querySelectorAll('.pages li');

    const link = pages[0]!.querySelector('a')!;
    expect(link.href).toBe('https://www.example.com/kettle');
    expect(link.rel).toBe('noopener noreferrer');
    expect(text(pages[0]!)).toContain('page text · 6,123 characters');
    expect(pages[1]!.querySelector('a')).toBeNull();
    expect(text(pages[1]!)).toContain('Untitled result snippet only · 312 characters');
  });

  it('names a page by its address where it has no title', async () => {
    const details = runDetails({
      pages: [{ title: '', url: 'https://www.example.com/x', read: true, chars: 10 }],
    });

    expect(text((await render(details)).querySelector('.pages a'))).toBe(
      'https://www.example.com/x',
    );
  });

  it('leaves out the lists a run did not get to', async () => {
    const panel = await render(runDetails({ calls: [], pages: [] }));

    expect(panel.querySelector('.calls')).toBeNull();
    expect(panel.querySelector('.pages')).toBeNull();
  });

  it('is readable folded and open', async () => {
    expect(await accessibilityProblems(await render(runDetails()))).toEqual([]);
    expect(await accessibilityProblems(await render(runDetails(), true))).toEqual([]);
  });
});
