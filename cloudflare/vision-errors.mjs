// Workers AI's documented codes. Return a fixed category, never model output,
// provider error text, credentials, image bytes, or request data.
const codes = {
  3003: "invalid_input",
  3006: "invalid_input",
  3007: "timeout",
  3008: "timeout",
  3023: "model_unavailable",
  3036: "account_limit",
  3040: "capacity",
  3041: "model_unavailable",
  3042: "model_unavailable",
  5004: "invalid_input",
  5007: "model_unavailable",
  5016: "model_terms",
  5018: "model_unavailable",
  5019: "model_unavailable",
  5028: "model_unavailable",
  5035: "account_limit",
};

export function visionFailure(error) {
  for (const code of [error?.code, error?.internalCode, error?.errors?.[0]?.code]) {
    if (/^\d{4}$/.test(String(code)) && Object.hasOwn(codes, code)) return codes[code];
  }
  // The binding can wrap the internal code in an InferenceUpstreamError message.
  // Only recognized numeric prefixes are interpreted. The text never leaves here.
  const code = typeof error?.message === "string"
    ? /^(?:InferenceUpstreamError:\s*)?(\d{4})\b/.exec(error.message)?.[1]
    : undefined;
  return code && Object.hasOwn(codes, code) ? codes[code] : "provider_error";
}
