/**
 * ChoiceSet handling for item creation. pf2e opens a picker dialog (PickAThingPrompt) for
 * every ChoiceSet rule element that has no `selection` when an item lands on an actor; in a
 * headless GM tab nobody answers, so the bridge call times out. This file has two halves:
 *
 * - the pure half writes the caller's `rulesSelections` into the payload's rule sources
 *   (`selection` on ChoiceSet rules, `preselectChoices` on GrantItem rules), the only inputs
 *   pf2e reads during creation;
 * - the guard half closes any picker that still opens, remembers what it offered, and turns
 *   that into a typed `choice-required` error so the caller can retry with an answer.
 */
import { BridgeError } from "@astra/portal-shared";

/** pf2e's `sluggify`; injected so the pure functions run without pf2e. */
type Sluggify = (text: string, options?: { camel?: "dromedary" | "bactrian" | null }) => string;

/** Faithful copy of pf2e's `sluggify(text, { camel: "dromedary" })`, used when the runtime
 * global is unavailable. */
const fallbackSluggify: Sluggify = (text) =>
  text
    .replaceAll(/[^-\p{White_Space}\p{Alphabetic}\p{Mark}\p{Decimal_Number}\p{Join_Control}]/gu, "")
    .replaceAll(/[-_]+/g, " ")
    .replaceAll(
      /\p{Uppercase_Letter}|[^\p{Alphabetic}\p{Mark}\p{Decimal_Number}\p{Join_Control}]\p{Lowercase_Letter}/gu,
      (m, offset: number) => (offset === 0 ? m.toLowerCase() : m.toUpperCase()),
    )
    .replaceAll(/\s+/g, "");

/** `game.pf2e.system.sluggify` when pf2e exposes it, else {@link fallbackSluggify}. */
export function runtimeSluggify(): Sluggify {
  return game.pf2e?.system?.sluggify ?? fallbackSluggify;
}

type Rule = Record<string, unknown>;

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

/** The flag pf2e files a ChoiceSet's answer under: the rule's own `flag` with characters
 * outside `[-a-z0-9]` stripped, else the dromedary slug of the rule slug, the item slug or
 * the item name. */
export function choiceSetFlag(
  rule: Rule,
  item: { slug?: unknown; name?: unknown },
  sluggify: Sluggify,
): string {
  if (typeof rule.flag === "string" && rule.flag.length > 0) {
    return rule.flag.replaceAll(/[^-a-z0-9]/gi, "");
  }
  const source = [rule.slug, item.slug, item.name].find(
    (v): v is string => typeof v === "string" && v.length > 0,
  );
  return sluggify(source ?? "", { camel: "dromedary" });
}

function rulesOf(payload: Record<string, unknown>): Rule[] {
  const system = payload.system;
  if (!isRecord(system) || !Array.isArray(system.rules)) return [];
  return system.rules.filter(isRecord);
}

function itemIdentity(payload: Record<string, unknown>): { slug?: unknown; name?: unknown } {
  const system = isRecord(payload.system) ? payload.system : {};
  return { slug: system.slug, name: payload.name };
}

/** Returns a copy of `payload` whose rule sources carry the caller's answers: a ChoiceSet
 * whose computed flag is a key of `selections` gets `selection`; every GrantItem rule gets
 * the entries no ChoiceSet of this item consumed, merged into `preselectChoices` without
 * overwriting keys it already has. The input payload is never mutated. */
export function applyRulesSelections(
  payload: Record<string, unknown>,
  selections: Record<string, unknown> | undefined,
  sluggify: Sluggify,
): Record<string, unknown> {
  if (selections === undefined || Object.keys(selections).length === 0) return payload;
  const system = isRecord(payload.system) ? payload.system : undefined;
  if (system === undefined || !Array.isArray(system.rules)) return payload;

  const identity = itemIdentity(payload);
  const rules = system.rules.map((r: unknown) => (isRecord(r) ? { ...r } : r));
  const consumed = new Set<string>();
  for (const rule of rules) {
    if (!isRecord(rule) || rule.key !== "ChoiceSet") continue;
    const flag = choiceSetFlag(rule, identity, sluggify);
    if (Object.hasOwn(selections, flag)) {
      rule.selection = selections[flag];
      consumed.add(flag);
    }
  }
  const forGrants: Record<string, string> = {};
  for (const [flag, value] of Object.entries(selections)) {
    if (!consumed.has(flag) && typeof value === "string") forGrants[flag] = value;
  }
  for (const rule of rules) {
    if (!isRecord(rule) || rule.key !== "GrantItem" || Object.keys(forGrants).length === 0) {
      continue;
    }
    const existing = isRecord(rule.preselectChoices) ? rule.preselectChoices : {};
    rule.preselectChoices = { ...forGrants, ...existing };
  }
  return { ...payload, system: { ...system, rules } };
}

/** The flags of the payload's ChoiceSet rules that have no `selection`, in rule order. */
export function unselectedChoiceFlags(
  payload: Record<string, unknown>,
  sluggify: Sluggify,
): string[] {
  const identity = itemIdentity(payload);
  return rulesOf(payload)
    .filter((r) => r.key === "ChoiceSet" && (r.selection === undefined || r.selection === null))
    .map((r) => choiceSetFlag(r, identity, sluggify));
}

/** One picker dialog the guard closed. */
interface CaughtPrompt {
  itemName: string;
  prompt: string;
  choices: Array<{ value: string; label: string }>;
}

/** The slice of pf2e's `PickAThingPrompt` the guard reads and answers. */
interface PickerApp {
  item?: { name?: unknown; parent?: { id?: unknown } | null };
  prompt?: unknown;
  choices?: unknown;
  selection?: unknown;
  close(): unknown;
}

const PICKER_HOOK = "renderPickAThingPrompt";

function deepEqual(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  return JSON.stringify(a) === JSON.stringify(b);
}

/** A choice label compared loosely: lower-cased, and also with any `Category: ` prefix
 * dropped, since pf2e labels some choices that way ("Bloodline: Undead"). */
function labelForms(label: string): string[] {
  const lower = label.trim().toLowerCase();
  const colon = lower.lastIndexOf(": ");
  return colon === -1 ? [lower] : [lower, lower.slice(colon + 2)];
}

/** The choice a picker should take: the first choice whose `value` deep-equals one of the
 * answers, else the first whose `label` (or the part after a `Category: ` prefix) equals a
 * string answer ignoring case. */
function matchChoice(choices: Record<string, unknown>[], answers: unknown[]): unknown {
  for (const answer of answers) {
    const hit = choices.find((c) => deepEqual(c.value, answer));
    if (hit) return hit;
  }
  for (const answer of answers) {
    if (typeof answer !== "string") continue;
    const wanted = answer.trim().toLowerCase();
    const hit = choices.find(
      (c) => typeof c.label === "string" && labelForms(c.label).includes(wanted),
    );
    if (hit) return hit;
  }
  return undefined;
}

/** Starts catching ChoiceSet pickers for items on the actor `actorId`. The render hook is global
 * to the GM tab, so a picker for any other actor (a human GM working a sheet at the same time) is
 * left alone. A picker with a choice matching one of `answers` (the values of the caller's
 * `rulesSelections`) is answered with it, so pf2e carries on with that pick. Any other picker is
 * recorded and closed with no selection (pf2e then ignores that rule instead of waiting). Call
 * `release` when the create is over. */
function captureChoicePrompts(
  actorId: string | null,
  answers: unknown[],
): {
  prompts: CaughtPrompt[];
  release(): void;
} {
  const prompts: CaughtPrompt[] = [];
  const onRender = (app: PickerApp): void => {
    if (actorId === null || app.item?.parent?.id !== actorId) return;
    const rawChoices = Array.isArray(app.choices)
      ? (app.choices as unknown[]).filter(isRecord)
      : [];
    const match = matchChoice(rawChoices, answers);
    if (match !== undefined) {
      app.selection = match;
      void app.close();
      return;
    }
    prompts.push({
      itemName: typeof app.item?.name === "string" ? app.item.name : "(unknown item)",
      prompt: typeof app.prompt === "string" ? app.prompt : "",
      choices: rawChoices.map((c) => ({
        value: typeof c.value === "string" ? c.value : JSON.stringify(c.value),
        label: typeof c.label === "string" ? c.label : "",
      })),
    });
    void app.close();
  };
  const id = Hooks.on(PICKER_HOOK, onRender);
  return { prompts, release: () => Hooks.off(PICKER_HOOK, id) };
}

const CHOICE_CAP = 60;

/** The `choice-required` error: per picker, the item and its choices as `label = value`
 * (capped), the unanswered ChoiceSet flags, and how to retry. */
function choiceRequiredError(prompts: CaughtPrompt[], unselectedFlags: string[]): BridgeError {
  const blocks = prompts.map((p) => {
    const shown = p.choices.slice(0, CHOICE_CAP).map((c) => `  ${c.label} = ${c.value}`);
    const more = p.choices.length - shown.length;
    if (more > 0) shown.push(`  +${more} more`);
    const title = p.prompt.length > 0 ? ` (${p.prompt})` : "";
    return `item "${p.itemName}"${title} needs a choice:\n${shown.join("\n")}`;
  });
  const flags =
    unselectedFlags.length > 0
      ? `ChoiceSet flags with no selection: ${unselectedFlags.join(", ")}. `
      : "";
  return new BridgeError(
    "choice-required",
    `${blocks.join("\n")}\n${flags}The created document was deleted. Retry with ` +
      "rulesSelections: { <flag>: <value> }, where <value> is one of the values above.",
  );
}

/** The tail of the guarded-create queue: guarded creates run one at a time, so two overlapping
 * portal calls never see (and answer, or reject) each other's pickers. */
let guardQueue: Promise<unknown> = Promise.resolve();

/** What one guarded create needs besides the create itself. */
interface ChoiceGuardOptions<T> {
  /** The actor whose items' pickers this call owns; `null` (a world item) owns none. */
  actorId: string | null;
  /** Deletes what the create made, given its result. */
  discard: (result: T) => Promise<void>;
  /** The payload's ChoiceSet flags with no selection, for the error message. */
  unselectedFlags: string[];
  /** The values of the caller's `rulesSelections`, used to answer pickers by value or label. */
  answers: unknown[];
}

async function guarded<T>(run: () => Promise<T>, options: ChoiceGuardOptions<T>): Promise<T> {
  const capture = captureChoicePrompts(options.actorId, options.answers);
  let result: T;
  try {
    result = await run();
  } finally {
    capture.release();
  }
  if (capture.prompts.length > 0) {
    await options.discard(result);
    throw choiceRequiredError(capture.prompts, options.unselectedFlags);
  }
  return result;
}

/** Runs `run` (a create call) with the picker guard on, queued behind any other guarded create.
 * A picker on `actorId`'s items is answered from `answers` when one matches; if a picker nothing
 * answers opened, calls `discard` with the result so the caller can delete what was created,
 * then throws `choice-required`. A failure inside `run` passes through unchanged. */
export function runWithChoiceGuard<T>(
  run: () => Promise<T>,
  options: ChoiceGuardOptions<T>,
): Promise<T> {
  const next = guardQueue.then(() => guarded(run, options));
  guardQueue = next.catch(() => undefined);
  return next;
}
