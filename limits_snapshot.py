"""Read independently so a slow or unavailable provider does not hide other quotas."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
import sys

import agent_limits as agents
import limits_dashboard as dashboard
import codex_limits as ui


def meter(record, period, now):
  if record.get("disabled"):
    return {"note": record.get("disabled_label", "無効")}
  remaining, reset, time_left, color = dashboard.quota_values(record, dashboard.PERIODS[period][1], now)
  note = dashboard.duration(reset, now) if reset else "時刻不明"
  if record.get("awaiting_start"):
    note = "未開始"
  return {"remaining": remaining, "period": time_left, "color": color.strip(), "note": note}


def read(key):
  status = ""
  if key == "tickets":
    records = dashboard.codex_records(ui.DEFAULT_RESETS_URL, "reset credits", ui.find_reset_credit_records)
    now = datetime.now(ui.ACTIVE_TIMEZONE)
    valid = [expiry for label, expiry in (dashboard.ticket_info(r, now) for r in records) if label == "利用可能"]
    first = min(filter(None, valid), default=None)
    return f"Codex × {len(valid)}" + ("  ·  最短 " + dashboard.duration(first, now) if first else "")
  if key == "codex":
    records = dashboard.codex_records(ui.DEFAULT_USAGE_URL, "usage limits", ui.find_usage_records)
  elif key == "claude":
    age, records = agents.refresh_claude()
    if age is not None:
      status = "保存記録 " + (f"{age // 60}時間前" if age >= 60 else f"{age}分前")
  elif key == "agy":
    records = [r for r in agents.read_agy() if "gemini" in r["group"].lower()]
  else:
    label, records = agents.read_gemini_app()
    if agents.GEMINI_FAILED in label:
      status = agents.GEMINI_FAILED
    elif "待ち" in label:
      status = "更新待ち"
  now = datetime.now(ui.ACTIVE_TIMEZONE)
  rows = {}
  for record in records:
    period = dashboard.period_for(record)
    if not period:
      continue
    name = "Claude Fable" if key == "claude" and record.get("group") == "Fable" else dashboard.PROVIDERS[key]
    row = rows.setdefault(name, {"name": name, "status": status})
    row[period] = meter(record, period, now)
    if status == agents.GEMINI_FAILED and record.get("disabled"):
      row[period]["note"] = f"{status} · リセット済み"
  return list(rows.values()) or [{"name": dashboard.PROVIDERS[key], "status": status or "記録なし"}]


def safe_read(key):
  try:
    return read(key)
  except dashboard.ERRORS:
    if key == "tickets":
      return "チケット取得失敗"
    return [{"name": dashboard.PROVIDERS[key], "status": "取得失敗"}]


def updates():
  keys = dashboard.dashboard_keys(None)
  with ThreadPoolExecutor(max_workers=len(keys)) as pool:
    pending = {pool.submit(safe_read, key): key for key in keys}
    for task in as_completed(pending):
      yield {"key": pending[task], "value": task.result(),
             "stamp": datetime.now(ui.ACTIVE_TIMEZONE).strftime("%m/%d %H:%M")}


def snapshot():
  parts = {}
  for update in updates():
    parts[update["key"]] = update["value"]
  return {"rows": [row for key in dashboard.PROVIDERS for row in parts[key]],
          "tickets": parts["tickets"], "stamp": update["stamp"]}


if __name__ == "__main__":
  if "--stream" in sys.argv:
    for update in updates():
      print(json.dumps(update, ensure_ascii=False), flush=True)
  else:
    print(json.dumps(snapshot(), ensure_ascii=False))
