<script lang="ts">
  // Exact local return address for "Your own app" OAuth setup with copy button (ADR-0078).
  import Icon from "../../../ui/Icon.svelte";
  import Switch from "../controls/Switch.svelte";
  import { redirectUriFor, type RedirectHost } from "./ownApp";

  let {
    redirectHost,
    offeredUris,
    allowLocalhostSwitch = false,
    onChangeHost,
  }: {
    redirectHost: RedirectHost;
    offeredUris?: readonly string[];
    allowLocalhostSwitch?: boolean;
    onChangeHost?: (host: RedirectHost) => void;
  } = $props();

  let copied = $state(false);
  let copyTimer: ReturnType<typeof setTimeout> | undefined;
  let copyError = $state("");

  const uri = $derived(redirectUriFor(redirectHost, offeredUris));

  async function copyUri(): Promise<void> {
    copyError = "";
    try {
      await navigator.clipboard.writeText(uri);
      copied = true;
      clearTimeout(copyTimer);
      copyTimer = setTimeout(() => (copied = false), 2000);
    } catch {
      copyError = "Select the address above and copy it.";
    }
  }
</script>

<div class="return-addr">
  <span class="field-lbl">Return address</span>
  <div class="addr-row">
    <code class="mono addr">{uri}</code>
    <button type="button" class="ghost copy-btn" onclick={copyUri}>
      <Icon name={copied ? "check" : "copy"} size={12} />
      <span>{copied ? "Copied" : "Copy"}</span>
    </button>
  </div>
  <small class="muted">Add this exact address in the app you create.</small>
  {#if copyError}<small class="err" role="alert">{copyError}</small>{/if}
  {#if allowLocalhostSwitch && onChangeHost}
    <div class="localhost-row">
      <Switch
        on={redirectHost === "localhost"}
        set={(on) => onChangeHost(on ? "localhost" : "127.0.0.1")}
        label="The service only accepts localhost"
      />
      <span>The service only accepts <code>localhost</code></span>
    </div>
  {/if}
</div>

<style>
  .return-addr { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
  .field-lbl { font-size: 12px; font-weight: 700; color: var(--ink); }
  .addr-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; min-width: 0; }
  .addr {
    flex: 1 1 220px; min-width: 0; padding: 7px 10px;
    background: var(--surface-raised); border: 2px solid var(--line-strong);
    color: var(--navy); font-size: 12px; overflow-wrap: anywhere;
    user-select: all;
  }
  .copy-btn { display: inline-flex; align-items: center; gap: 5px; min-height: 32px !important; }
  .localhost-row { display: flex; align-items: center; gap: 8px; margin-top: 2px; font-size: 12px; color: var(--ink); flex-wrap: wrap; }
  .localhost-row code { font-family: "Cascadia Mono", Consolas, monospace; font-size: 11.5px; color: var(--navy); }
  small { font-size: 12px; line-height: 1.45; }
  .err { color: var(--dest); }
</style>
