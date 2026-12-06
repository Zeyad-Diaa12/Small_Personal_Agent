# ADR-0049: Attaching images and files to a chat message

- **Status:** Accepted
- **Date:** 2026-12-07
- **Deciders:** project owner
- **Related:** [ADR-0013](0013-agent-event-contract.md) (the core ↔ companion WebSocket),
  [ADR-0014](0014-companion-ui-tauri.md) (least privilege for the web view),
  [ADR-0017](0017-computer-use-perception.md) and [ADR-0030](0030-vision.md) (images are never
  stored), [ADR-0037](0037-long-tasks-and-big-input.md) (big input read in pieces),
  [ADR-0041](0041-fewer-approvals.md) (outside text and the user's own data),
  [ADR-0043](0043-cloud-model-providers.md) (images go to a cloud model only when allowed)

## Context

The chat box took text only. A user who wants SPA to look at a screenshot, or to work on a file,
had to describe it or type its path. The model layer already carries images on user messages
(ADR-0030), so the gap is the chat box, the `instruction.submit` call and the agent's first
message. The WebSocket also caps one message at 256 KB, which a screenshot exceeds.

## Options considered

### Option A: Images as pictures, files as paths (chosen)

- Pros: an image reaches a model that can see it; a file stays where it is, so SPA can read,
  summarise, move or edit it with its normal tools, approvals and Undo, at any size.
- Cons: SPA must still read the file with a tool, which takes a step.

### Option B: Copy every file's contents into the message

- Cons: only works for text; big files crowd the context; SPA could not act on the file itself.

### Option C: Upload copies into SPA's data folder

- Cons: duplicates the user's files, which then need their own clean-up and privacy rules.

## Decision

1. **Ways to attach.** A paper-clip button opens the Windows Open dialog; Ctrl+V pastes an image
   from the clipboard; files dropped on the open chat attach to the message being written. Each
   attachment shows as a chip (a thumbnail for an image) that can be removed before sending. A
   message may be attachments alone.
   - **Dropped on the character.** Files dropped anywhere else on the companion, with the chat
     closed or even while the character sleeps in bed, open a **new chat** with them attached
     (the character wakes first). The character catches them with a reaction and a line picked
     at random each time; both answer the user's own drop (ADR-0021), never agent work. While a
     task runs no new chat can start, so the files wait in the current chat's message box.
   - **Feedback while dragging.** Files dragged over the character show "Drop it here!" with
     the number of items in the character's own speech bubble, and a gold landing ring at its
     feet; over the open chat, a panel-wide "Drop to attach" overlay. On release, small file cards fly from the drop
     point into the character's hands or the message box and land with a burst of sparkles
     before the chat opens. With reduced motion the flight is skipped.
2. **Images.** Pasted images, and picked or dropped image files (PNG, JPEG, GIF, BMP, WebP), are
   shrunk in the companion to at most 1280 pixels on the longest side and sent as JPEG, at most
   4 per message. They are sent only while vision is active for the model in use (ADR-0030; for
   a cloud model that means "Send images" is on, ADR-0043). Otherwise an image file is attached
   as a file, and a pasted image is refused with a pointer to Settings > Model.
3. **Files.** A file or folder is sent as its full path, at most 10 per message. The core checks
   each path exists, then adds one line per attachment to the first user message. SPA reads the
   file with its own tools, so the usual rules apply: reading outside the allowed folders counts
   as outside content, and big text is read in pieces.
4. **Trust.** An attached image may show text written by others and the user's own data, so it
   counts as both (ADR-0041): the chat is marked as having read outside text and private data.
5. **Never stored** (ADR-0017, ADR-0030 §8). Image bytes live in memory for the task only. The
   chat history keeps the user's words plus a line such as "[Attached: 1 image]"; events and
   the audit log carry each attachment's kind and name (and a file's path), never its bytes.
6. **Transport.** `instruction.submit` takes an optional `attachments` list. The WebSocket
   message cap rises from 256 KB to 4 MB. The core refuses an image over 700 KB (so four still
   fit in one message after base64), a type other than PNG or JPEG, or more than the counts
   above. The companion lowers the JPEG quality until an image fits.
7. **Least privilege.** The companion shell gains two commands of its own: one opens the Open
   dialog (through `tauri-plugin-dialog`, MIT or Apache-2.0, used from Rust only; the web view
   gets no dialog permission) and one reads an image file, capped at 25 MB and to image
   extensions. It reads only a path the user picked in that dialog or dropped on the window,
   which the shell itself records; any other path is refused.

## Consequences

- Users can show SPA a screenshot or hand it a file without typing a path.
- A reopened chat shows that an image was attached, not the image itself.
- Revisit triggers: a model that needs larger images to read them; a request to keep images
  with the chat (which needs its own ADR under ADR-0017); file types SPA cannot read with its
  current tools.
