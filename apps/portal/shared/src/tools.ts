/**
 * Param + result contracts for portal's MCP tools. Both
 * sides (the Foundry module's `handlers/` and portal-server's `mcp.ts`) import these
 * so the wire shape can't drift between them — the module parses incoming params with
 * these schemas at the edge (KDL-at-the-edges' sibling rule for the bridge wire), and
 * the server uses the same param schemas as each MCP tool's `inputSchema`.
 *
 * Deliberately **compact and LLM-friendly**: an index/search row is a handful of
 * scalars (uuid/id/name/type/pack/...), never a modeled pf2e `system.*` tree. A single
 * document fetch (`get-document`) crosses as `z.unknown()` — the whole point is
 * that portal never hand-authors pf2e schemas, so the full `toObject()` payload is
 * opaque cargo the LLM client reasons about directly.
 */
import { z } from "zod";

// ---------------------------------------------------------------------------
// list-compendium-packs
// ---------------------------------------------------------------------------

export const ListCompendiumPacksParams = z.object({}).strict();
export type ListCompendiumPacksParams = z.infer<typeof ListCompendiumPacksParams>;

/** One row per `game.packs` entry — enough to pick a pack for `search-compendium`'s
 * `packIds` filter or to browse what's on disk at all. */
export const CompendiumPackRow = z
  .object({
    id: z.string(), // the collection key, e.g. "pf2e.pathfinder-monster-core"
    label: z.string(),
    type: z.string(), // metadata.type: Actor/Item/JournalEntry/RollTable/...
    system: z.string().optional(),
    size: z.number().int().nonnegative().optional(),
  })
  .strict();
export type CompendiumPackRow = z.infer<typeof CompendiumPackRow>;

export const ListCompendiumPacksResult = z
  .object({
    packs: z.array(CompendiumPackRow),
  })
  .strict();
export type ListCompendiumPacksResult = z.infer<typeof ListCompendiumPacksResult>;

// ---------------------------------------------------------------------------
// search-compendium
// ---------------------------------------------------------------------------

export const SearchCompendiumParams = z
  .object({
    query: z.string().min(1).describe("Case-insensitive substring matched against entry names."),
    // The LLM-facing .describe() is load-bearing (found live, 2026-07-07): without it a
    // client guesses the pf2e subtype ("npc") and silently gets zero results.
    type: z
      .string()
      .optional()
      .describe(
        'Restrict to packs of one document class — the pack\'s metadata.type, e.g. "Actor" ' +
          '(statblocks/NPCs), "Item", "JournalEntry", "Scene". NOT the pf2e subtype: "npc" ' +
          "matches nothing (result rows report the subtype in their own type field).",
      ),
    packIds: z
      .array(z.string())
      .optional()
      .describe(
        'Restrict to specific pack collection keys, e.g. "pf2e.pathfinder-monster-core" ' +
          "(browse them with list-compendium-packs).",
      ),
    limit: z.number().int().positive().max(200).optional().describe("Max results (default 25)."),
  })
  .strict();
export type SearchCompendiumParams = z.infer<typeof SearchCompendiumParams>;

/** One ranked compendium index hit. `uuid` is the index entry's own Foundry-13 `uuid`
 * field (`Compendium.<pack>.<type>.<id>`) — never hand-constructed. */
export const CompendiumIndexRow = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    type: z.string(),
    pack: z.string(),
    packLabel: z.string(),
    img: z.string().optional(),
  })
  .strict();
export type CompendiumIndexRow = z.infer<typeof CompendiumIndexRow>;

export const SearchCompendiumResult = z
  .object({
    results: z.array(CompendiumIndexRow),
  })
  .strict();
export type SearchCompendiumResult = z.infer<typeof SearchCompendiumResult>;

// ---------------------------------------------------------------------------
// get-document
// ---------------------------------------------------------------------------

export const GetDocumentParams = z
  .object({
    uuid: z
      .string()
      .min(1)
      .describe(
        "The uuid field of a search/list result row — a compendium uuid " +
          '("Compendium.<pack>.<type>.<id>") or a world uuid ("Actor.<id>", "Scene.<id>", …).',
      ),
  })
  .strict();
export type GetDocumentParams = z.infer<typeof GetDocumentParams>;

/** The full `toObject()` payload, opaque by design — never model pf2e `system.*`. */
export const GetDocumentResult = z
  .object({
    uuid: z.string(),
    document: z.unknown(),
  })
  .strict();
export type GetDocumentResult = z.infer<typeof GetDocumentResult>;

// ---------------------------------------------------------------------------
// search-world
// ---------------------------------------------------------------------------

export const WorldSearchType = z.enum(["actors", "items", "journal", "scenes"]);
export type WorldSearchType = z.infer<typeof WorldSearchType>;

export const SearchWorldParams = z
  .object({
    query: z.string().min(1).describe("Case-insensitive substring matched against entry names."),
    types: z
      .array(WorldSearchType)
      .optional()
      .describe("World collections to search; defaults to all four when omitted."),
    limit: z.number().int().positive().max(200).optional().describe("Max results (default 25)."),
  })
  .strict();
export type SearchWorldParams = z.infer<typeof SearchWorldParams>;

export const WorldSearchRow = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    documentType: z.string(),
    folder: z.string().optional(),
  })
  .strict();
export type WorldSearchRow = z.infer<typeof WorldSearchRow>;

export const SearchWorldResult = z
  .object({
    results: z.array(WorldSearchRow),
  })
  .strict();
export type SearchWorldResult = z.infer<typeof SearchWorldResult>;

// ---------------------------------------------------------------------------
// list-scenes
// ---------------------------------------------------------------------------

export const ListScenesParams = z.object({}).strict();
export type ListScenesParams = z.infer<typeof ListScenesParams>;

export const SceneRow = z
  .object({
    id: z.string(),
    name: z.string(),
    active: z.boolean(),
  })
  .strict();
export type SceneRow = z.infer<typeof SceneRow>;

export const ListScenesResult = z
  .object({
    scenes: z.array(SceneRow),
  })
  .strict();
export type ListScenesResult = z.infer<typeof ListScenesResult>;

// ---------------------------------------------------------------------------
// get-current-scene
// ---------------------------------------------------------------------------

export const GetCurrentSceneParams = z.object({}).strict();
export type GetCurrentSceneParams = z.infer<typeof GetCurrentSceneParams>;

export const CurrentSceneInfo = z
  .object({
    id: z.string(),
    name: z.string(),
    grid: z.object({ size: z.number(), type: z.number() }).strict(),
    width: z.number(),
    height: z.number(),
    tokenCount: z.number().int().nonnegative(),
  })
  .strict();
export type CurrentSceneInfo = z.infer<typeof CurrentSceneInfo>;

/** `scene: null` is a normal, non-error outcome — an idle world (no active scene) isn't
 * a failure, it's just nothing to report. */
export const GetCurrentSceneResult = z
  .object({
    scene: CurrentSceneInfo.nullable(),
  })
  .strict();
export type GetCurrentSceneResult = z.infer<typeof GetCurrentSceneResult>;

// ---------------------------------------------------------------------------
// import-from-compendium (write tool — clone-from-compendium ONLY)
// ---------------------------------------------------------------------------

/** A generous absolute sanity bound on any single call's create count — NOT the real
 * create cap. The real cap is `cfg.portal.maxCreatesPerRequest` (server-enforced, pre-
 * bridge) plus the module's own hard `MODULE_MAX_CREATES_CEILING` backstop; this is
 * just enough to reject an obviously-malformed request (e.g. `quantity: 1e9`) at parse
 * time rather than let it reach either cap check. */
const SANE_QUANTITY_MAX = 1000;

export const ImportFromCompendiumParams = z
  .object({
    // This tool ONLY clones from a compendium; a world uuid is rejected.
    uuid: z
      .string()
      .min(1)
      .describe(
        'A compendium document\'s uuid ("Compendium.<pack>.<type>.<id>", from ' +
          "search-compendium) — never a world uuid; this tool only clones from a compendium.",
      ),
    quantity: z
      .number()
      .int()
      .positive()
      .max(SANE_QUANTITY_MAX)
      .default(1)
      .describe("How many copies to create in one call (the server's per-request cap applies)."),
    folder: z
      .string()
      .optional()
      .describe(
        "Name of an EXISTING world folder (of the matching document type) to file the new " +
          'document(s) under — looked up, never created; a missing folder is a typed "not-found" ' +
          "error, not a silent skip.",
      ),
  })
  .strict();
export type ImportFromCompendiumParams = z.infer<typeof ImportFromCompendiumParams>;

/** One created world document — same compact shape as the search rows. */
export const ImportedDocumentRow = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    documentType: z.string(),
  })
  .strict();
export type ImportedDocumentRow = z.infer<typeof ImportedDocumentRow>;

export const ImportFromCompendiumResult = z
  .object({
    rows: z.array(ImportedDocumentRow),
  })
  .strict();
export type ImportFromCompendiumResult = z.infer<typeof ImportFromCompendiumResult>;

// ---------------------------------------------------------------------------
// create-token (write tool — import-then-tokenize)
// ---------------------------------------------------------------------------

export const CreateTokenParams = z
  .object({
    uuid: z
      .string()
      .min(1)
      .optional()
      .describe(
        "A compendium document uuid to import first, then tokenize. Exactly one of uuid or " +
          "actorId must be given.",
      ),
    actorId: z
      .string()
      .min(1)
      .optional()
      .describe(
        "Id of an actor already in the world to tokenize. Exactly one of uuid or actorId " +
          "must be given.",
      ),
    x: z.number().describe("Scene pixel x coordinate for the drop (see get-current-scene)."),
    y: z.number().describe("Scene pixel y coordinate for the drop (see get-current-scene)."),
    quantity: z
      .number()
      .int()
      .positive()
      .max(SANE_QUANTITY_MAX)
      .default(1)
      .describe(
        "How many tokens to drop (each offset by one grid square so they don't stack exactly); " +
          "when uuid is given, also how many copies of the actor to import.",
      ),
  })
  .strict()
  .refine((v) => (v.uuid !== undefined) !== (v.actorId !== undefined), {
    message: "exactly one of uuid or actorId must be given",
    path: ["uuid"],
  });
export type CreateTokenParams = z.infer<typeof CreateTokenParams>;

export const CreatedTokenRow = z
  .object({
    id: z.string(),
    x: z.number(),
    y: z.number(),
  })
  .strict();
export type CreatedTokenRow = z.infer<typeof CreatedTokenRow>;

export const CreateTokenResult = z
  .object({
    actor: z.object({ uuid: z.string(), id: z.string(), name: z.string() }).strict(),
    tokens: z.array(CreatedTokenRow),
    sceneId: z.string(),
  })
  .strict();
export type CreateTokenResult = z.infer<typeof CreateTokenResult>;

// ---------------------------------------------------------------------------
// create-journal (write tool)
// ---------------------------------------------------------------------------

export const CreateJournalParams = z
  .object({
    name: z.string().min(1).describe("The journal entry's title."),
    content: z.string().describe("HTML body for the journal's single text page."),
    folder: z
      .string()
      .optional()
      .describe(
        'Name of an EXISTING "JournalEntry"-type world folder — looked up, never created; ' +
          'a missing folder is a typed "not-found" error.',
      ),
  })
  .strict();
export type CreateJournalParams = z.infer<typeof CreateJournalParams>;

export const CreateJournalResult = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
  })
  .strict();
export type CreateJournalResult = z.infer<typeof CreateJournalResult>;

// ---------------------------------------------------------------------------
// Authoring tools — 8 write tools that, unlike the read tools, do carry pf2e
// `system` data (a hybrid: clone-from-compendium-then-patch via `baseUuid`,
// OR full hand-authored `system` JSON where no base fits). Every create is
// portal-stamped module-side and every create result carries a
// `warnings` array (a read-back): pf2e's `npc`/`spell`/`equipment`/... types
// are template.json — no schema validation, garbage stored silently — and rule
// elements (system.rules) are never DB-validated (a bad RE just goes
// `ignored: true` at actor data-prep). A create can report "ok" and still be
// wrong, so the module inspects what it actually made and says so, rather than
// pretending success.
// ---------------------------------------------------------------------------

// --- create-actor ---

export const CreateActorType = z.enum(["npc", "hazard", "character"]);
export type CreateActorType = z.infer<typeof CreateActorType>;

export const CreateActorParams = z
  .object({
    type: CreateActorType.describe(
      'pf2e actor subtype. "npc" is a template.json type — NO schema validation, garbage is ' +
        "stored silently (verified against pf2e-7.12.2); prefer a baseUuid clone when a " +
        'reasonably close statblock exists. "hazard" is a DataModel — strictly validated, so a ' +
        "bad field throws a typed validation-failed error naming the problem instead of quietly " +
        'storing junk. "character" is a player character, also a template.json type (no ' +
        "validation): create it bare, then add its ancestry, heritage, background, class and " +
        "feats as items (`items` here or create-item with `actorId`). Set `ownership` so the " +
        "player can open the sheet.",
    ),
    name: z.string().min(1).describe("The actor's display name."),
    ownership: z
      .record(z.string(), z.number().int().min(0).max(3))
      .optional()
      .describe(
        'Foundry ownership levels by user id, plus an optional "default" key: 0 none, 1 ' +
          'limited, 2 observer, 3 owner. E.g. { "<userId>": 3 } makes that player the owner. ' +
          "Replaces any ownership a cloned base carries.",
      ),
    rulesSelections: z
      .record(z.string(), z.unknown())
      .optional()
      .describe(
        "Answers for ChoiceSets in the embedded `items`: same meaning as create-item's " +
          "`rulesSelections` (keyed by ChoiceSet flag; every value also answers a picker, such " +
          "as a class feature's, whose choice value or label it equals). An unanswered picker " +
          "fails with choice-required and the new actor is deleted.",
      ),
    system: z
      .record(z.string(), z.unknown())
      .optional()
      .describe(
        "Opaque pf2e system data, deep-merged over Foundry's actor-type defaults (never " +
          "modeled or validated at this layer). NPCs take ability MODIFIERS directly at " +
          "abilities.<key>.mod (not scores), plus attributes.{ac.value, hp.value, hp.max, " +
          "speed}, saves.<key>.value, perception.mod, skills.<slug>.base, traits.{value, " +
          "rarity, size.value}, details.level.value. Omit entirely to accept Foundry's bare " +
          "defaults (a valid, if blank, actor).",
      ),
    items: z
      .array(z.record(z.string(), z.unknown()))
      .optional()
      .describe(
        "Embedded item source documents to create alongside the actor in the same call — e.g. " +
          'melee strikes (type "melee": bonus.value + damageRolls), special-ability "action" ' +
          "items (mechanics often live as @Damage/@Check enrichers in the HTML description, not " +
          "structured fields), or a spellcastingEntry plus its spells (set each spell's " +
          "system.location.value to the entry's id to make it castable — see create-item). Each " +
          "element is a full, structurally opaque item-source object (name/type/system/...), " +
          "the same opaque-payload posture as this tool's own `system`. Counts against the " +
          "per-request create cap alongside the actor itself: 1 + items.length.",
      ),
    baseUuid: z
      .string()
      .min(1)
      .optional()
      .describe(
        "A compendium document's uuid (from search-compendium) to clone as the starting point, " +
          "then patch with `system`/`items` on top — the safest path when a " +
          "reasonably close statblock already exists; the source compendium document is never " +
          "modified.",
      ),
    folder: z
      .string()
      .optional()
      .describe(
        'Name of an EXISTING "Actor"-type world folder to file the new actor under — looked up, ' +
          'never created; a missing folder is a typed "not-found" error.',
      ),
    img: z.string().optional().describe("Portrait/token image path or URL."),
  })
  .strict();
export type CreateActorParams = z.infer<typeof CreateActorParams>;

export const CreateActorResult = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    itemUuids: z
      .array(z.string())
      .optional()
      .describe("Uuids of any embedded items created from `items`, in the same order."),
    warnings: z
      .array(z.string())
      .describe(
        "Read-back findings — e.g. a rule element that came back ignored at data-prep, or a " +
          "template.json field that plainly didn't take. Always present, even when empty: an " +
          "empty array is itself the signal that the read-back ran and found nothing wrong.",
      ),
  })
  .strict();
export type CreateActorResult = z.infer<typeof CreateActorResult>;

// --- create-item ---

/** The pf2e item subtypes portal can author. A mix of DataModel types (`effect`,
 * `condition`, `melee`, `feat`, `action`, `class`, `heritage` — strictly validated) and
 * template.json types
 * (the rest — no schema validation). */
export const Pf2eItemType = z.enum([
  "ancestry",
  "heritage",
  "background",
  "class",
  "deity",
  "effect",
  "spell",
  "spellcastingEntry",
  "equipment",
  "weapon",
  "armor",
  "consumable",
  "feat",
  "action",
  "melee",
  "lore",
  "condition",
  "treasure",
  "backpack",
  "kit",
  "shield",
]);
export type Pf2eItemType = z.infer<typeof Pf2eItemType>;

export const CreateItemParams = z
  .object({
    name: z.string().min(1).describe("The item's display name."),
    type: Pf2eItemType.describe(
      '"effect"/"condition"/"melee"/"feat"/"action"/"class"/"heritage" are DataModels — ' +
        "strictly validated, a bad field throws a typed validation-failed error. The rest are " +
        "template.json types — no schema validation, garbage stored silently. " +
        '"ancestry"/"heritage"/"background"/"class"/"deity" are character-building items: ' +
        "clone them with `baseUuid` and embed them with `actorId`. Embedding one replaces the " +
        "character's existing item of that type, and an ancestry/background/class also " +
        "creates the feats it lists (a class: its class features up to the actor's level), " +
        "reported in `grantedItemUuids`.",
    ),
    system: z
      .record(z.string(), z.unknown())
      .optional()
      .describe(
        "Opaque pf2e system data, deep-merged over the type's defaults. Rule elements " +
          "ride system.rules — an unvalidated array; a bad RE is silently marked ignored:true " +
          "at actor data-prep and surfaced here as warnings[] when this item is created " +
          'embedded on an actor. AURAS ARE A TWO-ITEM PATTERN: this item carries {key:"Aura", ' +
          "radius, effects:[{uuid, affects, events, save, removeOnExit}]} pointing at a " +
          "SEPARATE companion effect item (create it first, world or compendium uuid) that " +
          "carries the actual modifier rule elements — the aura carrier alone does nothing. A " +
          "spell is castable only once system.location.value equals a spellcastingEntry item's " +
          "id — create the entry first. For a creature that should visibly glow, put a " +
          "TokenLight rule element here (it moves with the token); create-light instead places " +
          "static, unattached scene furniture (a torch, a room's ambient glow) — the two tools " +
          "are not interchangeable.",
      ),
    actorId: z
      .string()
      .optional()
      .describe(
        "Id of a world actor to create this item embedded ON, instead of as a standalone world " +
          "item. Required for strikes/spells/effects that should belong to a specific NPC or PC.",
      ),
    baseUuid: z
      .string()
      .min(1)
      .optional()
      .describe(
        "A compendium document's uuid (from search-compendium) to clone as the starting point, " +
          "then patch with `system` on top — strongly preferred for spells (keeps " +
          "pf2e's math sane) and for anything with a close-enough existing source.",
      ),
    rulesSelections: z
      .record(z.string(), z.unknown())
      .optional()
      .describe(
        "Answers for this item's ChoiceSet rule elements, keyed by the ChoiceSet's flag (its " +
          "`flag` field, else the camelCased slug of the rule/item name). The value must equal " +
          "one of the choice values: for a ChoiceSet that filters the compendium, the " +
          "compendium item UUID (Compendium.pf2e.feats-srd.Item.<id>). Entries no ChoiceSet " +
          "of this item uses also seed the ChoiceSets of items it grants (GrantItem " +
          "preselectChoices), e.g. a dedication's granted feat. Every value also answers any " +
          "nested picker (such as a class's muse or doctrine, which no rule source can " +
          "reach) by equalling one of its choice values or, case-insensitively, a choice " +
          "label (or the part after a `Category: ` prefix, as in 'Bloodline: Undead'). " +
          "If a picker still opens " +
          "(no entry, or a value that matches no choice) the call fails fast with a typed " +
          "choice-required error that lists the choices as `label = value`, and the item is " +
          "deleted; retry with rulesSelections set from that list.",
      ),
    img: z.string().optional().describe("Item icon path or URL."),
  })
  .strict();
export type CreateItemParams = z.infer<typeof CreateItemParams>;

export const CreateItemResult = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    grantedItemUuids: z
      .array(z.string())
      .optional()
      .describe(
        "Uuids of other items pf2e created in the same call (an ancestry's, background's or " +
          "class's feats). Only present when there are some.",
      ),
    warnings: z
      .array(z.string())
      .describe(
        "Read-back findings — rule elements found ignored:true after this item was " +
          "instantiated (an unknown RE key, a malformed Aura/TokenLight config, ...). Always " +
          "present, even when empty.",
      ),
  })
  .strict();
export type CreateItemResult = z.infer<typeof CreateItemResult>;

// --- apply-condition ---

export const ConditionAction = z.enum(["increase", "decrease", "toggle"]);
export type ConditionAction = z.infer<typeof ConditionAction>;

export const PersistentDamageParams = z
  .object({
    formula: z.string().min(1).describe('Damage formula, e.g. "2d6".'),
    damageType: z.string().min(1).describe('pf2e damage type slug, e.g. "fire", "bleed".'),
    dc: z
      .number()
      .int()
      .positive()
      .optional()
      .describe("Flat check DC to end the persistent damage; omit to use pf2e's default (15)."),
  })
  .strict();
export type PersistentDamageParams = z.infer<typeof PersistentDamageParams>;

export const ApplyConditionParams = z
  .object({
    actorId: z.string().min(1).describe("Id of the world actor to apply the condition to."),
    slug: z
      .string()
      .min(1)
      .describe(
        'pf2e condition slug, e.g. "frightened", "prone", "persistent-damage" — never a ' +
          "hand-built condition item; this tool always goes through " +
          "game.pf2e.ConditionManager, pf2e's own condition machinery.",
      ),
    action: ConditionAction.describe(
      '"increase"/"decrease" step a valued condition (e.g. frightened) by `value` (default 1); ' +
        '"toggle" turns a valueless condition (e.g. prone) on or off.',
    ),
    value: z
      .number()
      .int()
      .positive()
      .optional()
      .describe("Amount to increase/decrease by (default 1). Ignored for toggle."),
    persistentDamage: PersistentDamageParams.optional().describe(
      'REQUIRED when slug is "persistent-damage" — the bare ConditionManager path for this ' +
        "condition opens an interactive editor dialog in the GM's browser; this tool always " +
        "takes the explicit-params path instead, so the bridge never triggers UI.",
    ),
  })
  .strict();
export type ApplyConditionParams = z.infer<typeof ApplyConditionParams>;

export const ApplyConditionResult = z
  .object({
    actorUuid: z.string(),
    slug: z.string(),
    active: z.boolean().describe("Whether the condition is present on the actor after this call."),
    value: z
      .number()
      .optional()
      .describe("The condition's resulting value, for valued conditions; omitted for toggles."),
  })
  .strict();
export type ApplyConditionResult = z.infer<typeof ApplyConditionResult>;

// --- create-light ---

export const LightAnimationParams = z
  .object({
    type: z
      .string()
      .optional()
      .describe(
        'Foundry core animation type — common ones are "torch", "pulse", "chroma", "fog", ' +
          '"sunburst", "dome", "emanation", "hexa", "ghost", "energy", "roiling", "hole". ' +
          "Prefer one of these; an unrecognized string just renders the light unanimated " +
          "(harmless — passed through unvalidated).",
      ),
    speed: z.number().optional().describe("Animation speed, 0-10 (Foundry default 5)."),
    intensity: z.number().optional().describe("Animation intensity, 0-10 (Foundry default 5)."),
  })
  .strict();
export type LightAnimationParams = z.infer<typeof LightAnimationParams>;

export const LightDarknessRange = z
  .object({
    min: z
      .number()
      .min(0)
      .max(1)
      .optional()
      .describe("Scene darkness-level floor for this light to be active."),
    max: z
      .number()
      .min(0)
      .max(1)
      .optional()
      .describe("Scene darkness-level ceiling for this light to be active."),
  })
  .strict();
export type LightDarknessRange = z.infer<typeof LightDarknessRange>;

export const LightConfigParams = z
  .object({
    bright: z.number().nonnegative().optional().describe("Bright radius, in scene units (feet)."),
    dim: z.number().nonnegative().optional().describe("Dim radius, in scene units (feet)."),
    color: z.string().optional().describe('Light tint, e.g. "#ff8800".'),
    alpha: z.number().min(0).max(1).optional().describe("Color intensity, 0-1."),
    angle: z
      .number()
      .min(0)
      .max(360)
      .optional()
      .describe("Cone angle in degrees; 360 (default) is a full circle."),
    negative: z
      .boolean()
      .optional()
      .describe("True makes this a DARKNESS source (light-absorbing) instead of a light source."),
    animation: LightAnimationParams.optional(),
    darkness: LightDarknessRange.optional().describe(
      "Restricts this light to only be active within a scene darkness-level range.",
    ),
  })
  .strict();
export type LightConfigParams = z.infer<typeof LightConfigParams>;

export const CreateLightParams = z
  .object({
    sceneId: z
      .string()
      .optional()
      .describe(
        "Target scene id (see list-scenes/get-current-scene); defaults to the active scene.",
      ),
    x: z.number().describe("Scene pixel x coordinate."),
    y: z.number().describe("Scene pixel y coordinate."),
    hidden: z
      .boolean()
      .optional()
      .describe("Create the light hidden from players, visible only to the GM (default false)."),
    config: LightConfigParams.optional().describe(
      "Light appearance/behavior. This tool places static SCENE FURNITURE — a torch, a room's " +
        'ambient glow — for a light that MOVES WITH A CREATURE ("this monster glows"), use ' +
        "create-item with a TokenLight rule element instead; the two are not interchangeable.",
    ),
  })
  .strict();
export type CreateLightParams = z.infer<typeof CreateLightParams>;

export const CreateLightResult = z
  .object({
    sceneId: z.string(),
    lightUuid: z
      .string()
      .describe(
        "The created AmbientLight's embedded uuid (Scene.<id>.AmbientLight.<id>) — pass this " +
          "to update-document/delete-document to move, retint, or remove it later. There is no " +
          "scene-read tool that lists lights (a scene's full document is large — walls, tiles, " +
          "...); this uuid is the only handle you get back.",
      ),
    warnings: z.array(z.string()).describe("Read-back findings; always present, even when empty."),
  })
  .strict();
export type CreateLightResult = z.infer<typeof CreateLightResult>;

// --- create-macro ---

export const MacroType = z.enum(["script", "chat"]);
export type MacroType = z.infer<typeof MacroType>;

export const CreateMacroParams = z
  .object({
    name: z.string().min(1).describe("The macro's display name."),
    macroType: MacroType.describe(
      '"script" runs arbitrary JavaScript with the executing user\'s privileges — through this ' +
        'bridge that is always the GM (see execute-macro). "chat" posts `command` as a ' +
        "chat message when run. Named macroType, not type, to avoid colliding with the " +
        "document-type conventions used by create-actor/create-item.",
    ),
    command: z
      .string()
      .describe(
        "The macro body: JavaScript source for a script macro, or chat message text for chat.",
      ),
    img: z.string().optional().describe("Macro icon path or URL."),
  })
  .strict();
export type CreateMacroParams = z.infer<typeof CreateMacroParams>;

export const CreateMacroResult = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    warnings: z.array(z.string()).describe("Read-back findings; always present, even when empty."),
  })
  .strict();
export type CreateMacroResult = z.infer<typeof CreateMacroResult>;

// Note (verified against pf2e-7.12.2 + the Foundry v13 docs): creating a macro NEVER
// executes it — running one requires the separate execute-macro tool, below.

// --- update-document ---

export const UpdateDocumentParams = z
  .object({
    uuid: z
      .string()
      .min(1)
      .describe(
        "A world or embedded document uuid — e.g. Actor.<id>, Actor.<id>.Item.<id>, " +
          "Scene.<id>.AmbientLight.<id>, Macro.<id> (from a prior tool result or search-world).",
      ),
    updates: z
      .record(z.string(), z.unknown())
      .describe(
        'Dot-path keys to new values, e.g. {"system.attributes.hp.value": 20} — diff-merged ' +
          "onto the document (Foundry's native update semantics), NOT a wholesale replace. " +
          "Gotchas: ARRAYS ARE REPLACED WHOLESALE (no array splice — send the full array back); " +
          'a key like "system.foo.-=bar": null DELETES system.foo.bar; on player characters ' +
          "(actor type character) the DERIVED paths system.saves.*, system.perception.*, " +
          "system.traits.*, system.attributes.ac.*, and system.attributes.classDC.* are " +
          "REFUSED with a typed validation-failed error naming the path — pf2e recomputes " +
          "these every prep cycle, they cannot be hand-set. Mechanics can also hide inside " +
          "description HTML (@Damage/@Check enrichers) — a plain string update on a description " +
          "field is how those get changed.",
      ),
  })
  .strict();
export type UpdateDocumentParams = z.infer<typeof UpdateDocumentParams>;

export const UpdateDocumentResult = z
  .object({
    uuid: z.string(),
    updatedPaths: z
      .array(z.string())
      .optional()
      .describe("The dot-path keys actually applied — echoes the accepted subset of `updates`."),
  })
  .strict();
export type UpdateDocumentResult = z.infer<typeof UpdateDocumentResult>;

// --- delete-document ---

export const DeleteDocumentParams = z
  .object({
    uuid: z
      .string()
      .min(1)
      .describe(
        "A world or embedded document uuid to permanently delete. Any document may be " +
          "deleted, hand-authored ones included; there is no undo.",
      ),
  })
  .strict();
export type DeleteDocumentParams = z.infer<typeof DeleteDocumentParams>;

export const DeleteDocumentResult = z
  .object({
    uuid: z.string(),
    deleted: z.literal(true),
  })
  .strict();
export type DeleteDocumentResult = z.infer<typeof DeleteDocumentResult>;

// --- execute-macro ---

export const ExecuteMacroParams = z
  .object({
    macroId: z
      .string()
      .min(1)
      .describe(
        "Id of a world macro (from create-macro or search-world) to run IMMEDIATELY, AS THE " +
          "GM — a script macro executes arbitrary JavaScript with full GM privileges the " +
          "instant this call succeeds; there is no confirmation step and no undo. Gated by the " +
          "module's own allow-macro-execution setting (independently switchable off without " +
          "disabling other writes) in addition to the normal write gate.",
      ),
  })
  .strict();
export type ExecuteMacroParams = z.infer<typeof ExecuteMacroParams>;

export const ExecuteMacroResult = z
  .object({
    macroId: z.string(),
    returned: z
      .string()
      .optional()
      .describe(
        "The macro's return value, best-effort JSON-stringified, when it returned something " +
          "capturable. Omitted for chat macros and script macros that returned nothing.",
      ),
  })
  .strict();
export type ExecuteMacroResult = z.infer<typeof ExecuteMacroResult>;

// ---------------------------------------------------------------------------
// query-party / query-player (part of the player-key read-only tool subset).
// Module -> server wire shape stays typed compact JSON (the read tools'
// discipline, unchanged); the SERVER renders this into markdown for the
// player-facing tool result — the renderers live in portal-server's
// markdown.ts, not here.
// ---------------------------------------------------------------------------

// --- query-party ---

export const QueryPartyParams = z.object({}).strict();
export type QueryPartyParams = z.infer<typeof QueryPartyParams>;

/** A full player-character roster row — party actor member resolved to
 * `type: "character"`. `ownerPlayer` is best-effort (an OWNER-level (3) ownership
 * entry resolved against `game.users`, excluding the GM) and omitted when no such
 * entry resolves. */
export const PartyPcRow = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    level: z.number().int().optional(),
    hp: z.object({ value: z.number(), max: z.number() }).strict().optional(),
    heroPoints: z.object({ value: z.number(), max: z.number() }).strict().optional(),
    ancestry: z.string().optional(),
    className: z.string().optional(),
    ownerPlayer: z.string().optional(),
  })
  .strict();
export type PartyPcRow = z.infer<typeof PartyPcRow>;

/** A labeled minimal row for a non-`character` party member — verified live:
 * the party's own familiar, Othello, carries `system.master.id`. */
export const PartyCompanionRow = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    type: z.string(),
    master: z.string().optional().describe("The linked master actor's name, when resolvable."),
  })
  .strict();
export type PartyCompanionRow = z.infer<typeof PartyCompanionRow>;

export const QueryPartyResult = z
  .object({
    partyName: z.string().optional(),
    pcs: z.array(PartyPcRow),
    companions: z.array(PartyCompanionRow),
  })
  .strict();
export type QueryPartyResult = z.infer<typeof QueryPartyResult>;

// --- query-player ---

export const QueryPlayerSection = z.enum([
  "summary",
  "stats",
  "skills",
  "spells",
  "feats",
  "inventory",
  "notes",
]);
export type QueryPlayerSection = z.infer<typeof QueryPlayerSection>;

export const QueryPlayerParams = z
  .object({
    name: z
      .string()
      .min(1)
      .optional()
      .describe(
        "The player character or familiar's name — case-insensitive exact match preferred, " +
          "falling back to an unambiguous case-insensitive prefix match. Give exactly one of " +
          "name or uuid.",
      ),
    uuid: z
      .string()
      .min(1)
      .optional()
      .describe(
        'A Foundry actor uuid ("Actor.<id>", from query-party) or a bare world actor id — ' +
          "either form is accepted. Give exactly one of name or uuid.",
      ),
    section: QueryPlayerSection.describe(
      "Which slice of the sheet to fetch — sheets are 166-579 KB, far too large for one call, " +
        'so always fetch one section at a time. "summary": identity, level/XP, HP/resources, ' +
        'ancestry/heritage/background/class/deity, languages. "stats": the LIVE derived ' +
        "projection — AC, saving throws, perception, ability modifiers, class/spell DC — " +
        'computed by pf2e at runtime (never available from stored source data). "skills": ' +
        'per-skill proficiency rank + derived total, lore skills included. "spells": a ' +
        "group-level summary by default (spell names + counts per spellcasting entry and " +
        "rank); pass the entry and/or rank params for full details (traits, prepared/slot " +
        'state) of one group. "feats": feats grouped by category. ' +
        '"inventory": weapons/armor/equipment/consumables with quantity/bulk/runes. "notes": ' +
        "deity and biography prose.",
    ),
    entry: z
      .string()
      .min(1)
      .optional()
      .describe(
        "spells section only: restrict to one spellcasting entry, matched by id or a " +
          'case-insensitive substring of its name (e.g. "Cleric Spells"). Passing entry ' +
          "and/or rank switches the spells section from its default summary to full " +
          "per-spell detail.",
      ),
    rank: z
      .number()
      .int()
      .min(0)
      .max(10)
      .optional()
      .describe("spells section only: restrict to one spell rank (0 = cantrips)."),
  })
  .strict()
  .refine((v) => (v.name !== undefined) !== (v.uuid !== undefined), {
    message: "exactly one of name or uuid must be given",
    path: ["name"],
  });
export type QueryPlayerParams = z.infer<typeof QueryPlayerParams>;

export const PlayerSummarySection = z
  .object({
    section: z.literal("summary"),
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    actorType: z.string(),
    level: z.number().int().optional(),
    xp: z.object({ value: z.number(), max: z.number() }).strict().optional(),
    hp: z
      .object({ value: z.number(), max: z.number().optional(), temp: z.number().optional() })
      .strict()
      .optional(),
    heroPoints: z.object({ value: z.number(), max: z.number() }).strict().optional(),
    ancestry: z.string().optional(),
    heritage: z.string().optional(),
    background: z.string().optional(),
    className: z.string().optional(),
    deity: z.string().optional(),
    languages: z.array(z.string()).optional(),
    alliance: z.string().optional(),
    master: z.string().optional().describe("Familiars only — the master actor's id."),
  })
  .strict();
export type PlayerSummarySection = z.infer<typeof PlayerSummarySection>;

export const PlayerSaveRow = z
  .object({ type: z.string(), value: z.number().optional(), dc: z.number().optional() })
  .strict();
export type PlayerSaveRow = z.infer<typeof PlayerSaveRow>;

/** The curated derived-stats projection — read off the LIVE prepared actor,
 * fail-soft per field (a missing/wrong-shaped pf2e-internal path renders the field
 * absent here, never throws; `warnings` names every field that came back missing). */
export const PlayerStatsSection = z
  .object({
    section: z.literal("stats"),
    ac: z.number().optional(),
    perception: z.object({ value: z.number().optional(), dc: z.number().optional() }).strict(),
    saves: z.array(PlayerSaveRow),
    abilityMods: z.record(z.string(), z.number()),
    classDC: z.object({ value: z.number().optional(), rank: z.number().optional() }).strict(),
    spellDC: z.object({ value: z.number().optional() }).strict(),
    warnings: z
      .array(z.string())
      .describe("Which derived paths came back missing/invalid on this actor, if any."),
  })
  .strict();
export type PlayerStatsSection = z.infer<typeof PlayerStatsSection>;

export const PlayerSkillRow = z
  .object({
    slug: z.string(),
    label: z.string().optional(),
    rank: z.number().optional(),
    value: z.number().optional(),
    dc: z.number().optional(),
    lore: z.boolean(),
  })
  .strict();
export type PlayerSkillRow = z.infer<typeof PlayerSkillRow>;

export const PlayerSkillsSection = z
  .object({ section: z.literal("skills"), skills: z.array(PlayerSkillRow) })
  .strict();
export type PlayerSkillsSection = z.infer<typeof PlayerSkillsSection>;

export const PlayerSpellRow = z
  .object({
    id: z.string(),
    name: z.string(),
    rank: z.number().int(),
    traits: z.array(z.string()),
    prepared: z.boolean().optional(),
    expended: z.boolean().optional(),
  })
  .strict();
export type PlayerSpellRow = z.infer<typeof PlayerSpellRow>;

export const PlayerSpellRankGroup = z
  .object({
    rank: z.number().int(),
    slots: z.object({ value: z.number(), max: z.number() }).strict().optional(),
    spells: z.array(PlayerSpellRow),
  })
  .strict();
export type PlayerSpellRankGroup = z.infer<typeof PlayerSpellRankGroup>;

export const PlayerSpellcastingEntryGroup = z
  .object({
    entryId: z.string(),
    entryName: z.string(),
    tradition: z.string().optional(),
    preparedType: z.string().optional(),
    dc: z.number().optional(),
    ranks: z.array(PlayerSpellRankGroup),
  })
  .strict();
export type PlayerSpellcastingEntryGroup = z.infer<typeof PlayerSpellcastingEntryGroup>;

export const PlayerSpellsSection = z
  .object({ section: z.literal("spells"), entries: z.array(PlayerSpellcastingEntryGroup) })
  .strict();
export type PlayerSpellsSection = z.infer<typeof PlayerSpellsSection>;

export const PlayerFeatRow = z
  .object({
    id: z.string(),
    name: z.string(),
    category: z.string(),
    level: z.number().int().optional(),
  })
  .strict();
export type PlayerFeatRow = z.infer<typeof PlayerFeatRow>;

export const PlayerFeatsSection = z
  .object({ section: z.literal("feats"), feats: z.array(PlayerFeatRow) })
  .strict();
export type PlayerFeatsSection = z.infer<typeof PlayerFeatsSection>;

export const PlayerInventoryRow = z
  .object({
    id: z.string(),
    name: z.string(),
    type: z.string(),
    quantity: z.number().optional(),
    bulk: z.number().optional(),
    carryType: z.string().optional(),
    invested: z.boolean().optional(),
    runes: z.array(z.string()).optional(),
  })
  .strict();
export type PlayerInventoryRow = z.infer<typeof PlayerInventoryRow>;

export const PlayerInventorySection = z
  .object({ section: z.literal("inventory"), items: z.array(PlayerInventoryRow) })
  .strict();
export type PlayerInventorySection = z.infer<typeof PlayerInventorySection>;

export const PlayerNotesSection = z
  .object({
    section: z.literal("notes"),
    deity: z.string().optional(),
    appearance: z.string().optional(),
    backstory: z.string().optional(),
    likes: z.string().optional(),
    dislikes: z.string().optional(),
    campaignNotes: z.string().optional(),
  })
  .strict();
export type PlayerNotesSection = z.infer<typeof PlayerNotesSection>;

export const QueryPlayerResult = z.discriminatedUnion("section", [
  PlayerSummarySection,
  PlayerStatsSection,
  PlayerSkillsSection,
  PlayerSpellsSection,
  PlayerFeatsSection,
  PlayerInventorySection,
  PlayerNotesSection,
]);
export type QueryPlayerResult = z.infer<typeof QueryPlayerResult>;

// ---------------------------------------------------------------------------
// query-item / query-rolls. Same module-typed-JSON / server-renders-markdown
// split as query-party/query-player — the renderers live in portal-server's markdown.ts, not here.
// ---------------------------------------------------------------------------

// --- query-item ---

/** Where a hit/detail item lives (`query-item`'s tri-scope search: world items, items
 * embedded on party members, and compendium items). */
export const ItemProvenance = z.enum(["world", "embedded", "compendium"]);
export type ItemProvenance = z.infer<typeof ItemProvenance>;

export const QueryItemParams = z
  .object({
    uuid: z
      .string()
      .min(1)
      .optional()
      .describe(
        'A Foundry item uuid — world ("Item.<id>"), party-member-embedded ' +
          '("Actor.<id>.Item.<id>"), or compendium ("Compendium.<pack>.Item.<id>") — or a bare ' +
          "world item id. Fetches this ONE item's full detail (description, traits, price, " +
          "damage/AC where present). Give exactly one of uuid or name.",
      ),
    name: z
      .string()
      .min(1)
      .optional()
      .describe(
        "Case-insensitive substring matched by name across world items, items embedded on " +
          "party members, and compendium items (visible packs only — a GM-restricted spoiler " +
          "pack never surfaces a hit). Returns a provenance-labeled hit LIST, not full detail — " +
          "pass one hit's uuid back in a follow-up call to fetch its description. Give exactly " +
          "one of uuid or name.",
      ),
    limit: z
      .number()
      .int()
      .positive()
      .max(200)
      .optional()
      .describe("Max hits for a name search (default 25); ignored for a uuid lookup."),
  })
  .strict()
  .refine((v) => (v.uuid !== undefined) !== (v.name !== undefined), {
    message: "exactly one of uuid or name must be given",
    path: ["uuid"],
  });
export type QueryItemParams = z.infer<typeof QueryItemParams>;

export const QueryItemHitRow = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    type: z.string(),
    provenance: ItemProvenance,
    ownerActor: z
      .string()
      .optional()
      .describe("embedded hits only: the owning party member's name."),
    pack: z.string().optional().describe("compendium hits only: the pack's collection id."),
    packLabel: z.string().optional().describe("compendium hits only: the pack's display label."),
  })
  .strict();
export type QueryItemHitRow = z.infer<typeof QueryItemHitRow>;

/** A single item's full detail — the raw `description` HTML is rendered to
 * markdown server-side; everything else is a small, hand-picked read
 * projection (the same narrow-read-side-exception posture as query-player's stats section). */
export const QueryItemDetail = z
  .object({
    uuid: z.string(),
    id: z.string(),
    name: z.string(),
    type: z.string(),
    provenance: ItemProvenance,
    ownerActor: z.string().optional(),
    pack: z.string().optional(),
    packLabel: z.string().optional(),
    level: z.number().optional(),
    traits: z.array(z.string()).optional(),
    rarity: z.string().optional(),
    price: z.string().optional().describe('Formatted denomination string, e.g. "4 gp".'),
    bulk: z.number().optional(),
    damage: z
      .string()
      .optional()
      .describe('A weapon/strike\'s base damage formula, e.g. "1d8 slashing".'),
    ac: z.number().optional().describe("An armor item's AC bonus."),
    description: z
      .string()
      .optional()
      .describe("Raw Foundry rich-text HTML; rendered to markdown server-side."),
  })
  .strict();
export type QueryItemDetail = z.infer<typeof QueryItemDetail>;

export const QueryItemResult = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("hits"), hits: z.array(QueryItemHitRow) }).strict(),
  z.object({ kind: z.literal("item"), item: QueryItemDetail }).strict(),
]);
export type QueryItemResult = z.infer<typeof QueryItemResult>;

// --- query-rolls ---

export const RollDegreeOutcome = z.enum([
  "criticalFailure",
  "failure",
  "success",
  "criticalSuccess",
]);
export type RollDegreeOutcome = z.infer<typeof RollDegreeOutcome>;

export const RollDieResult = z
  .object({
    result: z.number(),
    discarded: z
      .boolean()
      .optional()
      .describe("True for a dropped/discarded die (kept-vs-dropped, e.g. a reroll)."),
  })
  .strict();
export type RollDieResult = z.infer<typeof RollDieResult>;

export const RollDieRow = z
  .object({ faces: z.number().int(), results: z.array(RollDieResult) })
  .strict();
export type RollDieRow = z.infer<typeof RollDieRow>;

/** One enabled, non-ignored `flags.pf2e.modifiers` entry (player-feedback fast-
 * follow to 0028) — a single line of the modifier breakdown players asked to see
 * (e.g. an occultism check's intelligence/proficiency/item/status/circumstance
 * bonuses). Field names verified against the live container's `pf2e.mjs`
 * `ModifierPF2e#toObject()` (~:43698-43701: `label`, `modifier`, `type`, `enabled`,
 * `ignored`, ...) and the serialization site that writes `flags.pf2e.modifiers`
 * (~:24070: `check.modifiers.map((m) => m.toObject())`) — see the module's
 * `buildRollModifiers` for the exact filter. */
export const RollModifierRow = z
  .object({
    label: z.string(),
    value: z
      .number()
      .describe("Signed numeric contribution (ModifierPF2e#modifier — never re-derived)."),
    type: z
      .string()
      .optional()
      .describe(
        'pf2e modifier type, e.g. "ability", "proficiency", "item", "status", "circumstance", ' +
          '"untyped", "potency".',
      ),
  })
  .strict();
export type RollModifierRow = z.infer<typeof RollModifierRow>;

/** The compact per-message roll row, parsed from the stored serialized-Roll
 * JSON — never re-evaluated. */
export const RollRow = z
  .object({
    id: z.string(),
    timestamp: z.number().describe("Ms-epoch creation time."),
    speakerAlias: z.string().optional(),
    speakerActorId: z.string().optional(),
    checkName: z
      .string()
      .optional()
      .describe("flags.pf2e.modifierName, falling back to a flavor-text-derived name."),
    rollType: z
      .string()
      .describe(
        'The pf2e flags.pf2e.context.type taxonomy value (e.g. "skill-check", "saving-throw", ' +
          '"damage-roll"), or "roll" for an untagged /roll message.',
      ),
    outcome: RollDegreeOutcome.optional().describe("Absent when the roll had no DC to compare to."),
    dcValue: z.number().optional().describe("Only present when the DC was player-visible."),
    formula: z.string(),
    total: z.number(),
    dice: z.array(RollDieRow),
    originItemName: z
      .string()
      .optional()
      .describe("The item this roll originated from (a strike, spell, etc.), when resolvable."),
    modifiers: z
      .array(RollModifierRow)
      .optional()
      .describe(
        "The check's enabled, non-ignored flags.pf2e.modifiers breakdown (e.g. ability/" +
          "proficiency/item/status/circumstance bonuses), capped defensively at 12 entries. " +
          "Absent when the message carries no modifiers flag (a plain /roll, or an older pf2e " +
          "message shape).",
      ),
  })
  .strict();
export type RollRow = z.infer<typeof RollRow>;

export const QueryRollsParams = z
  .object({
    actor: z
      .string()
      .min(1)
      .optional()
      .describe(
        "Restrict to rolls from one actor — a world actor uuid/id, or a name (case-insensitive " +
          "exact match preferred, falling back to an unambiguous prefix match — same resolution " +
          "as query-player's name param). Matches either the roll's speaker or its pf2e " +
          "origin actor.",
      ),
    type: z
      .string()
      .min(1)
      .optional()
      .describe(
        'Restrict to one roll type — the pf2e taxonomy (e.g. "skill-check", "attack-roll", ' +
          '"saving-throw", "perception-check", "damage-roll", "flat-check", "spell-cast", ' +
          '"initiative") or "roll" for untagged /roll messages.',
      ),
    outcome: RollDegreeOutcome.optional().describe("Restrict to one degree of success."),
    since: z
      .union([z.number().int(), z.string().datetime()])
      .optional()
      .describe(
        "Only rolls at or after this time — a ms-epoch number, or an ISO-8601 string " +
          '(e.g. "2026-07-01T00:00:00Z"). A plain numeric STRING is rejected; pass a JSON number ' +
          "for an epoch timestamp.",
      ),
    until: z
      .union([z.number().int(), z.string().datetime()])
      .optional()
      .describe("Only rolls at or before this time — same shape as since."),
    cursor: z
      .string()
      .min(1)
      .optional()
      .describe(
        "Opaque pagination cursor from a prior call's nextCursor — omit for the first (most " +
          "recent) page.",
      ),
    limit: z
      .number()
      .int()
      .positive()
      .max(100)
      .optional()
      .describe("Max rows per page (default 20, max 100)."),
    format: z
      .enum(["markdown", "json"])
      .optional()
      .describe(
        'Output shape for the response. "markdown" (default) renders a human-readable table ' +
          'for chat/LLM consumption. "json" returns the typed rows verbatim (pretty-printed) ' +
          "for data analysis/scripting — a server-side presentation switch only, the module's " +
          "wire shape is unaffected.",
      ),
  })
  .strict();
export type QueryRollsParams = z.infer<typeof QueryRollsParams>;

/** Newest-first page of public roll messages (the privacy filter is baked in
 * module-side, never a param). `totalMessages` is the RAW `game.messages` collection
 * size (all messages, not just qualifying rolls), a probe for how large the log has grown. */
export const QueryRollsResult = z
  .object({
    rows: z.array(RollRow),
    totalMessages: z.number().int().nonnegative(),
    hasMore: z.boolean(),
    nextCursor: z.string().optional(),
  })
  .strict();
export type QueryRollsResult = z.infer<typeof QueryRollsResult>;

// ---------------------------------------------------------------------------
// bridge-status (answered by portal-server alone, never forwarded to the module)
// ---------------------------------------------------------------------------

/** Liveness + handshake snapshot for the `bridge-status` tool. Everything but
 * `connected` comes straight from the module's auth `meta` (`AuthMeta`), so an older
 * module build that doesn't send a field just leaves it absent. `userId`/`userName`
 * prove which Foundry session (e.g. the headless "Portal" account) holds
 * the bridge. */
export const BridgeStatusResult = z
  .object({
    connected: z.boolean(),
    worldId: z.string().optional(),
    world: z.string().optional(),
    system: z.string().optional(),
    systemVersion: z.string().optional(),
    foundryVersion: z.string().optional(),
    userId: z.string().optional(),
    userName: z.string().optional(),
  })
  .strict();
export type BridgeStatusResult = z.infer<typeof BridgeStatusResult>;
