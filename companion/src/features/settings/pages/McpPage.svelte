<script lang="ts">
  // The user's MCP servers (ADR-0011, ADR-0031): programs SPA starts, or URLs on this computer
  // or remote. Keys and headers go to the core's secret store and never come back here: the
  // page only learns which ones are set. Sign-in opens the browser, only when the user asks.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);
  const coreState = $derived(store.coreState);

  type Kind = "env" | "header";
  type SecretInfo = { env: string[]; header: string[]; signed_in: boolean };
  let secrets = $state<Record<string, SecretInfo>>({});
  let signIn = $state<Record<string, { state: string; detail?: string }>>({});
  let modes = $state<Record<string, "program" | "url">>({});
  let confirming = $state<Record<string, string>>({}); // server id -> host waiting for an OK
  let acknowledged = $state<Record<string, string>>({}); // server id -> host the user accepted
  let drafts = $state<Record<string, { key: string; value: string }>>({});
  let values = $state<Record<string, string>>({});
  let busy = $state("");
  let message = $state<Record<string, string>>({});

  const saved = $derived.by(() => {
    try {
      return new Map<string, any>((JSON.parse(store.original).mcp_servers ?? []).map((m: any) => [m.id, m]));
    } catch {
      return new Map<string, any>();
    }
  });

  function host(url: string): string {
    try {
      return new URL(url.trim()).hostname.replace(/^\[|\]$/g, "").toLowerCase();
    } catch {
      return "";
    }
  }
  function isLoopback(h: string): boolean {
    return h === "localhost" || h.endsWith(".localhost") || h === "::1" || /^127\.\d+\.\d+\.\d+$/.test(h);
  }
  const remoteHost = (m: any) => (m.url && !m.command && host(m.url) && !isLoopback(host(m.url)) ? host(m.url) : "");
  const mode = (m: any) => modes[m.id] ?? (m.url && !m.command ? "url" : "program");

  function urlProblem(m: any): string {
    if (!m.url || m.command) return "";
    const h = host(m.url);
    if (!h || !/^https?:\/\//i.test(m.url.trim())) return "Use an http:// or https:// address.";
    if (/^http:/i.test(m.url.trim()) && !isLoopback(h)) return `${h} is not this computer, so its address must start with https://.`;
    return "";
  }

  // A remote server connects only after the user said yes to its host, once.
  function needsOk(m: any): boolean {
    const h = remoteHost(m);
    if (!h) return false;
    const before = saved.get(m.id);
    const wasOn = before && before.enabled && remoteHost(before) === h;
    return !wasOn && acknowledged[m.id] !== h;
  }
  function setEnabled(m: any, on: boolean): void {
    if (on && needsOk(m)) confirming[m.id] = remoteHost(m);
    else m.enabled = on;
  }
  function urlChanged(m: any): void {
    if (m.enabled && needsOk(m)) {
      m.enabled = false;
      confirming[m.id] = remoteHost(m);
    }
  }
  function accept(m: any): void {
    acknowledged[m.id] = confirming[m.id];
    delete confirming[m.id];
    m.enabled = true;
  }

  function setMode(m: any, to: "program" | "url"): void {
    modes[m.id] = to;
    if (to === "url") {
      m.command = "";
      m.args = [];
    } else {
      m.url = "";
      m.auth = "none";
    }
  }

  async function loadSecrets(): Promise<void> {
    secrets = await core.request("mcp.secrets").catch(() => ({}));
  }
  async function refreshState(): Promise<void> {
    store.coreState = await core.request("state.get").catch(() => store.coreState);
  }

  async function setValue(m: any, kind: Kind, key: string, value: string): Promise<boolean> {
    busy = `${m.id}/${kind}/${key}`;
    try {
      await core.request("mcp.set_secret", { server: m.id, kind, key, value });
      await loadSecrets();
      message[m.id] = "";
      return true;
    } catch (e) {
      message[m.id] = String((e as Error).message);
      return false;
    } finally {
      busy = "";
    }
  }

  async function addKey(m: any, kind: Kind): Promise<void> {
    const d = drafts[`${m.id}/${kind}`];
    const key = d?.key.trim() ?? "";
    const list: string[] = kind === "env" ? m.env_keys : m.header_keys;
    if (!key || !d.value || list.includes(key)) return;
    if (await setValue(m, kind, key, d.value)) {
      list.push(key);
      drafts[`${m.id}/${kind}`] = { key: "", value: "" };
    }
  }

  async function removeKey(m: any, kind: Kind, i: number): Promise<void> {
    const list: string[] = kind === "env" ? m.env_keys : m.header_keys;
    list.splice(i, 1);
  }

  async function startSignIn(m: any): Promise<void> {
    signIn[m.name] = { state: "waiting" };
    try {
      await core.request("mcp.sign_in", { server: m.id });
    } catch (e) {
      signIn[m.name] = { state: "failed", detail: String((e as Error).message) };
    }
  }
  async function signOut(m: any): Promise<void> {
    await core.request("mcp.sign_out", { server: m.id }).catch(() => {});
    delete signIn[m.name];
    await loadSecrets();
  }

  function addServer(): void {
    const id = crypto.randomUUID();
    s.mcp_servers.push({ id, name: `server${s.mcp_servers.length + 1}`, command: "", args: [], url: "", enabled: true,
      trusted_for_auto: false, env_keys: [], header_keys: [], auth: "none" });
  }

  onMount(() => {
    loadSecrets();
    return core.onEvent((method, p: any) => {
      if (method === "mcp.sign_in") {
        signIn[p.server] = { state: p.state, detail: p.detail };
        if (p.state === "done") loadSecrets();
      }
      if (method === "settings.changed") loadSecrets();
      if (method === "mcp.connected" || method === "mcp.error") refreshState();
    });
  });

  const STATE: Record<string, string> = { connected: "connected", error: "error", sign_in: "sign in needed" };
</script>

{#snippet keys(m: any, kind: Kind)}
  {@const list = kind === "env" ? m.env_keys : m.header_keys}
  {@const set = secrets[m.id]?.[kind] ?? []}
  {@const draftKey = `${m.id}/${kind}`}
  <div class="keys span2">
    <div class="keys-head">
      <b>{kind === "env" ? "Environment variables" : "Headers"}</b>
      <small>{kind === "env" ? "For API keys and settings the program reads, such as GITHUB_TOKEN." : "Sent with every request, such as Authorization: Bearer …"} Values are kept encrypted for your Windows account and never shown again.</small>
    </div>
    {#if !saved.has(m.id)}
      <p class="note top">Save this server first, then add {kind === "env" ? "variables" : "headers"}.</p>
    {:else}
      <ul class="keylist">
        {#each list as key, i (key)}
          {@const k = `${m.id}/${kind}/${key}`}
          <li>
            <code>{key}</code>
            <input type="password" autocomplete="off" placeholder={set.includes(key) ? "saved · type to replace" : "not set"} bind:value={values[k]} aria-label={`Value of ${key}`} />
            <button class="ghost" disabled={!values[k] || busy === k} onclick={async () => { if (await setValue(m, kind, key, values[k])) values[k] = ""; }}>Save</button>
            <button class="ghost icon" aria-label={`Remove ${key}`} title="Remove" onclick={() => removeKey(m, kind, i)}><Icon name="trash" size={12} /></button>
          </li>
        {/each}
      </ul>
      <form class="keyadd" onsubmit={(e) => { e.preventDefault(); addKey(m, kind); }}>
        <input placeholder={kind === "env" ? "NAME" : "Header-Name"} bind:value={() => drafts[draftKey]?.key ?? "", (v) => (drafts[draftKey] = { value: drafts[draftKey]?.value ?? "", key: v })} aria-label="Name" />
        <input type="password" autocomplete="off" placeholder="value" bind:value={() => drafts[draftKey]?.value ?? "", (v) => (drafts[draftKey] = { key: drafts[draftKey]?.key ?? "", value: v })} aria-label="Value" />
        <button class="ghost" disabled={!drafts[draftKey]?.key?.trim() || !drafts[draftKey]?.value}><Icon name="plus" size={12} /> Add</button>
      </form>
    {/if}
  </div>
{/snippet}

{#each s.mcp_servers as m, i (m.id)}
  {@const st = coreState?.mcp?.[m.name]}
  {@const rh = remoteHost(m)}
  {@const problem = urlProblem(m)}
  {@const si = signIn[m.name]}
  <section class="panel">
    <div class="panel-top">
      <h2><Icon name="plug" size={14} /> <span class="name">{m.name || "New server"}</span></h2>
      <div class="top-right">
        <span class="chip kind" class:remote={!!rh}>{mode(m) === "program" ? "Program on this computer" : rh ? `Remote · ${rh}` : "URL on this computer"}</span>
        <span class="chip {m.enabled ? (st?.state ?? 'idle') : 'off'}">{m.enabled ? (STATE[st?.state] ?? "not started") : "off"}</span>
        <Switch on={m.enabled} set={(v) => setEnabled(m, v)} label={`Use ${m.name}`} />
      </div>
    </div>

    {#if confirming[m.id]}
      <div class="confirm" role="alert">
        <p><b>Connect to {confirming[m.id]}?</b> What SPA gives this server's tools, including text from your files or chats, leaves this computer and goes to {confirming[m.id]}. Only connect to services you trust.</p>
        <div class="confirm-actions">
          <button class="ghost" onclick={() => delete confirming[m.id]}>Cancel</button>
          <button class="primary" onclick={() => accept(m)}>Connect</button>
        </div>
      </div>
    {/if}

    <div class="grid">
      <label>Name<input bind:value={m.name} /></label>
      <div class="howto">
        <span class="lbl-sm">Runs as</span>
        <div class="seg small" role="group" aria-label="How the server runs">
          <button class:on={mode(m) === "program"} onclick={() => setMode(m, "program")}>Program</button>
          <button class:on={mode(m) === "url"} onclick={() => setMode(m, "url")}>URL</button>
        </div>
      </div>

      {#if mode(m) === "program"}
        <label class="span2">Command<input bind:value={m.command} placeholder="npx" /></label>
        <label class="span2">Arguments <small>one per line</small>
          <textarea rows="2" value={m.args.join("\n")} oninput={(e) => (m.args = e.currentTarget.value.split("\n").filter(Boolean))}></textarea></label>
        {@render keys(m, "env")}
      {:else}
        <label class="span2">URL <small>https:// for remote services; http:// only on this computer</small>
          <input bind:value={m.url} onchange={() => urlChanged(m)} placeholder="https://mcp.example.com/mcp" class:bad={!!problem} /></label>
        {#if problem}<p class="note err span2">{problem}</p>{/if}
        {#if rh && !problem}
          <p class="note remote-note span2"><Icon name="info" size={12} /> Remote: what SPA sends to this server's tools leaves this computer and goes to <b>{rh}</b>.</p>
        {/if}
        {@render keys(m, "header")}
        <div class="keys span2">
          <div class="keys-head">
            <b>Sign-in</b>
            <small>For services that ask you to sign in with your account in the browser (OAuth).</small>
          </div>
          <div class="signin">
            <div class="seg small" role="group" aria-label="Sign-in">
              <button class:on={m.auth !== "oauth"} onclick={() => (m.auth = "none")}>None</button>
              <button class:on={m.auth === "oauth"} onclick={() => (m.auth = "oauth")}>Sign in with browser</button>
            </div>
            {#if m.auth === "oauth"}
              {#if !saved.has(m.id) || saved.get(m.id)?.auth !== "oauth" || saved.get(m.id)?.url !== m.url}
                <span class="muted small">Save first, then sign in.</span>
              {:else if secrets[m.id]?.signed_in}
                <span class="chip connected">signed in</span>
                <button class="ghost" onclick={() => signOut(m)}>Sign out</button>
              {:else if si?.state === "waiting"}
                <span class="chip warn">finish in your browser…</span>
              {:else}
                <button class="primary" onclick={() => startSignIn(m)}>Sign in</button>
              {/if}
            {/if}
          </div>
          {#if si?.state === "failed"}<p class="note err">{si.detail}</p>{/if}
        </div>
      {/if}

      <div class="inline span2">
        <Switch on={m.trusted_for_auto} set={(v) => (m.trusted_for_auto = v)} label="Trusted in Auto mode" />
        <span>Trusted in Auto mode <small>its tools have no risk level, so Auto mode asks before them unless you trust this server</small></span>
      </div>
    </div>
    {#if message[m.id]}<p class="note err">{message[m.id]}</p>{/if}
    {#if st?.detail && m.enabled && st.state !== "sign_in"}<p class="note" class:err={st.state === "error"}>{st.detail}</p>{/if}
    <div class="row-end"><button class="ghost" onclick={() => { delete confirming[m.id]; s.mcp_servers.splice(i, 1); }}><Icon name="trash" size={12} /> Remove server</button></div>
  </section>
{:else}
  <section class="panel none">
    <h2><Icon name="plug" size={14} /> No servers yet</h2>
    <p class="note top">An MCP server gives SPA more tools, such as your calendar or a code host. It can be a program on this computer or a remote one at an https address. SPA asks before it uses a new server's tools.</p>
    <div class="row-start"><button class="primary" onclick={addServer}><Icon name="plus" size={12} /> Add a server</button></div>
  </section>
{/each}
{#if s.mcp_servers.length}<button onclick={addServer}><Icon name="plus" size={12} /> Add server</button>{/if}

<style>
  .chip { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; padding: 3px 8px; background: var(--cream); color: var(--muted); white-space: nowrap; }
  .chip.connected { background: #e3f1e5; color: var(--ok); }
  .chip.error { background: #fbe9e5; color: var(--dest); }
  .chip.sign_in, .chip.warn { background: #fbf1d9; color: #8a5a00; }
  .chip.kind { text-transform: none; letter-spacing: 0; font-weight: 600; color: var(--ink); max-width: 22em; overflow: hidden; text-overflow: ellipsis; }
  .chip.kind.remote { background: var(--navy); color: var(--cream); }
  .top-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
  .name { overflow-wrap: anywhere; }
  .howto { display: flex; flex-direction: column; align-items: flex-start; gap: 5px; }
  .lbl-sm { font-size: 12.5px; font-weight: 600; color: var(--ink); }
  .note.err { color: var(--dest); }
  .note.span2 { margin: -4px 0 0; }
  .remote-note { color: var(--ink); }
  .remote-note :global(svg) { display: inline-block; vertical-align: -1px; margin-right: 4px; }
  input.bad { border-color: var(--dest); }
  .confirm { margin: 10px 0 2px; padding: 12px 14px; border: 2px solid var(--gold); background: #fbf1d9; font-size: 13px; line-height: 1.5; }
  .confirm p { margin: 0; }
  .confirm-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 10px; }
  .keys { display: flex; flex-direction: column; gap: 8px; padding-top: 10px; border-top: 2px solid var(--cream); }
  .keys-head { display: flex; flex-direction: column; gap: 2px; }
  .keys-head b { font-size: 12.5px; }
  .keys-head small { color: var(--muted); font-size: 12px; line-height: 1.45; }
  .keylist { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
  .keylist li, .keyadd { display: grid; grid-template-columns: minmax(0, 12em) minmax(0, 1fr) auto auto; gap: 8px; align-items: center; }
  .keyadd { grid-template-columns: minmax(0, 12em) minmax(0, 1fr) auto; }
  .keylist code { font-size: 12px; overflow-wrap: anywhere; }
  .icon { padding: 6px 8px; }
  .signin { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .none { display: grid; gap: 8px; padding-block: 20px; }
  .none h2 { margin: 0; }
  .row-start { margin-top: 6px; }
  .small { font-size: 12px; }
  @container page (max-width: 600px) {
    .keylist li { grid-template-columns: minmax(0, 1fr) auto auto; }
    .keylist li input { grid-column: 1 / -1; grid-row: 2; }
    .keyadd { grid-template-columns: minmax(0, 1fr); }
  }
</style>
