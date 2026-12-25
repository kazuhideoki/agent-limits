import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory, gettempdir
import time
import unittest
from unittest.mock import patch

import agent_limits as limits

NODE = shutil.which("node", path=os.environ.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin")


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

  @unittest.skipIf(NODE is None, "node is required")
  def test_gemini_background(self):
    subprocess.run([NODE, Path(__file__).with_name("gemini-extension") / "background.test.js"],
                   check=True, timeout=10)

  def test_gemini_failure_and_retry_keep_observation_time(self):
    import limits_snapshot
    now = 1796968800
    windows = {
      "five_hour": {"used_percentage": 10, "resets_at": now + 300},
      "seven_day": {"used_percentage": 20, "resets_at": now + 86400},
    }
    with TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CACHE_HOME": directory}), \
        patch.object(limits.time, "time", return_value=now) as clock:
      limits.capture_gemini_app({"error": "read_failed"})
      self.assertEqual(limits.read_gemini_app(), ("読み取り失敗", []))
      self.assertEqual(limits_snapshot.read("gemini-app")[0]["status"], "読み取り失敗")
      target = Path(directory) / "gemini.html"
      limits.main(["gemini-app", "--html", str(target)])
      self.assertIn("読み取り失敗", target.read_text())
      clock.return_value += 700
      limits.capture_gemini_app({"observed": now + 1, "windows": windows})
      self.assertIn("更新待ち", limits.read_gemini_app()[0])
      limits.capture_gemini_app({"error": "read_failed"})
      limits.capture_gemini_app({"observed": now + 1, "windows": windows})
      row = limits_snapshot.read("gemini-app")[0]
      self.assertEqual(row["status"], "読み取り失敗")
      self.assertIn("リセット", row["short"]["note"])
      self.assertEqual(row["week"]["remaining"], 80)
      clock.return_value += 1
      limits.capture_gemini_app(windows)
      limits.capture_gemini_app({"observed": now, "windows": windows})
      data = json.loads(limits.cache_path("gemini-app").read_text())
      self.assertEqual(data, {"observed": now + 701, "windows": windows})
      with self.assertRaises(ValueError):
        limits.capture_gemini_app({"observed": now + 999, "windows": windows})

  @unittest.skipIf(NODE is None, "node is required")
  def test_gemini_extension_parses_legacy_and_updated_usage_dom(self):
    usage_js = Path(__file__).with_name("gemini-extension") / "usage.js"
    script = """
      const {readUsage, readWindows} = require(process.argv[1]);
      const now = new Date("2026-12-24T16:55:26+09:00");
      function el(children, text) {
        return {
          children,
          innerText: text ?? children.map(c => c.innerText).filter(Boolean).join("\\n"),
        };
      }
      const legacy = readWindows([
        "現在の使用量\\n12% 使用中\\n18:23 にリセット",
        "週間の上限\\n34% 使用中\\n12月28日 17:23 にリセット",
      ], now);
      const cardRows = readUsage({
        querySelectorAll: () => [],
        body: el([
          el([], "更新: たった今"),
          el([
            el([el([], "現在の使用量"), el([], "0% を使用済み"), el([], "18:23にリセット")]),
            el([], ""),
            el([el([], "1 週間の上限"), el([], "0% を使用済み"), el([], "12月28日の17:23にリセットされます")]),
          ]),
        ]),
      }, now);
      const flatCard = readUsage({
        querySelectorAll: () => [],
        body: el([
          el([], "更新: たった今"),
          el([
            el([], "現在の使用量\\n0% を使用済み"),
            el([], ""),
            el([], "午前0:10にリセット"),
            el([], ""),
            el([], "1 週間の上限\\n25.5% を使用済み"),
            el([], "12月28日の17:23にリセットされます"),
          ]),
        ]),
      }, new Date("2026-12-24T22:00:00+09:00"));
      console.log(JSON.stringify({legacy, cardRows, flatCard}));
    """
    result = subprocess.run(
      [NODE, "-e", script, str(usage_js)],
      env={**os.environ, "TZ": "Asia/Tokyo"},
      capture_output=True, text=True, check=True,
    )
    parsed = json.loads(result.stdout)
    self.assertEqual(parsed["legacy"]["five_hour"]["used_percentage"], 12)
    self.assertEqual(parsed["legacy"]["seven_day"]["used_percentage"], 34)
    self.assertEqual(parsed["cardRows"], {
      "five_hour": {"used_percentage": 0, "resets_at": 1798104180},
      "seven_day": {"used_percentage": 0, "resets_at": 1798446180},
    })
    self.assertEqual(parsed["flatCard"], {
      "five_hour": {"used_percentage": 0, "resets_at": 1798125000},
      "seven_day": {"used_percentage": 25.5, "resets_at": 1798446180},
    })
    with TemporaryDirectory() as directory, patch.dict(limits.os.environ, {"XDG_CACHE_HOME": directory}):
      limits.capture_gemini_app(parsed["cardRows"])
      limits.capture_gemini_app(parsed["flatCard"])

  def test_overview_continues_after_provider_error(self):
    with patch.object(limits.ui, "show_codex", side_effect=SystemExit("offline")), \
        patch.object(limits, "show_claude", return_value=0) as claude, \
        patch.object(limits, "show_agy", return_value=0) as gemini, \
        contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
      self.assertEqual(limits.main([]), 1)
      claude.assert_called_once()
      gemini.assert_called_once()
