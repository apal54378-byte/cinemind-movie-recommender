"""Source and asset contract checks for the CineMind AI robot mascot integration."""

from pathlib import Path
import unittest

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]


class MascotFrontendContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        cls.mascot_css = (ROOT / "frontend" / "css" / "mascot.css").read_text(encoding="utf-8")
        cls.responsive_css = (ROOT / "frontend" / "css" / "responsive.css").read_text(encoding="utf-8")
        cls.style_css = (ROOT / "frontend" / "css" / "style.css").read_text(encoding="utf-8")
        cls.config_js = (ROOT / "frontend" / "js" / "mascot" / "mascot-config.js").read_text(encoding="utf-8")
        cls.controller_js = (ROOT / "frontend" / "js" / "mascot" / "mascot-controller.js").read_text(encoding="utf-8")
        cls.app_js = (ROOT / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
        cls.asset_path = ROOT / "frontend" / "assets" / "mascot" / "cinemind-bot.png"

    def test_mascot_image_asset_is_transparent_and_preserved(self):
        self.assertTrue(self.asset_path.is_file())
        with Image.open(self.asset_path) as im:
            self.assertEqual(im.mode, "RGBA")
            self.assertEqual(im.size, (512, 788))
            alpha_min, alpha_max = im.getchannel("A").getextrema()
            self.assertEqual(alpha_min, 0)
            self.assertEqual(alpha_max, 255)

    def test_launcher_and_chat_header_use_mascot_and_accessibility_labels(self):
        self.assertIn('href="assets/mascot/cinemind-bot.png"', self.html)
        self.assertIn('src="assets/mascot/cinemind-bot.png"', self.html)
        self.assertIn('aria-label="Open CineMind AI Assistant"', self.html)
        self.assertIn('alt="CineMind AI Robot Mascot"', self.html)
        self.assertIn('AI Assistant', self.html)
        self.assertIn('id="chatMascotAvatar"', self.html)
        self.assertIn('id="chatStatusText"', self.html)
        self.assertNotIn("cinemind-bot-transparent.png", self.html)
        self.assertNotIn("launcher-icon-open", self.html)

    def test_state_machine_covers_all_required_states(self):
        for state in ("idle", "welcome", "hover", "opening", "open", "thinking", "happy", "error", "closing"):
            self.assertIn(f"'{state}'", self.config_js)
        self.assertIn("visibilitychange", self.controller_js)
        self.assertIn("prefers-reduced-motion", self.controller_js)
        self.assertIn("chat-send", self.app_js)
        self.assertIn("chat-reply", self.app_js)
        self.assertIn("chat-error", self.app_js)

    def test_styles_preserve_aspect_ratio_responsiveness_and_reduced_motion(self):
        self.assertIn("object-fit: contain;", self.mascot_css)
        self.assertIn("aspect-ratio: 512 / 788;", self.mascot_css)
        self.assertIn("@media (prefers-reduced-motion: reduce)", self.mascot_css)
        self.assertIn("env(safe-area-inset-bottom", self.responsive_css)
        self.assertIn("height: 100dvh;", self.style_css)


if __name__ == "__main__":
    unittest.main()
