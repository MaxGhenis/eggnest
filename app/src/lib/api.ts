export function normalizeApiUrl(url: string): string {
  return url.trim().replace(/\/+$/, "");
}

const API_URL = normalizeApiUrl(
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
);

/** Default timeout for API requests (30 seconds) */
const DEFAULT_TIMEOUT_MS = 30_000;

/** Longer timeout for endpoints that run full simulations */
export const LONG_TIMEOUT_MS = 120_000;

// ============================================
// Custom error classes for better error handling
// ============================================

/**
 * Base error class for API errors with additional context
 */
export class ApiError extends Error {
  readonly statusCode?: number;
  readonly originalError?: unknown;

  constructor(message: string, statusCode?: number, originalError?: unknown) {
    super(message);
    this.name = "ApiError";
    this.statusCode = statusCode;
    this.originalError = originalError;
  }
}

/**
 * Network-related errors (offline, DNS failure, timeout, etc.)
 */
export class NetworkError extends ApiError {
  constructor(message: string = "Unable to connect to the server", originalError?: unknown) {
    super(message, undefined, originalError);
    this.name = "NetworkError";
  }
}

/**
 * Request timeout errors
 */
export class TimeoutError extends ApiError {
  constructor(message: string = "Request timed out", originalError?: unknown) {
    super(message, undefined, originalError);
    this.name = "TimeoutError";
  }
}

/**
 * Validation errors from the API (400-level errors with field information)
 */
export class ValidationError extends ApiError {
  readonly field?: string;
  readonly details?: Record<string, unknown>;

  constructor(
    message: string,
    field?: string,
    details?: Record<string, unknown>,
    statusCode?: number
  ) {
    super(message, statusCode);
    this.name = "ValidationError";
    this.field = field;
    this.details = details;
  }
}

/**
 * Server errors (500-level)
 */
export class SimulationError extends ApiError {
  constructor(message: string, statusCode?: number, originalError?: unknown) {
    super(message, statusCode, originalError);
    this.name = "SimulationError";
  }
}

/**
 * Parse error response from API and extract meaningful message
 */
async function parseErrorResponse(response: Response): Promise<{
  message: string;
  field?: string;
  details?: Record<string, unknown>;
}> {
  try {
    const data = await response.json();

    // FastAPI validation error format: { detail: [{ loc: [...], msg: "...", type: "..." }] }
    if (Array.isArray(data.detail)) {
      const firstError = data.detail[0];
      if (firstError && typeof firstError === "object") {
        const field = Array.isArray(firstError.loc)
          ? firstError.loc.filter((l: unknown) => l !== "body").join(".")
          : undefined;
        return {
          message: firstError.msg || "Validation error",
          field,
          details: { errors: data.detail },
        };
      }
    }

    // Simple error format: { detail: "message" }
    if (typeof data.detail === "string") {
      return { message: data.detail };
    }

    // Other formats
    if (data.message) {
      return { message: data.message };
    }
    if (data.error) {
      return { message: data.error };
    }

    return { message: response.statusText || "Unknown error" };
  } catch {
    return { message: response.statusText || "Unknown error" };
  }
}

/**
 * Create appropriate error from fetch failure
 */
function createFetchError(error: unknown): ApiError {
  if (error instanceof ApiError) {
    return error;
  }

  const message = error instanceof Error ? error.message : String(error);
  const lowerMessage = message.toLowerCase();

  // Check for abort (user cancellation)
  if (
    error instanceof DOMException &&
    error.name === "AbortError"
  ) {
    return new TimeoutError(
      "The request was cancelled.",
      error
    );
  }

  // Check for network-related errors
  if (
    lowerMessage.includes("failed to fetch") ||
    lowerMessage.includes("load failed") ||
    lowerMessage.includes("network") ||
    lowerMessage.includes("net::") ||
    lowerMessage.includes("dns") ||
    lowerMessage.includes("econnrefused") ||
    lowerMessage.includes("enotfound")
  ) {
    return new NetworkError(
      "Unable to connect. Please check your internet connection.",
      error
    );
  }

  // Check for timeout errors
  if (
    lowerMessage.includes("timeout") ||
    lowerMessage.includes("timed out") ||
    lowerMessage.includes("aborted")
  ) {
    return new TimeoutError(
      "The request took too long. Please try again.",
      error
    );
  }

  // Generic error
  return new SimulationError(message, undefined, error);
}

/**
 * Create appropriate error from HTTP response
 */
async function createResponseError(response: Response): Promise<ApiError> {
  const { message, field, details } = await parseErrorResponse(response);

  if (response.status >= 400 && response.status < 500) {
    // Client errors (validation, bad request, etc.)
    if (response.status === 422 || field) {
      return new ValidationError(message, field, details, response.status);
    }
    return new ApiError(message, response.status);
  }

  if (response.status >= 500) {
    // Server errors
    return new SimulationError(
      message || "Something went wrong on our end. Please try again.",
      response.status
    );
  }

  return new ApiError(message, response.status);
}

// ============================================
// Generic API fetch helper
// ============================================

interface ApiFetchOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE" | "PATCH";
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  timeoutMs?: number;
  token?: string;
}

/**
 * Generic fetch helper that standardizes base URL handling, error parsing,
 * AbortController support, and timeout handling for all API calls.
 * Exported for sibling API clients (e.g. the UK simulator client).
 */
export async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  const {
    method = "GET",
    body,
    headers: extraHeaders,
    signal: externalSignal,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    token,
  } = options;

  // Build headers
  const headers: Record<string, string> = { ...extraHeaders };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  // Set up timeout via AbortController
  const timeoutController = new AbortController();
  const timeoutId = setTimeout(() => timeoutController.abort(), timeoutMs);

  // Combine external signal with timeout signal
  let signal: AbortSignal = timeoutController.signal;
  if (externalSignal) {
    // If the external signal is already aborted, throw immediately
    if (externalSignal.aborted) {
      clearTimeout(timeoutId);
      throw new TimeoutError("The request was cancelled.");
    }
    // Use AbortSignal.any if available (modern browsers), otherwise fall back
    if (typeof AbortSignal.any === "function") {
      signal = AbortSignal.any([timeoutController.signal, externalSignal]);
    } else {
      // Fallback: listen to external signal to abort the timeout controller
      externalSignal.addEventListener("abort", () => timeoutController.abort(), { once: true });
    }
  }

  try {
    const response = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
    if (!response.ok) {
      throw await createResponseError(response);
    }
    // Inside the time limit too: a connection can stop after the headers.
    return await (response.json() as Promise<T>);
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (timeoutController.signal.aborted && !externalSignal?.aborted) {
      throw new TimeoutError("The request took too long. Please try again.", error);
    }
    throw createFetchError(error);
  } finally {
    clearTimeout(timeoutId);
  }
}

// ============================================
// Type definitions
// ============================================

export type AccountType =
  | "traditional_401k"
  | "traditional_ira"
  | "roth_401k"
  | "roth_ira"
  | "taxable";

export type FundType = "vt" | "sp500" | "bnd" | "treasury";

export interface Holding {
  account_type: AccountType;
  fund: FundType;
  balance: number;
}

export interface SpouseInput {
  age: number;
  gender: "male" | "female";
  social_security_monthly: number;
  social_security_start_age: number;
  pension_annual: number;
  employment_income: number;
  employment_growth_rate: number;
  retirement_age: number;
}

export interface AnnuityInput {
  monthly_payment: number;
  annuity_type: "life_with_guarantee" | "fixed_period" | "life_only";
  guarantee_years: number;
}

export interface SimulationInput {
  // Holdings-based portfolio (preferred)
  holdings?: Holding[];
  withdrawal_strategy?: "traditional_first" | "roth_first" | "taxable_first" | "pro_rata";

  // Legacy: simple portfolio (for backward compatibility)
  initial_capital?: number;
  annual_spending: number;
  home_value: number;
  current_age: number;
  max_age: number;
  gender: "male" | "female";

  // Income sources
  social_security_monthly: number;
  social_security_start_age: number;
  pension_annual: number;
  employment_income: number;
  employment_growth_rate: number;
  retirement_age: number;

  // Tax settings
  state: string;
  filing_status: "single" | "married_filing_jointly" | "head_of_household";

  // Spouse
  has_spouse: boolean;
  spouse?: SpouseInput;

  // Annuity
  has_annuity: boolean;
  annuity?: AnnuityInput;

  // Simulation settings
  n_simulations: number;
  random_seed?: number | null;
  include_mortality: boolean;
  // Spending and Social Security grow at this rate (default 2.5% server-side)
  inflation_rate?: number;

  // Market assumptions (normal model only; historical models use history)
  expected_return: number;
  return_volatility: number;
  dividend_yield: number;
  stock_allocation: number;
  stock_index?: "sp500" | "vt";  // vt = Vanguard Total World (default)
  bond_index?: "treasury" | "bnd";  // bnd = Vanguard Total Bond Market (default)

  // Legacy fields for backward compatibility
  n_years?: number;
}

export interface YearBreakdown {
  age: number;
  year_index: number;
  portfolio_start: number;
  portfolio_end: number;
  portfolio_return: number;
  employment_income: number;
  social_security: number;
  pension: number;
  dividends: number;
  annuity: number;
  total_income: number;
  withdrawal: number;
  federal_tax: number;
  state_tax: number;
  total_tax: number;
  effective_tax_rate: number;
  net_income: number;
}

export interface PercentileBands {
  p5: number[];
  p25: number[];
  p50: number[];
  p75: number[];
  p95: number[];
}

export interface SimulationResult {
  success_rate: number;
  median_final_value: number;
  mean_final_value: number;
  percentiles: Record<string, number>;
  median_depletion_age: number | null;
  median_depletion_year: number | null;
  total_withdrawn_median: number;
  total_taxes_median: number;
  /** Median of each path's withdrawals minus its taxes. Absent from older APIs, null in results they saved. */
  net_withdrawn_median?: number | null;
  percentile_paths: PercentileBands;
  year_breakdown: YearBreakdown[];
  initial_withdrawal_rate: number;
  prob_10_year_failure: number;
}

export interface MortalityRates {
  ages: number[];
  rates: number[];
  survival_curve: number[];
}

export interface ProgressEvent {
  type: "progress";
  year: number;
  total_years: number;
  progress?: number;
  message?: string | null;
  year_summary?: YearProgressSummary | null;
}

export interface CompleteEvent {
  type: "complete";
  result: SimulationResult;
}

export type SimulationEvent = ProgressEvent | CompleteEvent;

export interface YearProgressSummary {
  year: number;
  age: number;
  median_portfolio: number;
  p25_portfolio: number;
  p75_portfolio: number;
  active_paths: number;
  median_tax: number;
  median_withdrawal: number;
}

export interface SimulationJobStatus {
  job_id: string;
  status: "queued" | "running" | "succeeded" | "failed";
  current_year: number;
  total_years: number;
  progress: number;
  message?: string | null;
  year_summary?: YearProgressSummary | null;
  result?: SimulationResult | null;
  error?: string | null;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
}

interface CoreScenario<TInputs> {
  schema_version: "eggnest.scenario.v1";
  engine: "us_retirement";
  country: "USA";
  inputs: TInputs;
  tags?: Record<string, string>;
}

interface CoreResult<TOutputs> {
  schema_version: string;
  scenario_schema_version: string;
  engine: string;
  country: string;
  outputs: TOutputs;
}

type USRetirementCoreResult = CoreResult<{
  us_simulation_result: SimulationResult;
}>;

function buildUSRetirementScenario(params: SimulationInput): CoreScenario<SimulationInput> {
  return {
    schema_version: "eggnest.scenario.v1",
    engine: "us_retirement",
    country: "USA",
    inputs: params,
  };
}

// ============================================
// API functions
// ============================================

export async function runSimulation(
  params: SimulationInput,
  token?: string,
  signal?: AbortSignal
): Promise<SimulationResult> {
  const coreResult = await apiFetch<USRetirementCoreResult>("/core/simulate", {
    method: "POST",
    body: buildUSRetirementScenario(params),
    token,
    signal,
    timeoutMs: LONG_TIMEOUT_MS,
  });
  return coreResult.outputs.us_simulation_result;
}

export async function* runSimulationWithProgress(
  params: SimulationInput,
  token?: string,
  signal?: AbortSignal
): AsyncGenerator<SimulationEvent, void, unknown> {
  // One clock for warming the server, starting the job and reading it.
  const deadline = Date.now() + SIMULATION_MAX_WAIT_MS;
  yield {
    type: "progress",
    year: 0,
    total_years: params.max_age - params.current_age,
    progress: 0,
    message: "Starting calculation service",
  };
  // A simple GET warms the server without a CORS preflight. Loading the tax
  // engines on a cold container can exceed the usual 30-second request limit.
  await readWithRetry(
    () => apiFetch("/health", { timeoutMs: timeLeft(deadline, LONG_TIMEOUT_MS), signal }),
    signal
  );

  // Only a 404 on job *creation* means the backend predates the job API and
  // we should fall back to SSE streaming. A 404 mid-poll is a real failure
  // (e.g. the job was evicted) and must not silently relaunch the whole
  // simulation.
  let firstStatus: SimulationJobStatus;
  try {
    firstStatus = await createSimulationJob(params, token, signal, timeLeft(deadline, LONG_TIMEOUT_MS));
  } catch (error) {
    if (error instanceof ApiError && error.statusCode === 404) {
      yield* runSimulationStreamWithProgress(params, token, signal);
      return;
    }
    throw error;
  }

  yield* pollSimulationJob(firstStatus, deadline, token, signal);
}

export async function createSimulationJob(
  params: SimulationInput,
  token?: string,
  signal?: AbortSignal,
  timeoutMs: number = LONG_TIMEOUT_MS
): Promise<SimulationJobStatus> {
  // Never retry a POST: a lost response may still have created a job.
  return fetchJob("/simulate/jobs", { method: "POST", body: params, token, signal, timeoutMs }, isSimulationJob);
}

export async function getSimulationJob(
  jobId: string,
  token?: string,
  signal?: AbortSignal,
  timeoutMs: number = DEFAULT_TIMEOUT_MS
): Promise<SimulationJobStatus> {
  return fetchJob(`/simulate/jobs/${jobId}`, { token, signal, timeoutMs }, isSimulationJob, jobId);
}

function jobStatusToProgressEvent(status: SimulationJobStatus): ProgressEvent {
  const event: ProgressEvent = {
    type: "progress",
    year: status.current_year,
    total_years: status.total_years,
    progress: status.progress,
    message: status.message,
  };
  if (status.year_summary) {
    event.year_summary = status.year_summary;
  }
  return event;
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new TimeoutError("The request was cancelled."));
      return;
    }
    const id = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    function onAbort() {
      clearTimeout(id);
      reject(new TimeoutError("The request was cancelled."));
    }
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

async function readWithRetry<T>(
  read: () => Promise<T>,
  signal?: AbortSignal
): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await read();
    } catch (error) {
      // A cancelled request surfaces as a TimeoutError too; never retry it.
      if (signal?.aborted) throw error;
      const transient =
        error instanceof NetworkError ||
        error instanceof TimeoutError ||
        (error instanceof ApiError &&
          [502, 503, 504].includes(error.statusCode ?? 0));
      if (!transient || attempt >= 2) throw error;
      await sleep(1_000 * (attempt + 1), signal);
    }
  }
}

// ============================================
// Background jobs
// ============================================

// Modal workers may run for 15 minutes, plus queue/container startup time.
const SIMULATION_MAX_WAIT_MS = 18 * 60_000;

/**
 * How long a request may take: its own limit, or what is left of the whole
 * wait. The last one gets a few seconds past the deadline, so a computer that
 * slept through the wait still finds out how the job ended.
 */
function timeLeft(deadline: number, limitMs: number): number {
  return Math.min(limitMs, Math.max(5_000, deadline - Date.now()));
}

type Fields = Record<string, unknown>;

const isObject = (value: unknown): value is Fields =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const JOB_STATES = ["queued", "running", "succeeded", "failed"];
const COMPARISON_STATES = [...JOB_STATES, "partial"];

/** Whether an answer is a simulation job's status, with a result if it succeeded. */
function isSimulationJob(value: Fields): boolean {
  if (!JOB_STATES.includes(value.status as string)) return false;
  if (![value.current_year, value.total_years, value.progress].every(Number.isFinite)) return false;
  return value.status !== "succeeded" || isSimulationResult(value.result);
}

/** Whether an answer holds what the results page needs. */
export function isSimulationResult(value: unknown): value is SimulationResult {
  return isObject(value) && Number.isFinite(value.success_rate) && isObject(value.percentiles) &&
    isObject(value.percentile_paths) && Array.isArray(value.percentile_paths.p50) &&
    Array.isArray(value.year_breakdown);
}

/** Whether an answer is a comparison's status, with rows if any option succeeded. */
function isComparisonJob(value: Fields): boolean {
  if (!COMPARISON_STATES.includes(value.status as string)) return false;
  const { options, result } = value;
  if (!Array.isArray(options) || !options.every((option) =>
    isObject(option) && ["string", "number"].includes(typeof option.option) &&
    JOB_STATES.includes(option.status as string) && Number.isFinite(option.progress)
  )) return false;
  if (result != null) return isObject(result) && Array.isArray(result.results);
  return value.status !== "succeeded" && value.status !== "partial";
}

/**
 * Sends a request that a job's status answers. Any other answer that claims
 * success, such as a proxy's maintenance or sign-in page or another job, says
 * nothing about the job, so it counts as not reaching the server.
 */
async function fetchJob<TStatus>(
  path: string,
  options: ApiFetchOptions,
  isStatus: (value: Fields) => boolean,
  jobId?: string
): Promise<TStatus> {
  let answer: unknown;
  try {
    answer = await apiFetch<unknown>(path, options);
  } catch (error) {
    // A page instead of JSON.
    if (!(error instanceof ApiError) || !(error.originalError instanceof SyntaxError)) throw error;
  }
  const isThisJob = isObject(answer) && typeof answer.job_id === "string" && answer.job_id !== "" &&
    (jobId === undefined || answer.job_id === jobId);
  if (!isThisJob || !isStatus(answer as Fields)) {
    throw new NetworkError("We couldn't reach the calculation service. Please try again.");
  }
  return answer as TStatus;
}

/** Shown in place of the simulation's progress message until contact returns. */
const SIMULATION_CONTACT_LOST =
  "We've lost contact with the server. Your simulation may still be running, so we'll keep checking.";

interface PollOptions<TStatus> {
  read: (timeoutMs: number) => Promise<TStatus>;
  /** The wait between reads grows from the first to the longest. */
  firstIntervalMs: number;
  maxIntervalMs: number;
  /** When to give up. The clock started before the job was submitted. */
  deadline: number;
  tooLongMessage: string;
  lostContactMessage: string;
  signal?: AbortSignal;
}

/**
 * Reads a background job until it ends, and yields each status, or null when
 * a read fails.
 *
 * The job runs on the server whether or not this page can reach it, so a read
 * that fails, whatever the reason, changes nothing about the job, and the next
 * one is made as usual. An answer that isn't this job's status fails too. Only a 404 says that the job is gone. Throws that, or
 * an error once the wait is over.
 */
async function* pollJob<TStatus extends { status: string }>({
  read, firstIntervalMs, maxIntervalMs, deadline, tooLongMessage, lostContactMessage, signal,
}: PollOptions<TStatus>): AsyncGenerator<TStatus | null, void, unknown> {
  let intervalMs = firstIntervalMs;
  let inContact = true;

  // At least one read, even if starting the job used up the time.
  do {
    await sleep(Math.max(0, Math.min(intervalMs, deadline - Date.now())), signal);
    intervalMs = Math.min(maxIntervalMs, intervalMs * 1.25);
    let status: TStatus | null = null;
    try {
      status = await read(timeLeft(deadline, DEFAULT_TIMEOUT_MS));
    } catch (error) {
      // A cancelled request surfaces as a TimeoutError too.
      if (signal?.aborted) throw error;
      if (error instanceof ApiError && error.statusCode === 404) throw error;
    }
    inContact = status !== null;
    yield status;
    if (status && status.status !== "queued" && status.status !== "running") return;
  } while (Date.now() < deadline);
  throw inContact ? new TimeoutError(tooLongMessage) : new NetworkError(lostContactMessage);
}

async function* pollSimulationJob(
  initialStatus: SimulationJobStatus,
  deadline: number,
  token?: string,
  signal?: AbortSignal
): AsyncGenerator<SimulationEvent, void, unknown> {
  let status = initialStatus;
  yield jobStatusToProgressEvent(status);

  if (status.status === "queued" || status.status === "running") {
    const jobId = status.job_id;
    const updates = pollJob({
      read: (timeoutMs) => getSimulationJob(jobId, token, signal, timeoutMs),
      // Mild backoff keeps early progress snappy without polling a busy
      // backend every second for the whole run.
      firstIntervalMs: 1_000,
      maxIntervalMs: 3_000,
      deadline,
      tooLongMessage: "The simulation took too long. Please try again.",
      lostContactMessage: "We lost contact with the server while your simulation was running.",
      signal,
    });
    for await (const update of updates) {
      status = update ?? status;
      yield {
        ...jobStatusToProgressEvent(status),
        ...(!update && { message: SIMULATION_CONTACT_LOST }),
      };
    }
  }

  if (status.status === "succeeded" && status.result) {
    yield { type: "complete", result: status.result };
    return;
  }

  throw new SimulationError(status.error || "The simulation failed.");
}

async function* runSimulationStreamWithProgress(
  params: SimulationInput,
  token?: string,
  signal?: AbortSignal
): AsyncGenerator<SimulationEvent, void, unknown> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  let response: Response;
  try {
    response = await fetch(`${API_URL}/simulate/stream`, {
      method: "POST",
      headers,
      body: JSON.stringify(params),
      signal,
    });
  } catch (error) {
    throw createFetchError(error);
  }

  if (!response.ok) {
    throw await createResponseError(response);
  }

  const reader = response.body?.getReader();
  if (!reader) {
    throw new SimulationError("Failed to get response reader");
  }

  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      // Process complete SSE messages
      const lines = buffer.split("\n");
      buffer = lines.pop() || ""; // Keep incomplete line in buffer

      for (const line of lines) {
        if (line.startsWith("data: ")) {
          const data = line.slice(6);
          if (data.trim()) {
            try {
              const event = JSON.parse(data) as SimulationEvent;
              yield event;
            } catch (e) {
              console.error("Failed to parse SSE event:", data, e);
            }
          }
        }
      }
    }
  } catch (error) {
    throw createFetchError(error);
  }
}

export async function getMortalityRates(
  gender: "male" | "female",
  startAge: number = 65,
  endAge: number = 100,
  signal?: AbortSignal
): Promise<MortalityRates> {
  return apiFetch<MortalityRates>(
    `/mortality/${gender}?start_age=${startAge}&end_age=${endAge}`,
    { signal }
  );
}

export async function compareAnnuity(
  simulationInput: SimulationInput,
  annuityMonthlyPayment: number,
  annuityGuaranteeYears: number,
  token?: string,
  signal?: AbortSignal
): Promise<{
  simulation_result: SimulationResult;
  annuity_total_guaranteed: number;
  probability_simulation_beats_annuity: number;
  simulation_median_total_income: number;
  comparison_summary: string;
}> {
  return apiFetch("/compare-annuity", {
    method: "POST",
    body: {
      simulation_input: simulationInput,
      annuity_monthly_payment: annuityMonthlyPayment,
      annuity_guarantee_years: annuityGuaranteeYears,
    },
    token,
    signal,
    timeoutMs: LONG_TIMEOUT_MS,
  });
}

// ============================================
// Comparisons: background jobs, one simulation per option
// ============================================

export interface ComparisonOptionStatus {
  /** State code, claiming age or stock allocation. */
  option: string | number;
  status: SimulationJobStatus["status"];
  /** 0 to 1; 1 once the option has ended. */
  progress: number;
  error?: string | null;
}

export interface ComparisonJobStatus<TResult> {
  job_id: string;
  kind: "states" | "ss_timing" | "allocations";
  /** "partial": every option has ended, and some of them failed. */
  status: "queued" | "running" | "succeeded" | "partial" | "failed";
  progress: number;
  options: ComparisonOptionStatus[];
  /** Covers the options finished so far; null until one finishes. */
  result?: TResult | null;
  error?: string | null;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
}

export interface ComparisonRequestOptions<TResult> {
  signal?: AbortSignal;
  /** Called with every status, so the page can show rows as they finish. */
  onUpdate?: (status: ComparisonJobStatus<TResult>) => void;
  /** Called after each read of a running comparison: whether the server answered. */
  onContact?: (inContact: boolean) => void;
}

// An option may wait 15 minutes for a worker and run for 15 more, and the
// server takes up to 2 to notice a dead worker. It reports each of those
// itself, so this limit, counted from the press of the button, is only a
// backstop.
const COMPARISON_MAX_WAIT_MS = 35 * 60_000;

/** The error message when the wait ends without contact. The server knows nothing of it and carries on. */
export const LOST_CONTACT_MESSAGE =
  "The comparison may still be running. Check your connection, then run it again to pick it up.";

async function runComparison<TResult>(
  path: string,
  body: unknown,
  { signal, onUpdate, onContact }: ComparisonRequestOptions<TResult>
): Promise<TResult> {
  const deadline = Date.now() + COMPARISON_MAX_WAIT_MS;
  let status: ComparisonJobStatus<TResult>;
  try {
    // Unlike other POSTs this one is safe to retry: the server answers a
    // repeat with the comparison it already started.
    status = await readWithRetry(
      () =>
        fetchJob<ComparisonJobStatus<TResult>>(
          `${path}/jobs`,
          { method: "POST", body, signal, timeoutMs: timeLeft(deadline, LONG_TIMEOUT_MS) },
          isComparisonJob
        ),
      signal
    );
  } catch (error) {
    // This page can be newer than the API. The older API can only compare
    // inside one request, which takes far longer than a request may last.
    if (error instanceof ApiError && error.statusCode === 404) {
      throw new ApiError(
        "Comparisons aren't available while we update the calculation service. Please try again later.",
        404,
        error
      );
    }
    throw error;
  }
  onUpdate?.(status);

  if (status.status === "queued" || status.status === "running") {
    const jobId = status.job_id;
    const updates = pollJob({
      read: (timeoutMs) =>
        fetchJob<ComparisonJobStatus<TResult>>(
          `/comparison-jobs/${jobId}`, { signal, timeoutMs }, isComparisonJob, jobId
        ),
      firstIntervalMs: 1_500,
      maxIntervalMs: 4_000,
      deadline,
      tooLongMessage: "The comparison took too long. Please try again.",
      lostContactMessage: LOST_CONTACT_MESSAGE,
      signal,
    });
    try {
      for await (const update of updates) {
        onContact?.(update !== null);
        if (update) {
          status = update;
          onUpdate?.(status);
        }
      }
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 404) {
        throw new ApiError(
          "This comparison is no longer available. Please run it again.",
          404,
          error
        );
      }
      throw error;
    }
  }

  if (status.result) return status.result;
  throw new SimulationError(status.error || "The comparison failed. Please try again.");
}

export interface StateResult {
  state: string;
  success_rate: number;
  median_final_value: number;
  total_taxes_median: number;
  total_withdrawn_median: number;
  net_after_tax_median: number;
}

export interface StateComparisonResult {
  base_state: string;
  results: StateResult[];
  /** Empty while the base state has no result. */
  tax_savings_vs_base: Record<string, number>;
}

export async function compareStates(
  baseInput: SimulationInput,
  statesToCompare: string[],
  options: ComparisonRequestOptions<StateComparisonResult> = {}
): Promise<StateComparisonResult> {
  return runComparison(
    "/compare-states",
    {
      base_input: baseInput,
      compare_states: statesToCompare,
    },
    options
  );
}

// Social Security timing types
export interface SSTimingResult {
  claiming_age: number;
  monthly_benefit: number;
  annual_benefit: number;
  adjustment_factor: number;
  success_rate: number;
  median_final_value: number;
  total_ss_income_median: number;
  total_taxes_median: number;
  breakeven_vs_62: number | null;
}

export interface SSTimingComparisonResult {
  birth_year: number;
  full_retirement_age: number;
  pia_monthly: number;
  results: SSTimingResult[];
  highest_success_claiming_age: number;
  highest_lifetime_income_claiming_age: number;
}

export async function compareSSTimings(
  baseInput: SimulationInput,
  birthYear: number,
  piaMonthly: number,
  claimingAges?: number[],
  options: ComparisonRequestOptions<SSTimingComparisonResult> = {}
): Promise<SSTimingComparisonResult> {
  return runComparison(
    "/compare-ss-timing",
    {
      base_input: baseInput,
      birth_year: birthYear,
      pia_monthly: piaMonthly,
      ...(claimingAges && { claiming_ages: claimingAges }),
    },
    options
  );
}

// Asset allocation types
export interface AllocationResult {
  stock_allocation: number;
  bond_allocation: number;
  success_rate: number;
  median_final_value: number;
  percentile_5_final_value: number;
  percentile_95_final_value: number;
  volatility: number;
  expected_return: number;
}

export interface AllocationComparisonResult {
  results: AllocationResult[];
  highest_success_allocation: number;
  lowest_volatility_allocation: number;
  comparison_summary: string;
}

export async function compareAllocations(
  baseInput: SimulationInput,
  allocations?: number[],
  options: ComparisonRequestOptions<AllocationComparisonResult> = {}
): Promise<AllocationComparisonResult> {
  return runComparison(
    "/compare-allocations",
    {
      base_input: baseInput,
      ...(allocations && { allocations }),
    },
    options
  );
}

// === Life event tax calculator types ===

export interface PersonInput {
  age: number;
  employment_income?: number;
  self_employment_income?: number;
  social_security?: number;
  pension_income?: number;
  investment_income?: number;
  capital_gains?: number;
  is_tax_unit_head?: boolean;
  is_tax_unit_spouse?: boolean;
  is_tax_unit_dependent?: boolean;
}

export interface HouseholdInput {
  state: string;
  year?: number;
  filing_status?: "single" | "married_filing_jointly" | "married_filing_separately" | "head_of_household";
  people: PersonInput[];
}

export interface Citation {
  id: string;
  url: string;
}

/**
 * net_income = total_income - total_taxes + total_benefits.
 * Taxes are before refundable credits; refundable credits are counted once,
 * inside benefits.
 */
export interface HouseholdResult {
  /** After non-refundable credits, before refundable credits. */
  federal_income_tax: number;
  /** Before refundable credits. */
  state_income_tax: number;
  /** Employee payroll taxes plus self-employment tax. */
  payroll_tax: number;
  /** State use tax, local income and occupational taxes, and any reform flat tax. Absent from older API versions. */
  other_taxes?: number;
  total_taxes: number;
  /** Benefits and refundable credits, keyed by PolicyEngine-US variable. */
  benefits: Record<string, number>;
  total_benefits: number;
  /** Refundable credits included in total_benefits. */
  refundable_tax_credits?: number;
  /** Non-refundable credits already subtracted in federal_income_tax. */
  non_refundable_tax_credits?: number;
  /**
   * Non-refundable credits by PolicyEngine-US variable; the negative
   * unavailable_non_refundable_credits entry is the part that exceeds the
   * tax the credits can offset. Sums to non_refundable_tax_credits.
   */
  non_refundable_credit_breakdown?: Record<string, number>;
  total_income: number;
  net_income: number;
  tax_breakdown: Record<string, number>;
  marginal_tax_rate: number;
  effective_tax_rate: number;
  citations: Citation[];
  output_citations: Record<string, Citation[]>;
}

export interface LifeEventComparison {
  event_name: string;
  before_result: HouseholdResult;
  after_result: HouseholdResult;
  tax_change: number;
  benefit_change: number;
  net_income_change: number;
}

export async function calculateHousehold(
  household: HouseholdInput,
  signal?: AbortSignal
): Promise<HouseholdResult> {
  return apiFetch<HouseholdResult>("/calculate-household", {
    method: "POST",
    body: household,
    signal,
  });
}

export async function compareLifeEvent(
  before: HouseholdInput,
  after: HouseholdInput,
  eventName: string = "Life event",
  signal?: AbortSignal
): Promise<LifeEventComparison> {
  return apiFetch<LifeEventComparison>("/compare-life-event", {
    method: "POST",
    body: {
      before,
      after,
      event_name: eventName,
    },
    signal,
    timeoutMs: LONG_TIMEOUT_MS,
  });
}
