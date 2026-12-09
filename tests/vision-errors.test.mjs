import assert from "node:assert/strict";
import test from "node:test";
import { visionFailure } from "../cloudflare/vision-errors.mjs";

test("classifies documented provider codes without exposing messages", () => {
  assert.equal(visionFailure({ code: 5016 }), "model_terms");
  assert.equal(visionFailure({ errors: [{ code: "3036" }] }), "account_limit");
  assert.equal(visionFailure(new Error("InferenceUpstreamError: 3040: confidential response")), "capacity");
  assert.equal(visionFailure({ code: "constructor", message: "confidential response" }), "provider_error");
});
