import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from cloudflare import security_patch  # noqa: E402

SRC = '''    if m.get("is_private"):
        is_owner = cu and str(cu["_id"]) == m.get("author_id")
...
    if not src:
        raise HTTPException(status_code=404, detail="Not found")
    from collections import Counter
'''


class SecurityPatchTests(unittest.TestCase):
    def test_patch(self):
        out = security_patch.patch_server(SRC)
        self.assertIn('m.get("is_private") or m.get("hidden")', out)
        self.assertIn('src.get("is_private") or src.get("hidden")', out)

    def test_missing_anchor_fails_build(self):
        with self.assertRaises(RuntimeError):
            security_patch.patch_server("nothing")


if __name__ == "__main__":
    unittest.main()
