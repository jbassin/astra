/**
 * Whether a request comes from the home network or Tailscale. Server-only (`node:net`): reach
 * it from server functions, server routes and server.ts, never from a component.
 *
 * Traefik drops any `X-Forwarded-For` the client sent and writes the address that connected to
 * it, so the LAST entry is the one to trust. A tailnet client arrives through Traefik's
 * passthrough listener as 127.0.0.1. No header, or one that isn't an address, means not local.
 */
import { BlockList, isIP } from "node:net";

// The same ranges as Traefik's `local-only` middleware (jobs/platform/traefik.nomad.hcl in the
// infra repo): loopback, RFC 1918, IPv6 unique-local, and Tailscale's 100.64.0.0/10.
const LOCAL_RANGES = new BlockList();
LOCAL_RANGES.addSubnet("127.0.0.0", 8, "ipv4");
LOCAL_RANGES.addSubnet("10.0.0.0", 8, "ipv4");
LOCAL_RANGES.addSubnet("172.16.0.0", 12, "ipv4");
LOCAL_RANGES.addSubnet("192.168.0.0", 16, "ipv4");
LOCAL_RANGES.addSubnet("100.64.0.0", 10, "ipv4");
LOCAL_RANGES.addAddress("::1", "ipv6");
LOCAL_RANGES.addSubnet("fc00::", 7, "ipv6");

export function isLocalRequest(headers: Headers): boolean {
  const client = headers.get("x-forwarded-for")?.split(",").at(-1)?.trim() ?? "";
  const family = isIP(client);
  return family !== 0 && LOCAL_RANGES.check(client, family === 6 ? "ipv6" : "ipv4");
}
