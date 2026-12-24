import { Action, ActionPanel, Detail, environment, Icon, open } from "@raycast/api";
import { useCachedState } from "@raycast/utils";
import { useEffect, useState } from "react";
import { createInterface } from "node:readline";
import { Readable } from "node:stream";
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";

const run = promisify(execFile);
const env = {
  HOME: homedir(), USER: process.env.USER, LANG: "en_US.UTF-8",
  PATH: ["/opt/homebrew/bin", "/usr/local/bin", join(homedir(), ".local/bin"), "/usr/bin:/bin:/usr/sbin:/sbin"].join(":"),
};

const base = "http://127.0.0.1:43871/";
const launcher = join(homedir(), ".local/lib/agent_limits_dashboard/launcher.py");

const names = { codex: "Codex", claude: "Claude Code", agy: "Antigravity", "gemini-app": "Gemini App" };
type Provider = keyof typeof names;
type Row = { name: string; status: string; short?: object; week?: object };
type Parts = Partial<Record<Provider, Row[]>> & { tickets?: string };
type Update = { stamp: string } & ({ key: Provider; value: Row[] } | { key: "tickets"; value: string });
const providers = Object.keys(names) as Provider[];

async function* updates(signal: AbortSignal): AsyncGenerator<Update> {
  let response;
  try {
    response = await fetch(base + "api/snapshot/stream", {
      headers: { "X-Agent-Limits": "dashboard" }, redirect: "error", signal,
    });
  } catch (error) {
    if (!(error instanceof TypeError) || signal.aborted) throw error;
  }
  if (response?.ok && response.body) {
    const stream = Readable.from(response.body);
    for await (const line of createInterface({ input: stream })) yield JSON.parse(line);
    return;
  }
  // Older servers and standalone installs use the same streaming protocol.
  const child = run("python3", ["-B", join(environment.assetsPath, "limits_snapshot.py"), "--stream"], { env, signal });
  const lines = createInterface({ input: child.child.stdout! });
  try {
    for await (const line of lines) yield JSON.parse(line);
  } finally {
    await child;
  }
}

function render(parts: Parts, pending: Set<string>, stamp: string, signal: AbortSignal) {
  const rows = providers.flatMap(key => {
    const group = parts[key] ?? [{ name: names[key], status: "" }];
    return pending.has(key) ? group.map(row => ({ ...row, busy: true })) : group;
  });
  const tickets = pending.has("tickets") ? (parts.tickets ?? "チケット") + "  更新中…" : parts.tickets;
  const task = run(join(environment.assetsPath, "render"), [environment.appearance], {
    encoding: "base64", signal, timeout: 5000,
  });
  task.child.stdin!.end(JSON.stringify({
    rows, tickets, stamp, pending: pending.size, total: providers.length + 1, ticketsBusy: pending.has("tickets"),
  }));
  return task.then(({ stdout }) => stdout);
}

export default function Limits() {
  const [cache, setCache] = useCachedState<{ parts: Parts; image?: string; stamp?: string }>("overview-" + environment.appearance, { parts: {} });
  const [preview, setPreview] = useState<string>();
  const [round, setRound] = useState(0);
  const [isLoading, setLoading] = useState(true);
  const [title, setTitle] = useState("更新中…");

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    const timer = setTimeout(() => controller.abort(), 50000);
    let active = true;
    async function refresh() {
      const pending = new Set<string>([...providers, "tickets"]);
      const parts = { ...cache.parts };
      setLoading(true);
      setTitle("更新中…");
      // Start fetching immediately, even when the first response is slow.
      const stream = updates(signal);
      const first = stream.next();
      const initial = render(parts, pending, cache.stamp ?? "", signal).then(image => {
        if (active) setPreview(image);
      });
      const [, result] = await Promise.all([initial, first]);
      for (let item = result; !item.done; item = await stream.next()) {
        const event = item.value;
        if (!active || !pending.delete(event.key)) continue;
        if (event.key === "tickets") parts.tickets = event.value;
        else parts[event.key] = event.value;
        const image = await render(parts, pending, event.stamp, signal);
        if (active) {
          // Never persist a loading indicator across launches.
          setPreview(image);
          if (!pending.size) setCache({ parts: { ...parts }, image, stamp: event.stamp });
          setTitle(pending.size ? "更新中 · 残り " + pending.size + " 件" : "Agent Limits");
        }
      }
      if (pending.size) throw new Error("Incomplete stream");
    }
    refresh().catch(() => {
      if (active) {
        setPreview(undefined);
        setTitle("更新失敗 · ⌘R で再試行");
      }
    }).finally(() => {
      clearTimeout(timer);
      if (active) setLoading(false);
    });
    return () => { active = false; clearTimeout(timer); controller.abort(); };
  }, [round]);

  const data = preview ?? cache.image;
  return (
    <Detail
      navigationTitle={title}
      isLoading={isLoading}
      markdown={data ? `![Agent Limits](data:image/png;base64,${data})` :
        isLoading ? "利用枠を取得中…" : "取得できませんでした。⌘R で再試行できます。"}
      actions={
        <ActionPanel>
          <Action title={isLoading ? "更新中…" : "更新"} icon={Icon.ArrowClockwise} shortcut={{ modifiers: ["cmd"], key: "r" }}
            onAction={() => { if (!isLoading) setRound(n => n + 1); }} />
          <Action title="Webで開く" icon={Icon.Globe} shortcut={{ modifiers: ["cmd"], key: "o" }}
            onAction={async () => {
              if (existsSync(launcher)) await run("python3", [launcher], { env });
              else await open(base, "com.brave.Browser");
            }} />
        </ActionPanel>
      }
    />
  );
}
