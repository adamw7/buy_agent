import { HttpErrorResponse } from '@angular/common/http';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { Observable, Subject, of, throwError } from 'rxjs';
import { afterEach, vi } from 'vitest';

import { accessibilityProblems } from './a11y';
import { App } from './app';
import { ProductCard } from './product-card/product-card';
import { AgentService } from './agent';
import { WEIGHTS, defaults, product, receipt, runDetails, status } from './testing';
import type {
  AgentDefaults,
  BoundsCheck,
  Change,
  ModelSource,
  ModelStatus,
  PayOptions,
  RankOptions,
  Receipt,
  SearchEvent,
  SearchResult,
  SourcesCheck,
} from './agent.types';

/** Two products highlighted rather than the server's three: these tests are
 *  about what the page does with the split, so the rest is `defaults()`. */
const DEFAULTS = defaults({ top: 2 });
const STATUS = status();

/** One of the run's products: priced and scored off its rank, so a re-sort
 *  puts them in a different order than the one they arrive in. Off the shared
 *  fixture, with everything these tests read written out on top of it. */
const ranked = (rank: number, name: string) =>
  product({
    rank,
    name,
    score: 1 - rank / 10,
    breakdown: {
      rating: 0.9,
      popularity: 0.5,
      price: 1 - rank / 10,
      total: 1 - rank / 10,
      neutral: ['popularity'],
    },
    price: 100 * rank,
    price_label: `${100 * rank}.00 USD`,
    pay_label: `${100 * rank}.00 USD`,
    pay_merchant: 'shop.example',
    rating: 4.5,
    review_count: 10,
    rating_label: '4.5/5 (10 reviews)',
    seller: null,
    url: null,
    notes: null,
    opinions: [],
  });

const RESULT: SearchResult = {
  request: 'kettle',
  count: 3,
  top_n: 2,
  sort_by: 'score',
  weights: WEIGHTS,
  products: [ranked(1, 'Best Kettle'), ranked(2, 'Good Kettle'), ranked(3, 'Other Kettle')],
  scale: 'USD',
  dropped: [{ name: 'The 5 best kettles of 2026', step: 'clean', reason: 'Reads as an article.' }],
  changes: [],
  compared_with: null,
  alert: null,
  why_empty: null,
  seal: 'sealed by the server',
  run: runDetails(),
};

const RECEIPT = receipt({
  merchant: 'Shop',
  title: 'kettle 1',
  price: 100,
  amount: 10000,
  price_label: '100.00 USD',
});

/** Stands in for the HTTP layer: no request leaves the page in these tests. */
class FakeAgent {
  /** Replaced rather than reused for a second run: a completed subject stays
   *  completed, and a run that has finished has completed this one. */
  stream = new Subject<SearchEvent>();
  defaultsResponse = of(DEFAULTS);
  modelsResponse: Observable<ModelStatus> = of(STATUS);
  searched: unknown[] = [];
  modelsAsked: ModelSource[] = [];
  sourcesAsked: string[] = [];
  sourcesResponse = (sources: string): Observable<SourcesCheck> => of({ sources, error: '' });
  unsubscribed = false;
  ranked: RankOptions[] = [];
  /** What `/api/rank` answers with. */
  rankResponse: (options: RankOptions) => Observable<SearchResult> = (options) =>
    of({
      request: options.request,
      count: options.products.length,
      top_n: options.top,
      sort_by: options.sort_by,
      weights: WEIGHTS,
      products: [...options.products].reverse().map((entry, index) => ({
        ...entry,
        rank: index + 1,
      })),
      // Counted in what it was handed, as `/api/rank` is (ADR-0056).
      scale: options.currency || options.scale || null,
      // What `/api/rank` really answers: a re-sort runs no pipeline, so it
      // removed nothing and compared nothing (ADR-0035, ADR-0060).
      dropped: [],
      changes: [],
      compared_with: null,
      alert: null,
      why_empty: null,
      // The same set, so the same seal (ADR-0092).
      seal: options.seal ?? null,
      // Nothing ran, so nothing to say of it (ADR-0107).
      run: null,
    });

  defaults() {
    return this.defaultsResponse;
  }

  models(source: ModelSource) {
    this.modelsAsked.push(source);
    return this.modelsResponse;
  }

  checkSources(sources: string) {
    this.sourcesAsked.push(sources);
    return this.sourcesResponse(sources);
  }

  boundsAsked: string[] = [];
  boundsResponse: (request: string) => Observable<BoundsCheck> = (request) =>
    of({ request, noticed: [] });

  checkBounds(request: string) {
    this.boundsAsked.push(request);
    return this.boundsResponse(request);
  }

  rank(options: RankOptions) {
    this.ranked.push(options);
    return this.rankResponse(options);
  }

  paid: PayOptions[] = [];
  /** What `/api/pay` answers with. A function so a test can refuse one. */
  payResponse: (options: PayOptions) => Observable<{ receipt: Receipt }> = () =>
    of({ receipt: RECEIPT });

  pay(options: PayOptions) {
    this.paid.push(options);
    return this.payResponse(options);
  }

  search(options: unknown): Observable<SearchEvent> {
    this.searched.push(options);
    // Teardown is recorded rather than just performed, because closing the
    // stream is exactly what the Stop button is supposed to do.
    return new Observable<SearchEvent>((subscriber) => {
      const inner = this.stream.subscribe(subscriber);
      return () => {
        this.unsubscribed = true;
        inner.unsubscribe();
      };
    });
  }
}

/** A rendered page, settled -- which is the App every one of these starts from. */
const render = async (): Promise<ComponentFixture<App>> => {
  const fixture = TestBed.createComponent(App);
  await fixture.whenStable();
  return fixture;
};

/** Type into a named field. */
const fill = async (fixture: ComponentFixture<App>, name: string, value: string, left = false) => {
  const field = (fixture.nativeElement as HTMLElement).querySelector<HTMLInputElement>(
    `input[name="${name}"]`,
  )!;
  field.value = value;
  field.dispatchEvent(new Event('input'));
  if (left) {
    field.dispatchEvent(new Event('change'));
  }
  await fixture.whenStable();
};

/** Type a request into the form and submit it, the way a shopper would. */
const searchFor = async (fixture: ComponentFixture<App>, request: string) => {
  await fill(fixture, 'request', request);
  (fixture.nativeElement as HTMLElement).querySelector('form')!.dispatchEvent(new Event('submit'));
  await fixture.whenStable();
};

/** One whole run on the page: ask for something, and let the stream answer. */
const ran = async (
  agent: FakeAgent,
  request: string,
  result: SearchResult,
  fixture?: ComponentFixture<App>,
): Promise<ComponentFixture<App>> => {
  const page = fixture ?? (await render());
  await searchFor(page, request);
  agent.stream.next({ kind: 'result', result });
  agent.stream.complete();
  await page.whenStable();
  return page;
};

describe('App', () => {
  let agent: FakeAgent;

  beforeEach(() => {
    localStorage.clear();
    agent = new FakeAgent();
    TestBed.configureTestingModule({ providers: [{ provide: AgentService, useValue: agent }] });
  });

  it('is a page an assistive technology can read, run and be told about', async () => {
    /* The whole of it at once, which is the one subject of the four where the
       headings run h1 to h3 and the panels are drawn under one another: the form,
       the progress log, the cards, what moved since the last run and what the run
       took out. */
    const fixture = await ran(agent, 'kettle', {
      ...RESULT,
      compared_with: 'the run on 1 September',
      changes: [
        {
          name: 'Best Kettle',
          movement: 'cheaper',
          price_label: '100.00 USD',
          was_label: '140.00 USD',
          delta: -40,
          detail: 'Cheaper: 140.00 USD to 100.00 USD.',
        },
      ],
    });
    const page = fixture.nativeElement as HTMLElement;

    expect(page.querySelectorAll('app-product-card')).not.toHaveLength(0);
    expect(page.querySelector('.changes')).not.toBeNull();
    expect(page.querySelector('.dropped')).not.toBeNull();
    expect(await accessibilityProblems(page)).toEqual([]);
  });

  it('is still readable with a price alert and a listing marked out of stock', async () => {
    /* The banner and the pill are words first (ADR-0079, ADR-0080); colour only
       repeats them. */
    const fixture = await ran(agent, 'kettle', {
      ...RESULT,
      products: [
        {
          ...RESULT.products[0]!,
          availability: 'out of stock',
          listing_label: 'Out of stock',
        },
        ...RESULT.products.slice(1),
      ],
      alert: {
        below: 50,
        below_label: '50.00 USD',
        met: [],
        detail: 'Nothing found that can be bought is at or under 50.00 USD.',
      },
    });
    const page = fixture.nativeElement as HTMLElement;

    expect(page.querySelector('.alert')).not.toBeNull();
    expect(page.querySelector('.listing.gone')).not.toBeNull();
    expect(await accessibilityProblems(page)).toEqual([]);
  });

  it('says which server it is waiting on rather than showing the last answer', async () => {
    /* `/api/models` is a call per pulled tag on a five-second budget, so a dead
       server takes the whole of it. Left showing the previous answer, the pill
       reported a server nobody had asked about and Check again did nothing
       visible at all. */
    const listing = new Subject<ModelStatus>();
    agent.modelsResponse = listing;

    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('.server')!.textContent).toContain('Asking Ollama…');
    expect(page.querySelector('.server-reason'), 'no remedy for an unasked question').toBeNull();

    listing.next(STATUS);
    await fixture.whenStable();

    expect(page.querySelector('.server')!.textContent).toContain('Ollama · 1 model');
  });

  it('names the server being asked about, not the one still on screen', async () => {
    /* The provider picker fills in its pair and asks -- and the answer on screen
       is the *last* server's, which is not what the wait is about. */
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;
    agent.modelsResponse = new Subject<ModelStatus>();

    const picker = page.querySelector<HTMLSelectElement>('select[name="provider"]')!;
    picker.value = 'vllm';
    picker.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    expect(page.querySelector('.server')!.textContent).toContain('Asking vLLM…');
  });

  it('holds the model picker shut while the list is being replaced', async () => {
    /* What it holds is the last server's models, and one of those picked a moment
       before the new list lands is a model this server never offered. */
    agent.modelsResponse = new Subject<ModelStatus>();

    const page = (await render()).nativeElement as HTMLElement;
    const field =
      page.querySelector('select[name="model"]') ?? page.querySelector('input[name="model"]');

    expect((field as HTMLInputElement).disabled).toBe(true);
    expect(page.textContent).toContain('Asking Ollama what it is serving…');
  });

  it('seeds the form from the agent defaults and shows the model server status', async () => {
    const page = (await render()).nativeElement as HTMLElement;
    expect(page.querySelector<HTMLSelectElement>('select[name="model"]')!.value).toBe('llama3.2');
    expect(page.querySelector('.server')!.textContent).toContain('Ollama · 1 model');
  });

  it('says which build answered, as the server wrote it', async () => {
    const page = (await render()).nativeElement as HTMLElement;
    expect(page.querySelector('footer')!.textContent).toBe('buy_agent 1.2.0+0123456789ab');
  });

  it('says nothing about a build before the server has answered', async () => {
    agent.defaultsResponse = new Subject<AgentDefaults>();
    const page = (await render()).nativeElement as HTMLElement;
    expect(page.querySelector('footer')).toBeNull();
  });

  it('fills the model dropdown with what that server is serving', async () => {
    agent.modelsResponse = of({
      ...STATUS,
      models: ['llama3.2', 'lfm2.5', 'qwen2.5'].map((name) => ({ name, completion: true })),
    });

    const page = (await render()).nativeElement as HTMLElement;
    const options = page.querySelectorAll<HTMLOptionElement>('select[name="model"] option');

    expect([...options].map((option) => option.value)).toEqual(['llama3.2', 'lfm2.5', 'qwen2.5']);
  });

  it('re-asks when the form is pointed at another server', async () => {
    /* The dropdown lists one server's models; a different server has its own. */
    const fixture = await render();

    await fill(fixture, 'baseUrl', 'http://10.0.0.5:11434', true);

    expect(agent.modelsAsked).toEqual([
      { provider: 'ollama', base_url: DEFAULTS.base_url },
      { provider: 'ollama', base_url: 'http://10.0.0.5:11434' },
    ]);
  });

  it('asks the other provider when the form switches to it', async () => {
    /* Both halves change together: a vLLM asked Ollama's question answers 404,
       and Ollama's port is not where the vLLM is. */
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;

    const picker = page.querySelector<HTMLSelectElement>('select[name="provider"]')!;
    picker.value = 'vllm';
    picker.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    expect(agent.modelsAsked.at(-1)).toEqual({
      provider: 'vllm',
      base_url: 'http://localhost:8000/v1',
    });
  });

  it('names the server it could not reach, rather than always naming Ollama', async () => {
    /* The pill is over a form that may be pointed at either, so a vLLM that is
       down must not be reported as an Ollama that is. */
    agent.modelsResponse = of({ ...STATUS, provider: 'vllm', label: 'vLLM', reachable: false });

    const page = (await render()).nativeElement as HTMLElement;

    expect(page.querySelector('.server')!.textContent).toContain('vLLM unreachable');
  });

  it('says the server is unreachable rather than pretending it has no models', async () => {
    /** An empty model list and a server that never answered are different things. */
    agent.modelsResponse = throwError(() => new Error('connection refused'));

    const page = (await render()).nativeElement as HTMLElement;

    expect(page.querySelector('.server')!.textContent).toContain('Ollama unreachable');
    expect(page.querySelector('.server')!.classList).not.toContain('up');
  });

  it('shows what to start, as visible text rather than a hover', async () => {
    /** The pill alone says only that nothing answered. */
    agent.modelsResponse = of({
      ...STATUS,
      reachable: false,
      models: [],
      detail: 'connection refused',
      hint:
        'Could not reach Ollama at http://localhost:11434 (connection refused). ' +
        'Start it with:  ollama serve',
    });

    const page = (await render()).nativeElement as HTMLElement;

    expect(page.querySelector('.server-reason')!.textContent).toContain('ollama serve');
  });

  it('keeps quiet about a server that answered', async () => {
    const page = (await render()).nativeElement as HTMLElement;

    expect(page.querySelector('.server-reason')).toBeNull();
  });

  it('says nothing it was not told when the agent server is the one that is down', async () => {
    /* Nothing came back, so there is no hint to show -- and inventing one here
       would be the browser deciding what Python could not. */
    agent.modelsResponse = throwError(() => new Error('offline'));

    const page = (await render()).nativeElement as HTMLElement;

    expect(page.querySelector('.server')!.textContent).toContain('Ollama unreachable');
    expect(page.querySelector('.server-reason')).toBeNull();
  });

  it('offers a way back once the server that was down has been started', async () => {
    /* The remedy is one command, and the moment after running it there is
       nothing on the page that says "ask again" -- the pill re-asks when it is
       clicked, but nothing about a status pill says so. */
    agent.modelsResponse = of({ ...STATUS, reachable: false, models: [], hint: 'ollama serve' });
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;

    agent.modelsResponse = of(STATUS);
    page.querySelector<HTMLButtonElement>('.server-reason .recheck')!.click();
    await fixture.whenStable();

    expect(page.querySelector('.server-reason')).toBeNull();
    expect(page.querySelector('.server')!.textContent).toContain('1 model');
  });

  it('re-asks the same server when the status pill is clicked', async () => {
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;

    page.querySelector<HTMLButtonElement>('.server')!.click();
    await fixture.whenStable();

    expect(agent.modelsAsked).toEqual([
      { provider: 'ollama', base_url: DEFAULTS.base_url },
      { provider: STATUS.provider, base_url: STATUS.base_url },
    ]);
  });

  it('asks again when a run brings results back from a server it said was down', async () => {
    /* The remedy under the pill is one command, and the obvious next step after
       running it is Find products rather than Check again. The results came back
       through the server, and the header went on saying "Start it with: ollama
       serve" above them. */
    agent.modelsResponse = of({ ...STATUS, reachable: false, models: [], hint: 'ollama serve' });
    const fixture = await render();
    agent.modelsResponse = of(STATUS);

    await ran(agent, 'kettle', RESULT, fixture);

    const page = fixture.nativeElement as HTMLElement;
    expect(agent.modelsAsked).toHaveLength(2);
    expect(page.querySelector('.server-reason')).toBeNull();
    expect(page.querySelector('.server')!.textContent).toContain('1 model');
  });

  it('asks again when a run fails for want of a server it said was up', async () => {
    /* 503 is the model server's failure; the banner says so, and a green pill
       above it said the opposite. */
    const fixture = await render();
    agent.modelsResponse = of({ ...STATUS, reachable: false, models: [], hint: 'ollama serve' });

    await searchFor(fixture, 'kettle');
    agent.stream.next({
      kind: 'failure',
      message: 'Could not reach Ollama.',
      status: 503,
      field: null,
    });
    await fixture.whenStable();

    expect(agent.modelsAsked).toHaveLength(2);
    expect((fixture.nativeElement as HTMLElement).querySelector('.server')!.textContent).toContain(
      'Ollama unreachable',
    );
  });

  it('leaves the pill alone where a run agrees with it, or is not about it', async () => {
    /* A listing is a call per pulled tag on a five-second budget (ADR-0032), and the
       model picker stands down while one is in flight: asking after every run would
       cost that for nothing. A search that failed says nothing about the model. */
    const fixture = await ran(agent, 'kettle', RESULT);
    // Once, on load.
    expect(agent.modelsAsked).toHaveLength(1);

    agent.stream = new Subject<SearchEvent>();
    await searchFor(fixture, 'kettle');
    agent.stream.next({ kind: 'failure', message: 'Search failed.', status: 502, field: null });
    await fixture.whenStable();

    expect(agent.modelsAsked).toHaveLength(1);
  });

  it('says which step the run is on, and forgets it when the next run starts', async () => {
    const failedRun: SearchEvent = { kind: 'failure', message: 'x', status: 502, field: null };
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;
    const pill = () => page.querySelector('app-progress-log .pill.working')!.textContent!;

    await searchFor(fixture, 'kettle');
    await fixture.whenStable();
    expect(pill()).toContain('working');

    agent.stream.next({ kind: 'step', step: { step: 'fetch', doing: 'reading the pages' } });
    await fixture.whenStable();
    expect(pill()).toContain('reading the pages');

    agent.stream.next(failedRun);
    agent.stream.complete();
    agent.stream = new Subject<SearchEvent>();
    await searchFor(fixture, 'kettle');
    await fixture.whenStable();
    expect(pill()).not.toContain('reading the pages');
    expect(pill()).toContain('working');
  });

  it('says so when the agent server itself cannot be reached', async () => {
    agent.defaultsResponse = throwError(() => new Error('offline'));
    const page = (await render()).nativeElement as HTMLElement;
    expect(page.querySelector('.banner')!.textContent).toContain('Could not reach the agent');
  });

  it('starts a run, shows its progress, then the ranked products', async () => {
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;

    await searchFor(fixture, 'kettle');

    expect(agent.searched).toHaveLength(1);
    expect(page.querySelector('app-progress-log')).not.toBeNull();

    agent.stream.next({
      kind: 'log',
      line: {
        time: '18:12:19',
        level: 'INFO',
        logger: 'buy_agent.search',
        message: 'Search returned 10 results',
      },
    });
    await fixture.whenStable();
    expect(page.textContent).toContain('Search returned 10 results');

    agent.stream.next({ kind: 'result', result: RESULT });
    agent.stream.complete();
    await fixture.whenStable();

    expect(page.querySelector('.results h2')!.textContent).toContain('Top 2 of 3');
    expect(page.querySelectorAll('app-product-card')).toHaveLength(3);
    // The log folds to its header, so the results sit under the form.
    expect(page.querySelector<HTMLElement>('app-progress-log [role="log"]')!.hidden).toBe(true);
    expect(page.querySelector('.also summary')!.textContent).toContain('1 more');
    // In a column of their own, which is what spaces them: a `details` gap does not.
    expect(page.querySelectorAll('.also > .stack > app-product-card')).toHaveLength(1);
  });

  it('shows a failed run as a message, not as an empty page', async () => {
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;
    await searchFor(fixture, 'kettle');
    agent.stream.next({
      kind: 'failure',
      message: 'Start it with: ollama serve',
      status: 503,
      field: null,
    });
    agent.stream.complete();
    await fixture.whenStable();

    expect(page.querySelector('.banner')!.textContent).toContain('ollama serve');
    expect(page.querySelector('.results')).toBeNull();
    expect(page.querySelector<HTMLElement>('app-progress-log [role="log"]')!.hidden).toBe(false);
    // The log is what a bug report needs, and the panel is thrown away by the
    // next search, so a failed run offers to save it.
    expect(page.querySelector('app-progress-log .save')).not.toBeNull();
  });

  it("says which step left an empty result, in Python's sentence", async () => {
    /* The run knows which of its steps left nothing; listing all three and pointing
       at the log was the page guessing (ADR-0012). */
    const fixture = await render();
    await searchFor(fixture, 'kettle');
    const why = "All 7 products found are outside this run's limits; clear one to see them.";
    agent.stream.next({
      kind: 'result',
      result: { ...RESULT, count: 0, products: [], why_empty: why },
    });
    agent.stream.complete();
    await fixture.whenStable();

    const said = (fixture.nativeElement as HTMLElement)
      .querySelector('.banner.quiet')!
      .textContent!.replace(/\s+/g, ' ')
      .trim();
    expect(said).toBe(`Nothing came back for “kettle”. ${why}`);
  });

  it('lists what can leave an empty result when the server does not say which', async () => {
    const fixture = await render();
    await searchFor(fixture, 'kettle');
    agent.stream.next({
      kind: 'result',
      result: { ...RESULT, count: 0, products: [] },
    });
    agent.stream.complete();
    await fixture.whenStable();

    const page = fixture.nativeElement as HTMLElement;
    const said = page.querySelector('.banner.quiet')!.textContent!;
    expect(said).toContain('Nothing came back');
    /* All three of the things that end a run with nothing, because naming only
       the two the pipeline does is what sent a reader looking at the web for a
       report their own Min reviews had emptied. */
    expect(said).toContain('no pages worth reading');
    expect(said).toContain('confirmed by the pages');
    expect(said).toContain('the limits may have removed');
    expect(said).toContain('Progress');
  });

  it('says the connection went, and stops looking busy', async () => {
    /* AgentService turns a dropped EventSource into an error rather than letting
       it reconnect and silently start the whole search again. */
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;
    await searchFor(fixture, 'kettle');

    agent.stream.error(new Error('Lost the connection to the agent. Is it still running?'));
    await fixture.whenStable();

    expect(page.querySelector('.banner')!.textContent).toContain('Lost the connection');
    expect(page.querySelector('button[type="submit"]')).not.toBeNull();
  });

  it('marks the field a refused run names, rather than only the banner', async () => {
    /* A value the page has no rule of its own for -- a region of the wrong shape
       -- still comes back named, and the box it came out of is where the sentence
       means something. */
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;
    await searchFor(fixture, 'kettle');

    agent.stream.next({
      kind: 'failure',
      message: "'en-US' is not a search region.",
      status: 400,
      field: 'region',
    });
    agent.stream.complete();
    await fixture.whenStable();

    expect(page.querySelector('input[name="region"]')!.classList).toContain('invalid');
    expect(page.querySelector('.field .problem')!.textContent).toContain('not a search region');
    expect(page.querySelector('.banner')!.textContent).toContain('not a search region');
  });

  it('drops the mark when the next run starts', async () => {
    /* The field was refused for what was sent, not for what is in it now. */
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;
    await searchFor(fixture, 'kettle');
    agent.stream.next({
      kind: 'failure',
      message: "'en-US' is not a search region.",
      status: 400,
      field: 'region',
    });
    agent.stream.complete();
    await fixture.whenStable();

    await searchFor(fixture, 'kettle again');

    expect(page.querySelector('.problem')).toBeNull();
  });

  it('drops the banner too once the refused value has been typed over', async () => {
    /* The mark under the box goes with the value; the banner repeating the same
       sentence used to stay until the next run, so the page went on refusing
       'en-US' over a Region box reading us-en. A refusal names a setting only
       where the options were read before the run opened, so the empty Progress
       panel goes with it rather than being left with nothing to explain it. */
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;
    await fill(fixture, 'region', 'en-US');
    await searchFor(fixture, 'kettle');
    agent.stream.next({
      kind: 'failure',
      message: "'en-US' is not a search region.",
      status: 400,
      field: 'region',
    });
    agent.stream.complete();
    await fixture.whenStable();
    expect(page.querySelector('.banner')).not.toBeNull();

    await fill(fixture, 'region', 'us-en');

    expect(page.querySelector('.banner')).toBeNull();
    expect(page.querySelector('.problem')).toBeNull();
    expect(page.querySelector('app-progress-log')).toBeNull();
  });

  it('keeps a banner that is not about a field the form holds', async () => {
    /* The rule is the mark's rule: a failure naming no box is about the run, and
       typing somewhere else says nothing about whether it still stands. */
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;
    await searchFor(fixture, 'kettle');
    agent.stream.next({
      kind: 'failure',
      message: 'Could not reach Ollama.',
      status: 503,
      field: null,
    });
    agent.stream.complete();
    await fixture.whenStable();

    await fill(fixture, 'region', 'pl-pl');

    expect(page.querySelector('.banner')!.textContent).toContain('Could not reach Ollama');
  });

  it('asks the server what a trusted source is, and shows what it said', async () => {
    /* The parse is Python's, so the page asks rather than keeping a copy of it. */
    agent.sourcesResponse = (sources) =>
      of({ sources, error: "'Marques' does not name a source." });
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;

    await fill(fixture, 'sources', 'Marques Brownlee', true);

    expect(agent.sourcesAsked).toContain('Marques Brownlee');
    expect(page.querySelector('.problem')!.textContent).toContain('does not name a source');
    expect(page.querySelector<HTMLButtonElement>('button[type="submit"]')!.disabled).toBe(true);
  });

  it('drops an answer about a sources field since typed over', async () => {
    /* The third ask the page holds, for the reason it holds the other two: the
       field is asked about on every blur, and an earlier answer landing last
       would mark -- or clear -- a box against text nobody can see any more. */
    const pending: Subject<SourcesCheck>[] = [];
    agent.sourcesResponse = () => {
      const answer = new Subject<SourcesCheck>();
      pending.push(answer);
      return answer;
    };
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;

    await fill(fixture, 'sources', 'Marques Brownlee', true);
    await fill(fixture, 'sources', 'rtings.com', true);

    expect(pending[0].observed).toBe(false);

    pending[1].next({ sources: 'rtings.com', error: '' });
    await fixture.whenStable();

    expect(page.querySelector('.problem')).toBeNull();
  });

  it('leaves the field alone when the agent server is the one that did not answer', async () => {
    /* Nothing came back to judge it with, and the banner already says why. */
    agent.sourcesResponse = () => throwError(() => new Error('down'));
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;

    await fill(fixture, 'sources', 'rtings.com', true);

    expect(page.querySelector('.problem')).toBeNull();
  });

  it('stops a run by closing the stream', async () => {
    const fixture = await render();
    await searchFor(fixture, 'kettle');

    const page = fixture.nativeElement as HTMLElement;
    page.querySelector<HTMLButtonElement>('.actions button')!.click();
    await fixture.whenStable();

    expect(agent.unsubscribed).toBe(true);
    expect(page.textContent).toContain('Stopped watching.');
    expect(page.querySelector('button[type="submit"]')).not.toBeNull();
  });

  it('says in the tab where the run stands, for a tab left in the background', async () => {
    /* A run takes minutes, most of them in two model calls that log nothing, and the
       tab said "buy_agent" from the click to the results. */
    const fixture = await render();
    expect(document.title).toBe('buy_agent');

    await searchFor(fixture, 'kettle');
    expect(document.title).toBe('Searching… — buy_agent');

    agent.stream.next({ kind: 'result', result: RESULT });
    agent.stream.complete();
    await fixture.whenStable();
    expect(document.title).toBe('3 found — buy_agent');
  });

  it('says in the tab that a run found nothing, failed or was stopped', async () => {
    const fixture = await ran(agent, 'kettle', { ...RESULT, count: 0, products: [] });
    expect(document.title).toBe('Nothing found — buy_agent');

    agent.stream = new Subject<SearchEvent>();
    await searchFor(fixture, 'kettle');
    // A failure ends the stream, as `AgentService` ends it.
    agent.stream.next({ kind: 'failure', message: 'Search failed.', status: 502, field: null });
    agent.stream.complete();
    await fixture.whenStable();
    expect(document.title).toBe('Failed — buy_agent');

    agent.stream = new Subject<SearchEvent>();
    await searchFor(fixture, 'kettle');
    (fixture.nativeElement as HTMLElement)
      .querySelector<HTMLButtonElement>('.actions button')!
      .click();
    await fixture.whenStable();
    expect(document.title).toBe('Stopped — buy_agent');
  });

  it('keeps the tab plain when no run has happened yet', async () => {
    /* The agent server not answering on load is a banner, not a run that failed. */
    agent.defaultsResponse = throwError(() => new Error('offline'));
    await render();

    expect(document.title).toBe('buy_agent');
  });

  it('offers the log of a run somebody stopped, as it does one that failed', async () => {
    /* A stopped run leaves no answer on the page and no banner either, and the
       reason to stop one is usually that it had gone quiet -- which is exactly
       the run worth attaching to a bug report. */
    const fixture = await render();
    await searchFor(fixture, 'kettle');
    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('.log .save'), 'nothing to keep while it runs').toBeNull();

    page.querySelector<HTMLButtonElement>('.actions button')!.click();
    await fixture.whenStable();

    expect(page.querySelector('.log .save')!.textContent).toContain('Download log');
  });

  it('stops offering the log once a new run is under way', async () => {
    /* The offer is about the run on screen, and the next search replaces it. */
    const fixture = await render();
    await searchFor(fixture, 'kettle');
    const page = fixture.nativeElement as HTMLElement;
    page.querySelector<HTMLButtonElement>('.actions button')!.click();
    await fixture.whenStable();

    agent.stream = new Subject<SearchEvent>();
    await searchFor(fixture, 'toaster');

    expect(page.querySelector('.log .save')).toBeNull();
  });

  it('says the run ends at the next step rather than at the click', async () => {
    /* Closing the stream is what stops it, but the server only notices at the
       pipeline's next boundary -- so a shopper who starts another search straight
       away has two on one model server. The line is the only place that is said. */
    const fixture = await render();
    await searchFor(fixture, 'kettle');

    const page = fixture.nativeElement as HTMLElement;
    page.querySelector<HTMLButtonElement>('.actions button')!.click();
    await fixture.whenStable();

    const line = page.textContent!;
    expect(line).toContain('next step');
    expect(line).toContain('before starting another search');
  });

  it('takes the newest server listing, not the one that answers last', async () => {
    /* Changing the provider fills in its address and asks, and editing the
       address asks again -- so two listings can be in flight at once. The slower
       one answering second left the pill and the model list describing a server
       the form is not pointed at. */
    const first = new Subject<ModelStatus>();
    const second = new Subject<ModelStatus>();
    agent.modelsResponse = first;
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;

    agent.modelsResponse = second;
    await fill(fixture, 'baseUrl', 'http://10.0.0.5:11434', true);

    second.next({ ...STATUS, base_url: 'http://10.0.0.5:11434', models: [] });
    first.next({ ...STATUS, models: [{ name: 'llama3.2', completion: true }] });
    await fixture.whenStable();

    expect(page.querySelector('.server')!.textContent).toContain('Ollama · 0 models');
  });

  it('closes the stream when the page goes away', async () => {
    const fixture = await render();
    await searchFor(fixture, 'kettle');
    fixture.destroy();
    expect(agent.unsubscribed).toBe(true);
  });
});

describe('App keeping a run in view', () => {
  /* With Settings open the form alone is taller than a laptop's window, and a budget
     in the request opens them by itself -- so everything a run produces lands below
     the fold, and a click that started one looked like a click that did nothing.
     jsdom lays nothing out, so each scroll is recorded by what it was asked of and
     how, and where an element sits is stubbed: below the window unless a test moves
     it. Whether a panel scrolled as little as `nearest` asks is the browser's to
     decide, which is the point of asking for it. */
  let agent: FakeAgent;
  let top: number;
  let scrolled: string[];
  const proto = HTMLElement.prototype as HTMLElement & { scrollIntoView?: unknown };
  const original = proto.scrollIntoView;

  beforeEach(() => {
    localStorage.clear();
    agent = new FakeAgent();
    TestBed.configureTestingModule({ providers: [{ provide: AgentService, useValue: agent }] });
    top = window.innerHeight + 500;
    // Every element is drawn 200 pixels tall from `top`.
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(
      () => ({ top, bottom: top + 200 }) as DOMRect,
    );
    scrolled = [];
    proto.scrollIntoView = function (this: HTMLElement, how?: ScrollIntoViewOptions) {
      const what = this.matches('app-progress-log')
        ? 'progress'
        : this.matches('.banner.failed')
          ? 'failure'
          : this.matches('.results')
            ? 'results'
            : this.className;
      scrolled.push(`${what} ${how?.block ?? ''}`);
    };
  });

  afterEach(() => {
    vi.restoreAllMocks();
    proto.scrollIntoView = original;
  });

  const line = (message: string): SearchEvent => ({
    kind: 'log',
    line: { time: '18:12:19', level: 'INFO', logger: 'buy_agent.agent', message },
  });

  const failed = (field: string | null = null): SearchEvent => ({
    kind: 'failure',
    message: field ? "'english' is not a search region." : 'Start it with: ollama serve',
    status: field ? 400 : 503,
    field,
  });

  /** Put an event on the run's stream, and let the page draw it. */
  const send = async (fixture: ComponentFixture<App>, event: SearchEvent) => {
    agent.stream.next(event);
    await fixture.whenStable();
  };

  it('brings the progress into view, whole, with the first line of a run', async () => {
    const fixture = await render();
    await searchFor(fixture, 'kettle');
    expect(scrolled).toEqual([]);

    await send(fixture, line('Shopping for: kettle'));
    await send(fixture, line('Search returned 10 results'));

    // Once: a reader who scrolls back up to the form is left there.
    expect(scrolled).toEqual(['progress nearest']);
  });

  it('brings a failure into view, whole', async () => {
    const fixture = await render();
    await searchFor(fixture, 'kettle');

    await send(fixture, failed());

    expect(scrolled).toEqual(['failure nearest']);
  });

  it('brings a dropped connection into view the way it does a failure', async () => {
    const fixture = await render();
    await searchFor(fixture, 'kettle');

    agent.stream.error(new Error('Lost the connection to the agent. Is it still running?'));
    await fixture.whenStable();

    expect(scrolled).toEqual(['failure nearest']);
  });

  it('leaves a refusal on the box it marks, rather than scrolling to the banner', async () => {
    /* A run refused before it opens logs nothing, and the form opens its panel on the
       marked box -- the banner below the form says the same sentence, and scrolling
       to it would take the box out of view. */
    const fixture = await render();
    await searchFor(fixture, 'kettle');

    await send(fixture, failed('region'));

    expect(fixture.nativeElement.querySelector('input[name="region"]').classList).toContain(
      'invalid',
    );
    expect(scrolled).toEqual([]);
  });

  it('brings the results into view when they land below the fold, and only then', async () => {
    const fixture = await ran(agent, 'kettle', RESULT);
    expect(scrolled).toEqual(['results start']);

    // A stream of its own, so the second run really lands: this time in view.
    agent.stream = new Subject<SearchEvent>();
    top = 10;
    await ran(agent, 'toaster', RESULT, fixture);

    expect(agent.searched).toHaveLength(2);
    expect(fixture.nativeElement.querySelector('.results')).not.toBeNull();
    expect(scrolled).toEqual(['results start']);
  });

  it('brings the results into view when the first card is cut off by the fold', async () => {
    /* A laptop's window showed the heading and the top 100 pixels of the first card,
       which started above the fold and so was never scrolled to. */
    top = window.innerHeight - 100;
    await ran(agent, 'kettle', RESULT);

    expect(scrolled).toEqual(['results start']);
  });

  it('measures an empty run by its sentence, there being no card', async () => {
    top = window.innerHeight - 100;
    await ran(agent, 'kettle', { ...RESULT, count: 0, products: [] });

    expect(scrolled).toEqual(['card banner quiet start']);
  });
});

describe('App results', () => {
  let agent: FakeAgent;

  beforeEach(() => {
    localStorage.clear();
    agent = new FakeAgent();
    TestBed.configureTestingModule({ providers: [{ provide: AgentService, useValue: agent }] });
  });

  afterEach(() => vi.restoreAllMocks());

  /** A finished run on the page, which is what both of these are about. */
  const finished = (result: SearchResult = RESULT) => ran(agent, 'kettle', result);

  /** Ask for something else, with a stream of its own for the new run. */
  const searchAgain = async (fixture: ComponentFixture<App>, request: string) => {
    agent.stream = new Subject<SearchEvent>();
    await searchFor(fixture, request);
  };

  /** Pick a criterion out of the Rank by control beside the results. */
  const rankBy = async (fixture: ComponentFixture<App>, criterion: string) => {
    const select = (fixture.nativeElement as HTMLElement).querySelector<HTMLSelectElement>(
      'select[name="resort"]',
    )!;
    select.value = criterion;
    select.dispatchEvent(new Event('change'));
    await fixture.whenStable();
  };

  it('re-sorts on the scale the run was counted on', async () => {
    /* A re-sort runs no pipeline, so the products carry the run with them -- and
       the scale is part of the run: left out, the set would vote again and one
       run could come back in two different orders (ADR-0035, ADR-0056). */
    const page = await render();
    const currency = (page.nativeElement as HTMLElement).querySelector<HTMLSelectElement>(
      'select[name="currency"]',
    )!;
    currency.value = 'PLN';
    currency.dispatchEvent(new Event('change'));
    await page.whenStable();
    await ran(agent, 'kettle', RESULT, page);

    await rankBy(page, 'price');

    expect(agent.ranked[0].currency).toBe('PLN');
  });

  it('re-sorts on the scale the run was counted on where the set chose it', async () => {
    /* With no currency named the set votes, and a tie goes to whichever currency came
       first -- which, once the products are in rank order, can be the other one. The
       run was counted in the one it answered with, so that is the one handed back. */
    const page = await finished({ ...RESULT, scale: 'EUR' });

    await rankBy(page, 'price');

    expect(agent.ranked[0].currency).toBe('');
    expect(agent.ranked[0].scale).toBe('EUR');
  });

  it('calls the two ordering controls two different things', async () => {
    /* One re-orders products already on the screen and one sets the criterion the
       next run is ranked by. Both said "Rank by", so they read as one setting
       shown twice -- and perpetually out of step with itself, since changing
       either leaves the other where it was. */
    const page = (await finished()).nativeElement as HTMLElement;

    const beside = page.querySelector('.resort span')!.textContent!.trim();
    const setting = page
      .querySelector('select[name="sortBy"]')!
      .closest('label')!
      .textContent!.trim();

    expect(beside).toBe('Re-order these');
    expect(setting).toContain('Rank by');
    expect(setting).toContain("How the next run's results come back ordered.");
  });

  it('gives every card the weights the run blended its scores by', async () => {
    /* Three shares under a total they do not add up to cannot be read at all --
       and the ones folded away are read the same way as the ones on top. */
    const page = (await finished()).nativeElement as HTMLElement;
    const weights = [...page.querySelectorAll('app-product-card .parts li .weight')];

    expect(weights.length).toBe(RESULT.products.length * 3);
    expect(weights[0].textContent).toContain('50% of the score');
  });

  it('offers the criteria the server named, showing the one the run used', async () => {
    const page = (await finished()).nativeElement as HTMLElement;
    const select = page.querySelector<HTMLSelectElement>('select[name="resort"]')!;

    expect([...select.options].map((option) => option.value)).toEqual(['score', 'price', 'rating']);
    expect(select.value).toBe('score');
  });

  it('names each criterion by the order it puts the products in', async () => {
    /* Beside "Top 2 of 3" this control is the only thing on the page saying what
       order the cards are in, and "price" does not say which end comes first. */
    const page = (await finished()).nativeElement as HTMLElement;
    const select = page.querySelector<HTMLSelectElement>('select[name="resort"]')!;

    expect([...select.options].map((option) => option.textContent!.trim())).toEqual([
      'Best score first',
      'Cheapest first',
      'Best rated first',
    ]);
    expect(select.selectedOptions[0]!.textContent!.trim()).toBe('Best score first');
  });

  it('re-orders a finished run without searching for it again', async () => {
    /* The whole point: the products are already on the page, and reordering them
       used to cost another search, ten more page fetches and another extraction
       (ADR-0035). One request, and no second run. */
    const fixture = await finished();
    const searches = agent.searched.length;

    await rankBy(fixture, 'price');

    expect(agent.ranked).toHaveLength(1);
    expect(agent.ranked[0].sort_by).toBe('price');
    expect(agent.ranked[0].products).toHaveLength(3);
    expect(agent.ranked[0].top).toBe(2);
    // Without it the server re-sorts nothing (ADR-0092).
    expect(agent.ranked[0].seal).toBe('sealed by the server');
    expect(agent.searched).toHaveLength(searches);

    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('app-product-card')!.textContent).toContain('Other Kettle');
  });

  it('does not ask again for the order the run already came back in', async () => {
    const fixture = await finished();

    await rankBy(fixture, 'score');

    expect(agent.ranked).toEqual([]);
  });

  it('says a re-order failed beside the results it left alone', async () => {
    /* Not the banner that means the run failed: the run did not, its products are
       still on the screen, and the log panel must not start offering a bug
       report about a search that worked. */
    agent.rankResponse = () => throwError(() => new Error('offline'));
    const fixture = await finished();

    await rankBy(fixture, 'rating');

    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('.results .banner')!.textContent).toContain(
      'still best score first, not best rated first',
    );
    expect(page.querySelector('app-progress-log .save')).toBeNull();
    expect(page.querySelector('app-product-card')!.textContent).toContain('Best Kettle');
  });

  it('names the orders a failed re-order is about the way the control does', async () => {
    /* "Could not re-order these by price; they are still ranked by score", beside a
       control whose options read "Cheapest first" and "Best score first": neither word
       was anywhere on the screen. A server older than the page sends no labels, and
       the names are all there is to say. */
    agent.rankResponse = () => throwError(() => new Error('offline'));
    const fixture = await finished();
    await rankBy(fixture, 'price');
    const banner = () =>
      (fixture.nativeElement as HTMLElement).querySelector('.results .banner')!.textContent;

    expect(banner()).toContain('they are still best score first, not cheapest first');

    const older = { ...DEFAULTS } as Partial<AgentDefaults>;
    delete older.sort_labels;
    agent.defaultsResponse = of(older as AgentDefaults);
    // A run of its own: the first one completed the stream it came back on.
    agent.stream = new Subject<SearchEvent>();
    const unlabelled = await finished();
    await rankBy(unlabelled, 'price');

    expect(
      (unlabelled.nativeElement as HTMLElement).querySelector('.results .banner')!.textContent,
    ).toContain('they are still by score, not by price');
  });

  it('says what the server said about a re-order it refused', async () => {
    /* The server names what it refused and why -- a body past its cap, a
       criterion it does not sort by -- and a sentence written here on top of
       that sent the reader after a server that had answered. */
    agent.rankResponse = () =>
      throwError(
        () =>
          new HttpErrorResponse({
            status: 413,
            error: { error: 'Request body is too large.', field: null },
          }),
      );
    const fixture = await finished();

    await rankBy(fixture, 'rating');

    const banner = (fixture.nativeElement as HTMLElement).querySelector('.results .banner')!;
    expect(banner.textContent).toContain('Request body is too large.');
    expect(banner.textContent).not.toContain('still running');
  });

  it('puts the Rank by control back when the re-order did not happen', async () => {
    /** The control is the one thing on the page saying what these are sorted by. */
    agent.rankResponse = () => throwError(() => new Error('offline'));
    const fixture = await finished();

    await rankBy(fixture, 'rating');

    const select = (fixture.nativeElement as HTMLElement).querySelector<HTMLSelectElement>(
      'select[name="resort"]',
    )!;
    expect(select.value).toBe('score');
  });

  it('leaves the Rank by control on the order the re-sort delivered', async () => {
    const fixture = await finished();

    await rankBy(fixture, 'price');

    const select = (fixture.nativeElement as HTMLElement).querySelector<HTMLSelectElement>(
      'select[name="resort"]',
    )!;
    expect(select.value).toBe('price');
  });

  it('drops a re-order that answers after the next search has started', async () => {
    /* The form stays usable through a re-sort, so a shopper can ask for one and
       search again before it answers. Left running, its answer landed on the
       cleared page and put the finished run's products back under a progress
       panel narrating the next one. */
    const reorder = new Subject<SearchResult>();
    agent.rankResponse = () => reorder;
    const fixture = await finished();
    await rankBy(fixture, 'price');

    await searchAgain(fixture, 'toaster');
    reorder.next({ ...RESULT, sort_by: 'price' });
    await fixture.whenStable();

    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('app-product-card')).toBeNull();
    expect(page.querySelector('.results')).toBeNull();
  });

  it('re-enables Download results when a new run cancels a re-order', async () => {
    /* The flag that greys the button out is cleared by the answer, and the
       cancelled request has none to give. */
    agent.rankResponse = () => new Subject<SearchResult>();
    const fixture = await finished();
    await rankBy(fixture, 'price');
    await searchAgain(fixture, 'toaster');

    agent.stream.next({ kind: 'result', result: RESULT });
    agent.stream.complete();
    await fixture.whenStable();

    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector<HTMLButtonElement>('.results-actions .save')!.disabled).toBe(false);
  });

  it('hands the finished run over as the file the API answered with', async () => {
    /* What `--json` writes, because it is what the server sent: the browser saves
       the answer rather than composing a shape of its own. */
    const blobs: Blob[] = [];
    const links: HTMLAnchorElement[] = [];
    vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => {
      blobs.push(blob as Blob);
      return 'blob:results';
    });
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      links.push(this);
    });
    const page = (await finished()).nativeElement as HTMLElement;

    page.querySelector<HTMLButtonElement>('.results-actions .save')!.click();

    expect(JSON.parse(await blobs[0].text())).toEqual(RESULT.products);
    expect(links[0].download).toMatch(/^buy-agent-results-\d{8}-\d{6}\.json$/);
  });

  it("says what the run took out, in Python's words and not its own", async () => {
    /* "Why is the one I had in mind not in there?" used to be answerable only from a
       log line that had scrolled past, or from a `-v` nobody had run. The sentence is
       the step's own -- the page groups and counts, and composes nothing. */
    const page = (await finished()).nativeElement as HTMLElement;
    const panel = page.querySelector('.dropped')!;

    expect(panel.querySelector('summary')!.textContent).toContain('1 candidate');
    expect(panel.textContent).toContain('The 5 best kettles of 2026');
    expect(panel.textContent).toContain('Reads as an article.');
  });

  it('counts more than one the way a reader would read it', async () => {
    const page = (
      await finished({
        ...RESULT,
        dropped: [
          ...RESULT.dropped,
          { name: 'Invented Kettle', step: 'ground', reason: 'No page mentions it.' },
        ],
      })
    ).nativeElement as HTMLElement;

    expect(page.querySelector('.dropped summary')!.textContent).toContain('2 candidates');
  });

  it('shows no panel at all for a run that took nothing out', async () => {
    const page = (await finished({ ...RESULT, dropped: [] })).nativeElement as HTMLElement;

    expect(page.querySelector('.dropped')).toBeNull();
  });

  it('keeps what the run took out when the results are re-ordered', async () => {
    /* A re-sort runs no pipeline and so answers an empty `dropped` (ADR-0035).
       Taken rather than carried across, re-ordering quietly emptied the panel
       saying what the run itself had left out. */
    const fixture = await finished();

    await rankBy(fixture, 'price');

    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('.dropped')).not.toBeNull();
    expect(page.querySelector('.dropped')!.textContent).toContain('The 5 best kettles of 2026');
  });

  it('says what was taken out even when the run reported nothing at all', async () => {
    /* The case the panel is most for: an empty report and the shopper's own limits
       are why. The banner above says to read the progress; this says it outright. */
    const page = (
      await finished({
        ...RESULT,
        count: 0,
        products: [],
        dropped: [{ name: 'Best Kettle', step: 'limits', reason: 'Outside the limits you set.' }],
      })
    ).nativeElement as HTMLElement;

    expect(page.textContent).toContain('Nothing came back');
    expect(page.querySelector('.dropped')!.textContent).toContain('Outside the limits you set.');
  });

  /** The same run, each product linked to a page of its own. */
  const LINKED: SearchResult = {
    ...RESULT,
    products: RESULT.products.map((entry) => ({
      ...entry,
      url: `https://shop.example/${entry.rank}`,
    })),
  };

  it('puts a picture of its page beside every product, where the server takes them', async () => {
    /* Whether it takes them is the server's to say (ADR-0065); the highlighted
       cards and the ones under "more the agent found" are told alike. */
    agent.defaultsResponse = of(defaults({ top: 2, screenshots: true }));
    const page = (await finished(LINKED)).nativeElement as HTMLElement;

    const shots = [...page.querySelectorAll<HTMLAnchorElement>('app-product-card a.shot')];
    expect(shots.map((shot) => shot.getAttribute('href'))).toEqual([
      'https://shop.example/1',
      'https://shop.example/2',
      'https://shop.example/3',
    ]);
  });

  it('draws no pictures where the server takes none', async () => {
    const page = (await finished(LINKED)).nativeElement as HTMLElement;

    expect(page.querySelectorAll('app-product-card')).toHaveLength(3);
    expect(page.querySelector('app-product-card .shot')).toBeNull();
  });
});

describe('App what changed since last time', () => {
  let agent: FakeAgent;

  beforeEach(() => {
    localStorage.clear();
    agent = new FakeAgent();
    TestBed.configureTestingModule({ providers: [{ provide: AgentService, useValue: agent }] });
  });

  /** A finished run that has a previous one to be compared with. */
  const COMPARED: SearchResult = {
    ...RESULT,
    compared_with: '11 Sep',
    changes: [
      {
        name: 'Best Kettle',
        movement: 'cheaper',
        price_label: '99.00 USD',
        was_label: '119.00 USD',
        delta: -20,
        detail: '99.00 USD, 20.00 USD cheaper than on 11 Sep.',
      },
    ],
  };

  /** A product whose price held, and one whose price there was nothing to compare with:
   *  each is listed, and neither is a change. */
  const STEADY: Change = {
    name: 'Good Kettle',
    movement: 'steady',
    price_label: '200.00 USD',
    was_label: '200.00 USD',
    delta: 0,
    detail: '200.00 USD, unchanged since 11 Sep.',
  };
  const UNPLACED: Change = {
    name: 'Other Kettle',
    movement: 'unplaced',
    price_label: 'price unknown',
    was_label: 'price unknown',
    delta: null,
    detail: 'price unknown now and price unknown on 11 Sep, so there is no movement to report.',
  };

  const finished = (result: SearchResult = COMPARED) => ran(agent, 'kettle', result);

  /** Pick a criterion out of the Re-order these control beside the results. */
  const rankBy = async (fixture: ComponentFixture<App>, criterion: string) => {
    const select = (fixture.nativeElement as HTMLElement).querySelector<HTMLSelectElement>(
      'select[name="resort"]',
    )!;
    select.value = criterion;
    select.dispatchEvent(new Event('change'));
    await fixture.whenStable();
  };

  it("says what moved since the last run, in Python's words", async () => {
    /* The reason to run the same search twice, and the agent had no memory of
       having run it at all (ADR-0060). */
    const page = (await finished()).nativeElement as HTMLElement;
    const panel = page.querySelector('.changes')!;

    expect(panel.querySelector('summary')!.textContent).toContain('1 change since 11 Sep');
    expect(panel.textContent).toContain('Best Kettle');
    expect(panel.textContent).toContain('99.00 USD, 20.00 USD cheaper than on 11 Sep.');
    expect(panel.querySelector('.moved-cheaper')).not.toBeNull();
  });

  it('counts more than one the way a reader would read it', async () => {
    const page = (
      await finished({
        ...COMPARED,
        changes: [
          ...COMPARED.changes,
          {
            name: 'Gone Kettle',
            movement: 'gone',
            price_label: null,
            was_label: '80.00 USD',
            delta: null,
            detail: 'Reported at 80.00 USD on 11 Sep, and not in this run.',
          },
        ],
      })
    ).nativeElement as HTMLElement;

    expect(page.querySelector('.changes summary')!.textContent).toContain('2 changes since');
  });

  it('counts what moved, and lists everything it compared', async () => {
    /* Every product is listed, the unchanged ones too -- and counted, they headed a
       run in which no price had moved "7 changes since 27 Sep". */
    const page = (await finished({ ...COMPARED, changes: [...COMPARED.changes, STEADY, UNPLACED] }))
      .nativeElement as HTMLElement;

    expect(page.querySelector('.changes summary')!.textContent).toContain('1 change since 11 Sep');
    expect(page.querySelectorAll('.movements li')).toHaveLength(3);
  });

  it('says nothing moved when nothing did', async () => {
    const page = (await finished({ ...COMPARED, changes: [STEADY, UNPLACED] }))
      .nativeElement as HTMLElement;
    const summary = page.querySelector('.changes summary')!.textContent!;

    expect(summary).toContain('Nothing moved since 11 Sep');
    expect(summary).not.toContain('change');
    expect(page.querySelector('.changes')!.textContent).toContain('unchanged since 11 Sep');
  });

  it('draws each product apart from what it did, and colours what moved', async () => {
    /* Left to the browser, the list was bulleted and indented and the name ran
       straight into the sentence after it -- "Best Kettle99.00 USD" -- Angular
       dropping the whitespace between the two spans. jsdom lays nothing out, but it
       does cascade, so what is asserted is the rule each line is drawn by. */
    const page = (await finished({ ...COMPARED, changes: [...COMPARED.changes, STEADY] }))
      .nativeElement as HTMLElement;
    const list = page.querySelector<HTMLElement>('.movements')!;
    const [cheaper, steady] = [...list.querySelectorAll('li')];

    expect(getComputedStyle(list).listStyle).toContain('none');
    expect(getComputedStyle(cheaper!).display).toBe('flex');
    expect(getComputedStyle(cheaper!).gap).toBeTruthy();
    expect(getComputedStyle(cheaper!.querySelector('.moved-name')!).fontWeight).toBe('600');
    /* The sentence says "cheaper" either way; the colour is the glance. The tokens
       live in styles.css, which the unit tests do not load, and jsdom 31 resolves
       var(): left undefined, both lines would inherit the same black. */
    const root = document.documentElement.style;
    root.setProperty('--good', '#0f7b52');
    root.setProperty('--text-dim', '#5c6470');
    try {
      expect(getComputedStyle(cheaper!.querySelector('.moved-why')!).color).not.toBe(
        getComputedStyle(steady!.querySelector('.moved-why')!).color,
      );
    } finally {
      root.removeProperty('--good');
      root.removeProperty('--text-dim');
    }
  });

  it('shows no panel for a first run of a search', async () => {
    const page = (await finished(RESULT)).nativeElement as HTMLElement;

    expect(page.querySelector('.changes')).toBeNull();
  });

  it('keeps what moved when the results are re-ordered', async () => {
    /* A re-sort ran no pipeline, so it compared nothing and answers empty -- carried
       across for the reason `dropped` is (ADR-0035, ADR-0060). */
    const fixture = await finished();

    await rankBy(fixture, 'price');

    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector('.changes')!.textContent).toContain('cheaper than on 11 Sep');
  });
});

describe('App with a price alert', () => {
  let agent: FakeAgent;

  beforeEach(() => {
    localStorage.clear();
    agent = new FakeAgent();
    TestBed.configureTestingModule({ providers: [{ provide: AgentService, useValue: agent }] });
  });

  const MET: SearchResult = {
    ...RESULT,
    alert: {
      below: 100,
      below_label: '100.00 USD',
      met: ['Best Kettle'],
      detail: 'At or under 100.00 USD: Best Kettle at 99.00 USD.',
    },
  };

  it("says the alert was met, in Python's sentence, above the results", async () => {
    /* Told and never applied (ADR-0080): every product is still listed. */
    const page = (await ran(agent, 'kettle', MET)).nativeElement as HTMLElement;
    const alert = page.querySelector('.alert')!;

    expect(alert.textContent).toContain('Price alert met.');
    expect(alert.textContent).toContain('At or under 100.00 USD: Best Kettle at 99.00 USD.');
    expect(alert.classList).toContain('met');
    expect(page.querySelectorAll('app-product-card')).toHaveLength(3);
    expect(alert.compareDocumentPosition(page.querySelector('.results')!)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
  });

  it('says in words when it was not met, so the colour is not the only carrier', async () => {
    const page = (
      await ran(agent, 'kettle', {
        ...RESULT,
        alert: {
          below: 50,
          below_label: '50.00 USD',
          met: [],
          detail:
            'Nothing found is at or under 50.00 USD; the cheapest is Best Kettle at 99.00 USD.',
        },
      })
    ).nativeElement as HTMLElement;
    const alert = page.querySelector('.alert')!;

    expect(alert.textContent).toContain('Price alert not met.');
    expect(alert.classList).not.toContain('met');
  });

  it('shows nothing for a run given no alert', async () => {
    const page = (await ran(agent, 'kettle', RESULT)).nativeElement as HTMLElement;

    expect(page.querySelector('.alert')).toBeNull();
  });

  it('shows what the run worked with, folded to its one line', async () => {
    const page = (await ran(agent, 'kettle', RESULT)).nativeElement as HTMLElement;

    const panel = page.querySelector('app-run-details details')!;
    expect(panel.hasAttribute('open')).toBe(false);
    expect(panel.querySelector('summary')!.textContent).toContain(
      'gemma4:12b on Ollama · 330 of 16,384 context tokens',
    );
  });

  it('keeps what the run worked with when the results are re-ordered', async () => {
    /* A re-sort ran nothing and answers `run: null`, as it answers `dropped` empty. */
    const fixture = await ran(agent, 'kettle', RESULT);
    const select = (fixture.nativeElement as HTMLElement).querySelector<HTMLSelectElement>(
      'select[name="resort"]',
    )!;
    select.value = 'price';
    select.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    expect((fixture.nativeElement as HTMLElement).querySelector('app-run-details')).not.toBeNull();
  });

  it('shows no details from a server that sends none', async () => {
    const page = (await ran(agent, 'kettle', { ...RESULT, run: null }))
      .nativeElement as HTMLElement;

    expect(page.querySelector('app-run-details')).toBeNull();
  });

  it("keeps the run's alert when the results are re-ordered", async () => {
    /* A re-sort ran no pipeline and answers `alert: null`, as it answers `dropped`
       empty (ADR-0035). */
    const fixture = await ran(agent, 'kettle', MET);
    const select = (fixture.nativeElement as HTMLElement).querySelector<HTMLSelectElement>(
      'select[name="resort"]',
    )!;
    select.value = 'price';
    select.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    expect((fixture.nativeElement as HTMLElement).querySelector('.alert')!.textContent).toContain(
      'Best Kettle at 99.00 USD',
    );
  });
});

describe('App reading the request', () => {
  let agent: FakeAgent;

  beforeEach(() => {
    localStorage.clear();
    agent = new FakeAgent();
    TestBed.configureTestingModule({ providers: [{ provide: AgentService, useValue: agent }] });
  });

  it('asks the server what the request asks for, when it is left', async () => {
    const fixture = await render();

    await fill(fixture, 'request', 'kettle under $90', true);

    expect(agent.boundsAsked).toEqual(['kettle under $90']);
  });

  it('asks nothing about an empty request and drops what it last read', async () => {
    const fixture = await render();
    await fill(fixture, 'request', 'kettle under $90', true);

    await fill(fixture, 'request', '', true);

    expect(agent.boundsAsked).toEqual(['kettle under $90']);
  });

  it('offers what the server read, in the box that would enforce it', async () => {
    /* Filled in and shown: the form fills the box, says so beside the request, and
       the shopper submits it or undoes it (ADR-0094). */
    agent.boundsResponse = (request) =>
      of({
        request,
        noticed: [
          {
            bound: 'max_price',
            value: 90,
            phrase: 'under $90',
            note: 'From your request: "under $90".',
          },
        ],
      });
    const fixture = await render();

    await fill(fixture, 'request', 'kettle under $90', true);

    const page = fixture.nativeElement as HTMLElement;
    const box = page.querySelector<HTMLInputElement>('input[name="max_price"]')!;
    expect(box.value).toBe('90');
    expect(page.textContent).toContain('From your request: "under $90".');
    expect(page.querySelector('.from-request')!.textContent).toContain('“under $90”');
  });

  it('keeps the form working when the server cannot be asked', async () => {
    agent.boundsResponse = () => throwError(() => new Error('down'));
    const fixture = await render();

    await fill(fixture, 'request', 'kettle under $90', true);

    const page = fixture.nativeElement as HTMLElement;
    expect(page.querySelector<HTMLInputElement>('input[name="max_price"]')!.value).toBe('');
  });

  it('runs a search that waited on a reading the server then could not give', async () => {
    /* The form holds a submit until the request it sends has been read (ADR-0094); a
       reading that fails is one that noticed nothing, and a run left waiting on it
       would wait for ever. */
    const reading = new Subject<BoundsCheck>();
    agent.boundsResponse = () => reading;
    const fixture = await render();
    await fill(fixture, 'request', 'kettle under $90', true);
    (fixture.nativeElement as HTMLElement)
      .querySelector('form')!
      .dispatchEvent(new Event('submit'));
    await fixture.whenStable();
    expect(agent.searched).toHaveLength(0);

    reading.error(new Error('down'));
    await fixture.whenStable();

    expect(agent.searched).toHaveLength(1);
  });
});

describe('App paying', () => {
  let agent: FakeAgent;

  beforeEach(() => {
    localStorage.clear();
    agent = new FakeAgent();
    TestBed.configureTestingModule({ providers: [{ provide: AgentService, useValue: agent }] });
  });

  afterEach(() => vi.restoreAllMocks());

  /** A finished run, started with paying either on or off. */
  const finished = async (pay: boolean) => {
    const fixture = await render();
    if (pay) {
      const box = (fixture.nativeElement as HTMLElement).querySelector<HTMLInputElement>(
        'input[name="pay"]',
      )!;
      box.checked = true;
      box.dispatchEvent(new Event('change'));
      await fixture.whenStable();
    }
    return ran(agent, 'kettle', RESULT, fixture);
  };

  /** Click Pay on the first card, then confirm it. */
  const buyTheTopOne = async (fixture: ComponentFixture<App>) => {
    const page = fixture.nativeElement as HTMLElement;
    page.querySelector<HTMLButtonElement>('app-product-card .pay')!.click();
    await fixture.whenStable();
    page.querySelector<HTMLButtonElement>('app-product-card .confirm .pay')!.click();
    await fixture.whenStable();
  };

  it('offers no payment on a run that did not ask to pay', async () => {
    const page = (await finished(false)).nativeElement as HTMLElement;
    expect(page.querySelector('app-product-card .pay')).toBeNull();
  });

  /** Set one paying control in the form, the way a click or a keystroke does. */
  const setPaying = async (
    fixture: ComponentFixture<App>,
    name: string,
    value: string | boolean,
  ) => {
    const control = (fixture.nativeElement as HTMLElement).querySelector<
      HTMLInputElement | HTMLSelectElement
    >(`[name="${name}"]`)!;
    if (typeof value === 'boolean') {
      (control as HTMLInputElement).checked = value;
      control.dispatchEvent(new Event('change'));
    } else {
      control.value = value;
      control.dispatchEvent(new Event(control instanceof HTMLSelectElement ? 'change' : 'input'));
    }
    await fixture.whenStable();
  };

  it('offers a payment on results already in once paying is ticked', async () => {
    /* Paying runs no pipeline (ADR-0046), and the run's own setting only ever decided
       whether its cards had a button: ticked once the results were in, the box did
       nothing until the same search was run again, and said nothing about why. */
    const fixture = await finished(false);
    await setPaying(fixture, 'pay', true);

    await buyTheTopOne(fixture);

    expect(agent.paid).toHaveLength(1);
    expect(agent.paid[0].rail).toBe('dry-run');
  });

  it('takes the buttons away again once paying is unticked', async () => {
    const fixture = await finished(true);
    const page = fixture.nativeElement as HTMLElement;
    page.querySelector<HTMLButtonElement>('app-product-card .pay')!.click();
    await fixture.whenStable();

    await setPaying(fixture, 'pay', false);

    expect(page.querySelector('app-product-card .pay')).toBeNull();
    expect(page.querySelector('app-product-card .confirm'), 'nor the open confirmation').toBeNull();
  });

  it('pays through the rail, endpoint and limit the form holds now', async () => {
    /* What the confirmation restates and what is sent are the same settings: the
       form's as they stand, not the run's as it was started. */
    const fixture = await finished(true);
    await setPaying(fixture, 'rail', 'http');
    await setPaying(fixture, 'merchantUrl', 'https://pay.example');
    await setPaying(fixture, 'spend_limit', '500');

    const page = fixture.nativeElement as HTMLElement;
    page.querySelector<HTMLButtonElement>('app-product-card .pay')!.click();
    await fixture.whenStable();
    expect(page.querySelector('app-product-card .confirm')!.textContent).toContain(
      'will be charged',
    );
    page.querySelector<HTMLButtonElement>('app-product-card .confirm .pay')!.click();
    await fixture.whenStable();

    expect(agent.paid[0]).toMatchObject({
      rail: 'http',
      merchant_url: 'https://pay.example',
      spend_limit: 500,
    });
  });

  it('sends the run, the rank and the approval, and nothing else', async () => {
    const fixture = await finished(true);
    await buyTheTopOne(fixture);

    expect(agent.paid).toHaveLength(1);
    expect(agent.paid[0].rank).toBe(1);
    expect(agent.paid[0].products).toHaveLength(RESULT.products.length);
    expect(agent.paid[0].approved).toEqual({
      title: RESULT.products[0].name,
      price: RESULT.products[0].price,
      currency: 'USD',
    });
    expect(agent.paid[0].rail).toBe('dry-run');
  });

  it('pays in the currency the run was counted in, not a second vote', async () => {
    /* The cart is built by the server out of the products posted back, and left to
       vote on them it can land on another currency than the cards were priced in
       (ADR-0056). */
    const fixture = await finished(true);
    await buyTheTopOne(fixture);

    expect(agent.paid[0].scale).toBe(RESULT.scale);
  });

  it('shows the receipt on the card that was bought', async () => {
    const fixture = await finished(true);
    await buyTheTopOne(fixture);

    const page = fixture.nativeElement as HTMLElement;
    expect(page.textContent).toContain('ref-abc');
    expect(page.textContent).toContain('Nothing was charged.');
  });

  /** Put text in a number box the browser cannot read, which it reports as empty. */
  const unreadable = async (fixture: ComponentFixture<App>, name: string, bad = true) => {
    const input = (fixture.nativeElement as HTMLElement).querySelector<HTMLInputElement>(
      `input[name="${name}"]`,
    )!;
    Object.defineProperty(input, 'validity', { value: { badInput: bad }, configurable: true });
    input.value = '';
    input.dispatchEvent(new Event('input'));
    await fixture.whenStable();
  };

  describe('held back by a paying setting the form marks', () => {
    /* Paying follows the form as it stands, so it is held to what a run is held to:
       a run cannot start past a marked box, and a payment may not either. An
       unreadable spend limit reads as null, which the server takes for no limit, so
       "500-" typed into it paid with no limit at all. */
    it('offers no payment while the spend limit is unreadable, and says why', async () => {
      const fixture = await finished(true);
      await setPaying(fixture, 'spend_limit', '500');
      await unreadable(fixture, 'spend_limit');

      const page = fixture.nativeElement as HTMLElement;
      expect(page.querySelector('app-product-card button.pay')).toBeNull();
      expect(page.querySelector('app-product-card .held')!.textContent).toContain(
        'Paying waits on Spend limit: That is not a number.',
      );

      await unreadable(fixture, 'spend_limit', false);

      expect(page.querySelector('app-product-card button.pay')).not.toBeNull();
    });

    it('offers no payment while the spend limit is out of range', async () => {
      const fixture = await finished(true);
      await setPaying(fixture, 'spend_limit', '0');

      const page = fixture.nativeElement as HTMLElement;
      expect(page.querySelector('app-product-card button.pay')).toBeNull();
      expect(page.querySelector('app-product-card .held')!.textContent).toContain('Between');
    });

    it('buys nothing on an approval that arrives once paying is off or held', async () => {
      /* The cards offer nothing then, so this is an approval in flight when the
         switch moved -- not one to send. */
      const fixture = await finished(true);
      const card = fixture.debugElement.query(By.directive(ProductCard))
        .componentInstance as ProductCard;
      const approval = { title: RESULT.products[0].name, price: 100, currency: 'USD' };

      await setPaying(fixture, 'spend_limit', '0');
      card.pay.emit(approval);
      await setPaying(fixture, 'spend_limit', '');
      await setPaying(fixture, 'pay', false);
      card.pay.emit(approval);
      await fixture.whenStable();

      expect(agent.paid).toEqual([]);
    });
  });

  describe('a payment refused on a paying setting', () => {
    /* A payment endpoint the rail needs was refused when a run started, on its box.
       Ticked once the results are in, it is refused when the payment is, and is marked
       on its box the same way -- not left as a sentence above the first card, a screen
       away from both the box and the card that was pressed. */
    const NEEDS_ADDRESS = 'Paying through HTTP endpoint needs an address.';

    const refusedOn = async (field: string) => {
      agent.payResponse = () => throwError(() => ({ error: { error: NEEDS_ADDRESS, field } }));
      const fixture = await finished(false);
      await setPaying(fixture, 'pay', true);
      await setPaying(fixture, 'rail', 'http');
      await buyTheTopOne(fixture);
      return fixture;
    };

    const box = (fixture: ComponentFixture<App>) =>
      (fixture.nativeElement as HTMLElement).querySelector<HTMLInputElement>(
        'input[name="merchantUrl"]',
      )!;

    it('marks the box it names, and holds paying on it', async () => {
      const fixture = await refusedOn('merchant_url');
      const page = fixture.nativeElement as HTMLElement;

      expect(box(fixture).getAttribute('aria-invalid')).toBe('true');
      expect(page.querySelector('details.advanced')!.hasAttribute('open')).toBe(true);
      expect(page.querySelector('app-product-card button.pay')).toBeNull();
      expect(page.querySelector('app-product-card .held')!.textContent).toContain(
        `Paying waits on Payment endpoint: ${NEEDS_ADDRESS}`,
      );
      expect(page.textContent).toContain('Nothing was bought');
    });

    it('lets go once the box holds something else', async () => {
      const fixture = await refusedOn('merchant_url');

      await setPaying(fixture, 'merchantUrl', 'https://pay.example');

      const page = fixture.nativeElement as HTMLElement;
      expect(box(fixture).getAttribute('aria-invalid')).toBeNull();
      expect(page.querySelector('app-product-card button.pay')).not.toBeNull();
      expect(page.textContent, 'nor says it any more').not.toContain('Nothing was bought');
    });

    it('lets go once the rail is one that needs no endpoint', async () => {
      /* The way out of "needs an address" for somebody with no endpoint is the dry run,
         whose box is as blank and disabled: held against the value alone, paying stayed
         held where nothing could be typed, and unticked, the summary still counted a
         setting to look at in a block it had hidden. */
      const fixture = await refusedOn('merchant_url');
      const page = fixture.nativeElement as HTMLElement;

      await setPaying(fixture, 'rail', 'dry-run');

      expect(box(fixture).getAttribute('aria-invalid')).toBeNull();
      expect(page.querySelector('app-product-card button.pay')).not.toBeNull();
    });

    it('counts no setting to look at once paying is unticked', async () => {
      const fixture = await refusedOn('merchant_url');

      await setPaying(fixture, 'pay', false);

      expect((fixture.nativeElement as HTMLElement).querySelector('summary .flagged')).toBeNull();
    });

    it('holds the mark against what the payment sent, not what the run did', async () => {
      /* The run went out with one endpoint; the payment, with the box changed since,
         with another. Held against the run's, the refusal read as already moved on. */
      agent.payResponse = () =>
        throwError(() => ({
          error: { error: 'The payment endpoint did not answer.', field: 'merchant_url' },
        }));
      const fixture = await render();
      await setPaying(fixture, 'pay', true);
      await setPaying(fixture, 'rail', 'http');
      await setPaying(fixture, 'merchantUrl', 'https://old.example');
      await ran(agent, 'kettle', RESULT, fixture);
      await setPaying(fixture, 'merchantUrl', 'https://new.example');

      await buyTheTopOne(fixture);

      expect(box(fixture).getAttribute('aria-invalid')).toBe('true');
      expect(agent.paid[0].merchant_url).toBe('https://new.example');
    });

    it('marks nothing for a refusal that names no box on the form', async () => {
      /* "approved" is the echo the page sent, and "products" the run's: neither is a
         setting anybody can put right. */
      const fixture = await refusedOn('approved');
      const page = fixture.nativeElement as HTMLElement;

      expect(page.querySelector('[aria-invalid="true"]')).toBeNull();
      expect(page.querySelector('summary .flagged'), 'nor a setting to look at').toBeNull();
      expect(page.querySelector('app-product-card button.pay')).not.toBeNull();
      expect(page.textContent).toContain('Nothing was bought');
    });
  });

  it('leaves the cards under the spend limit payable when one is over it', async () => {
    /* "Good Kettle costs 200.00 USD, over the 150.00 USD spend limit" is about that cart
       and not about the box: marked on it, it held every card, the ones under the
       limit too, until a limit nobody had got wrong was changed. */
    agent.payResponse = () =>
      throwError(() => ({
        error: {
          error: 'Best Kettle costs 100.00 USD, over the 50.00 USD spend limit.',
          field: 'spend_limit',
        },
      }));
    const fixture = await finished(true);
    await setPaying(fixture, 'spend_limit', '50');
    await buyTheTopOne(fixture);

    const page = fixture.nativeElement as HTMLElement;
    expect(
      page.querySelector('input[name="spend_limit"]')!.getAttribute('aria-invalid'),
    ).toBeNull();
    expect(page.querySelector('app-product-card .held')).toBeNull();
    expect(page.querySelectorAll('app-product-card button.pay').length).toBeGreaterThan(0);
    expect(page.textContent).toContain('Nothing was bought. Best Kettle costs 100.00 USD');
  });

  it('pays in the currency the run was counted in after the form names another', async () => {
    /* The rail, endpoint and limit follow the form as it stands, and the currency does
       not: the products were counted in the run's, and a cart counted in another is a
       second vote (ADR-0056). The spend limit's hint names the run's too, since that is
       the currency the limit is checked in. */
    const fixture = await render();
    const page = fixture.nativeElement as HTMLElement;
    const currency = page.querySelector<HTMLSelectElement>('select[name="currency"]')!;
    currency.value = 'EUR';
    currency.dispatchEvent(new Event('change'));
    await setPaying(fixture, 'pay', true);
    await ran(agent, 'kettle', { ...RESULT, scale: 'EUR' }, fixture);

    currency.value = 'GBP';
    currency.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    const hint = page.querySelector('input[name="spend_limit"]')!.closest('.field')!.textContent;
    await buyTheTopOne(fixture);

    expect(hint).toContain('The most one payment may be, in EUR.');
    expect(agent.paid[0]).toMatchObject({ currency: 'EUR', scale: 'EUR' });
  });

  it("hands the run's seal back with a payment, and after a re-sort too", async () => {
    /* The server pays only for products it sealed (ADR-0092); a re-sort answers the same
       seal, since it is the same set, and the page pays with the one it holds. */
    const fixture = await render();
    await setPaying(fixture, 'pay', true);
    await ran(agent, 'kettle', RESULT, fixture);
    const resort = (fixture.nativeElement as HTMLElement).querySelector<HTMLSelectElement>(
      'select[name="resort"]',
    )!;
    resort.value = 'price';
    resort.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    await buyTheTopOne(fixture);

    expect(agent.ranked[0].seal).toBe('sealed by the server');
    expect(agent.paid[0]).toMatchObject({ seal: 'sealed by the server' });
  });

  it('says a payment failed beside the products and not in the run banner', async () => {
    /** The banner at the top means the *run* failed, and this run did not -- it found these. */
    agent.payResponse = () => throwError(() => ({ error: { error: 'Card declined' } }));
    const fixture = await finished(true);
    await buyTheTopOne(fixture);

    const page = fixture.nativeElement as HTMLElement;
    expect(page.textContent).toContain('Nothing was bought');
    expect(page.textContent).toContain('Card declined');
    expect(page.querySelectorAll('app-product-card').length).toBeGreaterThan(0);
  });

  it('pays for one thing at a time', async () => {
    /* A purchase abandoned halfway is not a question the page has moved on
       from; it is money in the air. */
    agent.payResponse = () => new Subject<{ receipt: Receipt }>();
    const fixture = await finished(true);
    await buyTheTopOne(fixture);

    const page = fixture.nativeElement as HTMLElement;
    const buttons = [...page.querySelectorAll<HTMLButtonElement>('app-product-card button.pay')];
    expect(buttons.every((button) => button.disabled)).toBe(true);
  });

  it('says which product it is paying for while it is paying', async () => {
    /* `App.paying` has always held the name; the cards were told only that it was
       not null, so none of them could say it was the one. A payment is two calls
       to a counterparty on a 30-second budget each, and the whole of what the page
       did about that wait was grey every button out -- the one action here that
       moves money being the only one with nothing saying it was under way. */
    agent.payResponse = () => new Subject<{ receipt: Receipt }>();
    const fixture = await finished(true);
    await buyTheTopOne(fixture);

    const cards = [...(fixture.nativeElement as HTMLElement).querySelectorAll('app-product-card')];
    const waiting = cards.filter((card) => card.querySelector('.authorising'));

    expect(waiting.length, 'exactly the card being paid for says so').toBe(1);
    expect(waiting[0].textContent).toContain('Authorising');
    expect(waiting[0].querySelector('h3')!.textContent).toContain('Best Kettle');
  });

  /** Ask for the same products in another order, the way the control beside the results does. */
  const reorder = async (fixture: ComponentFixture<App>, criterion: string) => {
    const select = (fixture.nativeElement as HTMLElement).querySelector<HTMLSelectElement>(
      'select[name="resort"]',
    )!;
    select.value = criterion;
    select.dispatchEvent(new Event('change'));
    await fixture.whenStable();
  };

  it('leaves the receipt on the product that was bought when the run is re-ordered', async () => {
    /* A re-sort ranks the same products again from 1 (ADR-0035), so a receipt
       filed under a rank moved to whatever came up that rank next: the page
       showed a purchase against a product nobody had bought, and offered the one
       that had been bought a Pay button for a second go. */
    const fixture = await finished(true);
    await buyTheTopOne(fixture);

    await reorder(fixture, 'price');

    const cards = [...(fixture.nativeElement as HTMLElement).querySelectorAll('app-product-card')];
    const bought = cards.filter((card) => card.textContent!.includes('ref-abc'));
    expect(bought).toHaveLength(1);
    expect(bought[0].textContent).toContain('Best Kettle');
    expect(bought[0].querySelector('.pay'), 'nothing left to buy on this one').toBeNull();
  });

  it('does not carry a confirmation over to whatever a re-order puts in its place', async () => {
    /* The second click is the one that spends the money, so it has to be about
       the product the first click was about. Tracked by rank, the card kept its
       component and swapped the product underneath it. */
    const fixture = await finished(true);
    const page = fixture.nativeElement as HTMLElement;
    page.querySelector<HTMLButtonElement>('app-product-card .pay')!.click();
    await fixture.whenStable();
    expect(page.querySelector('app-product-card .confirm')).not.toBeNull();

    await reorder(fixture, 'price');

    expect(page.querySelector('app-product-card .confirm')).toBeNull();
  });

  it('forgets the receipts when a new run replaces the products', async () => {
    const fixture = await finished(true);
    await buyTheTopOne(fixture);
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('ref-abc');

    agent.stream = new Subject<SearchEvent>();
    await ran(agent, 'toaster', RESULT, fixture);

    expect((fixture.nativeElement as HTMLElement).textContent).not.toContain('ref-abc');
  });

  it('drops a receipt that arrives after a new run has replaced the products', async () => {
    /* The payment is left to finish rather than unsubscribed -- a request that may
       have moved money is nobody's to abandon halfway -- so its answer has to be
       dropped when it lands. Receipts are filed by name, and a second search for the
       same thing finds the same names, so a late one marked a product this run never
       bought. */
    const answer = new Subject<{ receipt: Receipt }>();
    agent.payResponse = () => answer;
    const fixture = await finished(true);
    await buyTheTopOne(fixture);

    agent.stream = new Subject<SearchEvent>();
    await ran(agent, 'kettle again', RESULT, fixture);
    answer.next({ receipt: RECEIPT });
    answer.complete();
    await fixture.whenStable();

    expect((fixture.nativeElement as HTMLElement).textContent).not.toContain('ref-abc');
  });

  it('drops a failed payment that arrives after a new run has replaced the products', async () => {
    /* The other half of the same answer: a banner about a purchase the shopper made
       against products that are no longer on the page. */
    const answer = new Subject<{ receipt: Receipt }>();
    agent.payResponse = () => answer;
    const fixture = await finished(true);
    await buyTheTopOne(fixture);

    agent.stream = new Subject<SearchEvent>();
    await ran(agent, 'kettle again', RESULT, fixture);
    answer.error({ error: { error: 'Card declined' } });
    await fixture.whenStable();

    expect((fixture.nativeElement as HTMLElement).textContent).not.toContain('Nothing was bought');
  });
});
