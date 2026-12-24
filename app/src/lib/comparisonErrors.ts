import { ApiError, ValidationError } from "./api";

/** The form's own words for the Social Security comparison's inputs. */
export const SS_TIMING_LABELS = {
  birth_year: "Your birth year",
  pia_monthly: "Estimated benefit at FRA (PIA)",
} as const;

/** What to tell the visitor. A refused input is named as the form names it. */
export function comparisonErrorMessage(error: unknown): string {
  if (!(error instanceof Error)) return "The comparison failed. Please try again.";
  if (!(error instanceof ValidationError) || !error.field) return error.message;

  const name = error.field.split(".").at(-1)!;
  const words = name.replace(/_/g, " ");
  const label = name in SS_TIMING_LABELS
    ? SS_TIMING_LABELS[name as keyof typeof SS_TIMING_LABELS]
    : words.charAt(0).toUpperCase() + words.slice(1);
  const message = error.message
    .replace(/^Value error, /, "")
    .replace("greater than or equal to", "at least")
    .replace("less than or equal to", "at most");
  return message.startsWith("Input should ")
    ? `${label} should ${message.slice("Input should ".length)}.`
    : `${label}: ${message}`;
}

/**
 * Whether sending the same request again can help. It can't when the server
 * refused what was asked. It can after a limit, a fault or a lost connection,
 * and once an API that is being updated knows the address.
 */
export function canTryAgain(error: unknown): boolean {
  const code = error instanceof ApiError ? error.statusCode : undefined;
  return code === undefined || code >= 500 || [404, 408, 429].includes(code);
}
