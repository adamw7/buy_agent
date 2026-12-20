import { TestBed, ComponentFixture } from '@angular/core/testing';

import { accessibilityProblems } from '../a11y';
import { SearchForm } from './search-form';
import type { PaySettings } from './search-form';
import { LITELLM, TRTLLM, VLLM, defaults, status } from '../testing';
import type {
  AgentDefaults,
  InstalledModel,
  ModelSource,
  NoticedBound,
  SearchOptions,
} from '../agent.types';

const DEFAULTS = defaults();

/** What the server answers a region of the right shape the wrong way round with:
 *  a sentence and the box it came out of (ADR-0033). */
const REJECTED = { field: 'region', message: "'en-us' is not a search region." };

describe('SearchForm', () => {
  let fixture: ComponentFixture<SearchForm>;
  let submitted: SearchOptions[];

  const element = <T extends HTMLElement>(selector: string): T =>
    fixture.nativeElement.querySelector(selector) as T;

  /** Submit the form, the way clicking Find products does. */
  const send = async () => {
    element<HTMLFormElement>('form').dispatchEvent(new Event('submit'));
    await fixture.whenStable();
  };

  /** A second form, rendered after storage has been set up by the test. */
  const seeded = async (): Promise<HTMLElement> => {
    const next = TestBed.createComponent(SearchForm);
    next.componentRef.setInput('defaults', DEFAULTS);
    await next.whenStable();
    return next.nativeElement as HTMLElement;
  };

  const type = async (selector: string, value: string) => {
    const input = element<HTMLInputElement>(selector);
    input.value = value;
    input.dispatchEvent(new Event('input'));
    await fixture.whenStable();
  };

  /** Leave a field, which is when the form asks the server about what it holds -- and
   *  what Enter does to the request box on its way to submitting it. */
  const leave = async (selector: string) => {
    element<HTMLInputElement>(selector).dispatchEvent(new Event('change'));
    await fixture.whenStable();
  };

  const choose = async (selector: string, value: string) => {
    const select = element<HTMLSelectElement>(selector);
    select.value = value;
    select.dispatchEvent(new Event('change'));
    await fixture.whenStable();
  };

  /** Tell the form what the server reported serving, the way the page does. */
  const pulled = async (models: (string | InstalledModel)[]) => {
    fixture.componentRef.setInput(
      'status',
      status({
        models: models.map((model) =>
          typeof model === 'string' ? { name: model, completion: true } : model,
        ),
      }),
    );
    await fixture.whenStable();
  };

  const modelNames = (): string[] =>
    [...fixture.nativeElement.querySelectorAll('select[name="model"] option')].map(
      (option) => (option as HTMLOptionElement).value,
    );

  /** What each entry reads as, which is where anything wrong with it is said. */
  const modelLabels = (): string[] =>
    [...fixture.nativeElement.querySelectorAll('select[name="model"] option')].map(
      (option) => (option as HTMLOptionElement).textContent ?? '',
    );

  /** The submit button, which is where a field the server would refuse shows up. */
  const submit = () => element<HTMLButtonElement>('button[type="submit"]');

  /** What is said under the field with this name, if anything is. */
  const problem = (name: string): string =>
    element(`input[name="${name}"]`).closest('label')!.querySelector('.problem')?.textContent ?? '';

  /** Make a number box report what a box holding `12abc` reports: nothing for a
   *  value, and a `badInput` saying why. jsdom sanitises the value away exactly
   *  as a browser does, but has no user to have typed the rest, so the validity
   *  is the half that has to be staged. */
  const unreadable = async (name: string, bad = true) => {
    const input = element<HTMLInputElement>(`input[name="${name}"]`);
    Object.defineProperty(input, 'validity', {
      value: { badInput: bad },
      configurable: true,
    });
    input.value = '';
    input.dispatchEvent(new Event('input'));
    await fixture.whenStable();
  };

  /** Tell the form what the server made of the sources it was asked about. */
  const checked = async (sources: string, error: string) => {
    fixture.componentRef.setInput('checked', { sources, error });
    await fixture.whenStable();
  };

  /** The line beside the request naming what it filled in, or '' with none. */
  const fromRequest = (): string =>
    element('.from-request span')?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
  const undo = () => element<HTMLButtonElement>('.from-request button');

  /** Tell the form what the server read out of the request it was asked about. */
  const noticed = async (request: string, bounds: NoticedBound[]) => {
    fixture.componentRef.setInput('noticed', { request, noticed: bounds });
    await fixture.whenStable();
  };

  beforeEach(async () => {
    localStorage.clear();
    submitted = [];
    fixture = TestBed.createComponent(SearchForm);
    fixture.componentRef.setInput('defaults', DEFAULTS);
    fixture.componentInstance.run.subscribe((options) => submitted.push(options));
    await fixture.whenStable();
  });

  it('is a form an assistive technology can fill in and be refused by', async () => {
    /* ADR-0033 puts every refusal on the box it is about, which is a claim about
       what somebody can perceive and reach before it is one about a CSS class: a
       mark drawn as a colour on a border says nothing to a reader who cannot see
       it. The box carries `aria-invalid`, the sentence under it is a live
       `role="alert"` the box itself points at, and every control in the panel
       has a name. */
    await type('input[name="request"]', 'kettle');
    const paying = element<HTMLInputElement>('input[name="pay"]');
    paying.checked = true;
    paying.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    await type('input[name="results"]', '99');
    await type('input[name="sources"]', 'rtings');
    await checked('rtings', 'A source has to name a site or a handle.');

    expect(element<HTMLDetailsElement>('details.advanced').open).toBe(true);
    expect(element('input[name="results"]').getAttribute('aria-invalid')).toBe('true');
    expect(element('input[name="sources"]').getAttribute('aria-invalid')).toBe('true');
    expect(
      element('input[name="results"]')
        .closest('label')!
        .querySelector('.problem')!
        .getAttribute('role'),
    ).toBe('alert');

    /* And the box points at that sentence rather than only announcing it once as
       it appears: a reader arriving at a box already marked is otherwise told
       there is a problem and never which. */
    for (const name of ['results', 'sources']) {
      const box = element(`input[name="${name}"]`);
      const described = box.getAttribute('aria-describedby');
      const sentence = box.closest('label')!.querySelector('.problem')!;
      expect(described, name).not.toBeNull();
      expect(sentence.id, name).toBe(described);
      expect(sentence.textContent?.trim(), name).not.toBe('');
    }

    expect(await accessibilityProblems(fixture.nativeElement)).toEqual([]);
  });

  it('leaves no mark on a box this run does not take', async () => {
    /* A mark on a box nobody can type into is one nobody can act on, and an
       `aria-invalid` on a disabled box is that mark where it cannot even be
       seen to be pointless. */
    await type('input[name="num_ctx"]', '0');
    expect(element('input[name="num_ctx"]').getAttribute('aria-invalid')).toBe('true');

    await choose('select[name="provider"]', VLLM.name);

    const box = element<HTMLInputElement>('input[name="num_ctx"]');
    expect(box.disabled).toBe(true);
    expect(box.getAttribute('aria-invalid')).toBeNull();
    /* And it points at nothing: an `aria-describedby` naming an element that is
       no longer rendered is a mark that reaches nobody. */
    expect(box.getAttribute('aria-describedby')).toBeNull();
    expect(await accessibilityProblems(fixture.nativeElement)).toEqual([]);
  });

  it('offers a bound the server read out of the request, in the box that holds it', async () => {
    /* Filled in and shown: the form fills the box and the shopper submits it or
       clears it (ADR-0094). */
    await type('input[name="request"]', 'kettle under $90');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);

    expect(element<HTMLInputElement>('input[name="max_price"]').value).toBe('90');
    await send();
    expect(submitted[0].max_price).toBe(90);
  });

  it('says why a box holds a number nobody typed, and does not mark it', async () => {
    /* Nothing is wrong with it, so a mark would be a refusal nobody can act on. */
    await type('input[name="request"]', 'kettle under $90');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);
    const box = element<HTMLInputElement>('input[name="max_price"]').closest('label')!;

    expect(box.querySelector('.noticed')!.textContent).toContain('From your request');
    expect(box.querySelector('.problem')).toBeNull();
    expect(submit().disabled).toBe(false);
  });

  it('still names the currency a budget read out of the request is counted in', async () => {
    /* No currency is carried over (ADR-0094): "below 1000 EUR" offers a bare 1000,
       counted in whatever the run counts in, "and the box says so". The note took the
       place of the hint that did, so the box said where the number came from and
       nothing about which currency it was being read in -- nor that a product nobody
       priced is kept. */
    await type('input[name="request"]', 'laptop below 1000 EUR');
    await noticed('laptop below 1000 EUR', [
      {
        bound: 'max_price',
        value: 1000,
        phrase: 'below 1000 EUR',
        note: 'From your request: "below 1000 EUR".',
      },
    ]);
    const box = element('input[name="max_price"]').closest('label')!;

    expect(box.querySelector('.noticed')!.textContent).toContain('below 1000 EUR');
    expect(box.textContent).toContain('In the currency most of the pages quote');
    expect(box.textContent).toContain('Unpriced products are still shown, after the rest');
    expect(await accessibilityProblems(fixture.nativeElement)).toEqual([]);
  });

  it('says what it filled in beside the request, leaving the settings shut', async () => {
    /* An offer nobody can see is not one; a panel of twenty fields thrown open under
       the request was seeing it the hard way (ADR-0094). */
    await type('input[name="request"]', 'kettle under $90');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);

    expect(element<HTMLDetailsElement>('details.advanced').open).toBe(false);
    expect(fromRequest()).toBe('Applied from your request: “under $90”.');
  });

  it('leaves a bound the shopper typed alone', async () => {
    await type('input[name="max_price"]', '50');
    await type('input[name="request"]', 'kettle under $90');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);

    expect(element<HTMLInputElement>('input[name="max_price"]').value).toBe('50');
  });

  it('does not put back a number the shopper cleared', async () => {
    /* Re-offering a figure somebody deleted is enforcing it slowly. */
    await type('input[name="request"]', 'kettle under $90');
    const offer: NoticedBound[] = [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ];
    await noticed('kettle under $90', offer);
    await type('input[name="max_price"]', '');

    await noticed('kettle under $90', [...offer]);

    expect(element<HTMLInputElement>('input[name="max_price"]').value).toBe('');
  });

  it('ignores a reading of a request the box no longer holds', async () => {
    /* The answer is in flight while the box is typed into, as the sources one is. */
    await type('input[name="request"]', 'kettle');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);

    expect(element<HTMLInputElement>('input[name="max_price"]').value).toBe('');
  });

  it('follows the request with a figure it filled in and nobody touched', async () => {
    /* Kept, "under $90" was sent with "kettle under $150" under a note quoting the
       $150 -- and cleared from the request, sent with every search after it. */
    const box = () => element<HTMLInputElement>('input[name="max_price"]');
    await type('input[name="request"]', 'kettle under $90');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);

    await type('input[name="request"]', 'kettle under $150');
    await noticed('kettle under $150', [
      {
        bound: 'max_price',
        value: 150,
        phrase: 'under $150',
        note: 'From your request: "under $150".',
      },
    ]);
    expect(box().value).toBe('150');

    await type('input[name="request"]', 'kettle under $90');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);
    expect(box().value).toBe('90');

    await type('input[name="request"]', 'kettle');
    expect(box().value).toBe('90');
    await noticed('kettle', []);
    expect(box().value).toBe('');
    await send();
    expect(submitted[0].max_price).toBeNull();

    await type('input[name="request"]', 'kettle under $90');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);
    expect(box().value).toBe('90');
  });

  it('leaves a figure it filled in alone once the shopper has changed it', async () => {
    await type('input[name="request"]', 'kettle under $90');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);
    await type('input[name="max_price"]', '80');

    await type('input[name="request"]', 'kettle');
    await noticed('kettle', []);

    expect(element<HTMLInputElement>('input[name="max_price"]').value).toBe('80');
  });

  it('says a figure came from the request only while the box still holds it', async () => {
    await type('input[name="max_price"]', '50');
    await type('input[name="request"]', 'kettle under $90');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);
    const box = element<HTMLInputElement>('input[name="max_price"]').closest('label')!;

    expect(box.querySelector('.noticed')).toBeNull();
  });

  it('does not remember a figure read off the request it was sent with', async () => {
    /* The request is not remembered, so a bound read off it would come back on the
       next visit as a filter nobody typed and no note explains. */
    await type('input[name="request"]', 'kettle under $90');
    await noticed('kettle under $90', [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ]);
    await send();

    expect(submitted[0].max_price).toBe(90);
    expect(JSON.parse(localStorage.getItem('buy_agent.settings')!)).not.toHaveProperty('maxPrice');
  });

  it('does not remember a bound the shopper typed either', async () => {
    /* It was, as a standing answer shopped under for weeks. But a budget belongs to the
       thing it was set for: 650 and 4.4 set for a laptop came back on the next visit
       inside a closed panel and filtered a search for running shoes down to one pair,
       with nothing on the page saying a limit was set. The request is not remembered
       either, and "under $650" typed into it fills the box again (ADR-0077). */
    await type('input[name="max_price"]', '650');
    await type('input[name="min_rating"]', '4.4');
    await type('input[name="min_reviews"]', '100');
    await type('input[name="request"]', 'light laptop');
    await send();

    expect(submitted[0]).toMatchObject({ max_price: 650, min_rating: 4.4, min_reviews: 100 });
    const saved = JSON.parse(localStorage.getItem('buy_agent.settings')!);
    for (const key of ['maxPrice', 'minRating', 'minReviews']) {
      expect(saved).not.toHaveProperty(key);
    }
  });

  it('sends a price alert and does not remember it for the next search', async () => {
    /* An alert, like a bound, is set for the one thing it is watching (ADR-0080). */
    await type('input[name="alert_below"]', '180');
    await type('input[name="request"]', 'headphones');
    await send();

    expect(submitted[0]).toMatchObject({ alert_below: 180 });
    expect(JSON.parse(localStorage.getItem('buy_agent.settings')!)).not.toHaveProperty(
      'alertBelow',
    );
  });

  it('restores no bound an older build remembered', async () => {
    /* A browser that kept one before this held still has it stored, and restoring it
       is the filter nobody can see that the rule above exists to stop. The settings
       stored beside it still come back. */
    localStorage.setItem(
      'buy_agent.settings',
      JSON.stringify({ maxPrice: 650, minRating: 4.4, minReviews: 100, region: 'pl-pl' }),
    );

    const form = await seeded();
    const value = (name: string) =>
      form.querySelector<HTMLInputElement>(`input[name="${name}"]`)!.value;

    expect([value('max_price'), value('min_rating'), value('min_reviews')]).toEqual(['', '', '']);
    expect(value('region')).toBe('pl-pl');
    expect(form.querySelector<HTMLDetailsElement>('details.advanced')!.open).toBe(false);
  });

  it('ignores a bound it has no box for', async () => {
    /* A fourth bound named by Python and not yet drawn here is nothing to fill in,
       and never a crash. */
    await type('input[name="request"]', 'kettle');
    await noticed('kettle', [
      { bound: 'min_weight', value: 2, phrase: 'at least 2 kg', note: 'From your request.' },
    ]);

    expect(element<HTMLDetailsElement>('details.advanced').open).toBe(false);
  });

  it('asks what the request asks for when an example is picked', async () => {
    /* An example is the request now, and gets the reading a typed one gets. */
    const asked: string[] = [];
    fixture.componentInstance.read.subscribe((request) => asked.push(request));

    element<HTMLButtonElement>('.examples button').click();
    await fixture.whenStable();

    expect(asked).toEqual(['wireless noise cancelling headphones under $200']);
  });

  it('sends a submit that waited with what the reading filled in, and says so by the request', async () => {
    /* Enter leaves the request box and submits it in one keystroke, so the reading
       lands just after the press. The run waits for it and goes with the figure it
       put in the box -- once held back until a second press, behind a panel thrown
       open, which turned the headline request into two presses. What it applied is
       said beside the request, with the panel left shut (ADR-0094). */
    await type('input[name="request"]', 'laptop under $700');
    await leave('input[name="request"]');
    await send();
    expect(submitted).toEqual([]);

    await noticed('laptop under $700', [
      {
        bound: 'max_price',
        value: 700,
        phrase: 'under $700',
        note: 'From your request: "under $700".',
      },
    ]);

    expect(submitted).toHaveLength(1);
    expect(submitted[0].max_price).toBe(700);
    expect(element<HTMLInputElement>('input[name="max_price"]').value).toBe('700');
    expect(element<HTMLDetailsElement>('details.advanced').open).toBe(false);
    expect(fromRequest()).toBe('Applied from your request: “under $700”.');
    expect(undo().textContent!.trim()).toBe('Search again without it');
  });

  describe('what the request filled in, beside the request', () => {
    const read = async (request = 'laptop under $700 with at least 4 stars') => {
      await type('input[name="request"]', request);
      await leave('input[name="request"]');
      await noticed(request, [
        {
          bound: 'max_price',
          value: 700,
          phrase: 'under $700',
          note: 'From your request: "under $700".',
        },
        {
          bound: 'min_rating',
          value: 4,
          phrase: 'at least 4 stars',
          note: 'From your request: "at least 4 stars".',
        },
      ]);
    };

    it("names each bound in the shopper's words, with the panel shut", async () => {
      await read();

      expect(fromRequest()).toBe('Applied from your request: “under $700”, “at least 4 stars”.');
      expect(element('.from-request').getAttribute('role')).toBe('status');
      expect(undo().textContent!.trim()).toBe('Don’t apply it');
      expect(element<HTMLDetailsElement>('details.advanced').open).toBe(false);
      expect(submitted).toEqual([]);
      expect(await accessibilityProblems(fixture.nativeElement)).toEqual([]);
    });

    it('clears what it filled in on a click, sends nothing, and does not fill it again', async () => {
      await read();
      undo().click();
      await fixture.whenStable();

      expect(element<HTMLInputElement>('input[name="max_price"]').value).toBe('');
      expect(element<HTMLInputElement>('input[name="min_rating"]').value).toBe('');
      expect(fromRequest()).toBe('');
      expect(submitted).toEqual([]);

      // A box the shopper cleared is theirs (ADR-0094).
      await read();
      expect(element<HTMLInputElement>('input[name="max_price"]').value).toBe('');
      await send();
      expect(submitted[0].max_price).toBeNull();
      expect(submitted[0].min_rating).toBeNull();
    });

    it('searches again without it once the results came from it', async () => {
      await read();
      await send();
      expect(submitted[0]).toMatchObject({ max_price: 700, min_rating: 4 });
      expect(undo().textContent!.trim()).toBe('Search again without it');

      undo().click();
      await fixture.whenStable();

      expect(submitted).toHaveLength(2);
      expect(submitted[1]).toMatchObject({ max_price: null, min_rating: null });
      expect(fromRequest()).toBe('');
    });

    it('offers no search again once the request is another question', async () => {
      /* The results on screen were not of these words, so undoing the figure is
         only clearing it. */
      await read();
      await send();
      await read('laptop under $700 with at least 4 stars, in silver');

      expect(undo().textContent!.trim()).toBe('Don’t apply it');
    });

    it('names only what its box still holds', async () => {
      await read();
      await type('input[name="max_price"]', '650');

      expect(fromRequest()).toBe('Applied from your request: “at least 4 stars”.');
    });

    it('cannot be undone while a search is running', async () => {
      await read();
      fixture.componentRef.setInput('running', true);
      await fixture.whenStable();

      expect(undo().disabled).toBe(true);
    });
  });

  it('sends a submit that waited once the reading finds nothing new to show', async () => {
    await type('input[name="request"]', 'kettle');
    await leave('input[name="request"]');
    await send();
    expect(submitted).toEqual([]);

    await noticed('kettle', []);

    expect(submitted).toHaveLength(1);
    expect(submitted[0].request).toBe('kettle');
  });

  it('does not hold a run back to show a figure the box already holds', async () => {
    /* Seen once already, when the request was first left; the reading of the longer
       request only says it again. */
    const offer: NoticedBound[] = [
      {
        bound: 'max_price',
        value: 90,
        phrase: 'under $90',
        note: 'From your request: "under $90".',
      },
    ];
    await type('input[name="request"]', 'kettle under $90');
    await leave('input[name="request"]');
    await noticed('kettle under $90', offer);
    await type('input[name="request"]', 'kettle under $90, in red');
    await leave('input[name="request"]');
    await send();

    await noticed('kettle under $90, in red', offer);

    expect(submitted).toHaveLength(1);
    expect(submitted[0].max_price).toBe(90);
  });

  it('takes a waiting submit back once the request is typed over', async () => {
    /* It was a submit of what the box held then; sending the new words on the old
       reading's say-so would be a run nobody asked for. */
    await type('input[name="request"]', 'kettle');
    await leave('input[name="request"]');
    await send();

    await type('input[name="request"]', 'kettle, in red');
    await noticed('kettle', []);

    expect(submitted).toEqual([]);
  });

  it('takes a waiting submit back when the typing and the reading land together', async () => {
    /* One pass sees both: sent then, the run would carry words nobody had submitted. */
    await type('input[name="request"]', 'kettle');
    await leave('input[name="request"]');
    await send();

    const box = element<HTMLInputElement>('input[name="request"]');
    box.value = 'kettle, in red';
    box.dispatchEvent(new Event('input'));
    await noticed('kettle', []);

    expect(submitted).toEqual([]);
  });

  it('does not send a waiting submit past a box marked while it waited', async () => {
    await type('input[name="request"]', 'kettle');
    await leave('input[name="request"]');
    await send();
    await type('input[name="top"]', '0');

    await noticed('kettle', []);

    expect(submitted).toEqual([]);
    expect(problem('top')).toContain('Between');
  });

  it('waits for no reading when the request was never left', async () => {
    /* Nothing was asked, so nothing is on its way: a submit that waited for it would
       wait for ever. */
    await type('input[name="request"]', 'kettle');
    await send();

    expect(submitted).toHaveLength(1);
  });

  it('sends whether this run is to be remembered', async () => {
    await type('input[name="request"]', 'kettle');
    await send();
    expect(submitted[0].journal).toBe(true);

    const box = element<HTMLInputElement>('input[name="journal"]');
    box.click();
    box.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    await send();

    expect(submitted[1].journal).toBe(false);
  });

  it('says under the page-reading box what turning it off costs', async () => {
    /* The sentence was a paragraph at the foot of the panel, below every other
       setting -- the one checkbox here with nothing under it. */
    const box = element<HTMLInputElement>('input[name="fetch"]');

    expect(box.closest('.field')!.querySelector('small')!.textContent).toContain(
      'rarely quote a price',
    );
  });

  it('says under the sources box what naming a source does', async () => {
    /* It was a paragraph at the foot of the panel: on a phone two screens below the
       box, and directly under the paying switch, which it then read as explaining. */
    const box = element<HTMLInputElement>('input[name="sources"]');

    expect(box.closest('.field')!.querySelector('small')!.textContent).toContain(
      'Only those are searched',
    );
    expect(element('details.advanced').textContent).not.toContain('Naming trusted sources');
  });

  it('starts from the agent config defaults the server served', async () => {
    expect(element<HTMLInputElement>('input[name="model"]').value).toBe('llama3.2');
    expect(element<HTMLInputElement>('input[name="results"]').value).toBe('10');
    expect(element<HTMLInputElement>('input[name="fetch"]').checked).toBe(true);
  });

  it('names the default the context field falls back to when cleared', async () => {
    const field = () => element<HTMLInputElement>('input[name="num_ctx"]');
    expect(field().placeholder).toBe("Ollama's own (4096)");

    const wide = TestBed.createComponent(SearchForm);
    wide.componentRef.setInput('defaults', { ...DEFAULTS, num_ctx: 8192 });
    await wide.whenStable();

    const placeholder = (wide.nativeElement as HTMLElement).querySelector<HTMLInputElement>(
      'input[name="num_ctx"]',
    )!.placeholder;
    expect(placeholder).toBe('The default (8192)');
  });

  it('sends the shopper bounds it was given, and null for the ones it was not', async () => {
    /* Null is a value here: "no bound" is what a shopper who set none asked for,
       and what the server reads an empty field as (ADR-0039). */
    await type('input[name="request"]', 'headphones');
    await type('input[name="max_price"]', '200');
    await type('input[name="min_rating"]', '4.5');
    await send();

    expect(submitted[0].max_price).toBe(200);
    expect(submitted[0].min_rating).toBe(4.5);
    expect(submitted[0].min_reviews).toBeNull();
  });

  it('says how long the cache box holds a page in words, not only in seconds', async () => {
    /* It opens holding 86400, a number of seconds nobody reads as a day, which is
       what --cache-ttl's help has always said beside it. */
    const box = element<HTMLInputElement>('input[name="cache_ttl"]');

    expect(box.closest('.field')!.querySelector('small')!.textContent).toContain('86400 is a day');
  });

  it('says under the temperature box what a run above 0 gives up', async () => {
    /* Only a run at 0 is cached (ADR-0044), which --temperature's help did not say
       and the box, opening on a bare 0, gave no reason for either. */
    const box = element<HTMLInputElement>('input[name="temperature"]');

    expect(box.closest('.field')!.querySelector('small')!.textContent).toContain('never cached');
  });

  it('sends how long pages may be cached for', async () => {
    await type('input[name="request"]', 'headphones');
    await type('input[name="cache_ttl"]', '0');
    await send();

    expect(submitted[0].cache_ttl).toBe(0);
  });

  it('sends how long the model may take to answer', async () => {
    await type('input[name="request"]', 'headphones');
    await type('input[name="model_timeout"]', '45');
    await send();

    expect(submitted[0].model_timeout).toBe(45);
  });

  it('holds the wait on the model to the range the server shipped', async () => {
    /* An hour is the ceiling, and a shopper who typed a day should be told on the
       box rather than by a run that is refused once it is opened (ADR-0033). */
    await type('input[name="request"]', 'headphones');
    await type('input[name="model_timeout"]', '86400');

    expect(problem('model_timeout')).toContain('Between 1 and 3600');
    expect(submit().disabled).toBe(true);
  });

  it('offers the wait the server defaults to rather than a number of its own', async () => {
    expect(element<HTMLInputElement>('input[name="model_timeout"]').placeholder).toBe('600');
  });

  it('holds each bound to the range the server shipped for it', async () => {
    /* Every one of them, not the first: each is a field of its own, and a mark
       that lands on none of them is a greyed-out button with no visible reason. */
    await type('input[name="request"]', 'headphones');
    await type('input[name="min_rating"]', '9');
    await type('input[name="max_price"]', '0');
    await type('input[name="min_reviews"]', '-1');
    await type('input[name="cache_ttl"]', '99999999');

    expect(problem('min_rating')).toContain('Between 0 and 5');
    expect(problem('max_price')).toContain('Between 1 and 10000000');
    expect(problem('min_reviews')).toContain('Between 0 and 10000000');
    expect(problem('cache_ttl')).toContain('Between 0 and 2592000');
    expect(submit().disabled).toBe(true);
  });

  it('says a cleared bound is no bound rather than naming a number', async () => {
    /* Every other cleared box falls back to a number the server named; these
       fall back to no bound at all, and a grey "10" would say otherwise. */
    expect(element<HTMLInputElement>('input[name="max_price"]').placeholder).toBe('No limit');
    expect(element<HTMLInputElement>('input[name="min_reviews"]').placeholder).toBe('No limit');
    expect(element<HTMLInputElement>('input[name="cache_ttl"]').placeholder).toBe('86400');
  });

  it('will not search for nothing', async () => {
    expect(element<HTMLButtonElement>('button[type="submit"]').disabled).toBe(true);
    await type('input[name="request"]', '  ');
    expect(element<HTMLButtonElement>('button[type="submit"]').disabled).toBe(true);
  });

  it('holds a number to the range the server shipped, before a run starts', async () => {
    /* The server refuses 51 products; finding that out costs a stream, a
       progress panel and an error banner, and the range was on the page all
       along (ADR-0033). */
    await type('input[name="request"]', 'kettle');
    await type('input[name="results"]', '51');

    expect(problem('results')).toContain('Between 1 and 50');
    expect(submit().disabled).toBe(true);

    await send();
    expect(submitted).toHaveLength(0);
  });

  it('marks every number field out of range, not only the first', async () => {
    await type('input[name="request"]', 'kettle');
    await type('input[name="top"]', '0');
    await type('input[name="temperature"]', '3');
    await type('input[name="num_ctx"]', '0');

    expect(problem('top')).toContain('Between 1 and 50');
    expect(problem('temperature')).toContain('Between 0 and 2');
    expect(problem('num_ctx')).toContain('Between 1 and 1000000');
    expect(submit().disabled).toBe(true);
  });

  it('takes the bounds from the server rather than from the markup', async () => {
    /* A range written into the template is a second copy of `api.LIMITS`, and
       the one nobody would notice going stale. */
    const bounds = (name: string) => {
      const field = element<HTMLInputElement>(`input[name="${name}"]`);
      return [field.getAttribute('min'), field.getAttribute('max')];
    };

    expect(bounds('results')).toEqual(['1', '50']);
    expect(bounds('temperature')).toEqual(['0', '2']);
    expect(bounds('num_ctx')).toEqual(['1', '1000000']);
    expect(bounds('alert_below')).toEqual(['1', '10000000']);
  });

  it('holds the price alert to its range before anything is sent', async () => {
    await type('input[name="request"]', 'kettle');
    await type('input[name="alert_below"]', '0');

    expect(problem('alert_below')).toContain('Between 1 and 10000000');
    expect(submit().disabled).toBe(true);
  });

  it('starts the price alert empty, which is no alert', async () => {
    await type('input[name="request"]', 'kettle');
    await send();

    expect(element<HTMLInputElement>('input[name="alert_below"]').value).toBe('');
    expect(submitted[0].alert_below).toBeNull();
  });

  it('lets a cleared number field mean the default, not a number out of range', async () => {
    /* A blank field is "unset" (ADR-0012), which is how the context window asks
       for the server's own -- and is nothing to hold to a range. */
    await type('input[name="request"]', 'kettle');
    await type('input[name="num_ctx"]', '');

    expect(problem('num_ctx')).toBe('');
    expect(submit().disabled).toBe(false);
  });

  it('asks the server what the sources field holds, when it is left', async () => {
    const asked: string[] = [];
    fixture.componentInstance.check.subscribe((spec) => asked.push(spec));

    const field = element<HTMLInputElement>('input[name="sources"]');
    field.value = '  Marques Brownlee  ';
    field.dispatchEvent(new Event('input'));
    field.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    expect(asked).toEqual(['Marques Brownlee']);
  });

  it('asks about a remembered source too, which nobody is about to type', async () => {
    /* Left unasked, a browser holding a bad one finds out a run later. */
    localStorage.setItem('buy_agent.settings', JSON.stringify({ sources: 'Marques Brownlee' }));
    const next = TestBed.createComponent(SearchForm);
    const asked: string[] = [];
    next.componentInstance.check.subscribe((spec) => asked.push(spec));
    next.componentRef.setInput('defaults', DEFAULTS);
    await next.whenStable();

    expect(asked).toEqual(['Marques Brownlee']);
  });

  it('refuses a source the server said names no site', async () => {
    await type('input[name="request"]', 'kettle');
    await type('input[name="sources"]', 'Marques Brownlee');
    await checked('Marques Brownlee', "'Marques' does not name a source.");

    expect(problem('sources')).toContain('does not name a source');
    expect(submit().disabled).toBe(true);
  });

  it('drops an answer about text the field no longer holds', async () => {
    /* The answer arrives after the request, and the shopper has kept typing. */
    await type('input[name="request"]', 'kettle');
    await type('input[name="sources"]', 'rtings.com');
    await checked('Marques', "'Marques' does not name a source.");

    expect(problem('sources')).toBe('');
    expect(submit().disabled).toBe(false);
  });

  it('marks the field a refused run named, without deciding it itself', async () => {
    /* The region has no rule the page could apply -- ADR-0031 keeps that shape
       in Python -- so the mark is the server's own sentence, and it does not
       gate the button: what is in the box now may well be right. */
    await type('input[name="request"]', 'kettle');
    fixture.componentRef.setInput('rejected', {
      field: 'region',
      message: "'en-US' is not a search region.",
    });
    await fixture.whenStable();

    expect(problem('region')).toContain('not a search region');
    expect(element('input[name="region"]').classList).toContain('invalid');
    expect(submit().disabled).toBe(false);
  });

  it('marks the model server address a refused run named, and points the box at it', async () => {
    /* A page served on port 8000 is at vLLM's own default address, so picking vLLM
       fills in this very server -- which the server refuses on this box rather than
       asking itself for a model and calling the answer an unstarted vLLM. */
    fixture.componentRef.setInput('rejected', {
      field: 'base_url',
      message: "http://localhost:8000/v1 is this page's own address, not vLLM's.",
    });
    await fixture.whenStable();

    const box = element<HTMLInputElement>('input[name="baseUrl"]');
    const sentence = box.closest('label')!.querySelector('.problem')!;
    expect(sentence.textContent).toContain("this page's own address");
    expect(box.classList).toContain('invalid');
    expect(box.getAttribute('aria-invalid')).toBe('true');
    expect(box.getAttribute('aria-describedby')).toBe(sentence.id);
    expect(await accessibilityProblems(fixture.nativeElement)).toEqual([]);
  });

  it('says what the field holds now rather than what a run was refused for', async () => {
    await type('input[name="request"]', 'kettle');
    await type('input[name="results"]', '51');
    fixture.componentRef.setInput('rejected', {
      field: 'results',
      message: 'results must be between 1 and 50; got 99.',
    });
    await fixture.whenStable();

    expect(problem('results')).toContain('Between 1 and 50');
    expect(problem('results')).not.toContain('99');
  });

  it('drops a refusal once the box stops holding what was refused', async () => {
    /** The mark is about what was *sent*. */
    await type('input[name="request"]', 'kettle');
    await type('input[name="region"]', 'en-us');
    await send();
    fixture.componentRef.setInput('rejected', REJECTED);
    await fixture.whenStable();
    expect(problem('region')).toContain('not a search region');

    await type('input[name="region"]', 'us-en');

    expect(problem('region')).toBe('');
    expect(element('input[name="region"]').classList).not.toContain('invalid');
    expect(element('summary .flagged')).toBeNull();
  });

  it('keeps a refusal while the box still holds what was refused', async () => {
    /* Typing in another field says nothing about this one, and a mark that
       vanished on the first keystroke anywhere would be no mark at all. */
    await type('input[name="request"]', 'kettle');
    await type('input[name="region"]', 'en-us');
    await send();
    fixture.componentRef.setInput('rejected', REJECTED);
    await fixture.whenStable();

    await type('input[name="request"]', 'toaster');

    expect(problem('region')).toContain('not a search region');
  });

  it('says so when a number box holds something that is not a number', async () => {
    /* `12abc` reaches the model as `null`, which is how a *cleared* box spells
       "use the default" -- so a box visibly full of nonsense was sent as absent
       and the run used the default without a word from anybody. */
    await type('input[name="request"]', 'kettle');

    await unreadable('results');

    expect(problem('results')).toContain('not a number');
    expect(submit().disabled).toBe(true);
  });

  it('takes the box back once it holds a number again', async () => {
    await type('input[name="request"]', 'kettle');
    await unreadable('results');

    await unreadable('results', false);
    await type('input[name="results"]', '12');

    expect(problem('results')).toBe('');
    expect(submit().disabled).toBe(false);
  });

  it('reads a box no environment can judge as holding nothing wrong', async () => {
    /** `validity` is not everywhere. */
    await type('input[name="request"]', 'kettle');
    const input = element<HTMLInputElement>('input[name="results"]');
    Object.defineProperty(input, 'validity', { value: undefined, configurable: true });
    input.dispatchEvent(new Event('input'));
    await fixture.whenStable();

    expect(problem('results')).toBe('');
    expect(submit().disabled).toBe(false);
  });

  it('sends what was typed, trimmed, along with the settings', async () => {
    await type('input[name="request"]', '  kettle  ');
    await type('input[name="model"]', 'qwen2.5');
    await send();

    expect(submitted).toHaveLength(1);
    expect(submitted[0].request).toBe('kettle');
    expect(submitted[0].model).toBe('qwen2.5');
    expect(submitted[0].sort_by).toBe('score');
    expect(submitted[0].think).toBe(false);
  });

  it('turns the thinking selector back into the boolean the config takes', async () => {
    await type('input[name="request"]', 'kettle');
    const select = element<HTMLSelectElement>('select[name="thinking"]');
    select.value = 'on';
    select.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    await send();
    expect(submitted[0].think).toBe(true);
  });

  it('offers only the states the server can be told about', async () => {
    const options = Array.from(
      element<HTMLSelectElement>('select[name="thinking"]').options,
      (option) => option.value,
    );

    // 'default' would send nothing, which the server reads as its own default --
    // an option that silently did what 'off' does (ADR-0019).
    expect(options).toEqual(['off', 'on']);
  });

  it('ignores a thinking mode remembered from when the form offered three', async () => {
    localStorage.setItem('buy_agent.settings', JSON.stringify({ thinking: 'default' }));

    const form = await seeded();

    expect(form.querySelector<HTMLSelectElement>('select[name="thinking"]')!.value).toBe('off');
  });

  it('ignores a rank criterion the server no longer offers', async () => {
    /**
     * The same rule the thinking mode gets, on the field that most needed it: `sort_options` is the
     * server's list and it is free to change, while storage outlives every version of it.
     */
    localStorage.setItem('buy_agent.settings', JSON.stringify({ sortBy: 'cheapness' }));

    const form = await seeded();

    expect(form.querySelector<HTMLSelectElement>('select[name="sortBy"]')!.value).toBe('score');
  });

  it('keeps a rank criterion the server does still offer', async () => {
    localStorage.setItem('buy_agent.settings', JSON.stringify({ sortBy: 'price' }));

    const form = await seeded();

    expect(form.querySelector<HTMLSelectElement>('select[name="sortBy"]')!.value).toBe('price');
  });

  it("names each rank criterion by the order it produces, in Python's words", async () => {
    /* "price" was the whole of what the option said, and it does not say cheapest
       from dearest -- the half of an ordering a field name cannot carry. The report
       has always said it in its heading; the picker now lists the same words. */
    const form = await seeded();
    const options = [
      ...form.querySelector<HTMLSelectElement>('select[name="sortBy"]')!.options,
    ].map((option) => [option.value, option.textContent!.trim()]);

    expect(options).toEqual([
      ['score', 'Best score first'],
      ['price', 'Cheapest first'],
      ['rating', 'Best rated first'],
    ]);
  });

  it('lists the criteria by name for a server too old to send their labels', async () => {
    /* `ng build` writes under a server that may still be running the code from
       before it: one missing field is no reason to take the whole form down. */
    const older = { ...DEFAULTS } as Partial<AgentDefaults>;
    delete older.sort_labels;
    const next = TestBed.createComponent(SearchForm);
    next.componentRef.setInput('defaults', older);
    await next.whenStable();

    const select = (next.nativeElement as HTMLElement).querySelector<HTMLSelectElement>(
      'select[name="sortBy"]',
    )!;
    expect([...select.options].map((option) => option.textContent!.trim())).toEqual([
      'score',
      'price',
      'rating',
    ]);
  });

  it('ignores a provider the server no longer offers, and its pair with it', async () => {
    /* A provider dropped from the table -- or a name this build never had --
       leaves the picker matching nothing, which takes the model and address
       fields with it: they describe a server that is not there, and the context
       field goes back to guessing because `takes_num_ctx` has no row to read. */
    localStorage.setItem(
      'buy_agent.settings',
      JSON.stringify({ provider: 'llamacpp', model: 'ggml', baseUrl: 'http://localhost:9999' }),
    );

    const form = await seeded();

    expect(form.querySelector<HTMLSelectElement>('select[name="provider"]')!.value).toBe('ollama');
  });

  it('keeps a provider the server does still offer', async () => {
    localStorage.setItem('buy_agent.settings', JSON.stringify({ provider: 'vllm' }));

    const form = await seeded();

    expect(form.querySelector<HTMLSelectElement>('select[name="provider"]')!.value).toBe('vllm');
  });

  it('offers the models the server reported, as a dropdown', async () => {
    await pulled(['llama3.2', 'lfm2.5']);

    expect(modelNames()).toEqual(['llama3.2', 'lfm2.5']);
    expect(element<HTMLSelectElement>('select[name="model"]').value).toBe('llama3.2');
  });

  it('sends the model picked from the dropdown', async () => {
    await pulled(['llama3.2', 'lfm2.5']);
    await type('input[name="request"]', 'kettle');
    await choose('select[name="model"]', 'lfm2.5');

    await send();

    expect(submitted[0].model).toBe('lfm2.5');
  });

  it('marks a model that cannot answer a prompt rather than hiding it', async () => {
    /** An embedding model is pulled the same way a chat one is and lists the same. */
    await pulled(['llama3.2', { name: 'nomic-embed-text', completion: false }]);

    expect(modelNames()).toEqual(['llama3.2', 'nomic-embed-text']);
    expect(modelLabels()[1]).toContain('embedding only');
    expect(modelLabels()[0]).not.toContain('embedding only');
  });

  it('keeps a chosen model the server is not serving in the list', async () => {
    /* Dropping it would silently run the search on somebody else's model. */
    await pulled(['lfm2.5']);

    expect(modelNames()).toEqual(['llama3.2', 'lfm2.5']);
    expect(element<HTMLSelectElement>('select[name="model"]').value).toBe('llama3.2');
    expect(element('select[name="model"] option')!.textContent).toContain('not served');
  });

  it('falls back to typing a name when the server listed nothing', async () => {
    /* A dropdown holding one unusable entry is worse than a text box. */
    await pulled([]);

    expect(element('select[name="model"]')).toBeNull();
    expect(element<HTMLInputElement>('input[name="model"]').value).toBe('llama3.2');
    expect(element('input[name="model"] ~ small')!.textContent).toContain('Ollama listed nothing');
  });

  it('says a server that could not be reached was not asked, rather than empty', async () => {
    /* It listed nothing because nobody could ask it. "Ollama listed nothing to choose
       from", under a header saying Ollama was unreachable, pointed at pulling a model
       into a server that was not running. */
    fixture.componentRef.setInput('status', status({ reachable: false, models: [] }));
    await fixture.whenStable();

    expect(element('select[name="model"]')).toBeNull();
    const said = element('input[name="model"] ~ small')!.textContent;
    expect(said).toContain('Ollama could not be reached');
    expect(said).not.toContain('listed nothing');
  });

  it('asks for the model list of the server that was typed in', async () => {
    const asked: ModelSource[] = [];
    fixture.componentInstance.refresh.subscribe((source) => asked.push(source));

    const server = element<HTMLInputElement>('input[name="baseUrl"]');
    server.value = ' http://10.0.0.5:11434 ';
    server.dispatchEvent(new Event('input'));
    server.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    expect(asked).toEqual([{ provider: 'ollama', base_url: 'http://10.0.0.5:11434' }]);
  });

  it('offers every provider the server named', async () => {
    const names = Array.from(
      element<HTMLSelectElement>('select[name="provider"]').options,
      (option) => option.value,
    );

    expect(names).toEqual(['ollama', 'vllm', 'litellm', 'trtllm']);
  });

  it('brings the model and the address along when the provider changes', async () => {
    /* Left alone, the two would still hold an Ollama tag on Ollama's port, asked
       of a vLLM -- a run that fails for a reason nothing on the form explains. */
    await choose('select[name="provider"]', 'vllm');

    expect(element<HTMLInputElement>('input[name="model"]').value).toBe(VLLM.model);
    expect(element<HTMLInputElement>('input[name="baseUrl"]').value).toBe(VLLM.base_url);
  });

  it('brings a LiteLLM proxy its own pair, and asks it what it routes', async () => {
    const asked: ModelSource[] = [];
    fixture.componentInstance.refresh.subscribe((source) => asked.push(source));

    await choose('select[name="provider"]', 'litellm');

    expect(element<HTMLInputElement>('input[name="model"]').value).toBe(LITELLM.model);
    expect(element<HTMLInputElement>('input[name="baseUrl"]').value).toBe(LITELLM.base_url);
    expect(asked).toEqual([{ provider: 'litellm', base_url: LITELLM.base_url }]);
  });

  it('closes both server-side settings for a proxy, and words neither as a startup', async () => {
    /* Both belong to whatever the proxy routes to: "when LiteLLM starts" would send a
       reader to restart the wrong thing. */
    const cpuOnly = () => element<HTMLInputElement>('input[name="cpu_only"]');

    await choose('select[name="provider"]', 'litellm');

    expect(element<HTMLInputElement>('input[name="num_ctx"]').placeholder).toBe(
      'Set by the server',
    );
    expect(cpuOnly().disabled).toBe(true);
    expect(cpuOnly().closest('.field')!.querySelector('small')!.textContent).toContain(
      'With LiteLLM the device is chosen where the model is served',
    );
  });

  it('brings TensorRT-LLM its own pair, and closes what it fixes at startup', async () => {
    const asked: ModelSource[] = [];
    fixture.componentInstance.refresh.subscribe((source) => asked.push(source));
    const cpuOnly = () => element<HTMLInputElement>('input[name="cpu_only"]');

    await choose('select[name="provider"]', 'trtllm');

    expect(element<HTMLInputElement>('input[name="model"]').value).toBe(TRTLLM.model);
    expect(element<HTMLInputElement>('input[name="baseUrl"]').value).toBe(TRTLLM.base_url);
    expect(asked).toEqual([{ provider: 'trtllm', base_url: TRTLLM.base_url }]);
    expect(element<HTMLInputElement>('input[name="num_ctx"]').placeholder).toBe(
      'Set by the server',
    );
    expect(cpuOnly().disabled).toBe(true);
    expect(cpuOnly().closest('.field')!.querySelector('small')!.textContent).toContain(
      'With TensorRT-LLM the device is chosen where the model is served',
    );
  });

  it('asks the newly chosen provider what it is serving', async () => {
    const asked: ModelSource[] = [];
    fixture.componentInstance.refresh.subscribe((source) => asked.push(source));

    await choose('select[name="provider"]', 'vllm');

    expect(asked).toEqual([{ provider: 'vllm', base_url: VLLM.base_url }]);
  });

  it('sends the provider along with the request', async () => {
    await choose('select[name="provider"]', 'vllm');
    await type('input[name="request"]', 'kettle');
    await send();

    expect(submitted[0].provider).toBe('vllm');
    expect(submitted[0].model).toBe(VLLM.model);
  });

  it('names the server the address field belongs to', async () => {
    const label = () => element<HTMLInputElement>('input[name="baseUrl"]').closest('label')!;
    expect(label().querySelector('span')!.textContent).toContain('Ollama address');

    await choose('select[name="provider"]', 'vllm');

    expect(label().querySelector('span')!.textContent).toContain('vLLM address');
  });

  it('stops holding a run to a box the provider has since switched off', async () => {
    /* A mark on a disabled box is one nobody can act on: the button stays off,
       the summary counts a setting to look at, and the field it points at cannot
       be typed into. Switching to a vLLM over a context window the form had
       already refused left a form that would not search and no way to fix it. */
    await type('input[name="request"]', 'kettle');
    await type('input[name="num_ctx"]', '0');
    expect(submit().disabled).toBe(true);

    await choose('select[name="provider"]', 'vllm');

    expect(element<HTMLInputElement>('input[name="num_ctx"]').disabled).toBe(true);
    expect(problem('num_ctx')).toBe('');
    expect(submit().disabled).toBe(false);
  });

  it('sends nothing for a box the provider has switched off', async () => {
    /* The other half of the same thing: left sending it, the value the disabled
       box still held came back as the server's refusal, marking that same box. */
    await type('input[name="request"]', 'kettle');
    await type('input[name="num_ctx"]', '9999');
    await choose('select[name="provider"]', 'vllm');
    await send();

    expect(submitted[0].num_ctx).toBeNull();
  });

  it('tells the page its paying settings as they change, without a run', async () => {
    /* Paying runs no pipeline (ADR-0046), so the Pay buttons on results already in go
       by these as they stand: the switch, the rail, the endpoint and the limit -- and
       no limit while the switch is off, as no run would carry one. */
    const told: PaySettings[] = [];
    fixture.componentInstance.payWith.subscribe((settings) => told.push(settings));
    const pay = element<HTMLInputElement>('input[name="pay"]');

    pay.checked = true;
    pay.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    await choose('select[name="rail"]', 'http');
    await type('input[name="merchantUrl"]', ' https://pay.example ');
    await type('input[name="spend_limit"]', '250');

    expect(told.at(-1)).toEqual({
      pay: true,
      rail: 'http',
      merchant_url: 'https://pay.example',
      spend_limit: 250,
      held: null,
    });
    expect(submitted).toEqual([]);

    pay.checked = false;
    pay.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    expect(told.at(-1)).toMatchObject({ pay: false, spend_limit: null });
  });

  describe('what holds paying back', () => {
    /* Paying follows the form as it stands, so it is held to what a run is held to: a
       marked paying box. An unreadable spend limit reads as null, which the server
       takes for no limit. */
    let told: PaySettings[];

    beforeEach(async () => {
      told = [];
      fixture.componentInstance.payWith.subscribe((settings) => told.push(settings));
      const pay = element<HTMLInputElement>('input[name="pay"]');
      pay.checked = true;
      pay.dispatchEvent(new Event('change'));
      await fixture.whenStable();
    });

    it('names a spend limit the form cannot read', async () => {
      await type('input[name="spend_limit"]', '500');
      await unreadable('spend_limit');

      expect(told.at(-1)).toMatchObject({
        spend_limit: null,
        held: 'Paying waits on Spend limit: That is not a number. Clear the box to use the default.',
      });

      await unreadable('spend_limit', false);
      expect(told.at(-1)!.held).toBeNull();
    });

    it('names a spend limit out of range', async () => {
      await type('input[name="spend_limit"]', '0');

      expect(told.at(-1)!.held).toBe('Paying waits on Spend limit: Between 1 and 10000000.');
    });

    it("holds a payment's refusal against what the payment sent, not the run", async () => {
      /* The run went out with one endpoint and the payment, once the results were in,
         with another. Held against the run's, the refusal of the payment's would read
         as already moved on, and be dropped before anybody saw it. */
      const moved: unknown[] = [];
      fixture.componentInstance.moved.subscribe(() => moved.push(true));
      await choose('select[name="rail"]', 'http');
      await type('input[name="merchantUrl"]', 'https://old.example');
      await type('input[name="request"]', 'kettle');
      await send();
      await type('input[name="merchantUrl"]', 'https://new.example');

      fixture.componentRef.setInput('rejected', {
        field: 'merchant_url',
        message: 'The payment endpoint did not answer.',
        payment: { sent: 'https://new.example', rail: 'http' },
      });
      await fixture.whenStable();

      // The box is `merchantUrl`; the key the refusal names is `merchant_url`.
      const endpoint = element<HTMLInputElement>('input[name="merchantUrl"]');
      expect(endpoint.getAttribute('aria-invalid')).toBe('true');
      expect(endpoint.closest('label')!.querySelector('.problem')!.textContent).toContain(
        'did not answer',
      );
      expect(told.at(-1)!.held).toBe(
        'Paying waits on Payment endpoint: The payment endpoint did not answer.',
      );
      expect(moved).toEqual([]);

      await type('input[name="merchantUrl"]', 'https://newer.example');

      expect(moved).toEqual([true]);
    });

    it("lets a payment's refusal go when the rail or the switch moves", async () => {
      /* The dry run's endpoint is as blank as a refused one, in a box it disables: held
         against the value alone, "needs an address" outlived the switch to the dry run
         and held paying where nobody could type the address in. */
      const refuse = async () => {
        fixture.componentRef.setInput('rejected', {
          field: 'merchant_url',
          message: 'Paying through HTTP endpoint needs an address.',
          payment: { sent: '', rail: 'http' },
        });
        await fixture.whenStable();
      };
      const moved: unknown[] = [];
      fixture.componentInstance.moved.subscribe(() => moved.push(true));
      await choose('select[name="rail"]', 'http');
      await refuse();
      expect(told.at(-1)!.held).not.toBeNull();

      await choose('select[name="rail"]', 'dry-run');
      expect(moved).toHaveLength(1);
      expect(told.at(-1)!.held).toBeNull();

      await choose('select[name="rail"]', 'http');
      fixture.componentRef.setInput('rejected', null);
      await refuse();
      const pay = element<HTMLInputElement>('input[name="pay"]');
      pay.checked = false;
      pay.dispatchEvent(new Event('change'));
      await fixture.whenStable();

      expect(moved).toHaveLength(2);
    });

    it('names the currency a payment is checked in once results are on screen', async () => {
      /* The limit is checked in the currency the results were counted in, which the
         form's own may no longer be. */
      const hint = () => element('input[name="spend_limit"]').closest('.field')!.textContent;
      await choose('select[name="currency"]', 'GBP');
      expect(hint()).toContain('The most one payment may be, in GBP.');

      fixture.componentRef.setInput('countedIn', 'EUR');
      await fixture.whenStable();

      expect(hint()).toContain('The most one payment may be, in EUR.');
    });
  });

  it('neither holds nor sends a spend limit while paying is off', async () => {
    /* The same rule on the other field that has one: a limit typed and then
       switched off is not a setting this run has, so it is not a run to refuse.
       The box goes with the switch, so what is left to check is that the value it
       still holds is neither marked nor sent. */
    await type('input[name="request"]', 'kettle');
    const box = element<HTMLInputElement>('input[name="pay"]');
    box.checked = true;
    box.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    await type('input[name="spend_limit"]', '0');
    expect(submit().disabled).toBe(true);

    box.checked = false;
    box.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    expect(fixture.nativeElement.querySelector('input[name="spend_limit"]')).toBeNull();
    expect(submit().disabled).toBe(false);

    await send();
    expect(submitted[0].spend_limit).toBeNull();
  });

  it('closes the context field for a provider that does not take one', async () => {
    /* vLLM fixes its window with --max-model-len when it starts, so a box to type
       one into would be a setting that quietly does nothing. */
    const field = () => element<HTMLInputElement>('input[name="num_ctx"]');
    expect(field().disabled).toBe(false);

    await choose('select[name="provider"]', 'vllm');

    expect(field().disabled).toBe(true);
    expect(field().placeholder).toBe('Set by the server');
  });

  it('shows a switched-off box empty, so the sentence in its place is read', async () => {
    /* The placeholder says where the setting lives instead, and a box holding the
       number it would have sent hid it: a disabled context window read 16384 on a
       vLLM that ignores it. The number is kept, and back once the box is. */
    const field = () => element<HTMLInputElement>('input[name="num_ctx"]');
    await type('input[name="num_ctx"]', '9999');

    await choose('select[name="provider"]', 'vllm');
    expect(field().value).toBe('');
    expect(field().placeholder).toBe('Set by the server');

    await choose('select[name="provider"]', 'ollama');
    expect(field().value).toBe('9999');
  });

  it('sends the CPU-only switch along with the request', async () => {
    const box = element<HTMLInputElement>('input[name="cpu_only"]');
    expect(box.checked).toBe(false);

    box.checked = true;
    box.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    await type('input[name="request"]', 'kettle');
    await send();

    expect(submitted[0].cpu_only).toBe(true);
  });

  it('closes the CPU-only box for a provider that chose its own device', async () => {
    /* vLLM is started on the device it serves from, so a switch to type into would
       be a setting that quietly does nothing -- disabled rather than gone, so the
       sentence saying why is still on screen to read. */
    const box = () => element<HTMLInputElement>('input[name="cpu_only"]');
    const said = () => box().closest('.field')!.querySelector('small')!.textContent;
    expect(box().disabled).toBe(false);
    expect(said()).toContain('leaves the card free');

    await choose('select[name="provider"]', 'vllm');

    expect(box().disabled).toBe(true);
    expect(said()).toContain('With vLLM the device is chosen where the model is served');
  });

  it('sends nothing for a device switch the provider has taken away', async () => {
    /* The rule the context window follows: a switch this run cannot honour is not
       a setting it had, so it is left out rather than sent to be ignored. */
    const box = element<HTMLInputElement>('input[name="cpu_only"]');
    box.checked = true;
    box.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    await choose('select[name="provider"]', 'vllm');
    await type('input[name="request"]', 'kettle');
    await send();

    expect(submitted[0].cpu_only).toBeUndefined();
  });

  it('remembers whether this machine keeps the model off its card', async () => {
    /* A standing answer about the hardware, not a question per search. */
    const box = element<HTMLInputElement>('input[name="cpu_only"]');
    box.checked = true;
    box.dispatchEvent(new Event('change'));
    await fixture.whenStable();
    await type('input[name="request"]', 'kettle');
    await send();

    const form = await seeded();

    expect(form.querySelector<HTMLInputElement>('input[name="cpu_only"]')!.checked).toBe(true);
  });

  it('remembers the provider with the pair that belongs to it', async () => {
    /* Saved together, so a restore can never put one provider's model against
       the other one's address. */
    await choose('select[name="provider"]', 'vllm');
    await type('input[name="request"]', 'kettle');
    await send();

    const form = await seeded();

    expect(form.querySelector<HTMLSelectElement>('select[name="provider"]')!.value).toBe('vllm');
    expect(form.querySelector<HTMLInputElement>('input[name="model"]')!.value).toBe(VLLM.model);
    expect(form.querySelector<HTMLInputElement>('input[name="baseUrl"]')!.value).toBe(
      VLLM.base_url,
    );
  });

  it('does not go asking a server with no address', async () => {
    const asked: ModelSource[] = [];
    fixture.componentInstance.refresh.subscribe((source) => asked.push(source));

    const server = element<HTMLInputElement>('input[name="baseUrl"]');
    server.value = '   ';
    server.dispatchEvent(new Event('input'));
    server.dispatchEvent(new Event('change'));
    await fixture.whenStable();

    expect(asked).toEqual([]);
  });

  it('fills the request box from an example', async () => {
    element<HTMLButtonElement>('.example').click();
    await fixture.whenStable();
    expect(element<HTMLInputElement>('input[name="request"]').value).toContain('headphones');
  });

  it('locks the form and offers Stop while a search is running', async () => {
    fixture.componentRef.setInput('running', true);
    await fixture.whenStable();
    expect(element<HTMLInputElement>('input[name="request"]').disabled).toBe(true);
    expect(element('button[type="submit"]')).toBeNull();
    expect(element<HTMLButtonElement>('.actions button').textContent).toContain('Stop');
  });

  it('keeps one field while another is edited', async () => {
    /* Seeding the form from the defaults must not re-run on every keystroke. */
    await type('input[name="region"]', 'pl-pl');
    await type('input[name="model"]', 'qwen2.5');
    expect(element<HTMLInputElement>('input[name="region"]').value).toBe('pl-pl');
  });

  it('writes every setting under the name a browser already holds it by', async () => {
    /* The saved blob outlives any version of this form, so the names in it are
       a promise to whoever is holding one: rename a key and that browser's
       answer is not lost loudly, it is silently the default again. The number
       boxes are the ones at risk, being the only names the form derives rather
       than writes -- `cache_ttl` is remembered as `cacheTtl`, which is what the
       signal beside it is called and what is already stored. The three bounds are
       not among them: they belong to one request (ADR-0077). */
    await type('input[name="request"]', 'headphones');
    await send();

    const saved = Object.keys(JSON.parse(localStorage.getItem('buy_agent.settings')!)).sort();

    expect(saved).toEqual(
      [
        'backend',
        'baseUrl',
        'cacheTtl',
        'cpuOnly',
        'currency',
        'fetchPages',
        'journal',
        'merchantUrl',
        'modelTimeout',
        'model',
        'numCtx',
        'provider',
        'rail',
        'region',
        'results',
        'sortBy',
        'sources',
        'spendLimit',
        'temperature',
        'thinking',
        'top',
      ].sort(),
    );
  });

  it('falls back to the served defaults when what was remembered is unreadable', async () => {
    /* Storage is shared with whatever else the browser kept; it can be anything. */
    localStorage.setItem('buy_agent.settings', '{ not json at all');

    const form = await seeded();

    expect(form.querySelector<HTMLInputElement>('input[name="region"]')!.value).toBe('us-en');
    expect(form.querySelector<HTMLInputElement>('input[name="model"]')!.value).toBe('llama3.2');
  });

  it('ignores remembered settings that are not settings', async () => {
    localStorage.setItem('buy_agent.settings', '42');

    const form = await seeded();

    expect(form.querySelector<HTMLInputElement>('input[name="region"]')!.value).toBe('us-en');
  });

  it('ignores a remembered value of the wrong type, field by field', async () => {
    /* Storage outlives any version of this form, so a key can hold what a much
       older one wrote there. A value the field cannot take leaves the served
       default standing, rather than putting a number in a text box. */
    localStorage.setItem(
      'buy_agent.settings',
      JSON.stringify({ model: 42, results: 'ten', fetchPages: 'yes', region: 'pl-pl' }),
    );

    const form = await seeded();

    expect(form.querySelector<HTMLInputElement>('input[name="model"]')!.value).toBe('llama3.2');
    expect(form.querySelector<HTMLInputElement>('input[name="results"]')!.value).toBe('10');
    expect(form.querySelector<HTMLInputElement>('input[name="fetch"]')!.checked).toBe(true);
    expect(form.querySelector<HTMLInputElement>('input[name="region"]')!.value).toBe('pl-pl');
  });

  it('keeps a served context window that nothing was remembered against', async () => {
    /**
     * `null` is a real remembered value for this field -- "use whatever the server defaults to" --
     * so it cannot fall back the way the others do.
     */
    const withCtx: AgentDefaults = { ...DEFAULTS, num_ctx: 8192 };
    const render = async (): Promise<HTMLElement> => {
      const next = TestBed.createComponent(SearchForm);
      next.componentRef.setInput('defaults', withCtx);
      await next.whenStable();
      return next.nativeElement as HTMLElement;
    };
    const numCtx = (form: HTMLElement) =>
      form.querySelector<HTMLInputElement>('input[name="num_ctx"]')!.value;

    // Nothing remembered at all: every first visit.
    expect(numCtx(await render())).toBe('8192');

    // Remembered, but from before the field was one: the rest still restores.
    localStorage.setItem('buy_agent.settings', JSON.stringify({ region: 'pl-pl' }));
    const form = await render();

    expect(numCtx(form)).toBe('8192');
    expect(form.querySelector<HTMLInputElement>('input[name="region"]')!.value).toBe('pl-pl');
  });

  it('remembers a context window that was deliberately cleared', async () => {
    /* ...and the other half of the same rule: a stored null wins over the
       served default, because clearing the box is a choice -- the one the
       placeholder spells out. */
    const withCtx: AgentDefaults = { ...DEFAULTS, num_ctx: 8192 };
    localStorage.setItem('buy_agent.settings', JSON.stringify({ numCtx: null }));

    const next = TestBed.createComponent(SearchForm);
    next.componentRef.setInput('defaults', withCtx);
    await next.whenStable();
    const form = next.nativeElement as HTMLElement;

    expect(form.querySelector<HTMLInputElement>('input[name="num_ctx"]')!.value).toBe('');
  });

  it('still searches in a browser that refuses to store anything', async () => {
    const setItem = Storage.prototype.setItem;
    Storage.prototype.setItem = () => {
      throw new Error('storage is disabled');
    };

    try {
      await type('input[name="request"]', 'kettle');
      await send();
    } finally {
      Storage.prototype.setItem = setItem;
    }

    expect(submitted).toHaveLength(1);
    expect(submitted[0].request).toBe('kettle');
  });

  it('will not start a second run on top of the one already going', async () => {
    await type('input[name="request"]', 'kettle');
    fixture.componentRef.setInput('running', true);
    await fixture.whenStable();

    await send();

    expect(submitted).toHaveLength(0);
  });

  it('keeps the settings panel open once it has been opened', async () => {
    const settings = element<HTMLDetailsElement>('details.advanced');
    expect(settings.open).toBe(false);

    settings.open = true;
    settings.dispatchEvent(new Event('toggle'));
    await fixture.whenStable();

    expect(element<HTMLDetailsElement>('details.advanced').open).toBe(true);
  });

  it('opens the settings on a setting it has marked', async () => {
    /* Every mark this form makes is on a field inside that panel, and the panel
       is shut until somebody opens it -- so the whole of what is on screen is a
       Find products button that will not press. */
    expect(element<HTMLDetailsElement>('details.advanced').open).toBe(false);

    await type('input[name="request"]', 'kettle');
    await type('input[name="results"]', '51');

    expect(element<HTMLDetailsElement>('details.advanced').open).toBe(true);
    expect(element('summary .flagged').textContent).toContain('1 setting to look at');
    expect(submit().disabled).toBe(true);

    await type('input[name="top"]', '0');
    expect(element('summary .flagged').textContent).toContain('2 settings to look at');
  });

  it('opens them for a remembered value nobody is about to retype', async () => {
    /* The one that arrives without a keystroke: a value stored by an older
       build, or by a server whose ranges have since moved, is restored and
       marked before the form is first drawn. */
    localStorage.setItem('buy_agent.settings', JSON.stringify({ results: 99 }));
    const form = await seeded();

    expect(form.querySelector<HTMLDetailsElement>('details.advanced')!.open).toBe(true);
    expect(form.querySelector('summary .flagged')!.textContent).toContain('1 setting');
  });

  it('opens them for the field a refused run named', async () => {
    /* Marking the box a refusal came out of is the whole of what ADR-0033 asks
       the form to do with one, and a mark inside a closed panel is no mark. */
    fixture.componentRef.setInput('rejected', REJECTED);
    await fixture.whenStable();

    expect(element<HTMLDetailsElement>('details.advanced').open).toBe(true);
    expect(problem('region')).toContain('not a search region');
  });

  it('names the default each cleared number box falls back to', async () => {
    /* A cleared box means "use the default" (ADR-0012) -- an answer, and not a
       mistake -- but an empty box says nothing about which number that is. */
    const placeholder = (name: string) =>
      element<HTMLInputElement>(`input[name="${name}"]`).placeholder;

    expect(placeholder('results')).toBe('10');
    expect(placeholder('top')).toBe('3');
    expect(placeholder('temperature')).toBe('0');
  });

  it('locks the settings too while a search is running', async () => {
    fixture.componentRef.setInput('running', true);
    await fixture.whenStable();

    expect(element<HTMLInputElement>('input[name="model"]').disabled).toBe(true);
    expect(element<HTMLInputElement>('input[name="region"]').disabled).toBe(true);
    expect(element<HTMLButtonElement>('.pill.example').disabled).toBe(true);
  });

  it('leaves the trusted sources empty, which is the whole web', async () => {
    expect(element<HTMLInputElement>('input[name="sources"]').value).toBe('');

    await type('input[name="request"]', 'kettle');
    await send();

    expect(submitted[0].sources).toBe('');
  });

  it('sends the trusted sources as typed, for Python to make sense of', async () => {
    await type('input[name="request"]', 'kettle');
    await type('input[name="sources"]', '  rtings.com @mkbhd  ');
    await send();

    expect(submitted[0].sources).toBe('rtings.com @mkbhd');
  });

  it('remembers the trusted sources, which are a standing answer', async () => {
    await type('input[name="request"]', 'kettle');
    await type('input[name="sources"]', 'rtings.com');
    await send();

    const fields = await seeded();
    expect(fields.querySelector<HTMLInputElement>('input[name="sources"]')!.value).toBe(
      'rtings.com',
    );
  });

  it('remembers the settings but not the request', async () => {
    await type('input[name="request"]', 'kettle');
    await type('input[name="region"]', 'pl-pl');
    await send();

    const next = TestBed.createComponent(SearchForm);
    next.componentRef.setInput('defaults', DEFAULTS);
    await next.whenStable();
    const fields = next.nativeElement as HTMLElement;
    expect(fields.querySelector<HTMLInputElement>('input[name="region"]')!.value).toBe('pl-pl');
    expect(fields.querySelector<HTMLInputElement>('input[name="request"]')!.value).toBe('');
  });

  // -- the currency the run counts in, and the backend it asks ----------------

  it('sends no currency until one is picked, which is the whole web of pages', async () => {
    await type('input[name="request"]', 'headphones');
    await send();

    expect(submitted[0].currency).toBe('');
  });

  it('sends the currency that was picked', async () => {
    await choose('select[name="currency"]', 'PLN');
    await type('input[name="request"]', 'headphones');
    await send();

    expect(submitted[0].currency).toBe('PLN');
  });

  it('offers every currency the server named, under a blank that means the vote', async () => {
    const offered = [...fixture.nativeElement.querySelectorAll('select[name="currency"] option')];

    expect(offered.map((option) => (option as HTMLOptionElement).value)).toEqual([
      '',
      ...DEFAULTS.currency_options,
    ]);
    expect(offered[0].textContent).toContain('Whatever the pages quote');
  });

  it('names the scale the two amounts on this form are read on', async () => {
    /* The half of a budget nobody typed (ADR-0043): the number is the shopper's and
       the currency is whatever decided the scale. */
    const hint = () =>
      element('input[name="max_price"]').closest('label')!.querySelector('small')!.textContent;

    expect(hint()).toContain('the currency most of the pages quote');

    await choose('select[name="currency"]', 'PLN');

    expect(hint()).toContain('In PLN');
  });

  it('names the same scale under the price alert, and says it removes nothing', async () => {
    /* An alert is read in the run's currency as a budget is (ADR-0080). */
    const hint = () =>
      element('input[name="alert_below"]').closest('label')!.querySelector('small')!.textContent!;

    await choose('select[name="currency"]', 'EUR');

    expect(hint()).toContain('In EUR');
    expect(hint()).toContain('nothing is removed');
  });

  it('says under every bound that a product it cannot judge is kept', async () => {
    /* A bound admits a product whose figure no page printed (ADR-0039), so a run capped
       at 10 can report one reading "price unknown". Min rating always said so; the
       other two did not, and read as a limit that had not held. */
    for (const key of ['max_price', 'min_rating', 'min_reviews']) {
      const hint = element(`input[name="${key}"]`).closest('label')!.querySelector('small')!;
      expect(hint.textContent).toContain('still shown');
    }
  });

  it('says what a named currency costs a price in any other one', async () => {
    const hint = () =>
      element('select[name="currency"]').closest('label')!.querySelector('small')!.textContent ??
      '';

    expect(hint()).toContain('the currency most pages use');

    await choose('select[name="currency"]', 'PLN');

    expect(hint()).toContain('scores as the dearest one does');
  });

  it('sends the search backend that was picked', async () => {
    await choose('select[name="backend"]', 'searxng');
    await type('input[name="request"]', 'headphones');
    await send();

    expect(submitted[0].backend).toBe('searxng');
  });

  it('reads out what Python said each backend needs, and never works it out', async () => {
    const hint = () =>
      element('select[name="backend"]').closest('label')!.querySelector('small')!.textContent ?? '';

    expect(hint()).toContain('needs no server of your own');

    await choose('select[name="backend"]', 'searxng');
    expect(hint()).toContain('http://localhost:8080');

    await choose('select[name="backend"]', 'brave');
    expect(hint()).toContain('needs a key this server does not have');
  });

  it('says nothing about a backend the server never offered', async () => {
    /* Before the defaults land there is no row to read, and a sentence composed
       from the name alone would be the page deciding what Python decides. */
    const bare = TestBed.createComponent(SearchForm);
    await bare.whenStable();
    const label = (bare.nativeElement as HTMLElement)
      .querySelector('select[name="backend"]')!
      .closest('label')!;

    expect(label.querySelectorAll('option')).toHaveLength(0);
    expect(label.querySelector('small')!.textContent!.trim()).toBe('');
  });
});

describe('SearchForm, paying', () => {
  let fixture: ComponentFixture<SearchForm>;
  let submitted: SearchOptions[];

  const element = <T extends HTMLElement>(selector: string): T =>
    fixture.nativeElement.querySelector(selector) as T;

  /** Submit the form, the way clicking Find products does. */
  const send = async () => {
    element<HTMLFormElement>('form').dispatchEvent(new Event('submit'));
    await fixture.whenStable();
  };

  const tick = async (name: string, on: boolean) => {
    const box = element<HTMLInputElement>(`input[name="${name}"]`);
    box.checked = on;
    box.dispatchEvent(new Event('change'));
    await fixture.whenStable();
  };

  const choose = async (selector: string, value: string) => {
    const select = element<HTMLSelectElement>(selector);
    select.value = value;
    select.dispatchEvent(new Event('change'));
    await fixture.whenStable();
  };

  const build = async (defaults = DEFAULTS) => {
    fixture = TestBed.createComponent(SearchForm);
    fixture.componentRef.setInput('defaults', defaults);
    submitted = [];
    fixture.componentInstance.run.subscribe((options) => submitted.push(options));
    await fixture.whenStable();
  };

  beforeEach(async () => {
    localStorage.clear();
    await build();
  });

  it('is off until somebody asks for it', async () => {
    expect(element<HTMLInputElement>('input[name="pay"]').checked).toBe(false);
    expect(fixture.nativeElement.querySelector('select[name="rail"]')).toBeNull();
  });

  it('says what the switch does here, which is offer and not buy', async () => {
    /* "Pay for the top product" was `--pay`'s sentence. On this page nothing is bought
       by ticking it: every product a page priced grows a Pay button, and each asks
       again. It was also the one checkbox with nothing under it. */
    const box = element<HTMLInputElement>('input[name="pay"]');
    const field = box.closest('.field')!;

    expect(box.closest('label')!.textContent).not.toContain('top product');
    expect(field.querySelector('small')!.textContent).toContain('Pay button');
    expect(field.querySelector('small')!.textContent).toContain('approve');
  });

  it('says so instead of offering a switch when the server cannot pay', async () => {
    /* A build without the AP2 SDK: a button whose only outcome is a message
       about pip is worse than a sentence. */
    await build({ ...DEFAULTS, pay_available: false });

    expect(fixture.nativeElement.querySelector('input[name="pay"]')).toBeNull();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('optional install');
  });

  it('reveals the rail once paying is on, and says who is charged', async () => {
    await tick('pay', true);

    expect(element('select[name="rail"]')).not.toBeNull();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('charges nobody');
  });

  it('warns where the rail can really charge somebody', async () => {
    await tick('pay', true);
    await choose('select[name="rail"]', 'http');

    expect((fixture.nativeElement as HTMLElement).textContent).toContain('then charged');
  });

  it('fills the address in from the rail that was picked', async () => {
    /* The same care the provider picker takes with a model and a server address:
       left alone, the field would hold the last rail's endpoint. */
    await tick('pay', true);
    await choose('select[name="rail"]', 'http');

    expect(element<HTMLInputElement>('input[name="merchantUrl"]').value).toBe('');
  });

  it('disables the address on a rail with nowhere to be pointed', async () => {
    await tick('pay', true);

    expect(element<HTMLInputElement>('input[name="merchantUrl"]').disabled).toBe(true);
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('nowhere to be pointed');
  });

  it('marks the payment endpoint a refused run named, and points the box at it', async () => {
    /* The one `ValueError` an `AgentConfig` raises that neither door has already
       refused -- a paying rail with nowhere to be pointed -- translated into an
       `ApiError` naming `merchant_url`, so the mark lands on that box rather
       than in a banner about the run (ADR-0033). And the box points at the
       sentence: `aria-invalid` on its own says something is wrong and never
       what. */
    await tick('pay', true);
    await choose('select[name="rail"]', 'http');
    fixture.componentRef.setInput('rejected', {
      field: 'merchant_url',
      message: 'merchant_url is needed to pay over http.',
    });
    await fixture.whenStable();

    const box = element<HTMLInputElement>('input[name="merchantUrl"]');
    const sentence = box.closest('label')!.querySelector('.problem')!;
    expect(sentence.textContent).toContain('needed to pay');
    expect(box.getAttribute('aria-invalid')).toBe('true');
    expect(sentence.id).not.toBe('');
    expect(box.getAttribute('aria-describedby')).toBe(sentence.id);
    expect(await accessibilityProblems(fixture.nativeElement)).toEqual([]);
  });

  it('sends the payment settings with the run', async () => {
    await tick('pay', true);
    element<HTMLInputElement>('input[name="request"]').value = 'headphones';
    element<HTMLInputElement>('input[name="request"]').dispatchEvent(new Event('input'));
    await fixture.whenStable();
    await send();

    expect(submitted[0].pay).toBe(true);
    expect(submitted[0].rail).toBe('dry-run');
    expect(submitted[0].spend_limit).toBeNull();
  });

  it('draws the spend limit with the paying settings and not before them', async () => {
    /* It is one of the three settings that mean nothing without the switch, and it
       was the one drawn anyway -- disabled, four rows above that switch, under a
       sentence naming a control the reader could not see. */
    expect(fixture.nativeElement.querySelector('input[name="spend_limit"]')).toBeNull();

    await tick('pay', true);

    const fields = [...fixture.nativeElement.querySelectorAll('.grid > *')];
    const at = (selector: string) =>
      fields.findIndex((field) => (field as HTMLElement).querySelector(selector));

    expect(at('input[name="spend_limit"]')).toBeGreaterThan(at('input[name="pay"]'));
    expect(at('input[name="spend_limit"]')).toBeGreaterThan(at('input[name="merchantUrl"]'));
  });

  it('draws each setting under its group, the shopper’s own first', async () => {
    /* Twenty-odd boxes in one grid put the price limit below the context window. */
    await tick('pay', true);
    const groups = [...fixture.nativeElement.querySelectorAll('fieldset.group')] as HTMLElement[];
    const under = (name: string) =>
      groups
        .find((group) => group.querySelector(`[name="${name}"]`))
        ?.querySelector('legend')
        ?.textContent?.trim();

    expect(groups.map((group) => group.querySelector('legend')!.textContent!.trim())).toEqual([
      'Limits and order',
      'Where to search',
      'The model',
      'What is kept',
      'Paying',
    ]);
    for (const name of ['max_price', 'min_rating', 'min_reviews', 'alert_below', 'sortBy']) {
      expect(under(name)).toBe('Limits and order');
    }
    for (const name of ['sources', 'region', 'backend', 'fetch']) {
      expect(under(name)).toBe('Where to search');
    }
    for (const name of ['model', 'baseUrl', 'temperature', 'num_ctx', 'thinking', 'cpu_only']) {
      expect(under(name)).toBe('The model');
    }
    for (const name of ['cache_ttl', 'journal']) {
      expect(under(name)).toBe('What is kept');
    }
    for (const name of ['pay', 'rail', 'merchantUrl', 'spend_limit']) {
      expect(under(name)).toBe('Paying');
    }
  });

  it('holds the spend limit to the range the server shipped', async () => {
    await tick('pay', true);
    const box = element<HTMLInputElement>('input[name="spend_limit"]');

    expect(box.min).toBe('1');
    expect(box.max).toBe('10000000');
  });

  it('never remembers that it was allowed to spend money', async () => {
    /** The other settings are standing answers about this machine. */
    await tick('pay', true);
    element<HTMLInputElement>('input[name="request"]').value = 'headphones';
    element<HTMLInputElement>('input[name="request"]').dispatchEvent(new Event('input'));
    await fixture.whenStable();
    await send();

    await build();

    expect(element<HTMLInputElement>('input[name="pay"]').checked).toBe(false);
  });
});
