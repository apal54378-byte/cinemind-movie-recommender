"""Source-level checks for the dependency-free profile dashboard integration."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ProfileFrontendContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_js = (ROOT / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
        cls.auth_js = (ROOT / "frontend" / "js" / "auth.js").read_text(encoding="utf-8")
        cls.api_js = (ROOT / "frontend" / "js" / "api.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "frontend" / "css" / "style.css").read_text(encoding="utf-8")

    def test_dashboard_loads_live_profile_and_handles_loading_and_errors(self):
        self.assertIn("const profile = await API.profile()", self.app_js)
        self.assertIn("Loading your profile", self.app_js)
        self.assertIn("Profile could not be loaded", self.app_js)

    def test_dashboard_renders_real_taste_profile_fields_safely(self):
        for field in (
            "taste.genres", "taste.most_liked_movies", "taste.disliked_movies",
            "taste.avoided_genres", "taste.watchlist_genres", "taste.summary",
        ):
            self.assertIn(field, self.app_js)
        self.assertIn("Utils.esc(movie.title", self.app_js)
        self.assertIn("profile-genre-distribution", self.styles)
        self.assertIn("profile-signal-chip", self.styles)

    def test_signed_in_movie_recommendation_requests_personalized_api_path(self):
        self.assertIn("API.recommend(title, 8, !!Auth.user)", self.app_js)
        self.assertIn("personalized: !!personalized", self.api_js)

    def test_app_is_exposed_for_auth_gateway_bootstrap(self):
        self.assertIn("const App = window.App = {", self.app_js)
        self.assertIn("if (window.App)", self.auth_js)

    def test_for_you_row_excludes_existing_ratings_and_saved_titles(self):
        self.assertIn("...(prefs.disliked_movies || [])", self.app_js)
        self.assertIn("...(saved.results || [])", self.app_js)
        self.assertIn("excludedTitles.has", self.app_js)


if __name__ == "__main__":
    unittest.main()
