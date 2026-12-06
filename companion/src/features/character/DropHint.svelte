<script lang="ts">
  // While files are dragged over the character (ADR-0049): a drop zone around it and a tag over
  // its head that says what a drop will do, so the user sees SPA is ready to take them.
  import Icon from "../../ui/Icon.svelte";

  let { count, images, busy }: { count: number; images: number; busy: boolean } = $props();

  const what = $derived(
    images === count
      ? `${count} ${count === 1 ? "image" : "images"}`
      : images === 0
        ? `${count} ${count === 1 ? "file" : "files"}`
        : `${count} items`,
  );
</script>

<div class="zone" aria-hidden="true"></div>
<div class="tag" role="status">
  <span class="bob"><Icon name={images === count ? "image" : "file"} size={11} /></span>
  <span class="words">
    <b>Drop it here!</b>
    <small>{busy ? "adds to this chat" : "opens a new chat"}{count > 0 ? ` · ${what}` : ""}</small>
  </span>
</div>

<style>
  .zone {
    position: absolute; inset: 4px; z-index: 1; pointer-events: none;
    border: 2px dashed var(--gold); background: rgba(246, 220, 154, 0.22);
    animation: glow 900ms steps(2) infinite alternate;
  }
  @keyframes glow { to { background: rgba(246, 220, 154, 0.4); border-color: var(--brown); } }
  .tag {
    position: absolute; z-index: 6; left: var(--body-x); top: calc(var(--say-top) - 60px); translate: -50% 0;
    display: flex; align-items: center; gap: 6px; max-width: calc(var(--stage-w) - 8px);
    padding: 4px 8px; font-size: 11.5px; font-weight: 800; white-space: nowrap; pointer-events: none;
    color: var(--cream); background: var(--navy); box-shadow: 2px 2px 0 rgba(18, 26, 44, 0.3);
    animation: tag-in 220ms steps(4) both;
  }
  .tag::after {
    content: ""; position: absolute; left: calc(50% - 5px); bottom: -6px; width: 10px; height: 6px; background: var(--navy);
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
  .words { display: flex; flex-direction: column; min-width: 0; line-height: 1.25; }
  .words b { font-size: 12px; color: var(--gold); }
  .words small { font-size: 10.5px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; }
  .bob { display: grid; color: var(--gold); animation: bob 600ms steps(2) infinite alternate; }
  @keyframes bob { to { translate: 0 -2px; } }
  @keyframes tag-in { from { opacity: 0; translate: -50% 6px; } }

  @media (prefers-reduced-motion: reduce) {
    .zone, .tag, .bob { animation: none !important; }
  }
</style>
