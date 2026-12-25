<script lang="ts">
  // Encrypted environment variables or HTTP headers for a configured MCP server (ADR-0031).
  import Icon from "../../../ui/Icon.svelte";
  import type { SecretKind } from "./mcpLogic";

  let {
    server,
    kind,
    isSaved,
    setKeys,
    draft,
    values,
    busy,
    onSetValue,
    onAddKey,
    onRemoveKey,
    onDraftChange,
    onValueChange,
  }: {
    server: any;
    kind: SecretKind;
    isSaved: boolean;
    setKeys: string[];
    draft: { key: string; value: string } | undefined;
    values: Record<string, string>;
    busy: string;
    onSetValue: (server: any, kind: SecretKind, key: string, value: string) => Promise<boolean>;
    onAddKey: (server: any, kind: SecretKind) => Promise<void>;
    onRemoveKey: (server: any, kind: SecretKind, index: number) => Promise<void>;
    onDraftChange: (serverId: string, kind: SecretKind, draft: { key: string; value: string }) => void;
    onValueChange: (cacheKey: string, value: string) => void;
  } = $props();

  const list = $derived<string[]>(kind === "env" ? server.env_keys : server.header_keys);
</script>

<div class="keys span2">
  <div class="keys-head">
    <b>{kind === "env" ? "Environment variables" : "Headers"}</b>
    <small>{kind === "env" ? "For API keys and settings the program reads, such as GITHUB_TOKEN." : "Sent with every request, such as Authorization: Bearer …"} Values are kept encrypted for your Windows account and never shown again.</small>
  </div>
  {#if !isSaved}
    <p class="note top">Save this server first, then add {kind === "env" ? "variables" : "headers"}.</p>
  {:else}
    <ul class="keylist">
      {#each list as key, i (key)}
        {@const k = `${server.id}/${kind}/${key}`}
        <li>
          <code>{key}</code>
          <input
            type="password"
            autocomplete="off"
            placeholder={setKeys.includes(key) ? "saved · type to replace" : "not set"}
            value={values[k] ?? ""}
            oninput={(e) => onValueChange(k, e.currentTarget.value)}
            aria-label={`Value of ${key}`}
          />
          <button
            class="ghost"
            disabled={!values[k] || busy === k}
            onclick={async () => {
              if (await onSetValue(server, kind, key, values[k])) onValueChange(k, "");
            }}
          >Save</button>
          <button class="ghost icon" aria-label={`Remove ${key}`} title="Remove" onclick={() => onRemoveKey(server, kind, i)}><Icon name="trash" size={12} /></button>
        </li>
      {/each}
    </ul>
    <form class="keyadd" onsubmit={(e) => { e.preventDefault(); void onAddKey(server, kind); }}>
      <input
        placeholder={kind === "env" ? "NAME" : "Header-Name"}
        value={draft?.key ?? ""}
        oninput={(e) => onDraftChange(server.id, kind, { value: draft?.value ?? "", key: e.currentTarget.value })}
        aria-label="Name"
      />
      <input
        type="password"
        autocomplete="off"
        placeholder="value"
        value={draft?.value ?? ""}
        oninput={(e) => onDraftChange(server.id, kind, { key: draft?.key ?? "", value: e.currentTarget.value })}
        aria-label="Value"
      />
      <button class="ghost" disabled={!draft?.key?.trim() || !draft?.value}><Icon name="plus" size={12} /> Add</button>
    </form>
  {/if}
</div>

<style>
  .keys { display: flex; flex-direction: column; gap: 8px; padding-top: 10px; border-top: 2px solid var(--cream); }
  .keys-head { display: flex; flex-direction: column; gap: 2px; }
  .keys-head b { font-size: 12.5px; }
  .keys-head small { color: var(--muted); font-size: 12px; line-height: 1.45; }
  .keylist { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
  .keylist li, .keyadd { display: grid; grid-template-columns: minmax(0, 12em) minmax(0, 1fr) auto auto; gap: 8px; align-items: center; }
  .keyadd { grid-template-columns: minmax(0, 12em) minmax(0, 1fr) auto; }
  .keylist code { font-size: 12px; overflow-wrap: anywhere; }
  .icon { padding: 6px 8px; }

  @container page (max-width: 600px) {
    .keylist li { grid-template-columns: minmax(0, 1fr) auto auto; }
    .keylist li input { grid-column: 1 / -1; grid-row: 2; }
    .keyadd { grid-template-columns: minmax(0, 1fr); }
  }
</style>
