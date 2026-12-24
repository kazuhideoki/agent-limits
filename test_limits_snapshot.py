from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch

import limits_snapshot as view


class SnapshotTests(unittest.TestCase):
  def test_model_rows_share_periods_and_keep_weekly_only_scopes(self):
    short = {"window_seconds": 18000, "remaining_percent": 75}
    week = {"window_seconds": 604800, "remaining_percent": 90}
    with patch.object(view.agents, "refresh_claude", return_value=(None, [short, week, dict(week, group="Fable")])):
      common, scoped = view.read("claude")
    self.assertEqual(common["short"]["remaining"], 75)
    self.assertEqual(common["week"]["remaining"], 90)
    self.assertEqual(scoped["name"], "Claude Fable")
    self.assertNotIn("short", scoped)
    self.assertEqual(scoped["week"]["remaining"], 90)

  def test_agy_does_not_mix_model_groups(self):
    records = [{"window_seconds": 18000, "remaining_percent": value, "group": group}
               for group, value in [("Gemini Models", 35), ("Claude and GPT models", 95)]]
    with patch.object(view.agents, "read_agy", return_value=records):
      self.assertEqual(view.read("agy")[0]["short"]["remaining"], 35)

  def test_comparison_and_countdown(self):
    now = datetime(2026, 12, 24, tzinfo=timezone.utc)
    record = {"remaining_percent": 15, "reset_at": (now + timedelta(hours=3)).isoformat()}
    self.assertEqual(view.meter(record, "short", now),
                     {"remaining": 15, "period": 60, "color": "critical", "note": "あと3時間"})

  def test_stale_or_failed_provider_does_not_display_fake_zero(self):
    with patch.object(view.agents, "read_gemini_app", return_value=("更新待ち", [])):
      self.assertEqual(view.read("gemini-app"), [{"name": "Gemini App", "status": "更新待ち"}])
    with patch.object(view.agents, "read_agy", side_effect=ValueError):
      self.assertEqual(view.safe_read("agy"), [{"name": "Antigravity", "status": "取得失敗"}])

  def test_stream_returns_fast_results_before_slowest_provider(self):
    from threading import Event
    release = Event()

    def controlled(key):
      if key == "codex":
        self.assertTrue(release.wait(3))
      return key

    with patch.object(view, "safe_read", side_effect=controlled):
      stream = view.updates()
      try:
        early = [next(stream)["key"] for _ in range(4)]
        self.assertCountEqual(early, ["agy", "claude", "gemini-app", "tickets"])
      finally:
        release.set()
      self.assertEqual([part["key"] for part in stream], ["codex"])

  def test_complete_snapshot_keeps_service_order(self):
    with patch.object(view, "updates", return_value=[
        {"key": k, "value": [k], "stamp": "now"}
        for k in ["tickets", "gemini-app", "claude", "agy", "codex"]]):
      self.assertEqual(view.snapshot()["rows"], ["codex", "claude", "agy", "gemini-app"])
