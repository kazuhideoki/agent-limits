import contextlib
import io
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
import time
import unittest
from unittest.mock import patch

import agent_limits as limits


class ProviderTests(unittest.TestCase):
  def test_claude_roundtrip_keeps_only_quota_and_hides_expired(self):
    with TemporaryDirectory() as directory:
      path = Path(directory) / "claude.json"
      payload = {"private": "transcript", "rate_limits": {
        "five_hour": {"used_percentage": 0, "resets_at": time.time() + 500},
        "seven_day": {"used_percentage": 90, "resets_at": time.time() - 1}}}
      limits.capture_claude(payload, path)
      limits.capture_claude({}, path)
      self.assertNotIn("private", path.read_text())
      self.assertEqual(path.stat().st_mode & 0o777, 0o600)
      with patch.object(limits, "cache_path", return_value=path), contextlib.redirect_stdout(io.StringIO()) as out:
        self.assertEqual(limits.main(["claude"]), 0)
      self.assertIn("100%", out.getvalue())
      self.assertNotIn("週間利用上限", out.getvalue())

  def test_agy_and_gemini_alias_read_usage(self):
    output = ("Claude and GPT models\tFive Hour Limit Remaining\tdisabled\t\n"
              "Gemini Models\tFive Hour Limit Remaining\tdisabled\t\n"
              "Claude and GPT models\tWeekly Limit Remaining\t0%\t2026-11-30T04:45:19Z\n"
              "Gemini Models\tWeekly Limit Remaining\t31%\t2026-11-30T04:45:19Z\n")
    for name in ("agy", "gemini"):
      with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, output)) as run, \
          contextlib.redirect_stdout(io.StringIO()) as out:
        self.assertEqual(limits.main([name]), 0)
        self.assertEqual(run.call_args.args[0][-2:], ["-p", "/usage"])
        self.assertEqual(run.call_args.kwargs["cwd"], gettempdir())
        self.assertIn("Claude and GPT models · Weekly Limit Remaining", out.getvalue())
        self.assertIn("0%", out.getvalue())
        self.assertRegex(out.getvalue(), "Claude and GPT models · Five Hour Limit Remaining[^\n]*週間枠が上限到達")
        self.assertRegex(out.getvalue(), "Gemini Models · Five Hour Limit Remaining[^\n]*無効")

  def test_gemini_app_cache_drives_cli_and_dashboard(self):
    now = 1796968800
    windows = {
      "five_hour": {"used_percentage": 12, "resets_at": now + 3600},
      "seven_day": {"used_percentage": 100, "resets_at": now + 86400},
    }
    with TemporaryDirectory() as directory, patch.dict(limits.os.environ, {"XDG_CACHE_HOME": directory}), \
        patch.object(limits.time, "time", return_value=now), contextlib.redirect_stdout(io.StringIO()) as out:
      self.assertEqual(limits.main(["gemini-app"]), 0)
      self.assertIn(limits.GEMINI_WAITING, out.getvalue())
      limits.capture_gemini_app(windows)
      with self.assertRaises(ValueError):
        limits.capture_gemini_app({**windows, "seven_day": {"used_percentage": True, "resets_at": None}})
      self.assertEqual(limits.cache_path("gemini-app").stat().st_mode & 0o777, 0o600)
      self.assertEqual(limits.main(["gemini-app"]), 0)
      self.assertIn("88%", out.getvalue())
      self.assertIn("上限到達", out.getvalue())
      target = Path(directory) / "gemini.html"
      self.assertEqual(limits.main(["gemini-app", "--html", str(target)]), 0)
      html = target.read_text()
      self.assertIn('data-part="gemini-app"', html)
      self.assertIn("88<span>%", html)
      self.assertIn("JST 取得", html)
      with patch.object(limits.time, "time", return_value=now + 3700):
        status, (short, week) = limits.read_gemini_app()
      self.assertIn("更新待ち", status)
      self.assertEqual(short["disabled_label"], "リセット後の更新待ち")
      self.assertTrue(week["quota_exhausted"])

  def test_overview_continues_after_provider_error(self):
    with patch.object(limits.ui, "show_codex", side_effect=SystemExit("offline")), \
        patch.object(limits, "show_claude", return_value=0) as claude, \
        patch.object(limits, "show_agy", return_value=0) as gemini, \
        contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
      self.assertEqual(limits.main([]), 1)
      claude.assert_called_once()
      gemini.assert_called_once()
