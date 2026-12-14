const url = new URL("./mcpMarketplace" + ".ts", import.meta.url).href;
const { credentialTarget } = (await import(url)) as typeof import("./mcpMarketplace");

const card = {
  id: "same-name",
  source: "registry",
  url: "https://one.example/mcp",
  key_header: "Authorization",
  key_prefix: "Bearer ",
};
for (const difference of [
  { url: "https://two.example/mcp" },
  { url: "https://one.example/mcp?account=2" },
  { key_header: "X-Key" },
  { key_prefix: "" },
  { source: "bundled" },
]) {
  if (credentialTarget(card) === credentialTarget({ ...card, ...difference })) {
    throw new Error("A different destination could reuse this key input.");
  }
}
