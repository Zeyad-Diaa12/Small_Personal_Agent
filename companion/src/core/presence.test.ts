// Self-contained tests for the pure presence reducer (runnable with `node companion/src/core/presence.test.ts`).
// Zero external test-runner dependencies so it passes both Node 22 native TS execution and svelte-check.

import type { PresenceAnim, PresenceInput, PresenceProp } from "./presence";

const modUrl = new URL("./presence" + ".ts", import.meta.url).href;
const { ALL_ANIMS, ALL_PROPS, resolvePresence, resolveToolProp, withOverrides } = (await import(
  modUrl
)) as typeof import("./presence");

function assert(condition: unknown, message: string): void {
  if (!condition) throw new Error(`Assertion failed: ${message}`);
}

function assertEq<T>(actual: T, expected: T, message: string): void {
  if (actual !== expected) {
    throw new Error(`Assertion failed (${message}): expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

let passed = 0;
function test(name: string, fn: () => void): void {
  fn();
  passed += 1;
}

test("every Anim in ALL_ANIMS is reachable from real PresenceInput", () => {
  const cases: Record<PresenceAnim, PresenceInput> = {
    idle: { connected: true, modelState: "ready" },
    listening: { connected: true, modelState: "ready", busy: true, workPhase: "listening" },
    thinking: { connected: true, modelState: "ready", busy: true, workPhase: "thinking" },
    planning: { connected: true, modelState: "ready", busy: true, workPhase: "planning" },
    tool_use: { connected: true, modelState: "ready", busy: true, workPhase: "tool_use", toolState: "browsing" },
    waiting: { connected: true, modelState: "ready", busy: true, paused: true },
    requesting_approval: { connected: true, modelState: "ready", pendingApprovals: 1 },
    error_recovery: { connected: true, modelState: "ready", errorActive: true },
    success: { connected: true, modelState: "ready", outcome: "success" },
    sleeping: { connected: true, modelState: "ready", sleeping: true },
    walk: { connected: true, modelState: "ready", sleeping: true, sleepPhase: "walk" },
    bed: { connected: true, modelState: "ready", sleeping: true, sleepPhase: "bed" },
    unsure: { connected: true, modelState: "ready", outcome: "unsure" },
    warming: { connected: true, modelState: "warming" },
    notice: { connected: true, modelState: "ready", noticeActive: true },
    bed_notice: { connected: true, modelState: "ready", sleeping: true, sleepPhase: "bed", noticeActive: true },
    summoned: { connected: true, modelState: "ready", workPhase: "summoned" },
  };

  const reached = new Set<PresenceAnim>();
  for (const anim of ALL_ANIMS) {
    const input = cases[anim];
    assert(input, `missing test case for anim ${anim}`);
    const out = resolvePresence(input);
    assertEq(out.anim, anim, `anim ${anim}`);
    assert(out.label.length > 0, `label for ${anim} should be non-empty`);
    reached.add(out.anim);
  }
  assertEq(reached.size, ALL_ANIMS.length, "all anims reached");
});

test("every Prop in ALL_PROPS is reachable", () => {
  const propInputs: Record<Exclude<PresenceProp, null>, PresenceInput> = {
    searching: { connected: true, modelState: "ready", busy: true, workPhase: "tool_use", toolState: "searching" },
    computer_use: { connected: true, modelState: "ready", busy: true, workPhase: "tool_use", toolState: "computer_use" },
    file_management: { connected: true, modelState: "ready", busy: true, workPhase: "tool_use", toolState: "file_management" },
    mcp_connection: { connected: true, modelState: "ready", busy: true, workPhase: "tool_use", toolState: "mcp_connection" },
    browser: { connected: true, modelState: "ready", busy: true, workPhase: "tool_use", toolState: "browsing" },
    cloud: { connected: true, modelState: "ready", isCloud: true },
    watch_bell: { connected: true, modelState: "ready", noticeActive: true },
    effort_spark: { connected: true, modelState: "ready", busy: true, workPhase: "thinking", effortActive: true },
    memory: { connected: true, modelState: "ready", busy: true, workPhase: "tool_use", toolState: "memory" },
    hourglass: { connected: true, modelState: "ready", busy: true, workPhase: "waiting" },
  };

  for (const prop of ALL_PROPS) {
    const out = resolvePresence(propInputs[prop]);
    assertEq(out.prop, prop, `prop ${prop}`);
  }
});

test("fixed priority order: approval > error > notice > work > idle", () => {
  const allOn: PresenceInput = {
    connected: true,
    modelState: "ready",
    pendingApprovals: 1,
    errorActive: true,
    noticeActive: true,
    busy: true,
    workPhase: "tool_use",
    toolState: "browsing",
  };
  assertEq(resolvePresence(allOn).priority, "approval", "approval beats error/notice/work/idle");
  assertEq(resolvePresence(allOn).anim, "requesting_approval", "approval anim");

  const noApproval = { ...allOn, pendingApprovals: 0 };
  assertEq(resolvePresence(noApproval).priority, "error", "error beats notice/work/idle");
  assertEq(resolvePresence(noApproval).anim, "error_recovery", "error anim");

  const noError = { ...noApproval, errorActive: false };
  assertEq(resolvePresence(noError).priority, "notice", "notice beats work/idle");
  assertEq(resolvePresence(noError).anim, "notice", "notice anim");
  assertEq(resolvePresence(noError).prop, "watch_bell", "notice prop");

  const noNotice = { ...noError, noticeActive: false };
  assertEq(resolvePresence(noNotice).priority, "work", "work beats idle");
  assertEq(resolvePresence(noNotice).anim, "tool_use", "work anim");
  assertEq(resolvePresence(noNotice).prop, "browser", "browsing maps to browser prop");

  const idleOnly = { ...noNotice, busy: false, workPhase: null, toolState: null };
  assertEq(resolvePresence(idleOnly).priority, "idle", "falls through to idle");
  assertEq(resolvePresence(idleOnly).anim, "idle", "idle anim");
});

test("proactive notice while asleep stays in bed with bed_notice", () => {
  const out = resolvePresence({
    connected: true,
    modelState: "ready",
    sleeping: true,
    sleepPhase: "bed",
    noticeActive: true,
    noticeLabel: "Build finished",
  });
  assertEq(out.anim, "bed_notice", "bed_notice while asleep");
  assertEq(out.prop, null, "no floating prop while in bed");
  assertEq(out.badgeTone, "notice", "notice tone");
  assertEq(out.label, "Build finished", "preserves notice label");
});

test("specific tool and effort mappings", () => {
  assertEq(resolveToolProp("browsing"), "browser", "browsing -> browser");
  assertEq(resolveToolProp("read_more"), "memory", "read_more -> memory");
  assertEq(resolveToolProp("remember"), "memory", "remember -> memory");
  assertEq(resolveToolProp("effort"), "effort_spark", "effort -> effort_spark");
  assertEq(resolveToolProp("cloud"), "cloud", "cloud -> cloud");
  assertEq(resolveToolProp("wait"), "hourglass", "wait -> hourglass");
  assertEq(resolveToolProp("unknown_tool"), null, "unknown -> null");

  const effortThinking = resolvePresence({
    connected: true,
    modelState: "ready",
    busy: true,
    workPhase: "effort",
  });
  assertEq(effortThinking.anim, "thinking", "effort anim");
  assertEq(effortThinking.prop, "effort_spark", "effort prop");

  const standby = resolvePresence({ connected: true, modelState: "standby" });
  assertEq(standby.anim, "sleeping", "standby sleeps");
  assertEq(standby.label, "Standby (RAM freed)", "standby label");
});

test("an override left undefined keeps the real work phase", () => {
  const base: PresenceInput = {
    connected: true,
    modelState: "ready",
    busy: true,
    workPhase: "tool_use",
    toolState: "file_management",
  };
  const out = resolvePresence(withOverrides(base, { sleeping: false, workPhase: undefined }));
  assertEq(out.anim, "tool_use", "tool_use survives an undefined override");
  assertEq(out.prop, "file_management", "the tool's prop stays");
  const listening = resolvePresence(withOverrides({ ...base, workPhase: "listening" }, { workPhase: undefined }));
  assertEq(listening.anim, "listening", "listening survives an undefined override");
});

test("the Summon pose never hides loading, an outcome, a stop or a lost core", () => {
  const hud: Partial<PresenceInput> = { workPhase: "summoned" };
  const warming = resolvePresence(withOverrides({ connected: true, modelState: "warming" }, hud));
  assertEq(warming.anim, "warming", "a model waking from standby shows loading");
  const unsure = resolvePresence(withOverrides({ connected: true, modelState: "ready", outcome: "unsure" }, hud));
  assertEq(unsure.anim, "unsure", "an unsure outcome shows through the HUD");
  const gone = resolvePresence(withOverrides({ connected: false, modelState: "ready" }, hud));
  assertEq(gone.anim, "sleeping", "a lost core is not 'Listening'");
  const stopped = resolvePresence(withOverrides({ connected: true, stopped: true, modelState: "ready" }, hud));
  assertEq(stopped.label, "Stopped", "a stopped agent is not 'Listening'");
  const missing = resolvePresence(withOverrides({ connected: true, modelState: "missing" }, hud));
  assertEq(missing.label, "No model running", "no model is not 'Listening'");
  const ready = resolvePresence(withOverrides({ connected: true, modelState: "ready" }, hud));
  assertEq(ready.anim, "summoned", "the pose shows when nothing else is true");
  const cloud = resolvePresence(withOverrides({ connected: true, modelState: "unknown", isCloud: true }, hud));
  assertEq(cloud.anim, "summoned", "a cloud model can answer too");
});

console.log(`presence.test.ts: ${passed} tests passed (${ALL_ANIMS.length} anims, ${ALL_PROPS.length} props).`);
