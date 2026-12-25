const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function storage(data) {
  return {
    get: async () => structuredClone(data),
    set: async values => Object.assign(data, values),
    remove: async key => delete data[key],
  };
}
const event = () => ({addListener(fn) { this.fire = fn; }});
const local = {path: "/u/1/usage"}, session = {};
const tab = {id: 2, url: "https://gemini.google.com/u/1/usage?pageId=none"};
const other = {id: 1, url: "https://gemini.google.com/u/11/usage"};
const reloads = [], posts = [];
let tabs = [other, tab], online = false, interval;
const chrome = {
  storage: {local: storage(local), session: storage(session)},
  alarms: {get: async () => ({periodInMinutes: 2}), onAlarm: event(),
    create: async (_, options) => { interval = options.periodInMinutes; }},
  runtime: {onStartup: event(), onInstalled: event(), onMessage: event()},
  action: {onClicked: event(), setBadgeText() {}, setTitle() {}},
  tabs: {onRemoved: event(), query: async () => tabs, reload: id => reloads.push(id)},
};
const context = vm.createContext({chrome, URL, AbortSignal, importScripts() {},
  async fetch(_, options) {
    if (!online) throw Error("offline");
    if (options.body) posts.push(JSON.parse(options.body));
    return {ok: true, text: async () => "agent-limits-gemini-app-v1", status: 204};
  },
});
for (const file of ["usage-path.js", "background.js"]) {
  vm.runInContext(fs.readFileSync(__dirname + "/" + file, "utf8"), context);
}
const tick = () => chrome.alarms.onAlarm.fire({name: "refresh-gemini-usage"});
const send = (windows, sender = tab) => new Promise(resolve =>
  chrome.runtime.onMessage.fire({type: "usage", windows}, {frameId: 0, tab: sender, url: sender.url}, resolve));

(async () => {
  await tick();
  assert.equal(interval, 5);
  assert.deepEqual(reloads, [2]);
  assert.equal(await send({}, other), false);
  assert.equal(local.pending, undefined);
  await send({value: 1});
  await send({value: 2});
  const observed = local.pending.observed;
  online = true;
  tabs = [other];
  await tick();
  assert.deepEqual(reloads, [2]);
  assert.deepEqual(posts, [{observed, windows: {value: 2}}]);
  assert.equal(local.pending, undefined);
  tabs = [tab];
  await tick();
  await send(null);
  assert.deepEqual(posts[1], {error: "read_failed"});
  online = false;
  await send({value: 3});
  await chrome.action.onClicked.fire(other);
  assert.equal(local.pending, undefined);
  online = true;
  await tick();
  assert.equal(posts.length, 2);
})().catch(error => { console.error(error); process.exitCode = 1; });
