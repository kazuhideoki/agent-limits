const durationSeconds = {five_hour: 18000, seven_day: 604800};

function windowKey(text) {
  const fiveHour = text.includes("現在の使用量");
  const sevenDay = /(?:1\s*)?週間の上限/.test(text);
  if (fiveHour === sevenDay) return null;
  return fiveHour ? "five_hour" : "seven_day";
}

function nodeText(node) {
  return (node?.innerText ?? node?.textContent ?? "").normalize("NFKC");
}

function dateAtReset(text, now, limit) {
  const clock = text.match(/(?:午前|午後)?\s*(\d{1,2}):(\d{2})(?!\d)\s*にリセット/);
  if (!clock) return null;
  const hours = Number(clock[1]);
  const minutes = Number(clock[2]);
  if (hours > 23 || minutes > 59) return null;
  const meridiem = clock[0].match(/午前|午後/)?.[0];
  if (meridiem && hours > 12) return null;
  const hour = meridiem ? hours % 12 + (meridiem === "午後" ? 12 : 0) : hours;
  const date = text.match(/(\d{1,2})月(\d{1,2})日/);
  const reset = new Date(now);
  reset.setHours(hour, minutes, 0, 0);
  if (date) {
    const month = Number(date[1]) - 1;
    const day = Number(date[2]);
    reset.setMonth(month, day);
    if (reset.getMonth() !== month || reset.getDate() !== day) return null;
    if (reset < now - 60000) reset.setFullYear(reset.getFullYear() + 1);
  } else if (/明日(?:の|、)?\s*(?:午前|午後)?\s*\d{1,2}:/.test(text) ||
             (limit === durationSeconds.five_hour && !text.includes("今日") && reset < now - 60000)) {
    reset.setDate(reset.getDate() + 1);
  }
  const seconds = (reset - now) / 1000;
  return seconds >= -60 && seconds <= limit + 60 ? reset.getTime() / 1000 : null;
}

function readWindows(rows, now) {
  const windows = {};
  for (const row of rows) {
    const text = row.normalize("NFKC");
    const key = windowKey(text);
    if (!key) continue;
    const used = text.match(/(\d{1,3}(?:\.\d+)?)\s*%\s*(?:を\s*)?使用(?:中|済み)/);
    if (!used || Number(used[1]) > 100 || windows[key]) return null;
    windows[key] = {
      used_percentage: Number(used[1]),
      resets_at: dateAtReset(text, now, durationSeconds[key]),
    };
  }
  return windows.five_hour && windows.seven_day ? windows : null;
}

function findUsageContainer(node) {
  const text = nodeText(node);
  if (!text.includes("現在の使用量") || !/(?:1\s*)?週間の上限/.test(text)) return null;
  for (const child of node.children || []) {
    const deeper = findUsageContainer(child);
    if (deeper) return deeper;
  }
  return node;
}

function readUsage(root, now) {
  const listed = readWindows(
    Array.from(root.querySelectorAll?.('ul[aria-label="使用期間"] > li') || [], nodeText),
    now,
  );
  if (listed) return listed;
  const container = findUsageContainer(root.body || root);
  if (!container) return null;
  const children = Array.from(container.children || [], nodeText);
  const grouped = [];
  for (const raw of children) {
    if (windowKey(raw)) grouped.push(raw);
    else if (grouped.length) grouped[grouped.length - 1] += "\n" + raw;
  }
  return readWindows(grouped, now) || readWindows(children, now);
}

async function watchUsage() {
  const path = usagePath(location.href);
  if (!path) return;
  chrome.runtime.onMessage.addListener((message, _sender, respond) => {
    if (message.type === "page") respond(usagePath(location.href));
  });
  if (!await chrome.runtime.sendMessage({type: "watch"})) return;
  const read = () => readUsage(document, new Date());
  const windows = await new Promise((resolve) => {
    const initial = read();
    if (initial) {
      resolve(initial);
      return;
    }
    const observer = new MutationObserver(() => {
      const current = read();
      if (current) finish(current);
    });
    const timeout = setTimeout(() => finish(null), 20000);
    function finish(result) {
      clearTimeout(timeout);
      observer.disconnect();
      resolve(result);
    }
    observer.observe(document.body, {childList: true, characterData: true, subtree: true});
  });
  if (usagePath(location.href) === path) {
    await chrome.runtime.sendMessage({type: "usage", windows});
  }
}

if (typeof module === "object" && module?.exports) {
  module.exports = {dateAtReset, readUsage, readWindows};
} else {
  watchUsage().catch(() => {});
}
