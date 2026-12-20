import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import waybar_ai_meters as m

NOW = 1_800_000_000
CFG = m.DEFAULTS


class Format(unittest.TestCase):
    def test_compact(self):
        self.assertEqual(m.compact(NOW + 6.4 * 86400, NOW), "6.4d")
        self.assertEqual(m.compact(NOW + 3 * 3600 + 5, NOW), "3h")
        self.assertEqual(m.compact(NOW + 45 * 60, NOW), "45m")
        self.assertEqual(m.compact(None, NOW), "–")

    def test_expired_window_starts_again(self):
        self.assertEqual(m.window("5-hour", 80, NOW - 1, NOW), {"name": "5-hour", "used": 0, "resets": None})

    def test_levels(self):
        out = m.render("X", "X", [("", "", [m.window("a", 91, NOW + 60, NOW)])], CFG, NOW)
        self.assertEqual(out["class"], "critical")
        self.assertIn(CFG["colors"]["critical"], out["text"])

    def test_tooltip_is_escaped(self):
        out = m.render("X", "X", [("", "A & <B>", [m.window("a", 1, NOW + 60, NOW)])], CFG, NOW)
        self.assertIn("A &amp; &lt;B&gt;", out["tooltip"])

    def test_config_merge_keeps_defaults(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml") as f:
            f.write('warning = 50\n[colors]\nok = "#00ff00"\n')
            f.flush()
            cfg = m.load_config(f.name)
        self.assertEqual((cfg["warning"], cfg["critical"]), (50, 90))
        self.assertEqual((cfg["colors"]["ok"], cfg["colors"]["dim"]), ("#00ff00", "#aaaaaa"))


class Providers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patch = mock.patch.object(m, "CACHE_DIR", Path(self.tmp.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_claude_idle_without_data(self):
        self.assertEqual(m.claude(CFG, NOW)["class"], "idle")

    def test_claude(self):
        (m.CACHE_DIR / "claude.json").write_text(json.dumps({
            "five_hour": {"used_percentage": 43, "resets_at": NOW + 3 * 3600},
            "seven_day": {"used_percentage": 86, "resets_at": NOW + 18 * 3600},
            "updated": NOW - 60}))
        out = m.claude(CFG, NOW)
        self.assertEqual(out["class"], "warning")
        self.assertIn("43%", out["text"])
        self.assertIn("Weekly: 86% used", out["tooltip"])

    def test_claude_weekly_only(self):
        (m.CACHE_DIR / "claude.json").write_text(json.dumps({
            "seven_day": {"used_percentage": 5, "resets_at": NOW + 60}, "updated": NOW}))
        out = m.claude(CFG, NOW)
        self.assertIn("Weekly: 5% used", out["tooltip"])
        self.assertNotIn("5-hour", out["tooltip"])

    def test_missing_usage_is_not_zero(self):
        self.assertIsNone(m.window("5-hour", None, NOW + 60, NOW))
        with mock.patch.object(m, "codex_server", return_value={"windows": [{"minutes": 300, "used": None}]}):
            self.assertEqual(m.codex(CFG, NOW)["class"], "idle")

    def test_bad_config_shows_error(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml") as f:
            f.write('warning = "70"\n')
            f.flush()
            (m.CACHE_DIR / "claude.json").write_text(json.dumps({
                "five_hour": {"used_percentage": 1, "resets_at": NOW + 60}, "updated": NOW}))
            with mock.patch("sys.stdout") as out:
                m.main(["--config", f.name, "claude"])
        self.assertEqual(json.loads(out.write.call_args_list[0].args[0])["class"], "error")

    def test_claude_stale(self):
        (m.CACHE_DIR / "claude.json").write_text(json.dumps({
            "five_hour": {"used_percentage": 1, "resets_at": NOW + 60}, "updated": NOW - 3600}))
        self.assertEqual(m.claude(CFG, NOW)["class"], "stale")

    def test_codex_from_session_log(self):
        log = Path(self.tmp.name) / "codex" / "sessions" / "2026" / "a.jsonl"
        log.parent.mkdir(parents=True)
        limits = {"plan_type": "plus",
                  "primary": {"used_percent": 13, "window_minutes": 300, "resets_at": NOW + 3 * 3600},
                  "secondary": {"used_percent": 3, "window_minutes": 10080, "resets_at": NOW + 6 * 86400}}
        log.write_text(json.dumps({"payload": {"rate_limits": limits}}) + "\n")
        with mock.patch.object(m, "CODEX_HOME", log.parents[2]), \
                mock.patch.object(m, "codex_server", side_effect=OSError):
            out = m.codex(CFG, NOW)
        self.assertIn("5-hour: 13% used", out["tooltip"])
        self.assertIn("Weekly: 3% used", out["tooltip"])
        self.assertIn("Plan: plus", out["tooltip"])

    def test_gemini_groups(self):
        groups = [{"name": "Gemini Models", "buckets": [
                      {"window": "weekly", "remaining_fraction": 0.98, "reset_time": "2027-02-01T00:00:00Z"},
                      {"window": "5h", "remaining_fraction": 1.0, "reset_time": None}]},
                  {"name": "Other", "buckets": [{"window": "5h", "remaining_fraction": 0.1}]}]
        with mock.patch.object(m, "gemini_fetch", return_value=groups):
            out = m.gemini(CFG, NOW)
        self.assertEqual(out["class"], "ok")
        self.assertIn("Gemini Models\n5-hour: 0% used", out["tooltip"])
        self.assertIn("Weekly: 2% used", out["tooltip"])
        self.assertNotIn("Other", out["tooltip"])

    def test_gemini_skips_null_fraction(self):
        groups = [{"name": "Gemini <Pro>", "buckets": [{"window": "5h", "remaining_fraction": None}]}]
        with mock.patch.object(m, "gemini_fetch", return_value=groups):
            self.assertEqual(m.gemini(CFG, NOW)["class"], "idle")


if __name__ == "__main__":
    unittest.main()
