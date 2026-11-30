import { afterEach, describe, expect, it, vi } from "vitest";

import { BridgeError, dispatchQuery, registerHandlers } from "./index";
import { fakeDoc, fakeDocumentClass, stubFoundry, stubHooks, teardownFoundry } from "./testSupport";

/** The create-item ChoiceSet handling: rulesSelections written into rule sources, and the
 * picker guard that answers or rejects pickers pf2e opens. */

const ikonChoices = [
  { value: "Compendium.pf2e.feats-srd.Item.a", label: "Bell" },
  { value: "Compendium.pf2e.feats-srd.Item.b", label: "Mirror" },
];

/** An actor whose `createEmbeddedDocuments` renders the given picker (as pf2e would), then
 * returns one item carrying `deleteSpy`. */
function pickerActor(
  hooks: ReturnType<typeof stubHooks>,
  app: Record<string, unknown>,
  deleteSpy = vi.fn().mockResolvedValue(undefined),
) {
  return {
    ...fakeDoc({ id: "a1", uuid: "Actor.a1", name: "PC", documentName: "Actor" }),
    createEmbeddedDocuments: (_name: string, data: Record<string, unknown>[]) => {
      hooks.fire("renderPickAThingPrompt", app);
      return Promise.resolve([
        {
          id: "i1",
          uuid: "Actor.a1.Item.i1",
          name: String(data[0]?.name),
          documentName: "Item",
          toObject: () => data[0] ?? {},
          delete: deleteSpy,
        },
      ]);
    },
  };
}

/** An actor whose embedded create logs its start and end into `events`, waiting on `gate`
 * (when given) in between, so a test can see whether two creates overlap. */
function queuedActor(id: string, events: string[], gate?: Promise<void>) {
  return {
    ...fakeDoc({ id, uuid: `Actor.${id}`, name: id, documentName: "Actor" }),
    createEmbeddedDocuments: async (_name: string, data: Record<string, unknown>[]) => {
      events.push(`start ${id}`);
      if (gate) await gate;
      events.push(`end ${id}`);
      return [
        {
          ...fakeDoc({ id: "i", uuid: `Actor.${id}.Item.i`, name: "X", documentName: "Item" }),
          toObject: () => data[0] ?? {},
        },
      ];
    },
  };
}

/** Awaits a call that must fail with a BridgeError and returns it. */
async function failure(call: Promise<unknown>): Promise<BridgeError> {
  try {
    await call;
  } catch (err) {
    if (err instanceof BridgeError) return err;
    throw err;
  }
  throw new Error("expected the call to fail");
}

describe("create-item ChoiceSet handling", () => {
  afterEach(teardownFoundry);

  it("writes rulesSelections into the ChoiceSet rule and keeps the flags mirror", async () => {
    const { docClass, created } = fakeDocumentClass("Item");
    stubFoundry(true, { getDocumentClass: () => docClass });
    registerHandlers();
    await dispatchQuery("portal.create-item", {
      name: "Ancestry Feat Grant",
      type: "feat",
      system: { rules: [{ key: "ChoiceSet", flag: "choice-set-1" }, { key: "GrantItem" }] },
      rulesSelections: { "choice-set-1": "some-feat-slug", nested: "Compendium.x" },
    });
    expect(created[0]).toMatchObject({
      flags: {
        pf2e: { rulesSelections: { "choice-set-1": "some-feat-slug", nested: "Compendium.x" } },
        "astra-portal": { created: true, tool: "create-item" },
      },
      system: {
        rules: [
          { key: "ChoiceSet", flag: "choice-set-1", selection: "some-feat-slug" },
          { key: "GrantItem", preselectChoices: { nested: "Compendium.x" } },
        ],
      },
    });
  });

  it("closes an unanswerable picker, deletes the item and throws choice-required", async () => {
    const hooks = stubHooks();
    const closeSpy = vi.fn();
    const deleteSpy = vi.fn().mockResolvedValue(undefined);
    const app = {
      item: { name: "Divine Spark", parent: { id: "a1" } },
      prompt: "Select an Ikon",
      choices: ikonChoices,
      selection: null,
      close: closeSpy,
    };
    stubFoundry(true, { actors: [pickerActor(hooks, app, deleteSpy)] });
    registerHandlers();
    const err = await failure(
      dispatchQuery("portal.create-item", {
        name: "Divine Spark",
        type: "feat",
        system: { rules: [{ key: "ChoiceSet", flag: "firstIkon" }] },
        actorId: "a1",
        rulesSelections: { unrelated: "nothing-matches" },
      }),
    );
    expect(err.code).toBe("choice-required");
    expect(err.message).toContain('item "Divine Spark"');
    expect(err.message).toContain("Bell = Compendium.pf2e.feats-srd.Item.a");
    expect(err.message).toContain("firstIkon");
    expect(err.message).toContain("rulesSelections");
    expect(app.selection).toBeNull();
    expect(closeSpy).toHaveBeenCalledOnce();
    expect(deleteSpy).toHaveBeenCalledOnce();
    expect(hooks.active()).toBe(0);
  });

  it("answers a picker from a rulesSelections value that equals a choice value", async () => {
    const hooks = stubHooks();
    const deleteSpy = vi.fn();
    const app = {
      item: { name: "Muse", parent: { id: "a1" } },
      choices: ikonChoices,
      selection: null,
      close: vi.fn(),
    };
    stubFoundry(true, { actors: [pickerActor(hooks, app, deleteSpy)] });
    registerHandlers();
    const result = await dispatchQuery("portal.create-item", {
      name: "Muse Class",
      type: "feat",
      actorId: "a1",
      rulesSelections: { muse: "Compendium.pf2e.feats-srd.Item.b" },
    });
    expect(result).toMatchObject({ uuid: "Actor.a1.Item.i1" });
    expect(app.selection).toBe(ikonChoices[1]);
    expect(app.close).toHaveBeenCalledOnce();
    expect(deleteSpy).not.toHaveBeenCalled();
    expect(hooks.active()).toBe(0);
  });

  it("answers a picker from a rulesSelections value that equals a choice label, ignoring case", async () => {
    const hooks = stubHooks();
    const app = {
      item: { name: "Muse", parent: { id: "a1" } },
      choices: ikonChoices,
      selection: null,
      close: vi.fn(),
    };
    stubFoundry(true, { actors: [pickerActor(hooks, app)] });
    registerHandlers();
    await dispatchQuery("portal.create-item", {
      name: "Muse Class",
      type: "feat",
      actorId: "a1",
      rulesSelections: { muse: "bell" },
    });
    expect(app.selection).toBe(ikonChoices[0]);
  });

  it("matches a label after its Category: prefix", async () => {
    const hooks = stubHooks();
    const bloodlines = [
      { value: "Compendium.pf2e.classfeatures.Item.x", label: "Bloodline: Angelic" },
      { value: "Compendium.pf2e.classfeatures.Item.y", label: "Bloodline: Undead" },
    ];
    const app = {
      item: { name: "Sorcerer Dedication", parent: { id: "a1" } },
      choices: bloodlines,
      selection: null,
      close: vi.fn(),
    };
    stubFoundry(true, { actors: [pickerActor(hooks, app)] });
    registerHandlers();
    await dispatchQuery("portal.create-item", {
      name: "Sorcerer Dedication",
      type: "feat",
      actorId: "a1",
      rulesSelections: { bloodline: "Undead" },
    });
    expect(app.selection).toBe(bloodlines[1]);
  });

  it("caps a long choice list at 60 with a +N more note", async () => {
    const hooks = stubHooks();
    const app = {
      item: { name: "Big", parent: { id: "a1" } },
      prompt: "",
      choices: Array.from({ length: 65 }, (_, i) => ({ value: `v${i}`, label: `L${i}` })),
      close: () => {},
    };
    stubFoundry(true, { actors: [pickerActor(hooks, app)] });
    registerHandlers();
    const err = await failure(
      dispatchQuery("portal.create-item", { name: "Big", type: "feat", actorId: "a1" }),
    );
    expect(err.message).toContain("+5 more");
    expect(err.message).not.toContain("L60 = v60");
  });

  it("leaves a picker for another actor alone (a human GM working a different sheet)", async () => {
    const hooks = stubHooks();
    const app = {
      item: { name: "GM's Feat", parent: { id: "someone-else" } },
      choices: ikonChoices,
      selection: null,
      close: vi.fn(),
    };
    const deleteSpy = vi.fn();
    stubFoundry(true, { actors: [pickerActor(hooks, app, deleteSpy)] });
    registerHandlers();
    const result = await dispatchQuery("portal.create-item", {
      name: "Plain Feat",
      type: "feat",
      actorId: "a1",
      rulesSelections: { any: "Compendium.pf2e.feats-srd.Item.a" },
    });
    expect(result).toMatchObject({ uuid: "Actor.a1.Item.i1" });
    expect(app.close).not.toHaveBeenCalled();
    expect(app.selection).toBeNull();
    expect(deleteSpy).not.toHaveBeenCalled();
  });

  it("runs overlapping guarded creates one at a time", async () => {
    stubHooks();
    const events: string[] = [];
    const { promise: gate, resolve: release } = Promise.withResolvers<void>();
    stubFoundry(true, {
      actors: [queuedActor("a1", events, gate), queuedActor("a2", events)],
    });
    registerHandlers();
    const first = dispatchQuery("portal.create-item", { name: "X", type: "feat", actorId: "a1" });
    const second = dispatchQuery("portal.create-item", { name: "X", type: "feat", actorId: "a2" });
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(events).toEqual(["start a1"]);
    release();
    await Promise.all([first, second]);
    expect(events).toEqual(["start a1", "end a1", "start a2", "end a2"]);
  });

  it("unregisters the picker hook when the create fails", async () => {
    const hooks = stubHooks();
    const actor = {
      ...fakeDoc({ id: "a1", uuid: "Actor.a1", name: "PC", documentName: "Actor" }),
      createEmbeddedDocuments: () => Promise.reject(new Error("boom")),
    };
    stubFoundry(true, { actors: [actor] });
    registerHandlers();
    await dispatchQuery("portal.create-item", { name: "X", type: "feat", actorId: "a1" }).catch(
      (e: unknown) => e,
    );
    expect(hooks.active()).toBe(0);
  });
});
