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
  removeAllCreated,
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
    // Everything one create call made: the item first, then (for an ancestry, background or
    // class) the feats pf2e created from its `system.items`. The guard's clean-up removes all
    // of them, since pf2e's grant cascade does not cover those feats.
    const [created, ...granted] = await runWithChoiceGuard(
      async (): Promise<FoundryDocumentLike[]> => {
        if (params.actorId !== undefined) {
          const actor = game.actors.get(params.actorId);
          if (!actor) {
            throw new BridgeError("not-found", `actor not found: ${params.actorId}`);
          }
          const items = await createEmbeddedChecked(actor, "Item", [payload]);
          const [item] = items;
          if (!item) {
            throw new BridgeError("foundry-error", "item creation returned no document");
          }
          warnings = collectRuleWarnings(item.name, sentSystem, item);
          return items;
        }
        // World items have no owning actor, so pf2e's data-prep (which instantiates
        // rule elements) never runs on them — there is nothing to read back.
        return [await createChecked(getDocumentClass("Item"), payload)];
      },
      {
        actorId: params.actorId ?? null,
        // Everything here was made by this call, so deleting it is within bounds.
        discard: removeAllCreated,
        unselectedFlags: unselectedChoiceFlags(payload, sluggify),
        answers: Object.values(params.rulesSelections ?? {}),
      },
    );
    if (!created) {
      throw new BridgeError("foundry-error", "item creation returned no document");
    }

    const result: CreateItemResult = {
      uuid: created.uuid,
      id: created.id,
      name: created.name,
      ...(granted.length > 0 ? { grantedItemUuids: granted.map((g) => g.uuid) } : {}),
      warnings,
    };
    auditLog("create-item", params, `ok (${created.id}, ${granted.length} granted)`);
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
