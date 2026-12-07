<script lang="ts">
  // Where the model runs (ADR-0043): this computer, OpenRouter (an API key) or the user's
  // ChatGPT plan (Sign in with ChatGPT). Nothing leaves the computer until the user picks a
  // cloud model and confirms what goes with it. Like the rest of the Model page, a choice
  // applies at once. Keys go to the core's secret store and never come back here.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import type { SettingsStore } from "../store.svelte";

  type Provider = "openrouter" | "chatgpt";
  type Where = "" | Provider;
  type CloudStatus = {
    provider: Where; label: string;
    openrouter: { has_key: boolean };
    chatgpt: { signed_in: boolean; account: string; usage_page: string };
  };
  type CloudModel = { id: string; name: string; context?: number; images?: boolean; free?: boolean };

  let { store }: { store: SettingsStore } = $props();
  const s = $derived(store.s);
  const NAME: Record<Provider, string> = { openrouter: "OpenRouter", chatgpt: "ChatGPT plan" };

  let status = $state<CloudStatus>();
  let tab = $state<Where>("");
  let keyDraft = $state("");
  let models = $state<Record<Provider, CloudModel[] | null>>({ openrouter: null, chatgpt: null });
  let filter = $state("");
  let picked = $state<Record<Provider, string>>({ openrouter: "", chatgpt: "" });
  let confirming = $state<Provider | null>(null);
  let busy = $state("");
  let error = $state("");
  let signIn = $state<{ state: string; detail?: string } | null>(null);

  const active = $derived<Where>(s.cloud?.provider ?? "");
  const ready = (p: Provider) => (p === "openrouter" ? status?.openrouter.has_key : status?.chatgpt.signed_in) ?? false;
  const shown = $derived.by(() => {
    if (tab === "") return [];
    const q = filter.trim().toLowerCase();
    const list = models[tab] ?? [];
    return (q ? list.filter((m) => `${m.name} ${m.id}`.toLowerCase().includes(q)) : list).slice(0, 80);
  });
  const k = (n?: number) =>
    !n ? "" : n >= 1e6 ? `${+(n / 1e6).toFixed(1)}M tokens` : `${Math.round(n / 1000)}k tokens`;

  async function loadStatus(): Promise<void> {
    try {
      status = await core.request<CloudStatus>("cloud.status");
    } catch (e) {
      error = (e as Error).message;
    }
  }

  $effect(() => {
    if (core.connected) void loadStatus();
  });

  onMount(() => {
    tab = (s.cloud?.provider ?? "") as Where;
    picked = { openrouter: s.cloud?.openrouter_model ?? "", chatgpt: s.cloud?.chatgpt_model ?? "" };
    return core.onEvent((m, p: any) => {
      if (m === "cloud.changed") status = p as CloudStatus;
      if (m === "settings.changed") void loadStatus();
      if (m === "cloud.sign_in") signIn = p.state === "done" ? null : { state: p.state, detail: p.detail };
    });
  });

  /** Save a change to the cloud settings at once, like other choices on this page. */
  async function apply(patch: Record<string, unknown>): Promise<boolean> {
    if (store.dirty) {
      error = "Save or discard your other changes first.";
      return false;
    }
    error = "";
    Object.assign(s.cloud, patch);
    await store.save();
    if (store.error) {
      error = store.error;
      store.discard(); // nothing else was being edited, so this only drops the refused change
      return false;
    }
    return true;
  }

  async function step(label: string, run: () => Promise<unknown>): Promise<void> {
    busy = label;
    error = "";
    try {
      await run();
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = "";
    }
  }

  const saveKey = () => step("key", async () => {
    await core.request("cloud.set_key", { provider: "openrouter", value: keyDraft });
    keyDraft = "";
    await loadStatus();
  });
  const removeKey = () => step("key", async () => {
    if (active === "openrouter") await apply({ provider: "" });
    await core.request("cloud.delete_key", { provider: "openrouter" });
    await loadStatus();
  });
  const loadModels = (p: Provider) => step("models", async () => {
    models[p] = (await core.request<{ models: CloudModel[] }>("cloud.models", { provider: p })).models;
  });
  const startSignIn = () => step("sign_in", async () => {
    signIn = { state: "waiting" };
    await core.request("cloud.sign_in");
  });
  const signOut = () => step("sign_out", async () => {
    if (active === "chatgpt") await apply({ provider: "" });
    await core.request("cloud.sign_out");
    models.chatgpt = null;
    await loadStatus();
  });

  function choose(p: Provider, m: CloudModel): void {
    picked[p] = m.id;
    if (p === "openrouter" && active === "openrouter") void apply({ openrouter_model: m.id, openrouter_context: m.context ?? 0 });
    if (p === "chatgpt" && active === "chatgpt") void apply({ chatgpt_model: m.id });
  }

  async function useCloud(p: Provider): Promise<void> {
    const row = models[p]?.find((m) => m.id === picked[p]);
    const patch: Record<string, unknown> = { provider: p };
    if (p === "openrouter") Object.assign(patch, { openrouter_model: picked[p], openrouter_context: row?.context ?? s.cloud.openrouter_context });
    else patch.chatgpt_model = picked[p];
    if (await apply(patch)) confirming = null;
  }

  const setImages = (p: Provider, on: boolean) => apply({ images: { ...s.cloud.images, [p]: on } });
</script>

<section class="panel cloud" aria-labelledby="where-title">
  <h2 id="where-title">Where the model runs</h2>
  <p class="note top">
    On this computer, nothing you do leaves it. A cloud model is usually stronger and faster, but while
    you use it, your chats and what SPA reads for you go to that service.
  </p>

  <div class="seg where" role="tablist" aria-label="Where the model runs">
    <button role="tab" aria-selected={tab === ""} class:on={tab === ""} onclick={() => (tab = "")}>
      <Icon name="cpu" size={11} /> This computer{#if active === ""}<span class="inuse">in use</span>{/if}
    </button>
    {#each ["openrouter", "chatgpt"] as const as p (p)}
      <button role="tab" aria-selected={tab === p} class:on={tab === p} onclick={() => { tab = p; filter = ""; }}>
        <Icon name="globe" size={11} /> {NAME[p]}{#if active === p}<span class="inuse">in use</span>{/if}
      </button>
    {/each}
  </div>

  {#if tab === ""}
    {#if active}
      <div class="field">
        <div class="lbl">
          <b>Use the model on this computer again</b>
          <small>{status?.label || "A cloud model"} is in use. The local model starts again, and nothing leaves this computer.</small>
        </div>
        <button class="primary" disabled={!!busy || store.saving} onclick={() => apply({ provider: "" })}>Switch back</button>
      </div>
    {:else}
      <p class="note">The model below runs on this computer. Choose a cloud service above to use one of its models instead.</p>
    {/if}
  {:else}
    {@const p = tab}
    {#if active === p}
      <div class="now">
        <span class="led" class:ok={core.model.state === "ready"}></span>
        <div><b>{status?.label || NAME[p]}</b>
          <small>{core.model.state === "ready" ? "In use now. The model on this computer is stopped." : core.model.detail}</small></div>
      </div>
    {/if}
    <!-- Setting the service up: an API key, or signing in. -->
    {#if p === "openrouter"}
      <div class="field">
        <div class="lbl">
          <b>OpenRouter key</b>
          <small>One key reaches hundreds of models, Claude and Gemini included. Create it at openrouter.ai/keys; SPA keeps it encrypted on this computer.</small>
        </div>
        {#if status?.openrouter.has_key}
          <div class="inline"><span class="saved"><Icon name="check" size={11} /> Key saved</span>
            <button class="ghost" disabled={!!busy} onclick={removeKey}>Remove</button></div>
        {:else}
          <form class="inline" onsubmit={(e) => { e.preventDefault(); void saveKey(); }}>
            <input type="password" autocomplete="off" spellcheck="false" placeholder="sk-or-…" aria-label="OpenRouter key" bind:value={keyDraft} />
            <button class="primary" disabled={!keyDraft.trim() || !!busy}>Save key</button>
          </form>
        {/if}
      </div>
    {:else}
      <div class="field">
        <div class="lbl">
          <b>Your ChatGPT plan</b>
          {#if status?.chatgpt.signed_in}
            <small>Signed in{status.chatgpt.account ? ` as ${status.chatgpt.account}` : ""}. SPA uses your plan's allowance, shared with ChatGPT; see it at <span class="mono">chatgpt.com/settings/usage</span>.</small>
          {:else}
            <small>SPA uses the models your ChatGPT plan includes. Signing in opens your browser; SPA never sees your password.</small>
          {/if}
        </div>
        {#if status?.chatgpt.signed_in}
          <button class="ghost" disabled={!!busy} onclick={signOut}>Sign out</button>
        {:else}
          <button class="primary" disabled={!!busy || signIn?.state === "waiting"} onclick={startSignIn}>
            {signIn?.state === "waiting" ? "Waiting for the browser…" : "Sign in with ChatGPT"}</button>
        {/if}
      </div>
      {#if signIn?.state === "failed"}<p class="err" role="alert">{signIn.detail}</p>{/if}
    {/if}

    <!-- Choosing the model. -->
    {#if ready(p)}
      <div class="field stack">
        <div class="lbl">
          <b>Model</b>
          <small>{picked[p] ? `Chosen: ${picked[p]}.` : "Load the list, then pick one."}{p === "openrouter" ? " Only models that can use tools are listed." : ""}</small>
        </div>
        {#if models[p]}
          {#if (models[p]?.length ?? 0) > 8}
            <label class="search"><Icon name="search" size={11} /><input type="search" placeholder="Find a model" aria-label="Find a model" bind:value={filter} /></label>
          {/if}
          <ul class="mlist" role="listbox" aria-label="{NAME[p]} models">
            {#each shown as m (m.id)}
              <li role="option" aria-selected={picked[p] === m.id}>
                <button class:on={picked[p] === m.id} onclick={() => choose(p, m)}>
                  <b>{m.name}</b>
                  <span class="mono">{m.id}</span>
                  <span class="tags">
                    {#if m.context}<span>{k(m.context)}</span>{/if}
                    {#if m.images}<span>Sees images</span>{/if}
                    {#if m.free}<span>Free</span>{/if}
                  </span>
                </button>
              </li>
            {:else}
              <li class="none">No model matches.</li>
            {/each}
          </ul>
        {:else}
          <button class="ghost" disabled={!!busy} onclick={() => loadModels(p)}>
            <Icon name="refresh" size={11} /> {busy === "models" ? "Loading…" : "Load the model list"}</button>
        {/if}
      </div>

      <div class="field">
        <div class="lbl">
          <b>Send images</b>
          <small>Off: screenshots never leave this computer, and the model reads windows as text. On: the model can look at screenshots too.</small>
        </div>
        <Switch on={!!s.cloud.images?.[p]} set={(v) => setImages(p, v)} label="Send images to {NAME[p]}" />
      </div>
      {#if p === "openrouter"}
        <div class="field">
          <div class="lbl">
            <b>Only providers that keep no data</b>
            <small>OpenRouter sends each request only to providers that do not store it. A few models are then unavailable.</small>
          </div>
          <Switch on={s.cloud.zdr} set={(v) => apply({ zdr: v })} label="Only providers that keep no data" />
        </div>
      {/if}

      {#if active !== p}
        {#if confirming === p}
          <div class="confirm" role="alertdialog" aria-labelledby="confirm-title">
            <b id="confirm-title">Use {picked[p]} through {NAME[p]}?</b>
            <p>Your chats, what SPA reads for you (files, pages, windows) and your About you profile go to {p === "openrouter" ? "OpenRouter and the model's provider" : "OpenAI"} while this model is in use. {s.cloud.images?.[p] ? "Screenshots go too." : "Screenshots stay here."} The model on this computer stops until you switch back.</p>
            <div class="inline">
              <button class="primary" disabled={store.saving} onclick={() => useCloud(p)}>Use {NAME[p]}</button>
              <button class="ghost" onclick={() => (confirming = null)}>Cancel</button>
            </div>
          </div>
        {:else}
          <div class="row-end">
            <button class="primary" disabled={!picked[p] || !!busy} onclick={() => (confirming = p)}>Use this model</button>
          </div>
        {/if}
      {/if}
    {/if}
    {#if p === "openrouter"}
      <p class="note">Claude and Gemini subscriptions cannot be used here: Anthropic and Google allow them only in their own apps. Their models are on OpenRouter.</p>
    {/if}
  {/if}
  {#if error}<p class="err" role="alert">{error}</p>{/if}
</section>

<style>
  .cloud h2 { margin-bottom: 2px; }
  .where { margin: 12px 0 4px; }
  .where button { display: inline-flex; align-items: center; gap: 6px; }
  .inuse { font-size: 10.5px; font-weight: 700; padding: 0 5px; background: var(--gold); color: var(--navy); }
  .where button.on .inuse { background: var(--cream); }
  .now { display: flex; align-items: center; gap: 10px; margin-top: 12px; padding: 9px 12px; background: var(--paper); border: 2px solid var(--line); }
  .now div { display: grid; gap: 1px; min-width: 0; }
  .now b { font-size: 13px; color: var(--navy); overflow-wrap: anywhere; }
  .now small { font-size: 12px; color: var(--muted); }
  .saved { display: inline-flex; align-items: center; gap: 5px; font-size: 12.5px; font-weight: 600; color: var(--ok); }
  .inline input[type="password"] { width: 220px; }
  .search { flex-direction: row !important; align-items: center; gap: 8px !important; max-width: 320px; padding-left: 10px; border: 2px solid var(--line); background: var(--surface-raised); color: var(--muted); }
  .search:focus-within { border-color: var(--navy); }
  .search input { flex: 1; border: 0; padding-left: 0; background: transparent; }
  .search input:focus-visible { outline: none; }
  .mlist { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; max-height: 280px; overflow-y: auto; }
  .mlist button { width: 100%; display: grid; grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: "name tags" "id tags"; gap: 2px 12px; text-align: left; padding: 8px 11px; background: var(--paper); border: 2px solid var(--cream); font-weight: 400; }
  .mlist button:hover { border-color: var(--line); }
  .mlist button.on { border-color: var(--navy); background: var(--surface-raised); }
  .mlist b { grid-area: name; font-size: 13px; color: var(--navy); }
  .mlist .mono { grid-area: id; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tags { grid-area: tags; display: flex; gap: 4px; align-items: center; flex-wrap: wrap; justify-content: flex-end; }
  .tags span { font-size: 10.5px; font-weight: 600; padding: 1px 6px; background: var(--cream); color: var(--ink); }
  .none { color: var(--muted); font-size: 12.5px; padding: 6px 0; }
  .confirm { margin-top: 12px; padding: 12px 14px; border: 2px solid var(--navy); background: var(--gold-soft); display: grid; gap: 8px; }
  .confirm b { color: var(--navy); font-size: 13.5px; }
  .confirm p { margin: 0; font-size: 12.5px; line-height: 1.5; max-width: 72ch; }
  .row-end { padding-top: 12px; border-top: 2px solid var(--cream); }
  .err { margin: 8px 0 0; color: var(--dest); font-size: 12.5px; }
</style>
