// @vitest-environment node
import { describe, expect, test } from "vitest";

import { isLocalRequest } from "./clientNetwork";

const from = (xff?: string) => new Headers(xff === undefined ? {} : { "x-forwarded-for": xff });

describe("isLocalRequest", () => {
  test.each([
    "127.0.0.1",
    "10.1.2.3",
    "172.31.0.9",
    "192.168.0.1",
    "100.119.66.81",
    "::1",
    "fd7a:115c:a1e0::1",
    "::ffff:192.168.0.1",
  ])("%s is local", (ip) => {
    expect(isLocalRequest(from(ip))).toBe(true);
  });

  test.each(["8.8.8.8", "172.32.0.1", "100.128.0.1", "2606:4700::1111", "::ffff:8.8.8.8"])(
    "%s is public",
    (ip) => {
      expect(isLocalRequest(from(ip))).toBe(false);
    },
  );

  test("a missing or malformed header is public", () => {
    for (const xff of [undefined, "", "localhost", "192.168.0.1:443"]) {
      expect(isLocalRequest(from(xff))).toBe(false);
    }
  });

  test("only the last hop counts, so a client can't claim a local address", () => {
    expect(isLocalRequest(from("192.168.0.1, 8.8.8.8"))).toBe(false);
    expect(isLocalRequest(from("8.8.8.8, 192.168.0.1"))).toBe(true);
  });
});
