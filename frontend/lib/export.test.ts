import { describe, expect, it } from "vitest";
import { exportMarkdown } from "./export";

describe("export utilities", () => {
  it("is available", () => {
    expect(typeof exportMarkdown).toBe("function");
  });
});
