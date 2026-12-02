<script lang="ts">
  // A pixel on/off switch.
  let {
    on,
    set,
    label,
    disabled = false,
  }: { on: boolean; set: (v: boolean) => void; label: string; disabled?: boolean } = $props();
</script>

<button class="switch" class:on role="switch" aria-checked={on} aria-label={label} {disabled} onclick={() => set(!on)}>
  <span class="knob"></span>
</button>

<style>
  .switch { width: 40px; height: 22px; padding: 0; position: relative; flex: none; border: 2px solid var(--navy); background: var(--line); }
  .switch .knob { position: absolute; top: 2px; left: 2px; width: 14px; height: 14px; background: #fff; box-shadow: inset 0 -2px 0 rgba(0, 0, 0, 0.15); transition: translate 140ms ease-out; }
  .switch.on { background: var(--ok); }
  .switch.on .knob { translate: 18px 0; }
  .switch:hover:not(:disabled) { background: #c9bb95; }
  .switch.on:hover:not(:disabled) { background: #356a3f; }
  .switch:disabled { opacity: 0.35; }
  @media (prefers-reduced-motion: reduce) {
    .switch .knob { transition: none; }
  }
</style>
