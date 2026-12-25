// Self-contained tests for the pictures in a step (runnable via `pnpm test` in companion/).

const { pictureUrl } = (await import(new URL("./stepPictures.ts", import.meta.url).href)) as typeof import("./stepPictures");

function eq(actual: unknown, expected: unknown, what: string): void {
  if (actual !== expected) throw new Error(`${what}: expected ${expected}, got ${actual}`);
}

eq(pictureUrl({ kept: true, mime: "image/png", data: "aGk=" }), "data:image/png;base64,aGk=", "a kept picture");
eq(pictureUrl({ kept: false }), null, "SPA no longer has it");
eq(pictureUrl({ kept: true, mime: "image/png" }), null, "no picture in the answer");
// What a picture shows is up to other programs, so its type and text never reach the page as they are.
eq(pictureUrl({ kept: true, mime: "image/svg+xml", data: "aGk=" }), null, "a type that can hold a script");
eq(pictureUrl({ kept: true, mime: "image/png", data: 'aGk="><b>' }), null, "text that is not base64");

console.log("step pictures: all tests passed");
