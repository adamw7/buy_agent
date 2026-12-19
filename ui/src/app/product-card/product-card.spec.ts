import { TestBed } from '@angular/core/testing';

import { accessibilityProblems } from '../a11y';
import { ProductCard } from './product-card';
import { CHARGES, DRY_RUN, WEIGHTS, product, receipt } from '../testing';
import type { RailOption, RankedProduct, Receipt, ScoreWeights } from '../agent.types';

const SONY = product();

const UNKNOWN = product({
  rank: 4,
  score: 0.5,
  breakdown: {
    rating: 0.5,
    popularity: 0.5,
    price: 0.5,
    total: 0.5,
    neutral: ['rating', 'popularity', 'price'],
  },
  name: 'Anker Q30',
  cannot_pay: 'No source printed a price for Anker Q30, so there is nothing to authorise.',
  pay_currency: null,
  pay_label: null,
  pay_merchant: null,
  price: null,
  rating: null,
  seller: null,
  url: null,
  notes: null,
  opinions: [],
  price_label: 'price unknown',
  rating_label: 'unrated',
});

/** A product off a page that printed a bare "179.00": ranked in the run's currency
 *  (ADR-0043), never bought in it (ADR-0046), so Python offers no cart for it. */
const BARE = product({
  rank: 2,
  name: 'Sennheiser Accentum',
  price: 179,
  currency: null,
  price_label: '179.00',
  cannot_pay:
    "No page printed a currency beside Sennheiser Accentum's 179.00, so it is a number " +
    'and not an amount. Ranking counts it in USD with the rest of the run, but nothing ' +
    'is paid on a currency no page printed.',
  pay_currency: null,
  pay_label: null,
  pay_merchant: null,
});

/** A product off a page that named no seller, which is most of them: the cart
 *  falls back to the site, and so does what the confirmation says. */
const ANONYMOUS = product({
  rank: 3,
  name: 'Soundcore Space Q45',
  seller: null,
  pay_merchant: 'audiosite.example',
});

const RECEIPT = receipt();

/** What a card was asked to do about paying, which is nothing by default. */
interface Paying {
  canPay?: boolean;
  rail?: RailOption | null;
  /** The product being paid for, page-wide -- null while nothing is. */
  paying?: string | null;
  receipt?: Receipt | null;
  /** What holds paying back, as `App` hands it on from the form. */
  held?: string | null;
}

async function render(
  shown: RankedProduct,
  highlighted = false,
  weights: ScoreWeights | null = WEIGHTS,
  paying: Paying = {},
): Promise<HTMLElement> {
  const fixture = TestBed.createComponent(ProductCard);
  fixture.componentRef.setInput('product', shown);
  fixture.componentRef.setInput('highlighted', highlighted);
  fixture.componentRef.setInput('weights', weights);
  fixture.componentRef.setInput('canPay', paying.canPay ?? false);
  fixture.componentRef.setInput('rail', paying.rail ?? null);
  fixture.componentRef.setInput('paying', paying.paying ?? null);
  fixture.componentRef.setInput('receipt', paying.receipt ?? null);
  await fixture.whenStable();
  return fixture.nativeElement as HTMLElement;
}

/** The card on a server that takes pictures of pages, and the fixture to change it
 *  through (ADR-0065). */
async function pictured(shown: RankedProduct) {
  const fixture = TestBed.createComponent(ProductCard);
  fixture.componentRef.setInput('product', shown);
  fixture.componentRef.setInput('weights', WEIGHTS);
  fixture.componentRef.setInput('screenshots', true);
  await fixture.whenStable();
  return { fixture, card: fixture.nativeElement as HTMLElement };
}

/** The card, plus the approvals it emitted -- what `App` would receive. */
async function payable(shown: RankedProduct, paying: Paying = { canPay: true }) {
  const fixture = TestBed.createComponent(ProductCard);
  fixture.componentRef.setInput('product', shown);
  fixture.componentRef.setInput('weights', WEIGHTS);
  fixture.componentRef.setInput('canPay', paying.canPay ?? true);
  fixture.componentRef.setInput('rail', paying.rail ?? DRY_RUN);
  fixture.componentRef.setInput('paying', paying.paying ?? null);
  fixture.componentRef.setInput('receipt', paying.receipt ?? null);
  fixture.componentRef.setInput('held', paying.held ?? null);
  const approvals: { title: string; price: number; currency: string }[] = [];
  fixture.componentInstance.pay.subscribe((approval) => approvals.push(approval));
  await fixture.whenStable();
  return { fixture, card: fixture.nativeElement as HTMLElement, approvals };
}

describe('ProductCard', () => {
  it('shows the figures the way Python labelled them', async () => {
    const card = await render(SONY);
    expect(card.querySelector('.price')!.textContent).toContain('328.00 USD');
    expect(card.textContent).toContain('4.7/5 (12,000 reviews)');
    expect(card.textContent).toContain('Amazon');
    expect(card.querySelector('.rank')!.textContent).toContain('#1');
  });

  it('names the rank without an attribute the element may not carry', async () => {
    /* A `<div>` has the generic role, which is prohibited from taking a name, so
       the `aria-label` that said "Rank 1" was an announcement no reader owed
       anybody -- and "#1" on its own is a number with nothing saying what of. */
    const rank = (await render(SONY)).querySelector('.rank')!;
    expect(rank.getAttribute('aria-label')).toBeNull();
    expect(rank.textContent!.replace(/\s+/g, ' ').trim()).toBe('Rank #1');
  });

  it('is a card an assistive technology can read, paying and all', async () => {
    const { fixture, card } = await payable(SONY, { canPay: true, rail: CHARGES });
    expect(await accessibilityProblems(card)).toEqual([]);

    card.querySelector<HTMLButtonElement>('.pay')!.click();
    await fixture.whenStable();
    expect(await accessibilityProblems(card)).toEqual([]);
  });

  it('says a figure is unknown rather than leaving it out', async () => {
    /* A blanked figure means grounding did not find it in the sources. */
    const card = await render(UNKNOWN);
    expect(card.textContent).toContain('price unknown');
    expect(card.textContent).toContain('unrated');
  });

  it("lists the other listings the run read, in Python's words", async () => {
    /* The half a merge used to throw away: the headline price is one of these
       (ADR-0058). Every amount in it is Python's, as the headline is. */
    const card = await render(SONY);
    const offers = card.querySelector('.offers')!;

    expect(offers.querySelector('summary')!.textContent).toContain('2 listings, 328.00-349.00 USD');
    expect([...offers.querySelectorAll('.offer-price')].map((row) => row.textContent)).toEqual([
      '328.00 USD',
      '349.00 USD',
    ]);
    expect(offers.querySelector('.offer-seller')!.textContent).toContain('Amazon');
    expect(offers.querySelectorAll('a.source')).toHaveLength(2);
  });

  it('says nothing about listings where one page priced it', async () => {
    /* A spread of one is the headline price said twice, so Python sends null. */
    const card = await render(product({ offers: [], offers_label: null }));

    expect(card.querySelector('.offers')).toBeNull();
  });

  it("says whether the listing is in stock and what state it comes in, in Python's words", async () => {
    /* Grounded with the price (ADR-0079): a refurbished pair at a used price is not the
       new one it would otherwise be read as. */
    const card = await render(
      product({
        availability: 'in stock',
        condition: 'refurbished',
        listing_label: 'In stock, refurbished',
      }),
    );
    const listing = card.querySelector('.listing')!;

    expect(listing.textContent).toContain('In stock, refurbished');
    expect(listing.classList).not.toContain('gone');
  });

  it('marks a listing its page says is out of stock, in words and in colour', async () => {
    const card = await render(
      product({ availability: 'out of stock', listing_label: 'Out of stock' }),
    );
    const listing = card.querySelector('.listing')!;

    expect(listing.textContent).toContain('Out of stock');
    expect(listing.classList).toContain('gone');
  });

  it("says why it ranks below what may score less, in Python's sentence", async () => {
    /* Out of stock at 94% under a 66% was a place nothing on the card explained
       (ADR-0095, ADR-0097). */
    const note = 'Ranked last: a page says it is out of stock.';
    const card = await render(product({ availability: 'out of stock', placement_note: note }));

    expect(card.querySelector('.placement')!.textContent!.trim()).toBe(note);
    expect(await accessibilityProblems(card)).toEqual([]);
  });

  it('says nothing of its place where its score alone put it there', async () => {
    expect((await render(SONY)).querySelector('.placement')).toBeNull();
  });

  it('says nothing of stock where no page did', async () => {
    expect((await render(SONY)).querySelector('.listing')).toBeNull();
  });

  it('links to where the product was found, in a new tab', async () => {
    const link = (await render(SONY)).querySelector<HTMLAnchorElement>('h3 a')!;
    expect(link.href).toBe('https://www.example.com/sony');
    expect(link.rel).toContain('noopener');
  });

  it('shows the host, so it is obvious which shop this came from', async () => {
    expect((await render(SONY)).textContent).toContain('example.com');
  });

  it('names a shop printed as its own address once, not twice side by side', async () => {
    const pills = (card: HTMLElement) =>
      [...card.querySelectorAll('.figures .pill')].map((pill) => pill.textContent!.trim());

    const same = await render({
      ...SONY,
      seller: 'WWW.Example.com',
      url: 'https://www.example.com/x',
    });
    expect(pills(same).filter((text) => /example\.com/i.test(text))).toEqual(['WWW.Example.com']);

    // Only the same site: a seller on another page's site leaves both said.
    const other = await render({
      ...SONY,
      seller: 'shop.example',
      url: 'https://www.example.com/x',
    });
    expect(pills(other)).toEqual(expect.arrayContaining(['shop.example', 'example.com']));
  });

  it('survives an unparseable link rather than showing a broken host', async () => {
    /* The url is a search result's own, so nothing guarantees it parses. */
    const card = await render({ ...SONY, url: 'wherever you buy headphones' });

    expect(card.querySelectorAll('.pill').length).toBe(2); // rating and seller, no host
    expect(card.textContent).toContain('Sony WH-1000XM5');
  });

  it('is still readable when there is no link to give', async () => {
    const card = await render(UNKNOWN);
    expect(card.querySelector('h3 a')).toBeNull();
    expect(card.querySelector('h3')!.textContent).toContain('Anker Q30');
  });

  it('draws the score as a share of one, and says what the share is of', async () => {
    /* A bare `91` beside a bar is the one figure on the card with no unit. */
    const card = await render(SONY);
    const score = card.querySelector('.score')!;

    expect(score.textContent).toContain('Score');
    expect(score.querySelector('.value')!.textContent).toContain('91%');
    expect(card.querySelector<HTMLElement>('.fill')!.style.inlineSize).toBe('91%');
  });

  it('gives the bar a name and a value a screen reader can read', async () => {
    /* Without these the bar is a nameless div and the number is all there is. */
    const meter = (await render(SONY)).querySelector('[role="meter"]')!;

    expect(meter.getAttribute('aria-label')).toBe('Score');
    expect(meter.getAttribute('aria-valuenow')).toBe('91');
    expect(meter.getAttribute('aria-valuetext')).toBe('91%');
    expect(meter.getAttribute('aria-valuemin')).toBe('0');
    expect(meter.getAttribute('aria-valuemax')).toBe('100');
  });

  it('says what the score is made of, so the bar is not the whole story', async () => {
    /* A bare 91% says where a product placed and nothing about why (ADR-0041). */
    const shares = [...(await render(SONY)).querySelectorAll('.parts li')];

    expect(shares.map((share) => share.querySelector('.part')!.textContent)).toEqual([
      'rating',
      'popularity',
      'price',
    ]);
    expect(shares.map((share) => share.querySelector('.share')!.textContent)).toEqual([
      '94%',
      '100%',
      '32%',
    ]);
  });

  it('says how much of the score each criterion was allowed to decide', async () => {
    /* Without it the three read as parts of the total: 94, 100 and 32 under a
       91% is a sum that has gone wrong, and nothing says the placing turned on
       the rating rather than the price. */
    const shares = [...(await render(SONY)).querySelectorAll('.parts li')];

    expect(shares.map((share) => share.querySelector('.weight')!.textContent!.trim())).toEqual([
      '50% of the score',
      '20% of the score',
      '30% of the score',
    ]);
  });

  it('says in words that the criteria are not slices of the total', async () => {
    /* The numbers alone still invite adding up; one sentence is what stops it. */
    const card = await render(SONY);

    expect(card.querySelector('.parts-note')!.textContent).toContain('blended by weight');
  });

  it('draws the shares alone where no run has said what they were weighted at', async () => {
    /* A card with no weights is one nothing has answered for yet -- so it leaves
       the claim out rather than inventing a weight to make the row look whole. */
    const shares = [...(await render(SONY, false, null)).querySelectorAll('.parts li')];

    expect(shares.some((share) => share.querySelector('.weight'))).toBe(false);
    expect(shares[0].querySelector('.share')!.textContent).toBe('94%');
  });

  it('marks the shares nobody published rather than passing them off as read', async () => {
    /* The distinction the breakdown exists for: 0.5 because the page said
       nothing looks exactly like 0.5 because the product is middling. */
    const shares = [...(await render(UNKNOWN)).querySelectorAll('.parts li')];

    expect(shares.every((share) => share.classList.contains('assumed'))).toBe(true);
    expect(shares[0].textContent).toContain('assumed');
  });

  it('takes which shares were assumed from the payload, never from the value', async () => {
    /* A product priced exactly mid-way through the set scores 0.5 on price
       having been read off a page. Worked out here from the number, the card
       would call that one assumed and libel it. */
    const middling = {
      ...SONY,
      breakdown: { rating: 0.5, popularity: 0.5, price: 0.5, total: 0.5, neutral: [] },
    };

    const shares = [...(await render(middling)).querySelectorAll('.parts li')];

    expect(shares.some((share) => share.classList.contains('assumed'))).toBe(false);
    expect((await render(middling)).textContent).not.toContain('assumed');
  });

  it('quotes what the sources said about it, one line each', async () => {
    /* Every quote here survived grounding, so it is somebody's actual words. */
    const quotes = (await render(SONY)).querySelectorAll('.opinions .quote');

    expect([...quotes].map((quote) => quote.textContent!.trim())).toEqual([
      'the noise cancelling is uncanny',
      'the case is bulky',
    ]);
  });

  it('links each quote to the page that printed it', async () => {
    /* The only way to check a quote: a figure is checked by following the
       product's own link, and before this a quote could not be checked at all. */
    const sources = (await render(SONY)).querySelectorAll<HTMLAnchorElement>('.opinions .source');

    expect([...sources].map((link) => link.href)).toEqual([
      'https://www.example.com/sony',
      'https://audiosite.example/xm5',
    ]);
    expect(sources[0].rel).toBe('noreferrer noopener');
  });

  it('still shows a quote off a page that carried no link', async () => {
    /* A result the search returned without a URL printed the words all the
       same, and Python keeps the quote rather than dropping it. */
    const unlinked = {
      ...SONY,
      opinions: [{ text: 'the case is bulky', url: null }],
    };
    const card = await render(unlinked);

    expect(card.querySelector('.opinions .quote')!.textContent!.trim()).toBe('the case is bulky');
    expect(card.querySelector('.opinions .source')).toBeNull();
  });

  it('shows nothing at all where the sources gave no opinion', async () => {
    /* An empty quote block would read as a page that said nothing good. */
    const card = await render(UNKNOWN);

    expect(card.querySelector('.opinions')).toBeNull();
  });

  it('marks the ones that made the top of the report', async () => {
    expect((await render(SONY, true)).classList).toContain('highlighted');
    expect((await render(SONY, false)).classList).not.toContain('highlighted');
  });
});

describe('ProductCard, paying', () => {
  it('offers nothing at all when the run was not asked to pay', async () => {
    const card = await render(SONY);
    expect(card.querySelector('.pay')).toBeNull();
    expect(card.querySelector('.cannot-pay')).toBeNull();
  });

  it('offers the price as the button, so what is clicked is what is paid', async () => {
    const { card } = await payable(SONY);
    expect(card.querySelector('.pay')!.textContent).toContain('328.00 USD');
  });

  it('asks a second time before it emits anything', async () => {
    /* This is the small Trusted Surface: a single button would be a purchase
       made by a misclick on a card in a list. */
    const { fixture, card, approvals } = await payable(SONY);
    card.querySelector<HTMLButtonElement>('.pay')!.click();
    await fixture.whenStable();

    expect(approvals).toEqual([]);
    expect(card.querySelector('.confirm')).not.toBeNull();
  });

  it('restates the cart and says whether anybody is charged', async () => {
    const { fixture, card } = await payable(SONY, { canPay: true, rail: CHARGES });
    card.querySelector<HTMLButtonElement>('.pay')!.click();
    await fixture.whenStable();

    const confirm = card.querySelector('.confirm')!;
    expect(confirm.textContent).toContain('328.00 USD');
    expect(confirm.textContent).toContain('Sony WH-1000XM5');
    expect(confirm.textContent).toContain('Amazon');
    expect(confirm.textContent).toContain('HTTP endpoint');
    expect(confirm.textContent).toContain('will be charged');
  });

  it('names the site where no page printed a seller', async () => {
    /* `pay_merchant` and not `seller`: the cart falls back to the site the page
       is on, and most pages print no seller -- so a confirmation reading the
       product's own field asked for a purchase naming nobody at all, which is
       the one thing a person most needs before authorising one. */
    const { fixture, card } = await payable(ANONYMOUS, { canPay: true, rail: CHARGES });
    card.querySelector<HTMLButtonElement>('.pay')!.click();
    await fixture.whenStable();

    expect(card.querySelector('.confirm')!.textContent).toContain('audiosite.example');
  });

  it('says plainly when the rail charges nobody', async () => {
    const { fixture, card } = await payable(SONY);
    card.querySelector<HTMLButtonElement>('.pay')!.click();
    await fixture.whenStable();

    expect(card.querySelector('.confirm')!.textContent).toContain('will NOT be charged');
  });

  it('emits the three fields the server holds against its own cart', async () => {
    const { fixture, card, approvals } = await payable(SONY);
    card.querySelector<HTMLButtonElement>('.pay')!.click();
    await fixture.whenStable();
    card.querySelectorAll<HTMLButtonElement>('.confirm .pay')[0].click();
    await fixture.whenStable();

    expect(approvals).toEqual([{ title: 'Sony WH-1000XM5', price: 328, currency: 'USD' }]);
  });

  it('offers no cart for a product whose page printed no currency', async () => {
    /* A bare figure is ranked in the run's currency (ADR-0043), and was once bought in
       it too, as 179.00 USD. ADR-0046 refuses it, so the card shows the price as the
       page printed it and Python's sentence where the button would be. */
    const { card, approvals } = await payable(BARE);

    expect(card.querySelector('.pay')).toBeNull();
    expect(card.querySelector('.price')!.textContent).toContain('179.00');
    expect(card.querySelector('.cannot-pay')!.textContent).toContain('No page printed a currency');
    expect(approvals).toEqual([]);
  });

  it('cancelling puts the card back and buys nothing', async () => {
    const { fixture, card, approvals } = await payable(SONY);
    card.querySelector<HTMLButtonElement>('.pay')!.click();
    await fixture.whenStable();
    card.querySelector<HTMLButtonElement>('.confirm .secondary')!.click();
    await fixture.whenStable();

    expect(approvals).toEqual([]);
    expect(card.querySelector('.confirm')).toBeNull();
    expect(card.querySelector('.pay')).not.toBeNull();
  });

  /** Press a button in the payment area from the keyboard: focused, then activated. */
  const press = async (fixture: { whenStable(): Promise<unknown> }, button: HTMLElement) => {
    button.focus();
    button.click();
    await fixture.whenStable();
  };

  it('keeps the keyboard in the confirmation Pay opened, short of the button that buys', async () => {
    /* Pay is replaced by the confirmation, and focus on an element that is gone is
       focus on nothing: the next Tab went on to the next card, straight past "Yes,
       authorise it" and Cancel. On the cart, and not on the button that buys, or
       Enter pressed twice would be the one click the two steps exist to prevent. */
    const { fixture, card } = await payable(SONY);

    await press(fixture, card.querySelector<HTMLButtonElement>('.pay')!);

    expect(document.activeElement).toBe(card.querySelector('.confirm p'));
    expect(await accessibilityProblems(card)).toEqual([]);
  });

  it('puts the keyboard back on Pay when the confirmation is cancelled', async () => {
    const { fixture, card } = await payable(SONY);
    await press(fixture, card.querySelector<HTMLButtonElement>('.pay')!);

    await press(fixture, card.querySelector<HTMLButtonElement>('.confirm .secondary')!);

    expect(document.activeElement).toBe(card.querySelector('button.pay'));
  });

  it('takes the keyboard on from the confirmation to the wait, and to the receipt', async () => {
    const { fixture, card, approvals } = await payable(SONY);
    await press(fixture, card.querySelector<HTMLButtonElement>('.pay')!);
    await press(fixture, card.querySelector<HTMLButtonElement>('.confirm .pay')!);
    expect(approvals).toHaveLength(1);

    // What `App` does with the approval: this card's payment is the one in flight.
    fixture.componentRef.setInput('paying', SONY.name);
    await fixture.whenStable();
    expect(document.activeElement).toBe(card.querySelector('.authorising'));

    fixture.componentRef.setInput('paying', null);
    fixture.componentRef.setInput('receipt', RECEIPT);
    await fixture.whenStable();
    expect(document.activeElement).toBe(card.querySelector('.receipt'));
  });

  it('puts the keyboard back on Pay when the payment did not go through', async () => {
    /* The refusal is the page's banner, announced as it appears; the card is back to
       offering the button, which is what somebody retrying presses. */
    const { fixture, card } = await payable(SONY, { canPay: true, paying: SONY.name });
    card.querySelector<HTMLElement>('.authorising')!.focus();

    fixture.componentRef.setInput('paying', null);
    await fixture.whenStable();

    expect(document.activeElement).toBe(card.querySelector('button.pay'));
  });

  it('leaves the keyboard where the reader took it while the payment went through', async () => {
    /* Thirty seconds a call is long enough to go and read another card, and a receipt
       that pulled the focus back would be taking the reader somewhere they had left. */
    const { fixture, card } = await payable(SONY, { canPay: true, paying: SONY.name });
    card.querySelector<HTMLElement>('.authorising')!.focus();
    const elsewhere = card.querySelector<HTMLAnchorElement>('h3 a')!;
    elsewhere.focus();

    fixture.componentRef.setInput('paying', null);
    fixture.componentRef.setInput('receipt', RECEIPT);
    await fixture.whenStable();

    expect(document.activeElement).toBe(elsewhere);
  });

  describe('what the confirmation restates, changing under it', () => {
    /* Hidden rather than closed, a confirmation opened under the dry run came back
       open when paying was ticked again -- reading "you will be charged" once the rail
       was one that charges, one click from paying. The second click has to be about
       what the first was shown. */
    const opened = async () => {
      const shown = await payable(SONY);
      shown.card.querySelector<HTMLButtonElement>('.pay')!.click();
      await shown.fixture.whenStable();
      expect(shown.card.querySelector('.confirm')).not.toBeNull();
      return shown;
    };

    it('closes when paying is switched off, and stays closed when it is back on', async () => {
      const { fixture, card } = await opened();

      fixture.componentRef.setInput('canPay', false);
      await fixture.whenStable();
      fixture.componentRef.setInput('canPay', true);
      await fixture.whenStable();

      expect(card.querySelector('.confirm')).toBeNull();
      expect(card.querySelector('button.pay')).not.toBeNull();
    });

    it('closes when the rail it names is changed', async () => {
      const { fixture, card } = await opened();

      fixture.componentRef.setInput('rail', CHARGES);
      await fixture.whenStable();

      expect(card.querySelector('.confirm')).toBeNull();
    });

    it('closes when paying is held back', async () => {
      const { fixture, card } = await opened();

      fixture.componentRef.setInput('held', 'Paying waits on Spend limit: That is not a number.');
      await fixture.whenStable();

      expect(card.querySelector('.confirm')).toBeNull();
    });
  });

  describe('held back by a paying setting', () => {
    const HELD = 'Paying waits on Spend limit: That is not a number.';

    it('says what holds it back where the Pay button was', async () => {
      /* The box it names is in the Settings panel, a screen or more above the card the
         shopper is looking at. */
      const { card } = await payable(SONY, { canPay: true, held: HELD });

      expect(card.querySelector('button.pay')).toBeNull();
      expect(card.querySelector('.held')!.textContent!.trim()).toBe(HELD);
      expect(await accessibilityProblems(card)).toEqual([]);
    });

    it("says the product's own refusal before the setting's", async () => {
      /* A product nobody priced cannot be bought whatever the settings say. */
      const { card } = await payable(UNKNOWN, { canPay: true, held: HELD });

      expect(card.querySelector('.held')).toBeNull();
      expect(card.querySelector('.cannot-pay')!.textContent).not.toContain(HELD);
    });

    it('says nothing of it where paying is off or the product is bought', async () => {
      const off = await payable(SONY, { canPay: false, held: HELD });
      const bought = await payable(SONY, { canPay: true, held: HELD, receipt: RECEIPT });

      expect(off.card.querySelector('.held')).toBeNull();
      expect(bought.card.querySelector('.held')).toBeNull();
    });

    it('takes the keyboard to it when it replaces the button the reader was on', async () => {
      const { fixture, card } = await payable(SONY, { canPay: true, paying: SONY.name });
      card.querySelector<HTMLElement>('.authorising')!.focus();

      fixture.componentRef.setInput('paying', null);
      fixture.componentRef.setInput('held', HELD);
      await fixture.whenStable();

      expect(document.activeElement).toBe(card.querySelector('.held'));
    });

    it('gives the button back once nothing holds paying back', async () => {
      const { fixture, card } = await payable(SONY, { canPay: true, held: HELD });

      fixture.componentRef.setInput('held', null);
      await fixture.whenStable();

      expect(card.querySelector('.held')).toBeNull();
      expect(card.querySelector('button.pay')).not.toBeNull();
    });
  });

  it('says why a product cannot be bought rather than showing no button', async () => {
    /* A card with no button beside cards that have one is a question, and
       Python already wrote the answer. */
    const { card } = await payable(UNKNOWN);
    expect(card.querySelector('.pay')).toBeNull();
    expect(card.querySelector('.cannot-pay')!.textContent).toContain('nothing to authorise');
  });

  it('stands down while another card is being paid for', async () => {
    const { card } = await payable(SONY, { canPay: true, paying: 'Something else' });
    expect(card.querySelector<HTMLButtonElement>('.pay')!.disabled).toBe(true);
    // Somebody else's wait: this card says nothing about it, having nothing to say.
    expect(card.querySelector('.authorising')).toBeNull();
  });

  it('says so, in place of its button, while it is the card being paid for', async () => {
    /* Two calls to a counterparty on a 30-second budget each, and the whole of
       what the page used to do about the wait was grey the button out: the one
       action here that moves money was the only one with nothing saying it was
       under way, which is the moment somebody clicks again. */
    const { card } = await payable(SONY, { canPay: true, paying: SONY.name });

    const waiting = card.querySelector('.authorising')!;
    expect(waiting.textContent).toContain('Authorising');
    // The cart's amount and its merchant, which is what the confirmation showed --
    // never the product's own figures (ADR-0043).
    expect(waiting.textContent).toContain(SONY.pay_label!);
    expect(waiting.textContent).toContain(SONY.pay_merchant!);
    expect(card.querySelector('button.pay')).toBeNull();
  });

  it('shows the receipt in place of the button once something was bought', async () => {
    const { card } = await payable(SONY, { canPay: true, receipt: RECEIPT });

    expect(card.querySelector('.pay')).toBeNull();
    expect(card.querySelector('.receipt')!.textContent).toContain('Authorised');
    expect(card.textContent).toContain('Nothing was charged.');
    expect(card.textContent).toContain('ref-abc');
  });

  it('says Paid where money really moved', async () => {
    const { card } = await payable(SONY, {
      canPay: true,
      receipt: { ...RECEIPT, paid: true, detail: 'Charged.' },
    });

    expect(card.querySelector('.receipt')!.textContent).toContain('Paid');
  });

  describe('the picture of its page', () => {
    it('is drawn on the right, linking where the title does', async () => {
      /* The one thing about a result the run could not tell a shopper: what the
         page looks like. A link like the title's, so either one opens it. */
      const { card } = await pictured(SONY);
      const shot = card.querySelector<HTMLAnchorElement>('a.shot')!;

      expect(shot.getAttribute('href')).toBe(SONY.url);
      expect(shot.target).toBe('_blank');
      expect(shot.rel).toBe('noreferrer noopener');
      expect(card.querySelector('h3 a')!.getAttribute('href')).toBe(shot.getAttribute('href'));
    });

    it("is the server's picture of the product's own page", async () => {
      const img = (await pictured(SONY)).card.querySelector<HTMLImageElement>('a.shot img')!;

      expect(img.getAttribute('src')).toBe(
        '/api/screenshot?url=https%3A%2F%2Fwww.example.com%2Fsony',
      );
    });

    it('is asked for only once it is about to be seen', async () => {
      /* Ten cards are ten pages for one browser to load, and the seven in "more
         the agent found" are shut until somebody opens them. */
      const img = (await pictured(SONY)).card.querySelector<HTMLImageElement>('a.shot img')!;

      expect(img.getAttribute('loading')).toBe('lazy');
    });

    it('keeps the room it will take before it lands', async () => {
      /* The shape of the window it was taken in, so a card does not jump as its
         picture arrives under a reader's cursor. */
      const img = (await pictured(SONY)).card.querySelector<HTMLImageElement>('a.shot img')!;

      expect([img.getAttribute('width'), img.getAttribute('height')]).toEqual(['640', '400']);
    });

    it('says what it is a picture of, which is also what its link is called', async () => {
      const img = (await pictured(SONY)).card.querySelector<HTMLImageElement>('a.shot img')!;

      expect(img.alt).toBe('Screenshot of the page at example.com');
    });

    it('is not asked for where the server takes none', async () => {
      /* A server with no camera would answer every one of them 404, and a column of
         broken images is worse than none. */
      expect((await render(SONY)).querySelector('.shot')).toBeNull();
    });

    it('is not asked for where no page was linked', async () => {
      const { card } = await pictured(UNKNOWN);

      expect(card.querySelector('.shot')).toBeNull();
    });

    it('goes, rather than staying broken, when the page would not be photographed', async () => {
      /* A page that timed out or turned the browser away: the frame is dropped,
         and the title still links to the page. */
      const { fixture, card } = await pictured(SONY);

      card.querySelector('a.shot img')!.dispatchEvent(new Event('error'));
      await fixture.whenStable();

      expect(card.querySelector('.shot')).toBeNull();
      expect(card.querySelector('h3 a')).not.toBeNull();
    });

    it('is asked for again when the card is handed a product on another page', async () => {
      /* What failed was one address, not the card. */
      const { fixture, card } = await pictured(SONY);
      card.querySelector('a.shot img')!.dispatchEvent(new Event('error'));
      await fixture.whenStable();

      fixture.componentRef.setInput('product', { ...SONY, url: 'https://audiosite.example/xm5' });
      await fixture.whenStable();

      expect(card.querySelector('a.shot')!.getAttribute('href')).toBe(
        'https://audiosite.example/xm5',
      );
    });

    it('names a page it cannot find the host of by its address', async () => {
      const odd = product({ url: 'not a url at all' });

      const img = (await pictured(odd)).card.querySelector<HTMLImageElement>('a.shot img')!;

      expect(img.alt).toBe('Screenshot of the page at not a url at all');
    });

    it('is a picture an assistive technology can read', async () => {
      expect(await accessibilityProblems((await pictured(SONY)).card)).toEqual([]);
    });
  });
});
