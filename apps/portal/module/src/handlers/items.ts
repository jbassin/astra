/**
 * Item tools: author an item (`create-item`) and the player-facing item lookup
 * (`query-item`), which only shows what a player could see in Foundry. Its visibility
 * gates are in `./itemAccess`, the detail projection in `./itemDetail` and the name search
 * in `./itemSearch`.
 */
import {
  CreateItemParams,
  type CreateItemResult,
  QueryItemParams,
  type QueryItemResult,
  type BridgeToolHandlers,
  BridgeError,
} from "@astra/portal-shared";

import {
  applyRulesSelections,
  runtimeSluggify,
  runWithChoiceGuard,
  unselectedChoiceFlags,
} from "./choices";
import { resolveItemForFetch } from "./itemAccess";
import { buildItemDetail } from "./itemDetail";
import { searchItemsByName } from "./itemSearch";
import { buildCreatePayload, payloadSystem } from "./payloads";
import {
  auditLog,
  collectRuleWarnings,
  createChecked,
  createEmbeddedChecked,
  removeCreated,
  writeGate,
} from "./writes";

/** `create-item` — hand-authors a new item from scratch or
 * clones+patches a compendium base, either as a standalone world item or embedded
 * directly on an actor (`actorId`). `rulesSelections` answers ChoiceSet rules: it is written
 * into the rule sources (`selection`, `preselectChoices`) and mirrored into
 * `flags.pf2e.rulesSelections`; a picker that still opens is closed and reported as
 * `choice-required` (see `./choices`). Only the actor-embedded path gets a RE read-back — a world
 * item has no owner, so pf2e never instantiates its rule elements at all. */
async function handleCreateItem(rawParams: unknown): Promise<CreateItemResult> {
  const params = CreateItemParams.parse(rawParams);
  try {
    writeGate(1);

    const sluggify = runtimeSluggify();
    const payload = applyRulesSelections(
      await buildCreatePayload("create-item", params, {
        extraFlags:
          params.rulesSelections !== undefined
            ? { pf2e: { rulesSelections: params.rulesSelections } }
            : undefined,
      }),
      params.rulesSelections,
      sluggify,
    );
    const sentSystem = payloadSystem(payload);

    let warnings: string[] = [];
    const created = await runWithChoiceGuard(
      async (): Promise<FoundryDocumentLike> => {
        if (params.actorId !== undefined) {
          const actor = game.actors.get(params.actorId);
          if (!actor) {
            throw new BridgeError("not-found", `actor not found: ${params.actorId}`);
          }
          const [item] = await createEmbeddedChecked(actor, "Item", [payload]);
          if (!item) {
            throw new BridgeError("foundry-error", "item creation returned no document");
          }
          warnings = collectRuleWarnings(item.name, sentSystem, item);
          return item;
        }
        // World items have no owning actor, so pf2e's data-prep (which instantiates
        // rule elements) never runs on them — there is nothing to read back.
        return createChecked(getDocumentClass("Item"), payload);
      },
      // The item is portal-stamped, so deleting it is within bounds.
      removeCreated,
      unselectedChoiceFlags(payload, sluggify),
      Object.values(params.rulesSelections ?? {}),
    );

    const result: CreateItemResult = {
      uuid: created.uuid,
      id: created.id,
      name: created.name,
      warnings,
    };
    auditLog("create-item", params, `ok (${created.id})`);
    return result;
  } catch (err) {
    auditLog("create-item", params, `denied/failed: ${String(err)}`);
    throw err;
  }
}

/** `query-item` — an id/uuid fetch renders ONE item's full
 * detail; a name search returns a provenance-labeled hit LIST (never a single
 * item, even when exactly one hit matches — so a caller always sees
 * cross-scope name collisions, e.g. a world "Dagger" AND an embedded "Dagger"). */
async function handleQueryItem(rawParams: unknown): Promise<QueryItemResult> {
  const params = QueryItemParams.parse(rawParams);
  if (params.uuid !== undefined) {
    const resolved = await resolveItemForFetch(params.uuid);
    return { kind: "item", item: buildItemDetail(resolved) };
  }
  const hits = await searchItemsByName(params.name as string, params.limit);
  return { kind: "hits", hits };
}

/** This module's handlers, keyed by tool name; `./index.ts` assembles them into
 * `TOOL_HANDLERS`. */
export const itemHandlers = {
  "create-item": handleCreateItem,
  "query-item": handleQueryItem,
} satisfies Partial<BridgeToolHandlers>;
