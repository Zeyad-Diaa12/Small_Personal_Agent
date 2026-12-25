# ADR-0074: A budget for the memory and disk SPA takes

- **Status:** Accepted; amended on 2026-12-25 (what still stayed on the disk, see the end)
- **Date:** 2026-12-22
- **Deciders:** project owner
- **Related:** extends [ADR-0033](0033-hardware-aware-performance.md) (model sizing) and
  [ADR-0058](0058-model-standby-and-inference-arbiter.md) (standby); [ADR-0003](0003-target-hardware-tiers.md)
  (8 GB computers are supported), [ADR-0020](0020-packaging-distribution.md) (installer)

## Context

SPA sized the model, its context cache and its screenshots (ADR-0033). It did not size what
llama-server adds while it runs:

- **Old prompts.** When a different prompt arrives, llama-server puts the previous one aside in
  system memory, so it does not have to read it again. SPA needs this: checking a task, choosing a
  route and summarizing all interrupt the chat, and there is one slot. The default limit is
  **8 GB on every computer**.
- **Checkpoints.** Qwen 3.5 has a recurrent state that cannot be rewound, so llama-server saves
  copies of it (50 MB each on the 4B model) to go back to an earlier point of a prompt. The
  default is up to **32 per prompt**, and every prompt put aside keeps its own.

On 2026-12-22 the server of the 4B model grew from 4.4 GB to 12.3 GB during the test suites, on a
32 GB computer with 1.2 GB left free. On an 8 GB computer this pushes everything else out of
memory. Graphics memory did not grow (4,047 to 4,053 MB).

An upgrade had a similar gap on disk. The setup copies its files over the old ones, and the
uninstaller knows only its own version's files. A file that a new version no longer has stayed on
the disk for good.

## Options considered

### Option A: turn the old-prompt cache off
- Pros: the least memory.
- Cons: every check or summary makes the model read the whole chat again.

### Option B: a lower limit only
- Pros: one setting.
- Cons: checkpoints fill the space. At 1 GB, two long prompts no longer fit together and each pushes
  the other out: the model read 170,200 tokens instead of 25,629.

### Option C: few checkpoints, and a limit sized from the model and the computer (chosen)
- Pros: about the same reading as with 8 GB, in a fraction of the memory.
- Cons: two numbers that depend on how llama.cpp works, so they are measured again when its
  version changes.

## Evidence

Qwen 3.5 4B, 16k context, Vulkan, build b12870, RTX 4060 Laptop. "Growth" is the largest private
memory of the server above its size after loading (4,419 MB). "Read" is the prompt tokens the model
had to process; less is faster.

- **Browser run:** the 150 model calls SPA really made in one pass of the browser suite, replayed.
- **Typical chat:** one chat growing to 12,000 tokens, with one of SPA's own short checks after every
  turn.
- **Hard chat:** the same chat with a different 8,700-token question after every turn.

| Checkpoints | Limit | Browser run: growth, read | Typical chat: growth, read | Hard chat: growth, read |
| --- | --- | --- | --- | --- |
| 32 (default) | 8 GB (default) | 4,355 MB, 109,800 | 4,319 MB, 23,580 | 3,048 MB, 25,629 |
| 32 | 1 GB | | | 1,734 MB, 170,200 |
| 1 | 8 GB | 3,105 MB, 486,029 | | 1,430 MB, 116,566 |
| 2 | 8 GB | 3,803 MB, 202,090 | | 1,530 MB, 25,629 |
| **6** | 1 GB (8 and 16 GB computers) | 1,739 MB, 119,230 | 1,929 MB, 23,580 | |
| **6** | 1.7 GB (32 GB computer) | 2,410 MB, 114,849 | | 1,738 MB, 25,629 |
| 4 | 512 MB | | 1,401 MB, **107,180** | |

The defaults keep growing with use, up to 8 GB; the rows with 6 checkpoints are ceilings. Qwen 3.5 2B with the
512 MB of an 8 GB computer read the same 23,580 tokens as with the defaults and grew 1,145 MB instead
of 1,954. The same model and limit on the processor build also read the same, grew 532 MB instead of
1,435, and were no slower (82 s instead of 92 s). Gemma 4 E2B read the same tokens with 276 MB as with 8 GB in both chats. The browser run took
146 s with the defaults, 146 s at 1 GB and 135 s at 1.7 GB.

In real use on the 32 GB computer, 33 minutes of the browser and episode suites kept the server between
4.5 and 6.7 GB, where the same suites had reached 12.3 GB. Results and model time did not change (55 of
70 browser runs, 798 s instead of 796 s). SPA's core stayed at about 80 MB and its browser under 460 MB.

## Decision

1. **Six checkpoints per prompt** (`CHECKPOINTS` in `runtime/sizing.py`). Every step of a task adds
   two. With only two, the one at the end of SPA's instructions is dropped, and every new task reads the
   instructions again. From three up, the browser run read about the same; six leaves room to spare.
2. **The old-prompt cache holds two full prompts** of the loaded model at the chosen context: the
   chat and the call that interrupts it. Their size comes from the GGUF header, like the rest of
   ADR-0033. The limit is never more than
   - a **sixteenth of the computer's memory** (512 MB on 8 GB, 1 GB on 16 GB). If one full chat and a
     short check do not fit in that, they may take up to an **eighth**: otherwise every check pushes the
     chat out and the model reads it again (the last row of the table). This is the 4B model on a
     graphics card in a computer with 8 GB, which SPA recommends when the card can hold it;
   - what the model leaves of the **half of the memory** SPA allows itself.

   It is at least 128 MB: zero would turn the cache off. If the model file or the
   computer's memory cannot be read, it is 512 MB.
3. **Set as llama.cpp's own variables** (`LLAMA_ARG_CACHE_RAM`, `LLAMA_ARG_CTX_CHECKPOINTS`), not as
   flags. A user may choose their own, older llama-server: it would stop at a flag it does not know
   and ignores such a variable. A value the user set for the computer wins. The speed test starts
   llama-server the same way.
4. **The memory shown per model does not change.** The cache only uses what is left of SPA's half,
   so it never makes a model "too big".
5. **An upgrade clears the program files of the version before it.** After the check that closes a
   running SPA and before the first file is copied, the setup removes the four folders under
   `runtime` that only it writes. It waits up to 20 seconds for SPA's core and the programs it started;
   if one still runs, it clears nothing, because half an old version is worse than a leftover file.
   User data and downloaded models are in another folder
   (`%LOCALAPPDATA%\SPA`) and are not touched. The smoke test plants old files and compares an
   upgrade with a clean install.
6. **A version that changes a pinned download removes the one it replaces.** Downloaded llama.cpp
   builds are in folders named after their version. All releases so far use the same one, so there is
   nothing to remove yet.

## Consequences

- SPA's memory has a known ceiling: the model as it loads, the limit above, and about 0.5 GB more that
  stays (the running prompt's own checkpoints and buffers). Peaks were up to 0.9 GB above the limit,
  while a prompt was being put aside.
- **When one full chat does not fit under the limit, a long chat gets slower:** 52 s instead of 17 s
  for 24 calls on a graphics card. By the sizes in the model files this is left only where the user
  picks more than SPA recommends: the 32k chat memory with the 4B or 9B model on 8 GB, or on the
  processor the 4B model with 8 GB and the 9B model with 16 GB. A user who prefers speed can set
  `LLAMA_ARG_CACHE_RAM` for the computer.
- **Revisit triggers:** a new llama.cpp version (measure both numbers again), more than one slot, a
  model family whose state works differently, or a context above 32k by default.

## Amendment, 2026-12-25: nothing stays that nobody needs

A check of what SPA leaves on a computer found five gaps. An uninstall with everything ticked kept
the automations with their reminders and Inbox (`watches.db`), the learned steps (`reflexes.json`) and
the keyboard shortcuts (`shortcuts.json`). Every update from inside SPA left its installer, about
80 MB, in the temporary folder. The llama.cpp builds that versions before 0.3.1 downloaded, about 150 MB,
stayed next to the ones the installer brings since. A download that ended with SPA itself left up
to 1 GB. And a model the user no longer wanted could not be removed in SPA.

7. **An uninstall removes every file SPA writes.** Each file belongs to one of the three choices:
   automations and learned steps go with the chats, shortcuts with the settings. The list stays
   explicit, because the folder may hold a file of the user's. Tests start a real core, and read the
   file names in the code, and fail when a file belongs to no choice.
8. **SPA deletes the installer of an update at its next start.** The updater plugin saves it in
   `<app>-<version>-updater-<random>` and ends SPA at once, so it cannot do this itself. SPA
   deletes only the installer the plugin names there, and the folder when it is empty then. The
   installer may still be running, so SPA tries for a few minutes and again at the next start.
9. **A llama.cpp build the installer brings replaces the downloaded one.** This changes point 6. If
   the settings name the downloaded build, they are moved to the installer's copy and saved first; only
   then does the old one go. A build that still runs, and any other build the user put there, stays.
   Where the app brings no copy, as in development, nothing is removed.
10. **Half a file goes at the next start.** A paused download is not half a file: it keeps its
   progress.
11. **The user can delete a model that is not in use** on the Model page, after a question that
   says how much space it frees. SPA deletes only what it downloaded itself: the model, its vision
   file and paused downloads, never a file in a folder the user chose. It refuses while a task, a
   speed test or a download runs. The files do not go to the Recycle Bin, because that would free
   nothing, and they can be downloaded again. The agent has no tool for it. A larger model may look
   unused and still help with harder steps (ADR-0072), so the question says so.

**Consequence.** Someone who runs SPA from its source and also has it installed shares one data folder.
The installed SPA removes the downloaded llama.cpp builds there, and the one from source downloads them
again when asked.
