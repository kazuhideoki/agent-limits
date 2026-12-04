from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import agent_limits
import limits_dashboard as dashboard


class DashboardTests(unittest.TestCase):
  def test_quota_color_compares_the_displayed_percentages(self):
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    for remaining, reset_minutes, color in (
        (98, 295, ""),  # 98.33% rounds to the displayed 98%.
        (81, 240, ""),
        (79, 240, " low"),
        (40.1, 240, " low"),
        (40, 240, " critical"),
        (39, 240, " critical"),
        (0, 0, ""),
    ):
      with self.subTest(remaining=remaining, reset_minutes=reset_minutes):
        reset = now + timedelta(minutes=reset_minutes)
        record = {"remaining_percent": remaining, "reset_at": reset.isoformat()}
        self.assertIn(f'class="bar overlay{color}"', dashboard.quota(record, 18000, now))

  def test_agy_snapshot_distinguishes_available_exhausted_and_disabled_quotas(self):
    output = ("Gemini Models\tFive Hour Limit Remaining\t31%\t2099-01-01T00:00:00Z\n"
              "Claude and GPT models\tWeekly Limit Remaining\t0%\t2099-01-01T00:00:00Z\n"
              "Claude and GPT models\tFive Hour Limit Remaining\tdisabled\t\n"
              "Gemini Models\tWeekly Limit Remaining\tdisabled\t\n")
    with TemporaryDirectory() as directory, patch.object(
        subprocess, "run", return_value=subprocess.CompletedProcess([], 0, output)):
      target = Path(directory) / "snapshot.html"
      self.assertEqual(agent_limits.main(["agy", "--html", str(target)]), 0)
      html = target.read_text()
      self.assertIn("31<span>%", html)
      self.assertIn("0<span>%</span></strong> <span>上限到達</span>", html)
      self.assertIn("01/01 09:00 リセット", html)
      self.assertIn(">週間枠が上限到達</strong>", html)
      self.assertIn(">無効</strong>", html)
      self.assertNotIn("取得失敗", html)
      self.assertNotIn("リセット時刻不明", html)

  def test_agy_fetch_failure_is_not_exhaustion(self):
    with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
      part, status = dashboard.collect_part("agy", agent_limits.read_claude, agent_limits.read_agy)
    self.assertEqual(status, 1)
    self.assertIn("取得失敗", part["rows"])
    self.assertNotIn("上限到達", part["rows"])

  def test_agy_group_and_unscheduled_reset(self):
    record = {"window": "Five Hour Limit Remaining", "group": "<group>",
              "remaining_percent": 0, "reset_at": "1970-01-01T00:00:00Z"}
    row, other = dashboard.model_rows("Antigravity", "", [record], datetime.now().astimezone())
    self.assertFalse(other)
    self.assertIn("&lt;group&gt;", row)
    self.assertIn("リセット時刻不明", row)
    self.assertIn("0<span>%", row)

  def test_partial_failure_still_writes_credits(self):
    credits = [{"status": "available", "expires_at": "2099-01-01T00:00:00Z"}, {"status": "used"}]
    with TemporaryDirectory() as directory, patch.object(
        dashboard, "codex_records", side_effect=[SystemExit("offline"), credits]):
      target = Path(directory) / "snapshot.html"
      self.assertEqual(agent_limits.main(["codex", "--html", str(target)]), 1)
      html = target.read_text()
      self.assertIn("取得失敗", html)
      self.assertIn("利用可能 1枚", html)
      self.assertIn("使用済み", html)
      self.assertNotIn("サンプルデータ", html)
