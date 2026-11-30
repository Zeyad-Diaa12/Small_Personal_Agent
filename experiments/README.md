# Experiments

Self-contained, reproducible experiments that answer a specific question. Experiments are
allowed to be throwaway and may use any language or library — **they do not commit the
project** to anything. Conclusions flow into ADRs ([../docs/decisions/](../docs/decisions/)).

## Layout

```
experiments/
  _template/                 # copy this to start
  YYYY-MM-DD-short-slug/
    README.md                # hypothesis, setup, results, conclusion (required)
    ...                      # code, configs, small result files
```

## Rules

- **One question per experiment.** Name it by date + slug: `2026-12-03-slm-tool-call-baseline`.
- **Reproducible:** pin versions, record hardware, seeds, and exact commands in the README.
- **Self-contained:** keep dependencies inside the experiment folder (its own venv /
  lockfile / manifest). Never add project-wide manifests from an experiment.
- **No large files:** no weights, datasets, checkpoints, or big outputs in git — record where
  they came from and how to fetch/regenerate them. Small summary tables/plots are fine.
- **No secrets:** read keys from environment variables; never hard-code them.
- **Record negative results** — they are as valuable as positive ones.
- When finished, set the status in its README and link it from the related ADR or open question.
