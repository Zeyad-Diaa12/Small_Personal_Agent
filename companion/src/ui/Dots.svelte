<script lang="ts">
  // Three blinking pixels: "working on it". Size and gap in CSS pixels.
  let { size = 4, gap = 3, still = false }: { size?: number; gap?: number; still?: boolean } = $props();
</script>

<span class="dots" class:still style="--size:{size}px; gap:{gap}px" aria-hidden="true"><i></i><i></i><i></i></span>

<style>
  .dots { display: inline-flex; gap: 3px; }
  .dots i { width: var(--size); height: var(--size); background: currentColor; animation: dot 900ms steps(2) infinite; }
  .dots i:nth-child(2) { animation-delay: 150ms; }
  .dots i:nth-child(3) { animation-delay: 300ms; }
  .still i { animation: none; }
  @keyframes dot { 50% { opacity: 0.2; } }
  @media (prefers-reduced-motion: reduce) {
    .dots i { animation: none !important; }
  }
</style>
