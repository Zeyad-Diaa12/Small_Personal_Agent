<script lang="ts">
  import { invoke } from "@tauri-apps/api/core";
  import { listen } from "@tauri-apps/api/event";
  import { getCurrentWindow } from "@tauri-apps/api/window";
  import { onMount, tick } from "svelte";
  import Sprite from "./lib/Sprite.svelte";
  import { core, type Approval } from "./lib/core.svelte";

  let open = $state(true);
  let text = $state("");
  let log: HTMLDivElement | undefined = $state();
  let down: { x: number; y: number } | null = null;

  const RISK_LABEL: Record<string, string> = {
    read_only: "read-only", reversible: "reversible", sensitive: "sensitive",
    destructive: "cannot be undone", unknown: "unknown risk",
  };
  const SCOPE_LABEL: Record<string, string> = {
    once: "Allow once", task: "Allow for this task", always: "Always allow",
  };

  onMount(() => {
    core.start();
    const un = listen("kill-switch", () => core.request("agent.stop").catch(() => {}));
    return () => { un.then((f) => f()); };
  });

  $effect(() => {
    core.chat.length;
    core.approvals.length;
    tick().then(() => log?.scrollTo({ top: log.scrollHeight }));
  });

  function onDown(e: MouseEvent) {
    if (e.button !== 0) return;
    down = { x: e.screenX, y: e.screenY };
  }
  function onMove(e: MouseEvent) {
    if (down && Math.hypot(e.screenX - down.x, e.screenY - down.y) > 4) {
      down = null;
      getCurrentWindow().startDragging();
    }
  }
  function onUp() {
    if (down) open = !open;
    down = null;
  }

  async function send(e: Event) {
    e.preventDefault();
    const t = text.trim();
    if (!t) return;
    text = "";
    await core.submit(t);
  }

  function respond(a: Approval, answer: "approve" | "reject", scope = "once") {
    core.respond(a, answer, scope).catch((err) => core.chat.push({ kind: "error", text: String(err) }));
  }

  const modelLine = $derived(
    !core.connected ? (core.error ? "Starting the core…" : "Connecting…")
    : core.model.state === "ready" ? `${core.model.alias} · local`
    : core.model.state === "starting" ? `Loading ${core.model.alias}…`
    : core.model.state === "missing" ? "No model set up yet"
    : core.model.state === "error" ? "Model error" : core.model.state,
  );
</script>

<main>
  {#if open}
    <section class="panel">
      <header>
        <span class="dot" class:ok={core.model.state === "ready"} class:warn={core.model.state !== "ready"}></span>
        <span class="model" title={core.model.detail}>{modelLine}</span>
        <button class="icon" title="Settings" onclick={() => invoke("open_settings")}>⚙</button>
        <button class="icon" title="Hide" onclick={() => (open = false)}>–</button>
      </header>

      <div class="log" bind:this={log}>
        {#if core.model.state === "missing" || core.model.state === "error"}
          <p class="note">{core.model.detail}<br />
            <button class="link" onclick={() => invoke("open_settings")}>Open Settings → Model</button></p>
        {/if}
        {#if core.chat.length === 0 && core.model.state === "ready"}
          <p class="note">Hi! Ask me to find, read, sort or write files, look something up, or remember things. Risky actions always ask you first.</p>
        {/if}
        {#each core.chat as item, i (i)}
          <div class="msg {item.kind}">
            {#if item.kind === "tool"}<span class="tag">tool</span>{/if}
            <span class="text">{item.text}</span>
            {#if item.detail}<span class="detail">{item.detail}</span>{/if}
          </div>
        {/each}
        {#each core.approvals as a (a.approval_id)}
          <div class="approval risk-{a.risk}">
            <div class="title">Allow <b>{a.tool}</b>?</div>
            <div class="why">{RISK_LABEL[a.risk] ?? a.risk} · {a.reason}</div>
            {#if a.data_egress}<div class="why">Leaves this computer: {a.data_egress}</div>{/if}
            <pre>{JSON.stringify(a.arguments, null, 2)}</pre>
            <div class="buttons">
              {#each a.scopes as s}
                <button class="primary" onclick={() => respond(a, "approve", s)}>{SCOPE_LABEL[s]}</button>
              {/each}
              <button onclick={() => respond(a, "reject")}>Reject</button>
            </div>
          </div>
        {/each}
      </div>

      {#if core.busy}
        <div class="controls">
          <span class="status">{core.status}</span>
          {#if core.paused}
            <button onclick={() => core.request("task.resume")}>Resume</button>
          {:else}
            <button onclick={() => core.request("task.pause")}>Pause</button>
          {/if}
          <button onclick={() => core.request("task.cancel")}>Cancel</button>
        </div>
      {/if}

      {#if core.stopped}
        <div class="controls stopped">
          <span class="status">Stopped by the kill switch</span>
          <button class="primary" onclick={() => core.request("agent.resume")}>Resume SPA</button>
        </div>
      {:else}
        <form onsubmit={send}>
          <input
            bind:value={text}
            placeholder={core.busy ? "Working…" : "Ask SPA…"}
            disabled={!core.connected || core.busy}
          />
          <button class="primary" disabled={!core.connected || core.busy || !text.trim()}>Send</button>
          <button type="button" class="stop" title="Stop everything (Ctrl+Alt+Shift+K)"
            onclick={() => core.request("agent.stop")}>■</button>
        </form>
      {/if}
    </section>
  {/if}

  <div
    class="character"
    role="button"
    tabindex="0"
    title="Click to open or close, drag to move"
    onmousedown={onDown}
    onmousemove={onMove}
    onmouseup={onUp}
    onkeydown={(e) => e.key === "Enter" && (open = !open)}
  >
    <Sprite anim={core.anim} prop={core.prop} scale={3} />
  </div>
</main>

<style>
  main {
    height: 100vh;
    display: flex;
    flex-direction: column;
    justify-content: flex-end;
    align-items: flex-end;
    padding: 6px;
    gap: 2px;
  }
  .panel {
    width: 100%;
    max-height: 340px;
    display: flex;
    flex-direction: column;
    background: var(--paper);
    border: 3px solid var(--navy);
    border-radius: 6px;
    box-shadow: 4px 4px 0 rgba(31, 42, 68, 0.35);
    overflow: hidden;
  }
  header {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 6px 8px;
    background: var(--navy);
    color: var(--cream);
    font-size: 12px;
  }
  .model { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--sens); }
  .dot.ok { background: #7bc47f; }
  .icon { background: none; border: none; color: var(--cream); font-size: 14px; padding: 0 4px; cursor: pointer; }
  .log { flex: 1; overflow-y: auto; padding: 8px; display: flex; flex-direction: column; gap: 6px; min-height: 80px; }
  .note { color: var(--muted); font-size: 12px; margin: 0; }
  .msg { font-size: 13px; line-height: 1.35; padding: 6px 8px; border-radius: 6px; max-width: 92%; white-space: pre-wrap; word-break: break-word; }
  .msg.user { align-self: flex-end; background: var(--gold-soft); }
  .msg.agent { align-self: flex-start; background: #fff; border: 1px solid var(--line); }
  .msg.tool, .msg.info { align-self: flex-start; font-size: 11px; color: var(--muted); padding: 2px 4px; }
  .msg.error { align-self: flex-start; font-size: 12px; color: var(--dest); background: #fbe9e5; }
  .tag { background: var(--rev); color: #fff; border-radius: 3px; padding: 0 4px; margin-right: 4px; }
  .detail { display: block; font-family: ui-monospace, Consolas, monospace; font-size: 10.5px; color: var(--muted); max-height: 3.2em; overflow: hidden; }
  .approval { border: 2px solid var(--unk); border-radius: 6px; padding: 8px; background: #fff; font-size: 12px; }
  .approval.risk-destructive { border-color: var(--dest); }
  .approval.risk-sensitive { border-color: var(--sens); }
  .approval.risk-reversible { border-color: var(--rev); }
  .approval .title { font-size: 13px; margin-bottom: 2px; }
  .approval .why { color: var(--muted); }
  .approval pre { margin: 6px 0; padding: 6px; background: var(--cream); border-radius: 4px; font-size: 11px; max-height: 120px; overflow: auto; white-space: pre-wrap; word-break: break-all; }
  .buttons, .controls { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .controls { padding: 6px 8px; border-top: 1px solid var(--line); font-size: 12px; }
  .controls.stopped { background: #fbe9e5; }
  .status { flex: 1; color: var(--muted); }
  form { display: flex; gap: 4px; padding: 6px; border-top: 1px solid var(--line); }
  input { flex: 1; min-width: 0; }
  .stop { color: var(--dest); font-weight: bold; }
  .character { cursor: grab; outline: none; margin-right: -10px; }
  .link { background: none; border: none; color: var(--rev); padding: 0; text-decoration: underline; cursor: pointer; }
</style>
