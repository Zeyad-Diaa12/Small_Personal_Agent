<script lang="ts">
  // The user's profile (ADR-0036). SPA may fill in the short fields when the user tells it in a
  // chat; the long ones only the user edits, here. Each field saves when it loses focus.
  import { onMount } from "svelte";
  import { core } from "../../../core/client.svelte";
  import Icon from "../../../ui/Icon.svelte";
  import type { SettingsStore } from "../store.svelte";

  let _props: { store: SettingsStore } = $props();

  type Field = { key: string; label: string; limit: number; agent: boolean; hint: string; choices: string[]; value: string };
  const CHOICE_LABELS: Record<string, string> = { "he/him": "He / him (male)", "she/her": "She / her (female)" };
  let fields = $state<Field[]>([]);
  let saved = $state<Record<string, string>>({}); // what the core holds
  let status = $state<Record<string, "saved" | string>>({});
  let timers: Record<string, ReturnType<typeof setTimeout>> = {};

  const short = $derived(fields.filter((f) => f.agent));
  const long = $derived(fields.filter((f) => !f.agent));
  const PLACEHOLDERS: Record<string, string> = {
    name: "Sam Example", preferred_name: "Sam", job_title: "Product designer",
    location: "Cairo, Egypt", languages: "Arabic, English", interests: "Coffee, cycling, sci-fi books",
    about: "I work late, and I'm learning Rust. I keep my projects in Documents\\Code.",
    reply_style: "Short and friendly. Use bullet points for steps.",
  };

  async function load(): Promise<void> {
    const r = await core.request("profile.get");
    fields = r.fields;
    saved = Object.fromEntries(r.fields.map((f: Field) => [f.key, f.value]));
  }

  $effect(() => { if (core.connected) void load(); });
  onMount(() => core.onEvent((m, p) => {
    // SPA changed a field in a chat (or Undo, or Forget everything): show the core's values,
    // keeping whatever the user is typing in another field.
    if (m === "memory.changed" && ["profile", "undone", "cleared"].includes(p.action)) {
      void core.request("profile.get").then((r) => {
        for (const f of r.fields as Field[]) {
          const mine = fields.find((x) => x.key === f.key);
          if (mine && mine.value === saved[f.key]) mine.value = f.value;
          saved[f.key] = f.value;
        }
      });
    }
  }));

  async function save(f: Field): Promise<void> {
    if (f.value === saved[f.key]) return;
    try {
      const r = await core.request("profile.set", { key: f.key, value: f.value });
      saved[f.key] = r.value;
      f.value = r.value;
      status[f.key] = "saved";
      clearTimeout(timers[f.key]);
      timers[f.key] = setTimeout(() => { if (status[f.key] === "saved") delete status[f.key]; }, 1800);
    } catch (e) {
      status[f.key] = String((e as Error).message);
    }
  }
</script>

<p class="note top">SPA reads this at the start of every chat. You can also tell it in a chat, for example “call me Sam” or “I'm a teacher”, and it fills in the fields here.</p>

<section class="panel">
  <h2><Icon name="person" size={14} /> You</h2>
  <div class="grid">
    {#each short as f (f.key)}
      <label class:span2={f.key === "interests"}>
        <span class="head">{f.label}{#if status[f.key] === "saved"}<span class="ok"><Icon name="check" size={10} /> Saved</span>{/if}</span>
        {#if f.choices.length}
          <select bind:value={f.value} onchange={() => save(f)}>
            <option value="">Not set</option>
            {#each f.choices as c}<option value={c}>{CHOICE_LABELS[c] ?? c}</option>{/each}
          </select>
        {:else}
          <input bind:value={f.value} maxlength={f.limit} placeholder={PLACEHOLDERS[f.key] ?? ""}
            onblur={() => save(f)} onkeydown={(e) => { if (e.key === "Enter") (e.currentTarget as HTMLInputElement).blur(); }} />
        {/if}
        {#if status[f.key] && status[f.key] !== "saved"}<small class="err">{status[f.key]}</small>{:else if f.hint}<small>{f.hint}</small>{/if}
      </label>
    {/each}
  </div>
</section>

<section class="panel">
  <h2><Icon name="shield" size={14} /> Only you can change these</h2>
  <p class="note">SPA follows them in every chat, so no web page or file it reads can change them, and SPA can't either.</p>
  <div class="grid">
    {#each long as f (f.key)}
      <label class="span2">
        <span class="head">{f.label}{#if status[f.key] === "saved"}<span class="ok"><Icon name="check" size={10} /> Saved</span>{/if}<span class="count">{f.value.length}/{f.limit}</span></span>
        <textarea bind:value={f.value} maxlength={f.limit} rows={f.key === "about" ? 4 : 2} placeholder={PLACEHOLDERS[f.key] ?? ""} onblur={() => save(f)}></textarea>
        {#if status[f.key] && status[f.key] !== "saved"}<small class="err">{status[f.key]}</small>{/if}
      </label>
    {/each}
  </div>
</section>

<p class="note">Passwords, keys and card numbers are never saved. To clear everything SPA knows about you, use Forget everything under Memory &amp; chats.</p>

<style>
  .head { display: flex; align-items: baseline; gap: 8px; }
  .ok { display: inline-flex; align-items: center; gap: 3px; font-size: 11px; font-weight: 700; color: var(--ok); }
  .count { margin-left: auto; font-size: 11px; font-weight: 400; color: var(--muted); font-variant-numeric: tabular-nums; }
  textarea { resize: vertical; min-height: 44px; font: inherit; font-weight: 400; line-height: 1.45; }
  small.err { color: var(--dest); }
</style>
