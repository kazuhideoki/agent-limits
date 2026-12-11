const durationSeconds = {five_hour: 18000, seven_day: 604800};

function dateAtReset(text, now, limit) {
  const clock = text.match(/(?:午前|午後)?\s*(\d{1,2}):(\d{2})(?!\d)\s*にリセット/);
  if (!clock) return null;
  const hours = Number(clock[1]);
  const minutes = Number(clock[2]);
  if (hours > 23 || minutes > 59) return null;
  const meridiem = clock[0].match(/午前|午後/)?.[0];
  if (meridiem && (hours < 1 || hours > 12)) return null;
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
  } else if (/明日(?:の)?\s*(?:午前|午後)?\s*\d{1,2}:/.test(text) ||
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
    const key = text.includes("現在の使用量") ? "five_hour" :
      /(?:1\s*)?週間の上限/.test(text) ? "seven_day" : null;
    if (!key) continue;
    const used = text.match(/(\d{1,3}(?:\.\d+)?)\s*%\s*使用中/);
    if (!used || Number(used[1]) > 100 || windows[key]) return null;
    windows[key] = {
      used_percentage: Number(used[1]),
      resets_at: dateAtReset(text, now, durationSeconds[key]),
    };
  }
  return windows.five_hour && windows.seven_day ? windows : null;
}

async function watchUsage() {
  const path = usagePath(location.href);
  if (!path) return;
  chrome.runtime.onMessage.addListener((message, _sender, respond) => {
    if (message.type === "page") respond(usagePath(location.href));
  });
  if (!await chrome.runtime.sendMessage({type: "watch"})) return;
  const read = () => readWindows(
    Array.from(document.querySelectorAll('ul[aria-label="使用期間"] > li'), row => row.innerText),
    new Date(),
  );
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

watchUsage().catch(() => {});
