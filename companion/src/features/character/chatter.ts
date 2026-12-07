// What the character says and does of its own accord (2026-12-06, ADR-0021 note). Every line
// answers the user's own input, sleep or a quiet moment. None says the agent is working,
// searching or doing anything it is not; real work is shown only by real events.

import type { CompanionPrefs, Reaction } from "../../core/types";

export const LINES = {
  click: [
    "Hi there!", "Hehe, that tickles!", "Boop!", "Oh, hello!", "You found me!", "Yes?",
    "Need something?", "Hey!", "Click me twice to chat!", "Heh!", "Ready for action!",
    "Right here!", "Beep boop!", "At your service!",
  ],
  pet: [
    "Aww, thanks!", "That's nice!", "You're the best!", "Happy happy!", "More please!",
    "Hehe, stop it~", "Best human ever!", "Warm fuzzies!",
  ],
  dance: [
    "Boogie time!", "Check out these moves!", "*tiny dance*", "Feeling the rhythm!", "Ooh yeah!",
  ],
  shy: [
    "Oh! Um, hi!", "Aw shucks…", "You're making me blush!", "Hehe, thanks…",
  ],
  proud: [
    "Ta-da!", "Looking sharp!", "Nailed it!", "Sparkle mode!", "Ready for anything!",
  ],
  dizzy: [
    "Whoa…", "The room is spinning…", "Easy there!", "Too many clicks!", "Wobbly…",
    "Seeing pixel stars…",
  ],
  scared: [
    "Whoa, careful!", "Put me down!", "Eek!", "Not so high!", "Hold on tight!",
    "My feet can't reach!",
  ],
  carried: [
    "Wheee!", "Up we go!", "Where are we going?", "I can fly!", "Weeee!", "What a view!",
    "Scenic tour!",
  ],
  zoom: [
    "Zoom zoom!!", "Super SPA away!", "Warp speed!", "To the other monitor!", "Whooosh!",
  ],
  land: [
    "Nice landing!", "Ta-da!", "Safe and sound!", "New spot!", "Stuck the landing!", "Phew!",
    "10 out of 10!", "Cozy corner!", "Whoa—meant to do that!",
  ],
  idle: [
    "La la la…", "*hums a tune*", "I like it here.", "Just hanging out.", "Ask me anything!",
    "Time for a stretch?", "Don't forget to drink water!", "I'm here if you need me.",
    "*looks around*", "Psst! Double-click me to chat.", "What a nice day.", "*whistles*",
    "Drop a file on me anytime!", "All quiet on the desktop.",
  ],
  night: [
    "Nap time!", "Sweet dreams!", "Zzz… o'clock", "Five more minutes…", "Recharging…",
    "Nighty night!", "Snooze mode!", "Bedtime!", "Dreaming of bytes…", "Off to dreamland!",
  ],
  morning: ["I'm up!", "Yawn… hi!", "Ready!", "Good morning!", "Ready when you are!", "Refreshed!"],
  // A file or image dropped on the character (ADR-0049): it opens a new chat with it.
  catch: [
    "Ooh, for me?", "Got it!", "Special delivery!", "Nice catch!", "What's this?", "Ooh, shiny!",
    "Into the chat it goes!", "Thanks!", "Caught it!", "Let's take a look!",
  ],
};
export type LineKind = keyof typeof LINES;

const last = new Map<string, string>();

/** A random item, never the one this list gave last time. */
export function pickNew<T extends string>(key: string, list: readonly T[]): T {
  const choices = list.length > 1 ? list.filter((x) => x !== last.get(key)) : list;
  const got = choices[Math.floor(Math.random() * choices.length)];
  last.set(key, got);
  return got;
}

/** A line of this kind; the same line never comes twice in a row. */
export const line = (kind: LineKind) => pickNew(`line:${kind}`, LINES[kind]);

/** Reactions to one click, a stroke of quick clicks, a drag, landing, and file drop. */
export const CLICK: Reaction[] = [
  "poked", "giggle", "surprised", "laugh", "cheer", "love", "dance", "shy", "proud",
];
export const PET: Reaction[] = ["petted", "love", "shy", "giggle"];
export const DRAG: Reaction[] = ["held", "carried", "zoom"];
export const LAND: Reaction[] = ["land", "flop"];
/** Reactions to a file or image dropped on the character, one picked at random each time. */
export const DROP: Reaction[] = ["surprised", "cheer", "laugh", "love", "giggle", "wave", "proud"];

/** How likely a reaction comes with words, for each "Says things" choice. Sleep and waking
 * always say their line unless it is off. */
const CHANCE: Record<CompanionPrefs["chatter"], number> = { off: 0, sometimes: 0.35, often: 0.75 };
export const speaks = (chatter: CompanionPrefs["chatter"], always = false) =>
  chatter !== "off" && (always || Math.random() < CHANCE[chatter]);

/** Milliseconds until the next quiet-moment remark, or null for none. */
export function nextRemark(chatter: CompanionPrefs["chatter"]): number | null {
  if (chatter === "off") return null;
  const [lo, hi] = chatter === "often" ? [90, 240] : [240, 540]; // seconds
  return (lo + Math.random() * (hi - lo)) * 1000;
}
