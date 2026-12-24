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
    options: [],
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
  poll: (n: number) => Response | Promise<Response> = () => json(status('running')),
) {
  let polls = 0;
  const requests: string[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options) => {
    requests.push(`${options?.method} ${new URL(String(url)).pathname}`);
    return options?.method === 'POST' ? submit() : poll(++polls);
  });
  return requests;
}

/** The promise's outcome, so a rejection under fake timers is never unhandled. */
const settle = (promise: Promise<unknown>) =>
  promise.then((value) => ({ value, error: undefined }), (error) => ({ value: undefined, error }));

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

  it.each([
    ['the network drops', () => Promise.reject(new TypeError('Failed to fetch'))],
    ['the server stops answering properly', () => json({ detail: 'Internal Server Error' }, 500)],
  ])('says it lost contact when %s, after passing on what it knew', async (_, poll) => {
    const failed = [{ option: 'FL', status: 'failed' as const, progress: 1, error: 'It stopped.' }];
    mockApi(
      () => json(status('queued'), 202),
      (n) => n === 1 ? json(status('running', { options: failed, result: rows('CA') })) : poll(),
    );
    const seen: ComparisonJobStatus<StateComparisonResult>[] = [];
    const outcome = settle(compareStates(input, ['FL'], { onUpdate: (update) => seen.push(update) }));
    await vi.advanceTimersByTimeAsync(30_000);

    expect((await outcome).error).toMatchObject({ message: LOST_CONTACT_MESSAGE });
    expect(LOST_CONTACT_MESSAGE).toMatch(/may still be running/);
    expect(seen.at(-1)).toMatchObject({ options: failed, result: rows('CA') });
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
