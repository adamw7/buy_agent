/** The payloads the server sends, as the specs need them to exist. */
import type {
  AgentDefaults,
  BackendOption,
  ModelStatus,
  ProviderOption,
  RailOption,
  RankedProduct,
  Receipt,
  RunDetails,
  ScoreWeights,
} from './agent.types';

/** The provider the form opens on, and the one that fixes its own window. */
export const OLLAMA: ProviderOption = {
  name: 'ollama',
  label: 'Ollama',
  model: 'llama3.2',
  base_url: 'http://localhost:11434',
  takes_num_ctx: true,
  takes_cpu_only: true,
};

export const VLLM: ProviderOption = {
  name: 'vllm',
  label: 'vLLM',
  model: 'Qwen/Qwen3-8B',
  base_url: 'http://localhost:8000/v1',
  takes_num_ctx: false,
  takes_cpu_only: false,
};

/** The proxy, which fixes neither the window nor the device itself (ADR-0068). */
export const LITELLM: ProviderOption = {
  name: 'litellm',
  label: 'LiteLLM',
  model: 'local_model',
  base_url: 'http://localhost:4000/v1',
  takes_num_ctx: false,
  takes_cpu_only: false,
};

/** A one-model server fixed at startup, as vLLM is, on the same port (ADR-0081). */
export const TRTLLM: ProviderOption = {
  name: 'trtllm',
  label: 'TensorRT-LLM',
  model: 'Qwen/Qwen3-8B',
  base_url: 'http://localhost:8000/v1',
  takes_num_ctx: false,
  takes_cpu_only: false,
};

/** The rail that charges nobody, and the one that would. */
export const DRY_RUN: RailOption = {
  name: 'dry-run',
  label: 'Dry run',
  endpoint: '',
  needs_endpoint: false,
  moves_money: false,
};

export const CHARGES: RailOption = {
  ...DRY_RUN,
  name: 'http',
  label: 'HTTP endpoint',
  needs_endpoint: true,
  moves_money: true,
};

/** The backend that needs nothing, one that is a server of your own, and one that
 *  needs a key this server has not got. */
export const DDG: BackendOption = {
  name: 'ddg',
  label: 'DuckDuckGo',
  endpoint: '',
  needs_key: false,
  configured: true,
};

export const SEARXNG: BackendOption = {
  name: 'searxng',
  label: 'SearXNG',
  endpoint: 'http://localhost:8080',
  needs_key: false,
  configured: true,
};

export const BRAVE: BackendOption = {
  name: 'brave',
  label: 'Brave Search',
  endpoint: 'https://api.search.brave.com/res/v1/web/search',
  needs_key: true,
  configured: false,
};

/** What a run says its scores were blended by: the defaults, normalised. */
export const WEIGHTS: ScoreWeights = { rating: 0.5, popularity: 0.2, price: 0.3 };

/** The ranges `limits_payload` ships, which is what the form holds a box to. */
const LIMITS: AgentDefaults['limits'] = {
  results: { min: 1, max: 50 },
  top: { min: 1, max: 50 },
  temperature: { min: 0, max: 2 },
  num_ctx: { min: 1, max: 1_000_000 },
  model_timeout: { min: 1, max: 3_600 },
  max_price: { min: 1, max: 10_000_000 },
  alert_below: { min: 1, max: 10_000_000 },
  min_rating: { min: 0, max: 5 },
  min_reviews: { min: 0, max: 10_000_000 },
  cache_ttl: { min: 0, max: 2_592_000 },
  spend_limit: { min: 1, max: 10_000_000 },
};

/** What `GET /api/config` answers with, with whatever this spec is about on top. */
export function defaults(overrides: Partial<AgentDefaults> = {}): AgentDefaults {
  return {
    provider: OLLAMA.name,
    provider_options: [OLLAMA, VLLM, LITELLM, TRTLLM],
    model: OLLAMA.model,
    base_url: OLLAMA.base_url,
    temperature: 0,
    num_ctx: null,
    model_timeout: 600,
    think: null,
    cpu_only: false,
    results: 10,
    top: 3,
    max_price: null,
    min_rating: null,
    min_reviews: null,
    alert_below: null,
    cache_ttl: 86400,
    journal: true,
    region: 'us-en',
    currency: '',
    currency_options: ['EUR', 'GBP', 'PLN', 'USD'],
    backend: DDG.name,
    backend_options: [DDG, SEARXNG, BRAVE],
    sources: '',
    fetch: true,
    pay: false,
    pay_available: true,
    screenshots: false,
    rail: DRY_RUN.name,
    rail_options: [DRY_RUN, CHARGES],
    merchant_url: '',
    spend_limit: null,
    sort_by: 'score',
    sort_options: ['score', 'price', 'rating'],
    sort_labels: { score: 'Best score first', price: 'Cheapest first', rating: 'Best rated first' },
    limits: LIMITS,
    version: '1.2.0+0123456789ab',
    ...overrides,
  };
}

/** What `GET /api/models` answers with for a server that was reachable. */
export function status(overrides: Partial<ModelStatus> = {}): ModelStatus {
  return {
    provider: OLLAMA.name,
    label: OLLAMA.label,
    base_url: OLLAMA.base_url,
    reachable: true,
    models: [{ name: OLLAMA.model, completion: true }],
    ...overrides,
  };
}

/** What came of a payment -- the dry run's, which charged nobody. */
export function receipt(overrides: Partial<Receipt> = {}): Receipt {
  return {
    paid: false,
    rail: DRY_RUN.name,
    merchant: 'Amazon',
    title: 'Sony WH-1000XM5',
    price: 328,
    currency: 'USD',
    amount: 32800,
    price_label: '328.00 USD',
    transaction_id: 'tx',
    reference: 'ref-abc',
    autonomous: false,
    enrolled_key: false,
    detail: 'Nothing was charged.',
    ...overrides,
  };
}

/** One whole ranked product, with the spec's overrides on top. */
export function product(overrides: Partial<RankedProduct> = {}): RankedProduct {
  return {
    rank: 1,
    score: 0.912,
    breakdown: {
      rating: 0.94,
      popularity: 1,
      price: 0.32,
      total: 0.912,
      neutral: [],
    },
    name: 'Sony WH-1000XM5',
    price: 328,
    currency: 'USD',
    availability: null,
    condition: null,
    rating: 4.7,
    review_count: 12000,
    seller: 'Amazon',
    url: 'https://www.example.com/sony',
    notes: 'Best noise cancelling.',
    opinions: [
      { text: 'the noise cancelling is uncanny', url: 'https://www.example.com/sony' },
      { text: 'the case is bulky', url: 'https://audiosite.example/xm5' },
    ],
    offers: [
      {
        price: 328,
        currency: 'USD',
        seller: 'Amazon',
        url: 'https://www.example.com/sony',
        availability: null,
        condition: null,
        price_label: '328.00 USD',
      },
      {
        price: 349,
        currency: 'USD',
        seller: null,
        url: 'https://audiosite.example/xm5',
        availability: null,
        condition: null,
        price_label: '349.00 USD',
      },
    ],
    price_label: '328.00 USD',
    rating_label: '4.7/5 (12,000 reviews)',
    offers_label: '2 listings, 328.00-349.00 USD',
    listing_label: null,
    unchecked: [],
    placement_note: null,
    cannot_pay: null,
    pay_currency: 'USD',
    pay_label: '328.00 USD',
    pay_merchant: 'Amazon',
    ...overrides,
  };
}

/** What one run worked with, as `RunDetails.payload` writes it (ADR-0107). */
export function runDetails(overrides: Partial<RunDetails> = {}): RunDetails {
  return {
    model: 'gemma4:12b',
    server: 'Ollama',
    base_url: 'http://localhost:11434',
    context_window: 16384,
    context_label: '16,384 tokens',
    backend: 'DuckDuckGo',
    region: 'us-en',
    sources: [],
    query: 'electric kettle',
    search_label: '“electric kettle” through DuckDuckGo, region us-en',
    calls: [
      {
        step: 'query',
        seconds: 1.4,
        took: '1.4 s',
        prompt_tokens: 312,
        answer_tokens: 18,
        share: 0.0201,
        reused: false,
        detail: '312 tokens read, 18 written: 330 of a 16,384-token context window',
      },
      {
        step: 'extract',
        seconds: 38.2,
        took: '38.2 s',
        prompt_tokens: null,
        answer_tokens: null,
        share: null,
        reused: false,
        detail: '',
      },
    ],
    pages: [
      { title: 'Kettle review', url: 'https://www.example.com/kettle', read: true, chars: 6123 },
      { title: '', url: null, read: false, chars: 312 },
    ],
    pages_read: 1,
    steps: [
      { step: 'query', seconds: 1.4, took: '1.4 s' },
      { step: 'extract', seconds: 38.2, took: '38.2 s' },
    ],
    seconds: 39.6,
    took: '39.6 s',
    time_label: '39.6 s (query 1.4 s, extract 38.2 s)',
    summary: 'gemma4:12b on Ollama · 330 of 16,384 context tokens · 1 of 2 pages read · 39.6 s',
    ...overrides,
  };
}
