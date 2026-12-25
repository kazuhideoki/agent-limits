importScripts("usage-path.js");

const endpoint = "http://127.0.0.1:43871/api/gemini-app";
const refreshAlarm = "refresh-gemini-usage";

async function badge(tabId, text, title) {
  await chrome.action.setBadgeText({tabId, text});
  await chrome.action.setTitle({tabId, title});
}

async function scheduleRefresh() {
  if ((await chrome.alarms.get(refreshAlarm))?.periodInMinutes !== 5) {
    await chrome.alarms.create(refreshAlarm, {periodInMinutes: 5});
  }
}

// Serialize retries, new observations and account changes.
let queue = Promise.resolve();
function enqueue(task) {
  const result = queue.then(task);
  queue = result.catch(() => {});
  return result;
}

async function restoreAlarm() {
  if ((await chrome.storage.local.get("path")).path) await scheduleRefresh();
}
chrome.runtime.onStartup.addListener(restoreAlarm);
chrome.runtime.onInstalled.addListener(restoreAlarm);
restoreAlarm();

chrome.action.onClicked.addListener(tab => enqueue(async () => {
  const path = usagePath(tab.url);
  if (!path) {
    await badge(tab.id, "!", "連携するアカウントの Gemini 使用量ページでクリックしてください");
    return;
  }
  const previous = await chrome.storage.local.get("path");
  if (previous.path !== path) await chrome.storage.local.remove("pending");
  await chrome.storage.local.set({path});
  await chrome.storage.session.set({tabId: tab.id});
  await badge(tab.id, "…", "Gemini App の使用量を取得中");
  await scheduleRefresh();
  await chrome.tabs.reload(tab.id);
}));

chrome.alarms.onAlarm.addListener(({name}) => enqueue(async () => {
  if (name !== refreshAlarm) return;
  const {path, pending} = await chrome.storage.local.get(["path", "pending"]);
  if (!path) return;
  if (pending && await post(pending)) await chrome.storage.local.remove("pending");

  const {tabId} = await chrome.storage.session.get("tabId");
  const tabs = await chrome.tabs.query({url: "https://gemini.google.com/*"});
  const matches = tabs.filter(tab => usagePath(tab.url) === path && !tab.pendingUrl);
  const tab = matches.find(t => t.id === tabId) ?? matches.find(t => t.pinned) ?? matches[0];
  if (!tab) return chrome.storage.session.remove("tabId");
  await chrome.storage.session.set({tabId: tab.id});
  await chrome.tabs.reload(tab.id);
}));

chrome.tabs.onRemoved.addListener(async (closedId) => {
  const {tabId} = await chrome.storage.session.get("tabId");
  if (tabId === closedId) await chrome.storage.session.remove("tabId");
});

async function acceptPage(message, sender) {
  const current = usagePath(sender.url);
  if (sender.frameId !== 0 || !sender.tab || !current) return false;
  const {path} = await chrome.storage.local.get("path");
  const {tabId} = await chrome.storage.session.get("tabId");
  if (path !== current || (tabId !== undefined && tabId !== sender.tab.id)) return false;
  if (message.type === "watch") {
    await chrome.storage.session.set({tabId: sender.tab.id});
    await scheduleRefresh();
    await badge(sender.tab.id, "…", "Gemini App の使用量を取得中");
    return true;
  }
  if (message.type !== "usage" || tabId !== sender.tab.id) return false;
  if (message.windows === null) {
    await post({error: "read_failed"});
    await badge(tabId, "!", "Gemini App の5時間枠・週間枠を読み取れませんでした");
    return false;
  }
  const pending = {observed: Date.now() / 1000, windows: message.windows};
  await chrome.storage.local.set({pending});
  if (!await post(pending)) {
    await badge(tabId, "!", "Agent Limits に記録できません。次回再送します");
    return false;
  }
  await chrome.storage.local.remove("pending");
  await badge(tabId, "OK", "Gemini App の使用量を Agent Limits に記録しました");
  return true;
}

async function post(payload) {
  try {
    const options = {credentials: "omit", redirect: "error", cache: "no-store"};
    const probe = await fetch(endpoint, {...options, signal: AbortSignal.timeout(5000)});
    if (!probe.ok || await probe.text() !== "agent-limits-gemini-app-v1") throw new Error("dashboard unavailable");
    const response = await fetch(endpoint, {...options, signal: AbortSignal.timeout(5000),
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    });
    return response.status === 204;
  } catch {
    return false;
  }
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  enqueue(() => acceptPage(message, sender)).then(respond, () => respond(false));
  return true;
});
