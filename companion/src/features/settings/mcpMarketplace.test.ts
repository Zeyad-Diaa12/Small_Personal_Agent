const url = new URL("./mcpMarketplace" + ".ts", import.meta.url).href;
const { authModeLabel, credentialTarget } = (await import(url)) as typeof import("./mcpMarketplace");

const card = {
  id: "same-name",
  source: "registry",
  url: "https://one.example/mcp",
  key_header: "Authorization",
  key_prefix: "Bearer ",
  second_key_header: "X-Org",
  second_key_prefix: "",
};
for (const difference of [
  { url: "https://two.example/mcp" },
  { url: "https://one.example/mcp?account=2" },
  { key_header: "X-Key" },
  { key_prefix: "" },
  { second_key_header: "X-Tenant" },
  { second_key_prefix: "Org " },
  { source: "bundled" },
]) {
  if (credentialTarget(card) === credentialTarget({ ...card, ...difference })) {
    throw new Error("A different destination could reuse this key input.");
  }
}

if (authModeLabel("own_app") !== "Your own app") {
  throw new Error(`Expected 'Your own app', got '${authModeLabel("own_app")}'`);
}
