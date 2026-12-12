const errors = {
  unreadable: "The server couldn’t extract a frame for AI. The original may still play normally.",
  no_metadata: "The AI model returned no usable metadata.",
  failed: "Couldn’t complete AI analysis.",
  inference_failed: "Couldn’t complete AI analysis.",
  not_configured: "The Workers AI connection is missing.",
  bridge_auth: "KinkVault couldn’t authenticate to its AI service.",
  model_terms: "Cloudflare says this account hasn’t accepted the vision model terms.",
  model_unavailable: "Cloudflare says this vision model is unavailable for the account.",
  account_limit: "Cloudflare says the account reached a usage or plan limit.",
  capacity: "Cloudflare’s vision model is temporarily at capacity.",
  invalid_input: "Cloudflare rejected the image or request format.",
  timeout: "The vision request timed out.",
  provider_error: "The Workers AI service returned an error without a recognized code.",
};

export function visionErrorMessage(status) {
  return Object.hasOwn(errors, status) ? errors[status] : null;
}
