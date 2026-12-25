<script lang="ts">
  // What a step showed the model (ADR-0081): small pictures in the step, and one of them large on
  // a click. The core keeps them in its memory only, so they are asked for once the steps are open,
  // and may be gone by then.
  import { core } from "../../core/client.svelte";
  import Icon from "../../ui/Icon.svelte";
  import { pictureUrl, type StepPicture } from "./stepPictures";

  let { ids }: { ids: string[] } = $props();

  let urls = $state<Record<string, string | null>>({}); // null: SPA no longer has it
  let failed = $state<Record<string, boolean>>({}); // the core did not answer this time
  let sizes = $state<Record<string, string>>({});
  let open = $state(-1);
  let full = $state(false);
  let dialog = $state<HTMLDialogElement>();
  let anchor = $state<HTMLDivElement>();
  const asked = new Set<string>();

  const gone = $derived(ids.length > 0 && ids.every((id) => urls[id] === null));
  const current = $derived(ids[open]);

  async function load(id: string) {
    if (asked.has(id)) return;
    asked.add(id);
    failed[id] = false;
    try {
      urls[id] = pictureUrl(await core.request<StepPicture>("chats.picture", { id }));
    } catch {
      asked.delete(id); // asked again when SPA is connected again, or the steps are opened again
      failed[id] = true;
    }
  }

  $effect(() => {
    if (core.connected) for (const id of ids) void load(id);
  });

  function show(index: number) {
    if (!urls[ids[index]]) return;
    full = false;
    open = index;
  }

  function keys(e: KeyboardEvent) {
    if (e.key === "ArrowRight") show(open + 1);
    else if (e.key === "ArrowLeft") show(open - 1);
    else if (e.key !== "Escape") return;
    e.stopPropagation(); // Escape closes the picture only, not the chat
  }

  // Over the chat, like SPA's other dialogs there: the window around it is see-through.
  $effect(() => {
    const panel = anchor?.closest<HTMLElement>(".panel") ?? document.body;
    if (!dialog || !current) return;
    const box = dialog;
    function position() {
      const { left, top, width, height } = panel.getBoundingClientRect();
      Object.assign(box.style, { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` });
    }
    position();
    const observer = new ResizeObserver(position);
    observer.observe(panel);
    window.addEventListener("resize", position);
    if (!box.open) box.showModal();
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", position);
    };
  });
</script>

<div class="pictures" bind:this={anchor}>
  <span class="cap"><Icon name="image" size={10} /> What SPA saw</span>
  {#if gone}
    <p class="gone">SPA no longer has {ids.length === 1 ? "this picture" : "these pictures"}. It never saves them: they stay in memory until SPA closes or newer ones need the room.</p>
  {:else}
    <div class="row" class:single={ids.length === 1}>
      {#each ids as id, i (id)}
        {@const url = urls[id]}
        {#if url}
          <button type="button" class="thumb" title="Open the picture" aria-label={`Open picture ${i + 1} of ${ids.length}`} onclick={() => show(i)}>
            <img
              src={url} alt={`What SPA saw, picture ${i + 1} of ${ids.length}`}
              onload={(e) => { const img = e.currentTarget as HTMLImageElement; sizes[id] = `${img.naturalWidth} × ${img.naturalHeight}`; }}
            />
            {#if ids.length > 1}<span class="num">{i + 1}</span>{/if}
          </button>
        {:else}
          <span class="thumb none">{url === null ? "No longer kept" : failed[id] ? "Could not load it" : "Loading…"}</span>
        {/if}
      {/each}
    </div>
  {/if}

  {#if current && urls[current]}
    <dialog bind:this={dialog} aria-label="What SPA saw" onkeydown={keys} onclose={() => (open = -1)}>
      <div class="bar">
        <span class="what">
          <b>What SPA saw</b>
          <small>{ids.length > 1 ? `Picture ${open + 1} of ${ids.length}` : ""}{ids.length > 1 && sizes[current] ? " · " : ""}{sizes[current] ?? ""}</small>
        </span>
        {#if ids.length > 1}
          <button type="button" class="ic prev" aria-label="Previous picture" title="Previous picture" disabled={!urls[ids[open - 1]]} onclick={() => show(open - 1)}><Icon name="chevron" size={11} /></button>
          <button type="button" class="ic next" aria-label="Next picture" title="Next picture" disabled={!urls[ids[open + 1]]} onclick={() => show(open + 1)}><Icon name="chevron" size={11} /></button>
        {/if}
        <button type="button" class="txt" aria-pressed={full} onclick={() => (full = !full)}>{full ? "Fit" : "Full size"}</button>
        <button type="button" class="ic" aria-label="Close the picture" title="Close" onclick={() => dialog?.close()}><Icon name="close" size={11} /></button>
      </div>
      <!-- A region that scrolls must be reachable with the keyboard. -->
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="view" class:full tabindex="0" role="region" aria-label="The picture">
        <img src={urls[current]} alt={`What SPA saw, picture ${open + 1} of ${ids.length}`} />
      </div>
    </dialog>
  {/if}
</div>

<style>
  .pictures { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .cap {
    display: flex; align-items: center; gap: 4px;
    font-size: 10px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted);
  }
  .gone { margin: 0; font-size: 11.5px; line-height: 1.42; color: var(--muted); }
  .row { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 6px; }
  .row.single { grid-template-columns: minmax(0, 260px); }
  .thumb {
    position: relative; display: grid; place-items: center; min-width: 0; min-height: 64px; padding: 0;
    background: var(--night); border: 2px solid var(--line-strong); box-shadow: none; overflow: hidden;
  }
  button.thumb { cursor: zoom-in; }
  button.thumb:hover { border-color: var(--navy); box-shadow: none; }
  button.thumb:focus-visible { outline: 2px solid var(--gold); outline-offset: 1px; }
  .thumb img { display: block; width: 100%; max-height: 150px; object-fit: contain; }
  .thumb.none { background: var(--surface-raised); border-style: dashed; color: var(--muted); font-size: 11px; }
  .num {
    position: absolute; left: 0; bottom: 0; min-width: 16px; padding: 1px 4px; text-align: center;
    font-size: 10.5px; font-weight: 800; color: var(--cream); background: var(--navy);
  }

  dialog {
    position: fixed; margin: 0; padding: 0; border: 0; max-width: none; max-height: none; box-sizing: border-box;
    background: var(--night); color: var(--cream);
  }
  dialog[open] { display: flex; flex-direction: column; }
  dialog::backdrop { background: transparent; }
  .bar { flex: none; display: flex; align-items: center; gap: 5px; padding: 7px 8px 7px 11px; background: var(--navy); }
  .what { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; line-height: 1.25; font-size: 12.5px; }
  .what small { font-size: 11px; color: var(--cream); opacity: 0.8; font-variant-numeric: tabular-nums; }
  .bar button {
    flex: none; min-height: 26px; padding: 3px 8px; font-size: 11.5px; font-weight: 700;
    color: var(--cream); background: var(--navy-2); border: 2px solid var(--navy-border); box-shadow: none;
  }
  .bar button:hover:not(:disabled) { background: var(--navy-3); box-shadow: none; }
  .bar button:disabled { opacity: 0.4; }
  .bar button:focus-visible, .view:focus-visible { outline: 2px solid var(--gold); outline-offset: -2px; }
  .bar .ic { width: 28px; padding: 0; display: grid; place-items: center; }
  .prev :global(svg) { transform: rotate(90deg); }
  .next :global(svg) { transform: rotate(-90deg); }
  .view { flex: 1 1 auto; min-height: 0; display: grid; place-items: center; overflow: auto; }
  .view img { display: block; max-width: 100%; max-height: 100%; object-fit: contain; }
  .view.full { place-items: start; }
  .view.full img { max-width: none; max-height: none; }
</style>
