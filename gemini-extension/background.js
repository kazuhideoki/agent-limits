importScripts("usage-path.js");

const endpoint = "http://127.0.0.1:43871/api/gemini-app";
const refreshAlarm = "refresh-gemini-usage";

async function badge(tabId, text, title) {
  await chrome.action.setBadgeText({tabId, text});
  await chrome.action.setTitle({tabId, title});
}

async function scheduleRefresh() {
  if (!await chrome.alarms.get(refreshAlarm)) {
    await chrome.alarms.create(refreshAlarm, {periodInMinutes: 2});
  }
}

chrome.action.onClicked.addListener(async (tab) => {
  const path = usagePath(tab.url);
  if (!path) {
    await badge(tab.id, "!", "連携するアカウントの Gemini 使用量ページでクリックしてください");
    return;
  }
  await chrome.storage.local.set({path});
  await chrome.storage.session.set({tabId: tab.id});
  await badge(tab.id, "…", "Gemini App の使用量を取得中");
  await scheduleRefresh();
  await chrome.tabs.reload(tab.id);
});

chrome.alarms.onAlarm.addListener(async ({name}) => {
  if (name !== refreshAlarm) return;
  const {tabId} = await chrome.storage.session.get("tabId");
  if (tabId === undefined) return;
  const {path} = await chrome.storage.local.get("path");
  const current = await chrome.tabs.sendMessage(tabId, {type: "page"}).catch(() => null);
  if (current === path) await chrome.tabs.reload(tabId).catch(() => {});
});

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
  if (!message.windows) {
    await badge(tabId, "!", "Gemini App の5時間枠・週間枠を読み取れませんでした");
    return false;
  }
  try {
    const options = {credentials: "omit", redirect: "error", cache: "no-store"};
    const probe = await fetch(endpoint, {...options, signal: AbortSignal.timeout(5000)});
    if (!probe.ok || await probe.text() !== "agent-limits-gemini-app-v1") throw new Error("dashboard unavailable");
    const response = await fetch(endpoint, {...options, signal: AbortSignal.timeout(5000),
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(message.windows),
    });
    if (response.status !== 204) throw new Error("dashboard rejected usage");
    await badge(tabId, "OK", "Gemini App の使用量を Agent Limits に記録しました");
    return true;
  } catch {
    await badge(tabId, "!", "Agent Limits に記録できません。127.0.0.1:43871 のダッシュボードを確認してください");
    return false;
  }
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  acceptPage(message, sender).then(respond, () => respond(false));
  return true;
});
