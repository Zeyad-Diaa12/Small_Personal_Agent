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

<button
  type="button"
  class="switch"
  class:on
  role="switch"
  aria-checked={on}
  aria-label={label}
  {disabled}
  onclick={() => set(!on)}
>
  <span class="word" aria-hidden="true">{on ? "On" : "Off"}</span>
  <span class="knob" aria-hidden="true"></span>
</button>

<style>
  .switch {
    /* 32px tall: the settings form gives every button that minimum. */
    position: relative; flex: none; width: 68px; height: 32px; padding: 0;
    border: 2px solid var(--navy); background: #e4d8b8; color: var(--navy);
    box-shadow: inset 0 2px 0 rgba(18, 26, 44, 0.14);
    transition: background-color 140ms ease-out, border-color 140ms ease-out;
  }
  .knob {
    position: absolute; top: 2px; left: 2px; width: 24px; height: 24px;
    background: var(--surface-raised); border: 2px solid var(--navy);
    box-shadow: inset 0 -3px 0 var(--line), inset 0 2px 0 #fff;
    transition: translate 160ms cubic-bezier(0.22, 1, 0.36, 1), width 90ms ease-out, box-shadow 140ms ease-out;
  }
  /* Subtle 2-pixel tactile grip notch inside the knob */
  .knob::after {
    content: ""; position: absolute; left: 50%; top: 50%; translate: -50% -50%;
    width: 6px; height: 8px;
    background: linear-gradient(90deg, var(--line-strong) 0 2px, transparent 2px 4px, var(--line-strong) 4px 6px);
  }
  .word {
    position: absolute; top: 0; bottom: 0; right: 8px; display: grid; place-items: center;
    font-size: 10.5px; font-weight: 800; letter-spacing: 0.06em; text-transform: uppercase;
    user-select: none;
  }
  .switch.on {
    background: var(--ok); color: #fff;
    box-shadow: inset 0 2px 0 rgba(18, 26, 44, 0.2);
  }
  .switch.on .knob {
    translate: 36px 0;
    box-shadow: inset 0 -3px 0 var(--gold-soft), inset 0 2px 0 #fff;
  }
  .switch.on .knob::after {
    background: linear-gradient(90deg, var(--gold) 0 2px, transparent 2px 4px, var(--gold) 4px 6px);
  }
  .switch.on .word { right: auto; left: 9px; }
  .switch:hover:not(:disabled) { background: #d6c79f; box-shadow: inset 0 2px 0 rgba(18, 26, 44, 0.14); }
  .switch.on:hover:not(:disabled) { background: var(--ok-hover); box-shadow: inset 0 2px 0 rgba(18, 26, 44, 0.2); }
  .switch:active:not(:disabled) { transform: none; }
  .switch:active:not(:disabled) .knob { width: 27px; }
  .switch.on:active:not(:disabled) .knob { translate: 33px 0; }
  /* The one disabled look of every Settings button: cream, line-strong, muted, no fade. */
  .switch:disabled { opacity: 1; background: var(--cream); border-color: var(--line-strong); color: var(--muted); box-shadow: none; cursor: not-allowed; }
  .switch:disabled .knob { border-color: var(--line-strong); box-shadow: none; }
  @media (prefers-reduced-motion: reduce) {
    .switch, .knob { transition: none; }
  }
</style>
