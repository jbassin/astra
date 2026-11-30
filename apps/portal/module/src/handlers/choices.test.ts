import { describe, expect, it } from "vitest";

import { applyRulesSelections, choiceSetFlag, unselectedChoiceFlags } from "./choices";

/** Stand-in for pf2e's dromedary sluggify: enough for the names used here. */
const sluggify = (text: string): string =>
  text
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean)
    .map((w, i) => (i === 0 ? w : w.charAt(0).toUpperCase() + w.slice(1)))
    .join("");

type Rules = Array<Record<string, unknown>>;
const rulesOf = (payload: Record<string, unknown>): Rules => {
  const system = payload.system;
  return typeof system === "object" && system !== null && "rules" in system
    ? Array.isArray(system.rules)
      ? system.rules
      : []
    : [];
};

describe("choiceSetFlag", () => {
  it("uses an explicit flag with disallowed characters stripped", () => {
    expect(choiceSetFlag({ flag: "first_Ikon!" }, { name: "X" }, sluggify)).toBe("firstIkon");
  });

  it("falls back to the rule slug, then the item slug, then the item name", () => {
    expect(choiceSetFlag({ slug: "rule-slug" }, { slug: "item-slug", name: "N" }, sluggify)).toBe(
      "ruleSlug",
    );
    expect(choiceSetFlag({}, { slug: "item-slug", name: "N" }, sluggify)).toBe("itemSlug");
    expect(choiceSetFlag({ flag: "" }, { name: "Divine Spark" }, sluggify)).toBe("divineSpark");
  });
});

describe("applyRulesSelections", () => {
  it("sets selection on the ChoiceSet whose flag matches and leaves others alone", () => {
    const payload = {
      name: "Divine Spark",
      system: {
        rules: [
          { key: "ChoiceSet", flag: "firstIkon" },
          { key: "ChoiceSet", flag: "other" },
          { key: "FlatModifier" },
        ],
      },
    };
    const out = applyRulesSelections(
      payload,
      { firstIkon: "Compendium.pf2e.feats-srd.Item.a" },
      sluggify,
    );
    expect(rulesOf(out)[0]?.selection).toBe("Compendium.pf2e.feats-srd.Item.a");
    expect(rulesOf(out)[1]).not.toHaveProperty("selection");
    // The input payload is not mutated.
    expect(payload.system.rules[0]).not.toHaveProperty("selection");
  });

  it("matches a ChoiceSet with no flag by the item name slug", () => {
    const payload = { name: "Divine Spark", system: { rules: [{ key: "ChoiceSet" }] } };
    const out = applyRulesSelections(payload, { divineSpark: "x" }, sluggify);
    expect(rulesOf(out)[0]?.selection).toBe("x");
  });

  it("merges unconsumed entries into every GrantItem's preselectChoices without overwriting", () => {
    const payload = {
      name: "Exemplar Dedication",
      system: {
        rules: [
          { key: "ChoiceSet", flag: "mine" },
          { key: "GrantItem", uuid: "u1" },
          { key: "GrantItem", uuid: "u2", preselectChoices: { firstIkon: "keep", n: "n" } },
        ],
      },
    };
    const out = applyRulesSelections(
      payload,
      { mine: "m", firstIkon: "new", extra: "e", notAString: 3 },
      sluggify,
    );
    expect(rulesOf(out)[0]?.selection).toBe("m");
    expect(rulesOf(out)[1]?.preselectChoices).toEqual({ firstIkon: "new", extra: "e" });
    expect(rulesOf(out)[2]?.preselectChoices).toEqual({ firstIkon: "keep", extra: "e", n: "n" });
  });

  it("returns the payload untouched without selections or rules", () => {
    const payload = { name: "X", system: { rules: [{ key: "ChoiceSet" }] } };
    expect(applyRulesSelections(payload, undefined, sluggify)).toBe(payload);
    expect(applyRulesSelections({ name: "X" }, { a: "b" }, sluggify)).toEqual({ name: "X" });
  });
});

describe("unselectedChoiceFlags", () => {
  it("lists ChoiceSet flags that still have no selection", () => {
    const payload = {
      name: "Feat",
      system: {
        rules: [
          { key: "ChoiceSet", flag: "a", selection: "x" },
          { key: "ChoiceSet", flag: "b" },
          { key: "ChoiceSet" },
        ],
      },
    };
    expect(unselectedChoiceFlags(payload, sluggify)).toEqual(["b", "feat"]);
  });
});
