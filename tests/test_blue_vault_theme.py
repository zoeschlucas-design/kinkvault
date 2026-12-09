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


# Blue Vault phase 2: leftover cyan on older pages.
CYAN = re.compile(r"#00e5ff|#00c9e0|#7fe9ff|rgba\(\s*0,\s*229,\s*255|%2300e5ff|%2300c9e0", re.I)
# Justified exceptions: user-selectable glow / announcement colour presets and their
# defaults (the admin-chosen site glow), and the holiday confetti palettes.
CYAN_ALLOWED = {
    "lib/holidays.js": 2,            # New Year confetti palette + hexToRgb fallback (site glow)
    "components/SiteTheme.jsx": 1,   # site glow default
    "components/ThemeEditor.jsx": 2, # glow preset swatch + glow default
    "pages/Admin.jsx": 1,            # announcement colour preset
    "index.css": 2,                  # New Year / July 4 confetti SVG
}


class BlueVaultPhase2Test(unittest.TestCase):
    def test_no_cyan_left_in_frontend_source(self):
        found = {}
        for path in sorted(SRC.rglob("*")):
            if path.suffix not in (".js", ".jsx", ".ts", ".tsx", ".css", ".html"):
                continue
            hits = len(CYAN.findall(path.read_text(encoding="utf-8")))
            if hits:
                found[str(path.relative_to(SRC))] = hits
        self.assertEqual(found, CYAN_ALLOWED)

    def test_spinners_use_approved_blue(self):
        for rel in ("pages/Auth.jsx", "components/ConnectionGuard.jsx", "pages/Concepts.jsx",
                    "pages/Stories.jsx", "pages/Saved.jsx"):
            text = (SRC / rel).read_text(encoding="utf-8")
            for line in text.splitlines():
                if "Loader2" in line and "animate-spin" in line and "text-[" in line:
                    self.assertIn("#0066FF", line, rel)

    def test_cyan_buttons_became_primary_with_white_text(self):
        upload = (SRC / "pages/Upload.jsx").read_text(encoding="utf-8")
        self.assertIn('data-testid="upload-submit"', upload)
        button = upload[upload.index('data-testid="upload-submit"'):]
        button = button[:button.index(">")]
        self.assertIn("bg-[#0066FF]", button)
        self.assertIn("text-white", button)


class BottomNavClearanceTest(unittest.TestCase):
    def test_bottom_nav_space_variable_and_pointer_events(self):
        css = (SRC / "components/community.css").read_text(encoding="utf-8")
        self.assertIn("--kv-bottom-nav-space: calc(var(--kv-bottom-nav-height) + var(--kv-bottom-nav-gap) + env(safe-area-inset-bottom, 0px))", css)
        self.assertIn("main#main-content.safe-main-pb { padding-bottom: calc(var(--kv-bottom-nav-space) + 16px); }", css)
        self.assertIn('[data-testid="backfill-progress-panel"]', css)
        self.assertIn(".kv-mobile-nav { pointer-events: none; }", css)
        self.assertIn(".kv-mobile-nav > * { pointer-events: auto; }", css)
        layout = (SRC / "components/Layout.jsx").read_text(encoding="utf-8")
        self.assertIn('id="main-content"', layout)
        self.assertIn("safe-main-pb", layout)


class BottomNavStripTest(unittest.TestCase):
    def test_opaque_strip_is_rendered_under_the_pill(self):
        layout = (SRC / "components/Layout.jsx").read_text(encoding="utf-8")
        strip = layout.index('data-testid="bottom-nav-strip"')
        self.assertLess(strip, layout.index("<MobileBottomNav unread={unread} />"))
        self.assertIn('aria-hidden="true"', layout[strip - 80:strip + 80])

    def test_strip_css_is_opaque_full_width_and_sized_to_nav_space(self):
        css = (SRC / "components/community.css").read_text(encoding="utf-8")
        block = css[css.index(".kv-bottom-nav-strip {", css.index(".kv-bottom-nav-strip {") + 1):]
        block = block[:block.index("}")]
        for rule in ("position: fixed", "left: 0; right: 0; bottom: 0", "height: var(--kv-bottom-nav-space)",
                     "background: var(--kv-bg)", "opacity: 1", "z-index: 49"):
            self.assertIn(rule, block)
        self.assertIn("--kv-bottom-nav-height: 66px;", css)
        self.assertNotIn(".fyp-scroll, .fyp-pane { height:", css)
        fyp = (SRC / "components/FeedFYP.jsx").read_text(encoding="utf-8")
        self.assertIn("useFitHeight({ lockScroll: false })", fyp)
        self.assertIn(".kv-story-actions { bottom: calc(var(--kv-bottom-nav-space) + 8px) !important; }", css)

    def test_panes_are_sized_from_their_own_top_to_the_strip(self):
        hook = (SRC / "lib/useFitHeight.js").read_text(encoding="utf-8")
        self.assertIn("strip.getBoundingClientRect().top", hook)
        self.assertIn("el.getBoundingClientRect().top", hook)
        self.assertIn("ResizeObserver", hook)
        self.assertIn("MutationObserver", hook)
        self.assertIn('visualViewport', hook)


if __name__ == "__main__":
    unittest.main()
