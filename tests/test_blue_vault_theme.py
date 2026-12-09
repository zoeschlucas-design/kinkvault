"""Guardrails for the Blue Vault theme (visual-only release)."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend/src"
COPPER = ["#f3b09a", "#ffbea7", "#141112", "#211a1b", "#423232", "#c9b8b2", "#b42449", "#ffc7b4", "#6b473e", "#58372e", "editorial-leather.webp"]


class BlueVaultThemeTest(unittest.TestCase):
    def test_copper_theme_removed(self):
        css = (SRC / "components/community.css").read_text().lower()
        for colour in COPPER:
            self.assertNotIn(colour, css)

    def test_tokens_present(self):
        css = (SRC / "index.css").read_text()
        for token in ("--kv-bg: #0A1020", "--kv-primary: #0066FF", "--kv-text: #EEF3FC", "--kv-link: #6AA8FF"):
            self.assertIn(token, css)

    def test_cards_do_not_blur(self):
        css = (SRC / "components/community.css").read_text()
        block = css[css.index(".kv-glass-card, .kv-post-card"):]
        block = block[:block.index("}")]
        self.assertNotIn("backdrop-filter", block)

    def test_approved_spinner_unchanged(self):
        feed = (SRC / "pages/Feed.jsx").read_text()
        self.assertIn('<Loader2 className="animate-spin text-[#0066FF]" size={compact ? 22 : 30} aria-hidden="true" />', feed)
        self.assertNotRegex((SRC / "components/community.css").read_text(), re.compile("skeleton", re.I))

    def test_privacy_controls_keep_their_endpoints(self):
        activity = (SRC / "components/ActivityStatus.jsx").read_text()
        self.assertIn('api.put("/me/activity-status", { value: !on })', activity)
        self.assertIn('role="switch"', activity)
        push = (SRC / "components/PushControls.jsx").read_text()
        self.assertIn("enablePush()", push)
        self.assertIn("disablePush()", push)

    def test_age_gate_behaviour_unchanged(self):
        gate = (SRC / "components/AgeGate.jsx").read_text()
        self.assertIn('localStorage.getItem("kv_age_ok")', gate)
        self.assertIn('localStorage.setItem("kv_age_ok", "1")', gate)

    def test_build_ships_theme_files(self):
        build = (ROOT / "cloudflare_build.py").read_text()
        for path in ("frontend/src/index.css", "frontend/src/components/AgeGate.jsx", "frontend/src/pages/Members.jsx",
                     "frontend/src/components/VerifiedSpotlight.jsx", "frontend/src/components/ActivityStatus.jsx",
                     "frontend/src/components/PushControls.jsx"):
            self.assertIn(f'"{path}"', build)
        self.assertIn("blue_vault_shell(OUT)", build)


if __name__ == "__main__":
    unittest.main()
