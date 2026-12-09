import base64
import io
import unittest

from PIL import Image

from cloudflare.mongo_runtime import EXPLICIT_VISION


class VisionFailure(RuntimeError):
    def __init__(self, category):
        self.category = category
        super().__init__(category)


def load(call, legacy):
    namespace = {"_call": call, "generate_vision": legacy, "io": io, "base64": base64,
                 "VisionFailure": VisionFailure}
    exec(EXPLICIT_VISION, namespace)
    return namespace["generate_vision_explicit"]


GOOD = '{"caption": "A man is spanked over a knee.", "tags": ["spanking"]}'
IMAGE = Image.new("RGB", (40, 40), "red")


class ExplicitVisionTests(unittest.TestCase):
    def test_uses_the_new_model_kind_and_reads_chat_replies(self):
        calls = []

        def call(kind, payload):
            calls.append(kind)
            return {"choices": [{"message": {"content": "```json\n" + GOOD + "\n```"}}]}

        reply = load(call, lambda *a: self.fail("fallback used"))("sys", "prompt", [IMAGE])
        self.assertIn("spanking", reply)
        self.assertEqual(calls, ["vision2"])

    def test_refusal_falls_back_to_the_licensed_model(self):
        refusal = lambda kind, payload: {"choices": [{"message": {"content": "I can't help with that."}}]}
        legacy = lambda system, prompt, images, json_mode: GOOD
        self.assertEqual(load(refusal, legacy)("sys", "prompt", [IMAGE]), GOOD)

    def test_provider_failure_falls_back(self):
        def broken(kind, payload):
            raise VisionFailure("capacity")

        legacy = lambda system, prompt, images, json_mode: GOOD
        self.assertEqual(load(broken, legacy)("sys", "prompt", [IMAGE]), GOOD)

    def test_admin_probe_reports_the_new_model_failure_without_fallback(self):
        def broken(kind, payload):
            raise VisionFailure("model_unavailable")

        legacy = lambda *a: self.fail("fallback must not hide a probe failure")
        with self.assertRaises(VisionFailure) as raised:
            load(broken, legacy)("sys", "prompt", [IMAGE], False)
        self.assertEqual(raised.exception.category, "model_unavailable")


if __name__ == "__main__":
    unittest.main()
