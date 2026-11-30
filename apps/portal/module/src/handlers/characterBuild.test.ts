import { afterEach, describe, expect, it, vi } from "vitest";

import { BridgeError, dispatchQuery, registerHandlers } from "./index";
import {
  fakeActorDocumentClass,
  fakeDoc,
  stubFoundry,
  stubHooks,
  teardownFoundry,
} from "./testSupport";

/** Building a player character from scratch: the character actor type, ownership, the
 * ancestry/heritage/background/class/deity item types, and the picker guard over them. */

const museChoices = [
  { value: "Compendium.pf2e.classfeatures.Item.lore", label: "Lore Muse" },
  { value: "Compendium.pf2e.classfeatures.Item.polymath", label: "Polymath Muse" },
];

async function failure(call: Promise<unknown>): Promise<BridgeError> {
  try {
    await call;
  } catch (err) {
    if (err instanceof BridgeError) return err;
    throw err;
  }
  throw new Error("expected the call to fail");
}

/** A class item plus two class features, as pf2e returns them from one embedded create:
 * the item first, its `system.items` feats after. Each records its deletion in `order`. */
function classWithFeatures(order: string[], hooks?: ReturnType<typeof stubHooks>, app = {}) {
  return (_name: string, data: Record<string, unknown>[]) => {
    hooks?.fire("renderPickAThingPrompt", app);
    return Promise.resolve(
      ["class", "feature-1", "feature-2"].map((id, i) => ({
        id,
        uuid: `Actor.a1.Item.${id}`,
        name: i === 0 ? String(data[0]?.name) : id,
        documentName: "Item",
        toObject: () => data[0] ?? {},
        delete: () => {
          order.push(id);
          return Promise.resolve();
        },
      })),
    );
  };
}

describe("building a character", () => {
  afterEach(teardownFoundry);

  it("creates a character actor with ownership and the creation stamp", async () => {
    const { docClass, created, updated } = fakeActorDocumentClass();
    stubFoundry(true, { getDocumentClass: () => docClass });
    registerHandlers();
    await dispatchQuery("portal.create-actor", {
      type: "character",
      name: "Argyle",
      ownership: { user1: 3, default: 0 },
    });
    expect(created[0]).toMatchObject({
      name: "Argyle",
      type: "character",
      ownership: { user1: 3, default: 0 },
      flags: { "astra-portal": { created: true, tool: "create-actor" } },
    });
    // pf2e overwrites a character's default ownership on create, so it is applied again.
    expect(updated).toEqual([{ ownership: { user1: 3, default: 0 } }]);
  });

  it("rejects an ownership level outside 0 to 3", async () => {
    stubFoundry(true, {});
    registerHandlers();
    const err = await dispatchQuery("portal.create-actor", {
      type: "character",
      name: "X",
      ownership: { user1: 4 },
    }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(Error);
  });

  it("clones a class by baseUuid, embeds it, and reports the features pf2e made", async () => {
    const order: string[] = [];
    const base = fakeDoc({
      id: "c1",
      uuid: "Compendium.pf2e.classes.Item.c1",
      name: "Bard",
      documentName: "Item",
      data: { _id: "c1", name: "Bard", type: "class", system: { items: {} } },
    });
    const actor = {
      ...fakeDoc({ id: "a1", uuid: "Actor.a1", name: "PC", documentName: "Actor" }),
      createEmbeddedDocuments: classWithFeatures(order),
    };
    stubFoundry(true, { actors: [actor], fromUuid: () => Promise.resolve(base) });
    registerHandlers();
    const result = await dispatchQuery("portal.create-item", {
      name: "Bard",
      type: "class",
      baseUuid: "Compendium.pf2e.classes.Item.c1",
      actorId: "a1",
    });
    expect(result).toMatchObject({
      uuid: "Actor.a1.Item.class",
      grantedItemUuids: ["Actor.a1.Item.feature-1", "Actor.a1.Item.feature-2"],
    });
    expect(order).toEqual([]);
  });

  it("removes the item and every feature it created when a picker is unanswerable", async () => {
    const order: string[] = [];
    const hooks = stubHooks();
    const app = {
      item: { name: "Muse", parent: { id: "a1" } },
      prompt: "Select a muse",
      choices: museChoices,
      selection: null,
      close: vi.fn(),
    };
    const actor = {
      ...fakeDoc({ id: "a1", uuid: "Actor.a1", name: "PC", documentName: "Actor" }),
      createEmbeddedDocuments: classWithFeatures(order, hooks, app),
    };
    stubFoundry(true, { actors: [actor] });
    registerHandlers();
    const err = await failure(
      dispatchQuery("portal.create-item", { name: "Bard", type: "class", actorId: "a1" }),
    );
    expect(err.code).toBe("choice-required");
    expect(err.message).toContain("Lore Muse = Compendium.pf2e.classfeatures.Item.lore");
    expect(order).toEqual(["feature-2", "feature-1", "class"]);
  });

  it("answers a class feature's picker from rulesSelections by label", async () => {
    const order: string[] = [];
    const hooks = stubHooks();
    const app = {
      item: { name: "Muse", parent: { id: "a1" } },
      choices: museChoices,
      selection: null,
      close: vi.fn(),
    };
    const actor = {
      ...fakeDoc({ id: "a1", uuid: "Actor.a1", name: "PC", documentName: "Actor" }),
      createEmbeddedDocuments: classWithFeatures(order, hooks, app),
    };
    stubFoundry(true, { actors: [actor] });
    registerHandlers();
    await dispatchQuery("portal.create-item", {
      name: "Bard",
      type: "class",
      actorId: "a1",
      rulesSelections: { muse: "Polymath Muse" },
    });
    expect(app.selection).toBe(museChoices[1]);
    expect(order).toEqual([]);
  });

  it("create-actor answers an embedded item's picker from rulesSelections", async () => {
    const hooks = stubHooks();
    const app = {
      item: { name: "Muse", parent: { id: "actor1" } },
      choices: museChoices,
      selection: null,
      close: vi.fn(),
    };
    const { docClass } = fakeActorDocumentClass((_name, data) => {
      hooks.fire("renderPickAThingPrompt", app);
      return Promise.resolve([
        { ...fakeDoc({ id: "i1", uuid: "Item.i1", name: "Bard", documentName: "Item" }), data },
      ]);
    });
    stubFoundry(true, { getDocumentClass: () => docClass });
    registerHandlers();
    await dispatchQuery("portal.create-actor", {
      type: "character",
      name: "Argyle",
      items: [{ name: "Bard", type: "class" }],
      rulesSelections: { muse: "lore muse" },
    });
    expect(app.selection).toBe(museChoices[0]);
  });

  it("create-actor removes the new actor when an embedded item's picker is unanswerable", async () => {
    const hooks = stubHooks();
    const app = {
      item: { name: "Muse", parent: { id: "actor1" } },
      choices: museChoices,
      selection: null,
      close: vi.fn(),
    };
    const onDelete = vi.fn().mockResolvedValue(undefined);
    const { docClass } = fakeActorDocumentClass((_name, data) => {
      hooks.fire("renderPickAThingPrompt", app);
      return Promise.resolve([
        { ...fakeDoc({ id: "i1", uuid: "Item.i1", name: "Bard", documentName: "Item" }), data },
      ]);
    }, onDelete);
    stubFoundry(true, { getDocumentClass: () => docClass });
    registerHandlers();
    const err = await failure(
      dispatchQuery("portal.create-actor", {
        type: "character",
        name: "Argyle",
        items: [{ name: "Bard", type: "class" }],
      }),
    );
    expect(err.code).toBe("choice-required");
    expect(onDelete).toHaveBeenCalledOnce();
  });
});
