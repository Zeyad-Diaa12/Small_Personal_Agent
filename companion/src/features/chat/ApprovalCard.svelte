<script lang="ts">
  // One action waiting for the user's answer (ADR-0012 §4): what, why, the risk, and the
  // scopes the policy offers. Nothing runs until the user picks one.
  import { core } from "../../core/client.svelte";
  import type { Approval } from "../../core/types";
  import Icon from "../../ui/Icon.svelte";
  import { argRows, label, RISK, SCOPE } from "./format";

  let { approval: a }: { approval: Approval } = $props();
  const r = $derived(RISK[a.risk] ?? RISK.unknown);

  function respond(answer: "approve" | "reject", scope = "once") {
    core.respond(a, answer, scope).catch((err) => core.add({ kind: "error", text: "Could not answer", detail: String(err) }));
  }
</script>

<div class="approval tone-{r.tone}" role="group" aria-label="Approval needed">
  <div class="ahead">
    <Icon name="shield" size={14} />
    <span>Allow <b>{label(a.tool)}</b>?</span>
    <span class="risk">{r.label}</span>
  </div>
  <div class="abody">
    <p class="why">{a.reason}{#if a.data_egress} · {a.data_egress}{/if}</p>
    <dl>
      {#each argRows(a.arguments) as [k, v]}
        <dt>{k}</dt><dd>{v}</dd>
      {/each}
    </dl>
    <div class="actions">
      <button class="ghost" onclick={() => respond("reject")}>Reject</button>
      <span class="grow"></span>
      {#each [...a.scopes].reverse() as s, i}
        <button class:primary={i === a.scopes.length - 1} onclick={() => respond("approve", s)}>{s === "task" && (a.for_app || a.for_site) ? `Allow ${a.for_app || a.for_site} for this task` : (SCOPE[s] ?? s)}</button>
      {/each}
    </div>
  </div>
</div>

<style>
  .approval { background: #fff; border: 2px solid var(--navy); box-shadow: 3px 3px 0 var(--line); }
  .ahead { display: flex; align-items: center; gap: 8px; padding: 8px 10px; color: #fff; background: var(--unk); font-size: 13px; }
  .tone-ok .ahead { background: var(--ok); }
  .tone-rev .ahead { background: var(--rev); }
  .tone-sens .ahead { background: var(--sens); }
  .tone-dest .ahead { background: var(--dest); }
  .risk { margin-left: auto; font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; background: rgba(0, 0, 0, 0.18); padding: 2px 6px; white-space: nowrap; }
  .abody { padding: 10px 12px 12px; display: flex; flex-direction: column; gap: 8px; }
  .why { margin: 0; font-size: 12.5px; color: var(--muted); line-height: 1.45; overflow-wrap: anywhere; }
  dl { margin: 0; display: grid; grid-template-columns: max-content 1fr; gap: 4px 10px; font-size: 12px; padding: 8px 10px; background: var(--paper); }
  dt { color: var(--muted); text-transform: capitalize; }
  dd { margin: 0; font-family: "Cascadia Mono", Consolas, monospace; font-size: 11.5px; overflow-wrap: anywhere; color: var(--ink); }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 2px; }
  .grow { flex: 1; }
</style>
