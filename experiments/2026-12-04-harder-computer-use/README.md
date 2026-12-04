# Experiment: computer use in harder windows

- **Date:** 2026-12-04
- **Status:** Done
- **Owner:** SPA maintainers
- **Related:** [ADR-0038](../../docs/decisions/0038-harder-computer-use.md),
  [ADR-0035](../../docs/decisions/0035-grounded-computer-use.md),
  [ADR-0026](../../docs/decisions/0026-computer-use-cua-driver.md),
  [previous experiment](../2026-12-03-computer-use-grounding/README.md)

## Question / hypothesis

ADR-0035's suite passed 18 of 18 runs in simple windows. Does computer use on the local 4B model
still work when a window has what real apps have: menus, a second (modal) window, tabs, a list, a
Yes/No message box and a control that appears late? If not, is the cause the model, SPA or the
driver, and what fixes it?

## Setup

- Hardware: laptop, RTX 4060 Laptop GPU (8 GB), Windows 11.
- Software: SPA core from `feat/harder-computer-use`; llama.cpp b12870 CUDA build; cua-driver
  0.71.1, started by SPA as a plain `cua-driver mcp` (telemetry and update checks off).
- Model: Qwen3.5-4B Q4_K_M, all layers on the GPU, 16k context, reasoning off, temperature 0.2.
- Apps: Windows Calculator, and the SPA Test Pad (`eval/src/spa_eval/fixtures/test_pad.ps1`) in
  its `simple` scene (the six earlier tasks) and its new `full` scene (six new tasks).
- Approvals: in Test Pad tasks only window actions on the Test Pad's own process, approved one at
  a time; the warm-up approves nothing.

```powershell
uv run spa-eval desktop --gguf models\gguf\Qwen3.5-4B-Q4_K_M.gguf --llama-server models\llama.cpp\b12870-cuda\llama-server.exe
```

`--task NAME --repeat 1 --trace` prints each tool call and the start of its result.

## Metrics

A run passes when the app itself shows the expected state (read with `cua-driver call`) and,
where the task asks a question, the answer has the expected text. Each task ran 3 times; steps
are tool calls; the step budget was 20.

The six new tasks:

| Task | What it needs |
| --- | --- |
| `pad_tab_order` | open the Order tab, fill in two fields, save |
| `pad_note_to_order` | copy an order number and a name from the note into the Order tab |
| `pad_list_remove` | pick Cherries in a list and press Remove |
| `pad_late_install` | Check for updates, wait about 4 s for Install to appear, press it |
| `pad_save_as` | File > Save As..., type a name in the dialog, Save |
| `pad_confirm_clear` | press Clear and answer Yes in the message box |

## Results

Three full runs of the suite (36 runs each): A after the main fixes, B after fixing a report
that called every control gone when nothing had changed (below) and moving the warm-up before
computer use, C on the final code (B plus a clearer `set_value` error).

| Task | First run | A | B | C | A+B+C |
| --- | --- | --- | --- | --- | --- |
| `pad_tab_order` | 0/3 | 2/3 | 3/3 | 1/3 | 6/9 |
| `pad_note_to_order` | 0/3 | 3/3 | 2/3 | 3/3 | 8/9 |
| `pad_list_remove` | 0/3 | 3/3 | 3/3 | 3/3 | 9/9 |
| `pad_late_install` | 0/3 | 3/3 | 3/3 | 3/3 | 9/9 |
| `pad_save_as` | 0/3 | 3/3 | 3/3 | 3/3 | 9/9 |
| `pad_confirm_clear` | 0/3 | 3/3 | 3/3 | 3/3 | 9/9 |
| **New tasks** | **0/18** | **17/18** | **17/18** | **16/18** | **50/54** |
| Calculator: 37 × 24 | | 2/3 | 3/3 | 3/3 | 8/9 |
| Calculator: √144 | | 2/3 | 3/3 | 2/3 | 7/9 |
| Test Pad: type a line | | 3/3 | 3/3 | 2/3 | 8/9 |
| Test Pad: read, replace | | 6/6 | 6/6 | 6/6 | 18/18 |
| Test Pad: form | | 2/3 | 2/3 | 3/3 | 7/9 |
| **Earlier tasks** (18/18 in ADR-0035) | | **15/18** | **17/18** | **16/18** | **48/54** |
| **All** | | **32/36** | **34/36** | **32/36** | **98/108** |

Mean time per run was 3 to 30 s, except Save As at 37 to 59 s: its dialog still blocks one
driver call, which costs the 20 s timeout and a driver restart.

The ten failed runs:

- **The model repeats a refused call** (3 runs): `set_value` with no control named, up to 18
  times until the step budget ran out. In run C, SPA's error listed the fields ("this window
  has: label 'Note', label 'Name'"), and the model still repeated the call.
- **The model reports success that the window contradicts** (4 runs): it typed into the Order
  tab with no field named, the text went nowhere, and it answered "saved" while the status line
  read "Saved order for ". Once it stopped after an error that asked it to read the window
  again.
- **Wrong buttons or an unfinished answer in Calculator** (3 runs): 1,752 for 37 × 24, and √144
  answered without pressing √.

So the ADR-0035 tasks moved from 18/18 to 48/54 over these runs. The traces show sampling
failures of the 4B model rather than a mechanism that breaks a task, but three runs per task
cannot rule a small effect in or out.

After run C, a review found that fixing the `no_change` read made one path reachable: a button
pressed with Space that opens a dialog leaves its window looking unchanged, and SPA would have
called that "Space did nothing" and used an Invoke, which the dialog blocks, on the next press.
SPA now checks for a dialog first and names it. A targeted run (`pad_confirm_clear` and
`pad_save_as`, 2 runs each) passed 4 of 4. In the Test Pad the message box shows in the main
window's tree, so this guard did not fire there; a unit test covers it. The suite's settings now
also give the file tools no folders: in run C the model looked for the saved file with them and
found nothing to read.What the runs showed on the way:

- **Classic tabs do not switch in the background.** The driver chose the Order tab through UI
  Automation; the tab header showed as chosen, the page stayed on Note, and a click on the tab
  afterwards did nothing, since the control believed it was already chosen. Posted clicks and
  keys did not switch it either. A real click, the window in front for a moment, did.
- **List box items are not selected by an Invoke.** Remove then answered "Pick a fruit first".
  A real click selects.
- **A dialog opened by an Invoke blocks the driver.** Invoke waits for the button's handler, and
  the handler waits in the dialog. Every driver call, `list_windows` included, then timed out
  after 60 s, and runs took 300 s. Pressing the button with Space, posted to its window, opens
  the dialog without blocking; for a menu item (Save As) the block still happens once, and SPA
  restarts the driver after 20 s and describes the dialog from the window manager.
- **The model sends keys to the window it read last.** With a dialog open, the 4B model typed the
  file name into the main window. SPA now sends keys for a window a dialog has disabled to that
  dialog, and says so.
- **Invisible status lines.** A report listed numbered rows only; "Saved order 4711 for Alex
  Doe" has no number. When rows were renumbered the report said only "the window changed a
  lot", so a run removed Cherries, did not see it, and removed two more fruits. Reports now
  include changed text and compare two full reads.
- **Ambiguous labels.** "Note" named a tab and a text box; a click now prefers the tab and typing
  the text box.- **"Every control gone" after a click that changed nothing.** When nothing changed, the driver
  answers a `since` read with `no_change` and no rows. SPA took that for a full read, found no
  rows, reported every control as gone and forgot them, so the next action by label failed with
  "read this window again" (2 runs in A). `main` had the same flaw, reported as "the window
  changed a lot". The rows now stay, and an empty read is never reported as controls gone.
- **The suite itself.** A Test Pad left open from an earlier run made the model work in the wrong
  window; the suite now refuses to start while one is open. During one early warm-up ("reply
  with OK") the model read another app's window and typed "OK" into it as a background key
  message, which the suite approved. That window did not answer UI Automation, so it most
  likely had no effect. Later warm-ups, with nothing approved, still read another app's window
  dozens of times (reads need no approval; that window showed no controls). The warm-up now runs
  before computer use is turned on, and Test Pad tasks approve only the Test Pad's own process.

## Conclusion

The new tasks failed because of how SPA and the driver handled classic Windows controls and
dialogs, not because the model could not plan them: with the fixes in ADR-0038, 50 of 54 runs
passed over three suite runs. The window comes forward for about a second when a classic tab or
list item is clicked; that is the price of reaching those controls, and the user can turn it
off.

The remaining failures are the 4B model's: it repeats a call SPA refused, and it reports success
that the window it just read contradicts. Better error texts did not stop the first. Both point
at the model (fine-tuning, Q-002) or at the controller (stopping a call repeated unchanged after
an error), not at the driver adapter.
## Follow-ups

- [ ] Run the suite on Gemma 4 E4B and on Qwen3.5 2B for Q-002.
- [ ] Ask the driver project about Invoke blocking on a modal dialog, and about choosing classic
      tabs and list items in the background (ADR-0038 revisit triggers).
- [ ] Stop a computer-use call repeated unchanged after the same error, in the controller.
- [ ] A release gate on the suite's pass rate.
