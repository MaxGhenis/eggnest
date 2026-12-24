import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  ApiError,
  LOST_CONTACT_MESSAGE,
  compareAllocations,
  compareSSTimings,
  compareStates,
  type ComparisonJobStatus,
  type SimulationInput,
  type StateComparisonResult,
} from './api';

const input = { state: 'CA', n_simulations: 1000 } as SimulationInput;

const rows = (...states: string[]): StateComparisonResult => ({
  base_state: 'CA',
  results: states.map((state) => ({
    state,
    success_rate: 0.9,
    median_final_value: 1,
    total_taxes_median: 1,
    total_withdrawn_median: 1,
    net_after_tax_median: 1,
  })),
  tax_savings_vs_base: {},
});

function status(
  state: ComparisonJobStatus<StateComparisonResult>['status'],
  changes: Partial<ComparisonJobStatus<StateComparisonResult>> = {},
): ComparisonJobStatus<StateComparisonResult> {
  return {
    job_id: 'job',
    kind: 'states',
    status: state,
    progress: 0,
    options: ['CA', 'FL', 'TX'].map((option) => ({ option, status: 'running' as const, progress: 0 })),
    result: null,
    created_at: '',
    updated_at: '',
    ...changes,
  };
}

function json(value: unknown, code = 200): Response {
  return new Response(JSON.stringify(value), {
    status: code,
    headers: { 'Content-Type': 'application/json' },
  });
}

/** Answers submits and polls, and lists the requests made. */
function mockApi(
  submit: () => Response | Promise<Response>,
  poll: (n: number, options?: RequestInit) => Response | Promise<Response> = () => json(status('running')),
) {
  let polls = 0;
  const requests: string[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options) => {
    requests.push(`${options?.method} ${new URL(String(url)).pathname}`);
    return options?.method === 'POST' ? submit() : poll(++polls, options);
  });
  return requests;
}

/** The promise's outcome, so a rejection under fake timers is never unhandled. */
const settle = (promise: Promise<unknown>) =>
  promise.then((value) => ({ value, error: undefined }), (error) => ({ value: undefined, error }));

const aborted = () => new DOMException('The operation was aborted.', 'AbortError');

/** What a poll can meet while the server can't be reached. */
const OUTAGES: Array<[string, (options?: RequestInit) => Response | Promise<Response>]> = [
  ['the network is down', () => Promise.reject(new TypeError('Failed to fetch'))],
  ['the server answers 500', () => json({ detail: 'Internal Server Error' }, 500)],
  ['a proxy answers 502 with a page', () => new Response('<html>', { status: 502 })],
  ['a sign-in page answers instead', () => new Response('<html>')],
  ['a maintenance notice answers 200', () => json({ detail: 'maintenance' })],
  ['nothing but null answers', () => json(null)],
  ['another job answers', () => json(status('succeeded', { job_id: 'other', result: rows('CA') }))],
  ['a status nobody knows answers', () => json({ ...status('running'), status: 'paused' })],
  ['a success comes without its rows', () => json(status('succeeded'))],
  ['a status comes without its options', () => json({ ...status('running'), options: undefined })],
  ['an option comes without its status', () => json({ ...status('running'), options: [{ option: 'CA', progress: 0 }] })],
  ['a failure comes without its options', () => json(status('failed', { options: [] }))],
  ['a failure lists fewer options', () => json(status('failed', { options: status('failed').options.slice(1) }))],
  ['a failure lists other options', () => json(status('failed', {
    options: ['CA', 'FL', 'NV'].map((option) => ({ option, status: 'failed' as const, progress: 1 })),
  }))],
  ['a comparison of another kind answers', () => json(status('running', { kind: 'ss_timing' }))],
  ['a status comes without its progress', () => json({ ...status('running'), progress: undefined })],
  ['a progress above 1 answers', () => json(status('running', { progress: 1.5 }))],
  ['a progress below 0 answers', () => json(status('running', { progress: -0.5 }))],
  ['requests hang', (options) => new Promise((_, reject) => {
    options?.signal?.addEventListener('abort', () => reject(aborted()), { once: true });
  })],
  ['answers hang after their headers', (options) => new Response(new ReadableStream({
    start(stream) {
      options?.signal?.addEventListener('abort', () => stream.error(aborted()), { once: true });
    },
  }))],
];

describe('comparisons as background jobs', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(0);
  });

  afterEach(() => {
    vi.clearAllTimers();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('waits out a comparison that takes ten minutes, passing on rows as they finish', async () => {
    const requests = mockApi(
      () => json(status('queued'), 202),
      () => {
        if (Date.now() < 5 * 60_000) return json(status('running'));
        if (Date.now() < 10 * 60_000) return json(status('running', { result: rows('CA') }));
        return json(status('succeeded', { result: rows('CA', 'TX') }));
      },
    );
    const seen: number[] = [];
    const outcome = settle(compareStates(input, ['TX'], {
      onUpdate: (update) => seen.push(update.result?.results.length ?? 0),
    }));

    await vi.advanceTimersByTimeAsync(10 * 60_000 + 10_000);

    expect((await outcome).value).toEqual(rows('CA', 'TX'));
    expect(new Set(seen)).toEqual(new Set([0, 1, 2]));
    expect(requests[0]).toBe('POST /compare-states/jobs');
    expect(new Set(requests.slice(1))).toEqual(new Set(['GET /comparison-jobs/job']));
  });

  it.each([
    ['states', () => compareStates(input, ['TX'])],
    ['claiming ages', () => compareSSTimings(input, 1960, 2000)],
    ['allocations', () => compareAllocations(input, [0, 1])],
  ])('says at once that an older API cannot compare %s', async (_, compare) => {
    const requests = mockApi(() => json({ detail: 'Not Found' }, 404));

    const { error } = await settle(compare());

    expect(error).toBeInstanceOf(ApiError);
    expect((error as Error).message).toMatch(/while we update the calculation service.*try again later/i);
    // No fall back to the synchronous endpoint, which would take minutes.
    expect(requests).toHaveLength(1);
    expect(Date.now()).toBe(0);
  });

  it('keeps the finished options when one fails', async () => {
    mockApi(() => json(status('partial', { result: rows('CA') }), 202));
    expect((await settle(compareStates(input, ['TX']))).value).toEqual(rows('CA'));
  });

  it.each([
    ['why every option failed', status('failed', { error: 'The calculation stopped.' }), 'The calculation stopped.'],
    ['something when no reason is given', status('failed'), 'The comparison failed. Please try again.'],
  ])('reports %s', async (_, final, message) => {
    mockApi(() => json(final, 202));
    expect((await settle(compareStates(input, ['TX']))).error).toMatchObject({ message });
  });

  it('shows the server\'s own words when a limit is reached, without retrying', async () => {
    const requests = mockApi(() => json({ detail: 'You already have 4 comparisons running.' }, 429));
    const { error } = await settle(compareStates(input, ['TX']));
    expect(error).toMatchObject({ message: 'You already have 4 comparisons running.', statusCode: 429 });
    expect(requests).toHaveLength(1);
  });

  it('retries a submit whose answer was lost, since a repeat starts nothing new', async () => {
    let submits = 0;
    mockApi(() => {
      submits += 1;
      return submits === 1
        ? Promise.reject(new TypeError('Failed to fetch'))
        : json(status('succeeded', { result: rows('CA') }), 202);
    });
    const outcome = settle(compareStates(input, ['TX']));
    await vi.advanceTimersByTimeAsync(5_000);
    expect((await outcome).value).toEqual(rows('CA'));
    expect(submits).toBe(2);
  });

  it.each(OUTAGES)('carries on by itself after ten minutes in which %s', async (_, outage) => {
    const back = 10 * 60_000;
    const readAt: number[] = [];
    const requests = mockApi(
      () => json(status('queued'), 202),
      (n, options) => {
        readAt.push(Date.now());
        if (n === 1) return json(status('running', { result: rows('CA') }));
        return Date.now() < back
          ? outage(options)
          : json(status('succeeded', { result: rows('CA', 'TX') }));
      },
    );
    const contact: boolean[] = [];
    const seen: number[] = [];
    const outcome = settle(compareStates(input, ['TX'], {
      onContact: (inContact) => contact.push(inContact),
      onUpdate: (update) => seen.push(update.result?.results.length ?? 0),
    }));

    await vi.advanceTimersByTimeAsync(back - 1);
    // It knows, and has taken nothing back.
    expect(contact.at(-1)).toBe(false);
    expect(seen).toEqual([0, 1]);
    await vi.advanceTimersByTimeAsync(40_000);

    expect((await outcome).value).toEqual(rows('CA', 'TX'));
    expect(contact[0]).toBe(true);
    expect(contact.at(-1)).toBe(true);
    expect(requests.filter((request) => request.startsWith('POST'))).toHaveLength(1);
    // At the usual interval: 4 seconds, after up to 30 for a read that hangs.
    const waits = readAt.slice(1).map((time, i) => time - readAt[i]);
    expect(Math.max(...waits)).toBeLessThanOrEqual(34_000);
    if (!_.includes('hang')) expect(Math.max(...waits)).toBeLessThanOrEqual(4_000);
  });

  it.each(OUTAGES)('gives up after 35 minutes, not before, when %s to the end', async (_, outage) => {
    const failed = [
      { option: 'CA', status: 'succeeded' as const, progress: 1 },
      { option: 'FL', status: 'failed' as const, progress: 1, error: 'It stopped.' },
      { option: 'TX', status: 'running' as const, progress: 0.5 },
    ];
    mockApi(
      () => json(status('queued'), 202),
      (n, options) => n === 1
        ? json(status('running', { options: failed, result: rows('CA') }))
        : outage(options),
    );
    const seen: ComparisonJobStatus<StateComparisonResult>[] = [];
    let ended = false;
    const outcome = settle(compareStates(input, ['FL'], { onUpdate: (update) => seen.push(update) }));
    void outcome.then(() => { ended = true; });
    await vi.advanceTimersByTimeAsync(35 * 60_000 - 1);
    expect(ended).toBe(false);
    await vi.advanceTimersByTimeAsync(6_000);

    expect((await outcome).error).toMatchObject({ message: LOST_CONTACT_MESSAGE });
    expect(LOST_CONTACT_MESSAGE).toMatch(/may still be running/);
    expect(seen.at(-1)).toMatchObject({ options: failed, result: rows('CA') });
  });

  it.each([
    ['contact is lost', () => Promise.reject(new TypeError('Failed to fetch')), LOST_CONTACT_MESSAGE],
    ['it never ends', () => json(status('running')), 'The comparison took too long. Please try again.'],
  ])('counts the 35 minutes from the press of the button, not from the answer, when %s', async (_, poll, message) => {
    // The first try hangs for its whole 2 minutes, and the second is slow.
    let submits = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation((_url, options) => {
      if (options?.method !== 'POST') return Promise.resolve(poll());
      submits += 1;
      return new Promise((resolve, reject) => {
        options.signal?.addEventListener('abort', () => reject(aborted()), { once: true });
        if (submits === 2) setTimeout(() => resolve(json(status('queued'), 202)), 100_000);
      });
    });
    let ended = 0;
    const outcome = settle(compareStates(input, ['TX']));
    void outcome.then(() => { ended = Date.now(); });
    await vi.advanceTimersByTimeAsync(40 * 60_000);

    expect((await outcome).error).toMatchObject({ message });
    expect(submits).toBe(2);
    expect(ended).toBeGreaterThanOrEqual(35 * 60_000);
    expect(ended).toBeLessThanOrEqual(35 * 60_000 + 5_000);
  });

  it('looks once more after a computer slept through the wait while submitting', async () => {
    mockApi(
      () => { vi.setSystemTime(60 * 60_000); return json(status('queued'), 202); },
      () => json(status('succeeded', { result: rows('CA') })),
    );
    const outcome = settle(compareStates(input, ['TX']));
    await vi.advanceTimersByTimeAsync(10_000);
    expect((await outcome).value).toEqual(rows('CA'));
  });

  it('retries a submit that something else answered, and shows no made-up comparison', async () => {
    const requests = mockApi(() => json({ detail: 'maintenance' }));
    const seen: unknown[] = [];
    const outcome = settle(compareStates(input, ['TX'], { onUpdate: (update) => seen.push(update) }));
    await vi.advanceTimersByTimeAsync(5_000);
    expect((await outcome).error).toMatchObject({
      message: "We couldn't reach the calculation service. Please try again.",
    });
    expect(requests).toHaveLength(3);
    expect(seen).toEqual([]);
  });

  it('reports a comparison that expired while the page was polling', async () => {
    const requests = mockApi(
      () => json(status('queued'), 202),
      () => json({ detail: 'Comparison job not found' }, 404),
    );
    const outcome = settle(compareStates(input, ['TX']));
    await vi.advanceTimersByTimeAsync(5_000);
    expect((await outcome).error).toMatchObject({
      message: 'This comparison is no longer available. Please run it again.',
    });
    expect(requests).toHaveLength(2);
  });

  it('stops polling when cancelled, and gives up in the end', async () => {
    const requests = mockApi(() => json(status('queued'), 202));
    const controller = new AbortController();
    const cancelled = settle(compareStates(input, ['TX'], { signal: controller.signal }));
    await vi.advanceTimersByTimeAsync(5_000);
    controller.abort();
    expect((await cancelled).error).toBeDefined();
    const made = requests.length;
    await vi.advanceTimersByTimeAsync(60_000);
    expect(requests).toHaveLength(made);

    const abandoned = settle(compareStates(input, ['TX']));
    await vi.advanceTimersByTimeAsync(35 * 60_000 + 10_000);
    expect((await abandoned).error).toMatchObject({ message: expect.stringMatching(/took too long/) });
  });
});
