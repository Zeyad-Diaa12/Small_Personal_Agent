// Self-contained tests for the reorganized Settings navigation tree and deep-link route aliases
// (runnable via `pnpm test` in companion/).

const load = (rel: string) => import(new URL(rel, import.meta.url).href);
const { ROUTE_ALIASES, SECTION_MAP, SECTIONS, buildBaseSearchIndex, resolveRoute } = (await load(
  "./nav.ts",
)) as typeof import("./nav");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function ok(cond: boolean, what: string): void {
  if (!cond) throw new Error(what);
}

// 1. Every section and sub-tab has an icon, and sibling sub-tabs use distinct icons.
ok(SECTIONS.length >= 9, "expected at least 9 top-level sections");
for (const sec of SECTIONS) {
  ok(Boolean(sec.icon), `section ${sec.id} must have an icon`);
  ok(SECTION_MAP[sec.id] === sec, `SECTION_MAP[${sec.id}] matches section`);
  if (sec.subTabs) {
    ok(sec.subTabs.length >= 2, `expandable section ${sec.id} should have >=2 sub-tabs`);
    const siblingIcons = new Set<string>();
    for (const st of sec.subTabs) {
      ok(Boolean(st.icon), `sub-tab ${sec.id}:${st.id} must have an icon`);
      ok(!siblingIcons.has(st.icon), `sub-tab ${sec.id}:${st.id} duplicates sibling icon ${st.icon}`);
      siblingIcons.add(st.icon);
    }
  }
}

// 2. Every legacy and new route alias resolves to a real section and sub-tab.
for (const [alias, route] of Object.entries(ROUTE_ALIASES)) {
  const sec = SECTION_MAP[route.section];
  ok(Boolean(sec), `alias ${alias} points to unknown section ${route.section}`);
  if (route.sub) {
    ok(
      Boolean(sec.subTabs?.some((st) => st.id === route.sub)),
      `alias ${alias} points to unknown sub-tab ${route.section}:${route.sub}`,
    );
  }
  eq(resolveRoute(alias), route, `resolveRoute(${alias})`);
}

// 3. Deep link with #anchor preserves anchor and routes to Companion › Shortcuts.
eq(
  resolveRoute("shortcuts#summon"),
  { section: "companion", sub: "shortcuts", anchor: "summon" },
  "shortcuts anchor route",
);

// 4. Reorganized homes for previously misplaced pages.
eq(resolveRoute("defaults"), { section: "desktop", sub: "defaults" }, "defaults under desktop");
eq(resolveRoute("activity"), { section: "safety", sub: "activity" }, "activity under safety");
eq(resolveRoute("mcp"), { section: "integrations", sub: "mcp" }, "mcp under integrations");
eq(resolveRoute("skills"), { section: "integrations", sub: "skills" }, "skills under integrations");
eq(resolveRoute("memory"), { section: "profile", sub: "memory" }, "memory under profile");

// 5. Search index covers every leaf section and every sub-tab.
const index = buildBaseSearchIndex();
const keys = new Set(index.map((h) => h.key));
for (const sec of SECTIONS) {
  if (!sec.subTabs?.length) {
    ok(keys.has(sec.id), `missing search hit for leaf ${sec.id}`);
  } else {
    for (const st of sec.subTabs) {
      ok(keys.has(`${sec.id}:${st.id}`), `missing search hit for ${sec.id}:${st.id}`);
    }
  }
}

// 6. Search keywords cover the 0.4.1 Tools & Activity controls.
const searchFor = (q: string) => index.filter((h) => h.haystack.includes(q.toLowerCase())).map((h) => h.key);
ok(searchFor("always asks").includes("safety:tools"), "search finds tools for 'always asks'");
ok(searchFor("keep activity").includes("safety:activity"), "search finds activity for 'keep activity'");
ok(searchFor("clear activity").includes("safety:activity"), "search finds activity for 'clear activity'");
ok(searchFor("retention").includes("safety:activity"), "search finds activity for 'retention'");
ok(searchFor("agent profile").includes("desktop:browser"), "search finds browser for 'agent profile'");
ok(searchFor("autofill").includes("desktop:browser"), "search finds browser for 'autofill'");
ok(searchFor("own answers").includes("desktop:browser"), "search finds browser for 'own answers'");
ok(searchFor("trust").includes("integrations:skills"), "search finds skills for 'trust'");
ok(searchFor("imported").includes("integrations:skills"), "search finds skills for 'imported'");
ok(searchFor("triggers").includes("integrations:skills"), "search finds skills for 'triggers'");
ok(searchFor("allowed tools").includes("integrations:skills"), "search finds skills for 'allowed tools'");

console.log("settings nav: all tests passed");
