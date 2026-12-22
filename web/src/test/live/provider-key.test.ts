import { afterEach, expect, it, vi } from "vitest";
import { liveProviderKey } from "./provider-key";

afterEach(() => {
  vi.unstubAllEnvs();
});

it.each([undefined, "0", "true"])("blocks credential access without explicit approval (%s)", (flag) => {
  vi.stubEnv("ALLOW_PAID_WEB_TESTS", flag);
  vi.stubEnv("OPENROUTER_API_KEY", "fixture");
  expect(() => liveProviderKey()).toThrow("ALLOW_PAID_WEB_TESTS=1");
});

it("allows the Models suite to read a supplied key after opt-in", () => {
  vi.stubEnv("ALLOW_PAID_WEB_TESTS", "1");
  vi.stubEnv("OPENROUTER_API_KEY", "fixture");
  expect(liveProviderKey()).toBe("fixture");
});
