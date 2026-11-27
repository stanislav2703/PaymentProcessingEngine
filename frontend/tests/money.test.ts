import { describe, expect, it } from "vitest";
import { dollars, MAX_CENTS, toCents } from "../src/money";

describe("Целые центы", () => {
  it("сохраняет точность за пределами Number.MAX_SAFE_INTEGER", () => {
    expect(toCents("92233720368547758.07")).toBe(MAX_CENTS.toString());
    expect(dollars(MAX_CENTS)).toBe(
      "92\u00a0233\u00a0720\u00a0368\u00a0547\u00a0758,07\u00a0$",
    );
    expect(toCents("0.29")).toBe("29");
    expect(toCents("0,29")).toBe("29");
  });
  it.each(["0", "-1", "1e4", "0.001", "NaN", "92233720368547758.08"])(
    "отклоняет %s",
    (value) => {
      expect(() => toCents(value)).toThrow();
    },
  );
});
