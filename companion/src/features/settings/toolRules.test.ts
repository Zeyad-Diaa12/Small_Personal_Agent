// Self-contained tests for Tool permissions rules and always-asks floors (ADR-0073).
// Runnable via `pnpm test` in companion/.

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const {
  alwaysAsksReason,
  currentApproval,
  defaultBehavior,
  effectiveApproval,
  formatAlwaysAsks,
  isCustomOverride,
  isHighRisk,
  warningForNeverAsk,
} = (await load("./toolRules.ts")) as typeof import("./toolRules");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function ok(cond: boolean, what: string): void {
  if (!cond) throw new Error(what);
}

const runCommandTool = {
  name: "run_command",
  spa: {
    permission_key: "run_command",
    risk: "sensitive",
    side_effects: ["command"],
    always_ask: true,
    always_asks: "it can run programs or code",
    source: "builtin",
  },
};

const payTool = {
  name: "shop__pay",
  spa: {
    permission_key: "shop__pay",
    risk: "sensitive",
    side_effects: ["money"],
    always_ask: false,
    always_asks: "it can pay money",
    source: "shop",
  },
};

const deleteTool = {
  name: "delete_file",
  spa: {
    permission_key: "delete_file",
    risk: "destructive",
    side_effects: ["file_write"],
    always_ask: false,
    always_asks: null,
    source: "builtin",
  },
};

const oldCoreTool = {
  name: "run_script",
  spa: {
    permission_key: "run_script",
    risk: "sensitive",
    side_effects: ["command"],
    always_ask: true,
    source: "builtin",
  },
};

const readTool = {
  name: "read_file",
  spa: {
    permission_key: "read_file",
    risk: "read_only",
    side_effects: [],
    always_ask: false,
    always_asks: null,
    source: "builtin",
  },
};

// 1. alwaysAsksReason reads string reason and ignores null/missing/blank.
eq(alwaysAsksReason(runCommandTool), "it can run programs or code", "run_command floor reason");
eq(alwaysAsksReason(payTool), "it can pay money", "pay floor reason");
eq(alwaysAsksReason(deleteTool), null, "null always_asks");
eq(alwaysAsksReason(oldCoreTool), null, "missing always_asks on older core");
eq(alwaysAsksReason({ spa: { always_asks: "   " } }), null, "blank always_asks ignored");
eq(formatAlwaysAsks("it can run programs or code"), "Because it can run programs or code.", "format reason");
eq(formatAlwaysAsks("Because it pays money."), "Because it pays money.", "keep existing Because prefix");

// 2. Saved approval choices are ignored for always_asks tools.
const savedSettings = {
  tool_approvals: { run_command: "never", shop__pay: "ask", delete_file: "never" },
  always_allow: ["run_command", "delete_file"],
  risk_overrides: {},
};
eq(currentApproval(savedSettings, "run_command"), "never", "raw saved value still readable");
eq(effectiveApproval(runCommandTool, savedSettings), "default", "floor ignores saved never");
eq(effectiveApproval(payTool, savedSettings), "default", "floor ignores saved ask");
eq(effectiveApproval(deleteTool, savedSettings), "never", "non-floor keeps saved never");
eq(effectiveApproval(oldCoreTool, savedSettings), "default", "unset keeps default");

// 3. Counters/filters stay accurate when a floor tool has stale saved choices.
eq(isCustomOverride(runCommandTool, savedSettings), false, "ignored floor approval is not a custom override");
eq(isCustomOverride(payTool, savedSettings), false, "ignored floor ask is not a custom override");
eq(isCustomOverride(deleteTool, savedSettings), true, "active delete override is custom");
eq(
  isCustomOverride(runCommandTool, { ...savedSettings, risk_overrides: { run_command: "destructive" } }),
  true,
  "risk override still counts as custom",
);

// 4. isHighRisk includes always_asks, always_ask, money, computer, destructive, sensitive, unknown.
eq(isHighRisk(runCommandTool, "read_only"), true, "always_asks is high risk");
eq(isHighRisk(payTool, "read_only"), true, "money + always_asks is high risk");
eq(isHighRisk(oldCoreTool, "read_only"), true, "legacy always_ask is high risk");
eq(isHighRisk(deleteTool, "destructive"), true, "destructive is high risk");
eq(isHighRisk(readTool, "read_only"), false, "read_only is not high risk");

// 5. Rewritten warning for `never` on delete-type tools mentions outside text and Recycle Bin.
const delWarn = warningForNeverAsk(deleteTool, "destructive");
ok(typeof delWarn === "string" && delWarn.length > 0, "delete warning exists");
ok(delWarn!.toLowerCase().includes("outside text"), "delete warning mentions outside text");
ok(delWarn!.toLowerCase().includes("recycle bin"), "delete warning mentions Recycle Bin");
ok(delWarn!.toLowerCase().includes("still asks"), "delete warning says SPA still asks");
eq(warningForNeverAsk(readTool, "read_only"), null, "read_only has no warning");
eq(defaultBehavior(readTool, "read_only"), "Default: never asks (only reads)", "read_only default");
eq(defaultBehavior(deleteTool, "destructive"), "Default: asks every time (can't be undone)", "destructive default");

console.log("toolRules: all tests passed");
