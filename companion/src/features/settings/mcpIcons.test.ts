// Self-contained tests for the bundled MCP server icons (ADR-0068)
// (runnable with `node companion/src/features/settings/mcpIcons.test.ts`).

const load = (file: string) => import(new URL(`./${file}.ts`, import.meta.url).href);
const { SERVICE_ICONS, MIN_CONTRAST, contrast, serverLook } = (await load("mcpIcons")) as typeof import("./mcpIcons");
const { catalogIdFor, initials } = (await load("mcpMarketplace")) as typeof import("./mcpMarketplace");

function check(ok: boolean, what: string): void {
  if (!ok) throw new Error(what);
}

const catalogFile: string = new URL(
  "../../../../packages/spa-core/src/spa_core/integrations/mcp_catalog.json",
  import.meta.url,
).href;
const servers: { id: string; name: string; url: string }[] = (
  await import(catalogFile, { with: { type: "json" } })
).default.servers;

// Every bundled service has its own icon, and no icon is left over.
const ids = new Set(servers.map((e) => e.id));
for (const id of ids) check(Object.hasOwn(SERVICE_ICONS, id), `no icon for catalog entry ${id}`);
for (const id of Object.keys(SERVICE_ICONS)) check(ids.has(id), `icon ${id} has no catalog entry`);
const paths = Object.values(SERVICE_ICONS).map((i) => i.path);
check(new Set(paths).size === paths.length, "two services share one icon");

// Icons are plain path data and a colour: nothing that could load or run anything.
for (const [id, icon] of Object.entries(SERVICE_ICONS)) {
  check(/^[Mm][0-9A-Za-z .,-]+$/.test(icon.path), `${id} is not plain path data`);
  check(/^#[0-9a-f]{6}$/.test(icon.color), `${id} has a bad colour`);
  check(icon.kind === "mark" || icon.kind === "glyph", `${id} has a bad kind`);
}

// The shape stays visible on its tile, also in the fallback.
for (const e of servers) {
  const look = serverLook(e.name, e.id);
  check(look.icon !== null, `${e.id} falls back to letters`);
  check(contrast(look.ink, look.tile) >= MIN_CONTRAST, `${e.id} is too faint on its tile`);
}
for (const name of ["", "My notes", "笔记", "a", "constructor", "Server 12"]) {
  const look = serverLook(name, null);
  check(look.icon === null, `${name} must use the fallback`);
  check(contrast(look.ink, look.tile) >= 4.5, `fallback letters of "${name}" are hard to read`);
  check(initials(name).length > 0, `no letters for "${name}"`);
}

// A server can't take over a service's icon by using its name; only the exact address counts.
check(serverLook("Gmail", null).icon === null, "a name alone must not give a service icon");
check(serverLook("x", "constructor").icon === null, "an inherited key must not count as an icon");
check(catalogIdFor("https://gmailmcp.googleapis.com/mcp/v1self/", servers) === "gmail", "same address, trailing slash");
check(catalogIdFor("https://gmailmcp.example.com/mcp/v1", servers) === null, "another host");
check(catalogIdFor("", servers) === null && catalogIdFor(undefined, servers) === null, "no address");

console.log("mcpIcons: all tests passed");
