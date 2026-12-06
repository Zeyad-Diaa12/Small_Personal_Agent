# companion/src/features/chat/

The chat panel: `ChatPanel` composes `ChatHeader`, `MessageList` (with `ToolSteps` and
`ApprovalCard`, `WaitingCard` while a task waits for a step only the user can do, and `TaskReport`:
what a task changed, with Undo task, ADR-0045),
`TaskBar` and `Composer`. `format.ts` holds the display helpers.
