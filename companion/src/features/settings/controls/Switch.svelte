<script lang="ts">
  // A pixel on/off switch. It says "On" or "Off" inside its track and slides its knob to the
  // other side: a friend did not recognise the old plain block as a switch (2026-12-05).
  let {
    on,
    set,
    label,
    disabled = false,
  }: { on: boolean; set: (v: boolean) => void; label: string; disabled?: boolean } = $props();
</script>

<button class="switch" class:on role="switch" aria-checked={on} aria-label={label} {disabled} onclick={() => set(!on)}>
  <span class="word" aria-hidden="true">{on ? "On" : "Off"}</span>
  <span class="knob" aria-hidden="true"></span>
</button>

<style>
  .switch {
    /* 32px tall: the settings form gives every button that minimum. */
    position: relative; flex: none; width: 66px; height: 32px; padding: 0;
    border: 2px solid var(--navy); background: #e4d8b8; color: var(--navy);
    box-shadow: inset 0 2px 0 rgba(18, 26, 44, 0.12);
  }
  .knob {
    position: absolute; top: 2px; left: 2px; width: 24px; height: 24px;
    background: var(--paper); border: 2px solid var(--navy);
    box-shadow: inset 0 -3px 0 #d9ccab;
    transition: translate 160ms cubic-bezier(0.22, 1, 0.36, 1);
  }
  .word {
    position: absolute; top: 0; bottom: 0; right: 7px; display: grid; place-items: center;
    font-size: 10.5px; font-weight: 800; letter-spacing: 0.06em; text-transform: uppercase;
  }
  .switch.on { background: var(--ok); color: #fff; }
  .switch.on .knob { translate: 34px 0; box-shadow: inset 0 -3px 0 var(--gold-soft); }
  .switch.on .word { right: auto; left: 8px; }
  .switch:hover:not(:disabled) { background: #d6c79f; }
  .switch.on:hover:not(:disabled) { background: #356a3f; }
  .switch:active:not(:disabled) { transform: none; }
  .switch:active:not(:disabled) .knob { width: 27px; }
  .switch.on:active:not(:disabled) .knob { translate: 31px 0; }
  .switch:disabled { opacity: 0.45; }
  @media (prefers-reduced-motion: reduce) {
    .knob { transition: none; }
  }
</style>
