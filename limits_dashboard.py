"""Render a local snapshot of the providers' current limits."""
from collections import defaultdict
from datetime import datetime
from html import escape
from pathlib import Path
import math
import re
from string import Template
import sys
from tempfile import NamedTemporaryFile

import codex_limits as ui
from agent_limits import GEMINI_WAITING, read_gemini_app

PERIODS = {"short": ("5時間枠", 18000), "week": ("週間枠", 604800)}
ERRORS = (OSError, ValueError, SystemExit, KeyError, TypeError, OverflowError)


def duration(end, now):
  minutes = math.ceil((end - now).total_seconds() / 60)
  if minutes <= 0:
    return "期限到達"
  days, hours = divmod(minutes // 60, 24)
  if days:
    return f"あと{days}日" + (f"{hours}時間" if hours else "")
  return "あと" + (f"{hours}時間" if hours else "") + (f"{minutes % 60}分" if minutes % 60 else "")


def date_label(value):
  return value.astimezone(ui.ACTIVE_TIMEZONE).strftime("%m/%d %H:%M")


def period_for(record):
  seconds = ui.first_number(record, ("window_seconds", "windowSeconds", "limit_window_seconds", "limitWindowSeconds"))
  for period, (_, length) in PERIODS.items():
    if seconds == length:
      return period
  window = record.get("window", "").lower()
  if re.search(r"weekly|7[ -]?days?|週間", window):
    return "week"
  if re.search(r"(?:5|five)[ -]?(?:hours?|hrs?|h\b|時間)", window):
    return "short"
  return None


def quota_values(record, seconds, now):
  remaining = ui.percent_number_from_display(ui.usage_remaining(record))
  reset_value = ui.first_present(record, ("reset_at", "resetAt", "resets_at", "resetsAt", "next_reset_at", "nextResetAt", "refresh_at", "refreshAt"))
  reset = ui.parse_datetime_value(reset_value)
  if reset and reset.timestamp() <= 0:
    reset = None
  time_left = ui.window_remaining_percent(reset_value, seconds, now) if reset else None
  if remaining is not None and not 0 <= remaining <= 100:
    remaining = None
  color = ""
  if remaining is not None and time_left is not None and remaining < round(time_left):
    color = " critical" if remaining <= round(time_left) / 2 else " low"
  return remaining, reset, time_left, color


def quota(record, seconds, now, scope=""):
  scope_label = f'<b class="scope">{escape(scope)}</b>' if scope else ""
  if record.get("disabled") is True:
    label = escape(record.get("disabled_label", "無効"))
    return f'<div class="meter-label"><span>{scope_label}<strong class="value">{label}</strong></span></div>'
  remaining, reset, time_left, color = quota_values(record, seconds, now)
  amount = "不明"
  fill = ""
  if remaining is not None and 0 <= remaining <= 100:
    amount = f'{remaining:g}<span>%</span>'
    fill = f'<i style="width:{remaining}%"></i>'
  period_label = "不明"
  background = ""
  if time_left is not None:
    period_percent = round(time_left)
    period_label = f"{period_percent}%"
    background = f'<span class="period-fill" style="width:{time_left}%"></span>'
  reset_label = f"{date_label(reset)} リセット" if reset else "リセット時刻不明"
  if record.get("awaiting_start"):
    period_label = "未開始"
    reset_label = "最初のメッセージで開始"
  status = ' <span>上限到達</span>' if record.get("quota_exhausted") is True else ""
  return (f'<div class="meter-label"><span>{scope_label}<strong class="value" title="利用枠残り">{amount}</strong>{status}</span>'
          f'<span class="time-value" title="期間残り">{period_label}</span></div>'
          f'<div class="bar overlay{color}" aria-hidden="true">{background}{fill}</div><div class="labels">'
          f'<strong>{duration(reset, now) if reset else ""}</strong>{reset_label}</div>')



def model_rows(name, subtitle, records, now, empty="該当枠なし"):
  groups = defaultdict(lambda: defaultdict(list))
  others = []
  for record in records:
    group = subtitle if name == "Claude Code" else record.get("group") or subtitle
    period = period_for(record)
    if period:
      scope = (record.get("group") or "共通") if name == "Claude Code" and period == "week" else ""
      groups[group][period].append(quota(record, PERIODS[period][1], now, scope))
    else:
      others.append(f'<li>{escape(name)} · {escape(ui.usage_name(record))}{quota(record, None, now)}</li>')
  rows = []
  for group, cells in (groups or {subtitle: {}}).items():
    rows.append(f'<div class="model"><strong>{escape(name)}</strong><small>{escape(group)}</small></div>')
    for period, (label, _) in PERIODS.items():
      content = '<hr>'.join(cells.get(period, [])) or escape(empty)
      rows.append(f'<div class="cell" data-period="{period}"><span class="mobile">{label}</span>{content}</div>')
  return ''.join(rows), ''.join(others)


def ticket_info(record, now):
  expiry = ui.parse_datetime_value(ui.first_present(record, ("expires_at", "expiresAt", "expiration", "expiration_at", "expirationAt")))
  status = ui.display_value(ui.first_present(record, ("status", "state"))).lower()
  redeemed = ui.display_reset_redeemed(record)
  if redeemed == "yes" or status in ("used", "redeemed"):
    label = "使用済み"
  elif status == "expired" or (expiry and expiry <= now):
    label = "失効"
  elif redeemed == "no" and status in ("available", "active", "unused", "unknown"):
    label = "利用可能"
  else:
    label = "状態不明"
  return label, expiry


def ticket_section(records, now):
  tickets = []
  count = 0
  for record in records:
    label, expiry = ticket_info(record, now)
    count += label == "利用可能"
    valid = label == "利用可能"
    remaining = duration(expiry, now) if valid and expiry else label
    expires = f'{date_label(expiry)} 失効' if expiry else '失効日時不明'
    bar = ""
    urgency = ""
    if valid and expiry:
      days = (expiry - now).total_seconds() / 86400
      percent = min(100, 100 * days / ui.DEFAULT_RESET_FULL_DAYS)
      urgency = ui.reset_urgency(days)
      bar = f'<div class="bar credit-bar"><i style="width:{percent:.2f}%"></i></div>'
    row = (f'<li class="credit {urgency}"><strong>{remaining}</strong>'
           f'<div>{bar}</div><span>{expires}</span></li>')
    tickets.append((not valid, expiry.timestamp() if expiry else math.inf, row))
  listing = ''.join(row for _, _, row in sorted(tickets))
  return (f'<section class="tickets"><h2>Codex リセットチケット <small>利用可能 {count}枚</small></h2>'
          f'<small>失効までの残り時間（満幅＝{ui.DEFAULT_RESET_FULL_DAYS:g}日）</small><ul>{listing}</ul></section>')


def codex_records(url, label, extract):
  payload = ui.fetch_response(ui.DEFAULT_AUTH_PATH, url, ui.DEFAULT_TIMEOUT_SECONDS, label)
  return extract(payload)


PROVIDERS = {"codex": "Codex", "claude": "Claude Code", "agy": "Antigravity", "gemini-app": "Gemini App"}


def dashboard_keys(service):
  if service == "codex":
    return ["codex", "tickets"]
  if service:
    return ["agy" if service == "gemini" else service]
  return [*PROVIDERS, "tickets"]


def collect_part(key, read_claude, read_agy):
  now = datetime.now(ui.ACTIVE_TIMEZONE)
  stamp = now.strftime("%Y/%m/%d %H:%M:%S JST 時点")
  if key == "tickets":
    try:
      credits = codex_records(ui.DEFAULT_RESETS_URL, "reset credits", ui.find_reset_credit_records)
      return {"tickets": ticket_section(credits, now), "snapshot": stamp}, 0
    except ERRORS as error:
      print(f"リセットチケット: {error}", file=sys.stderr)
      return {"tickets": '<section class="tickets"><h2>Codex リセットチケット</h2>取得失敗</section>', "snapshot": stamp}, 1
  name = PROVIDERS[key]
  status = 0
  subtitle = "共通枠"
  empty = "該当枠なし"
  try:
    if key == "codex":
      records = codex_records(ui.DEFAULT_USAGE_URL, "usage limits", ui.find_usage_records)
    elif key == "claude":
      age, records = read_claude()
      if age is None:
        subtitle += " · 今回取得"
      else:
        age_label = f"{age // 60}時間{age % 60}分" if age >= 60 else f"{age}分"
        subtitle += f" · 保存記録（{age_label}前）"
      empty = "有効な記録なし"
    elif key == "agy":
      records = read_agy()
    else:
      subtitle, records = read_gemini_app()
      if not records:
        subtitle, empty = "", GEMINI_WAITING
    row, other = model_rows(name, subtitle, records, now, empty)
  except ERRORS as error:
    print(f"{name}: {error}", file=sys.stderr)
    status = 1
    row, other = model_rows(name, "", [], now, "取得失敗")
  return {"rows": row, "other": other, "snapshot": stamp}, status


def assemble_dashboard(keys, parts):
  rows, others = [], []
  tickets = ""
  for key in keys:
    part = parts.get(key, {})
    if key == "tickets":
      tickets = '<div data-part="tickets">' + part.get("tickets", '<section class="tickets"><h2>Codex リセットチケット</h2></section>') + '</div>'
      continue
    row = part.get("rows")
    if row is None:
      row, _ = model_rows(PROVIDERS[key], "", [], None, "取得中…")
    rows.append(f'<div class="provider" data-part="{key}">{row}</div>')
    others.append(f'<ul data-other="{key}">{part.get("other", "")}</ul>')
  return {
    "snapshot": max((part["snapshot"] for part in parts.values()), default=""),
    "rows": ''.join(rows),
    "other": '<section class="tickets extra"><h2>その他の枠</h2>' + ''.join(others) + '</section>',
    "tickets": tickets,
  }


def collect_dashboard(service, read_claude, read_agy):
  keys = dashboard_keys(service)
  parts = {}
  status = 0
  for key in keys:
    parts[key], error = collect_part(key, read_claude, read_agy)
    status |= error
  return assemble_dashboard(keys, parts), status


def render_dashboard(data, live=False):
  template = Template(Path(__file__).with_name("limits-dashboard.html").read_text(encoding="utf-8"))
  return template.substitute(data, live="true" if live else "false")


def write_dashboard(path, service, read_claude, read_agy):
  data, status = collect_dashboard(service, read_claude, read_agy)
  html = render_dashboard(data)
  path = path.expanduser()
  try:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
      temporary = Path(tmp.name)
    try:
      temporary.write_text(html, encoding="utf-8")
      temporary.replace(path)
    finally:
      temporary.unlink(missing_ok=True)
  except OSError as error:
    print(error, file=sys.stderr)
    return 1
  print(path.absolute())
  return status
