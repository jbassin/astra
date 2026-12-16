/**
 * A blank secret (empty or ASCII-whitespace-only) counts as UNSET — the TS
 * twin of `libs/py/config/tests/test_config_blank_secrets.py`, same cases.
 *
 * Hermetic: runs a mock OpenBao HTTP server on a Node Worker thread (`127.0.0.1:0`) so
 * synchronous `execFileSync` HTTP calls never block the mock server's event loop.
 */
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Worker } from "node:worker_threads";

import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, test } from "vitest";

import {
  clearSecretCache,
  findRepoRoot,
  isBlankSecret,
  loadConfig,
  resolveSecretRef,
  SecretRef,
  SecretUnsetError,
} from "./index";

const REF = "bao:astra/test#astra_blank_test_secret";
const ENV = "ASTRA_BLANK_TEST_SECRET";
const BLANKS = ["", " ", "\t", "\n", " \t\r\n\f\v "];

const MOCK_SERVER_WORKER = `
const { createServer } = require("node:http");
const { parentPort } = require("node:worker_threads");

let kv = {};
let failStatus = null;
let rawBody = null;
let loginCalls = 0;

parentPort.on("message", (msg) => {
  if (msg.type === "set") {
    if ("kv" in msg) kv = msg.kv;
    if ("failStatus" in msg) failStatus = msg.failStatus;
    if ("rawBody" in msg) rawBody = msg.rawBody;
    if (msg.resetLogins) loginCalls = 0;
    parentPort.postMessage({ type: "ack", id: msg.id });
  } else if (msg.type === "stats") {
    parentPort.postMessage({ type: "stats", id: msg.id, loginCalls });
  } else if (msg.type === "close") {
    server.close(() => process.exit(0));
  }
});

const server = createServer((req, res) => {
  const chunks = [];
  req.on("data", (c) => chunks.push(c));
  req.on("end", () => {
    if (req.method === "POST" && req.url === "/v1/auth/approle/login") {
      loginCalls += 1;
      const body = JSON.parse(Buffer.concat(chunks).toString("utf8"));
      if (body.role_id === "good-role" && body.secret_id === "good-secret") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ auth: { client_token: "mock-client-token", lease_duration: 300 } }));
        return;
      }
      res.writeHead(400);
      res.end();
      return;
    }
    if (failStatus !== null) {
      res.writeHead(failStatus);
      res.end();
      return;
    }
    if (req.headers["x-vault-token"] !== "mock-client-token") {
      res.writeHead(403);
      res.end();
      return;
    }
    if (rawBody !== null) {
      res.writeHead(200);
      res.end(rawBody);
      return;
    }
    const prefix = "/v1/secret/data/";
    if (req.method === "GET" && req.url && req.url.startsWith(prefix)) {
      const secretPath = req.url.slice(prefix.length);
      if (Object.hasOwn(kv, secretPath)) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ data: { data: kv[secretPath] } }));
        return;
      }
    }
    res.writeHead(404);
    res.end();
  });
});

server.listen(0, "127.0.0.1", () => {
  parentPort.postMessage({ type: "ready", port: server.address().port });
});
`;

let worker: Worker;
let addr: string;
let dir: string;
let fileSeq = 0;
let msgSeq = 0;

function sendWorker<T = unknown>(payload: Record<string, unknown>): Promise<T> {
  const id = ++msgSeq;
  return new Promise((resolve) => {
    const onMsg = (msg: Record<string, unknown>) => {
      if (msg.id === id) {
        worker.off("message", onMsg);
        resolve(msg as T);
      }
    };
    worker.on("message", onMsg);
    worker.postMessage({ ...payload, id }, []);
  });
}

async function writeCreds(data: Record<string, unknown>): Promise<string> {
  await sendWorker({ type: "set", kv: { "astra/test": data }, failStatus: null, rawBody: null });
  const path = join(dir, `creds-${fileSeq++}.json`);
  writeFileSync(path, JSON.stringify({ addr, role_id: "good-role", secret_id: "good-secret" }));
  return path;
}

beforeAll(async () => {
  dir = mkdtempSync(join(tmpdir(), "astra-blank-secret-"));
  worker = new Worker(MOCK_SERVER_WORKER, { eval: true });
  const port = await new Promise<number>((resolve) => {
    worker.once("message", (msg: { type: string; port: number }) => resolve(msg.port));
  });
  addr = `http://127.0.0.1:${port}`;
});

afterAll(async () => {
  worker.postMessage({ type: "close" }, []);
  await worker.terminate();
});

beforeEach(async () => {
  clearSecretCache();
  delete process.env[ENV];
  await sendWorker({ type: "set", kv: {}, failStatus: null, rawBody: null, resetLogins: true });
});

afterEach(() => {
  clearSecretCache();
  delete process.env[ENV];
});

describe("isBlankSecret", () => {
  const cases: [string | null | undefined, boolean][] = [
    [undefined, true],
    [null, true],
    ...BLANKS.map((b): [string, boolean] => [b, true]),
    ["x", false],
    [" x ", false],
    [" ", false],
    ["﻿", false],
  ];
  test.each(cases)("%j → blank=%s", (value, blank) => {
    expect(isBlankSecret(value)).toBe(blank);
  });
});

describe("resolveSecretRef: blank counts as unset", () => {
  test("missing env falls through to OpenBao", async () => {
    const creds = await writeCreds({ astra_blank_test_secret: "from-bao" });
    expect(resolveSecretRef(REF, creds)).toBe("from-bao");
    const stats = await sendWorker<{ loginCalls: number }>({ type: "stats" });
    expect(stats.loginCalls).toBe(1);
  });

  test("missing env and missing key throws", async () => {
    const creds = await writeCreds({ other_key: "x" });
    expect(() => resolveSecretRef(REF, creds)).toThrow(/astra_blank_test_secret/);
  });

  test.each(BLANKS)("blank env %j falls through like missing", async (blank) => {
    const creds = await writeCreds({ astra_blank_test_secret: "from-bao" });
    process.env[ENV] = blank;
    expect(resolveSecretRef(REF, creds)).toBe("from-bao");
  });

  test.each(BLANKS)("blank env %j and missing key throws like missing", async (blank) => {
    const creds = await writeCreds({ other_key: "x" });
    process.env[ENV] = blank;
    expect(() => resolveSecretRef(REF, creds)).toThrow(/astra_blank_test_secret/);
  });

  test("blank env without creds file throws like missing (the in-container case)", () => {
    process.env[ENV] = "";
    expect(() => resolveSecretRef(REF, join(dir, "absent.json"))).toThrow(
      /OpenBao credentials file not found/,
    );
  });

  test.each([
    ["empty", { astra_blank_test_secret: "" }],
    ["whitespace", { astra_blank_test_secret: "  \t " }],
    ["null", { astra_blank_test_secret: null }],
  ])("blank OpenBao entry (%s) throws like missing", async (_name, entry) => {
    const creds = await writeCreds(entry);
    expect(() => resolveSecretRef(REF, creds)).toThrow(/astra_blank_test_secret/);
  });

  test.each(["real-value", "  padded value  "])(
    "real env value %j wins, verbatim",
    async (value) => {
      const creds = await writeCreds({ astra_blank_test_secret: "from-bao" });
      process.env[ENV] = value;
      expect(resolveSecretRef(REF, creds)).toBe(value);
    },
  );

  test("SecretRef.resolve applies the same rule", async () => {
    const ref = new SecretRef(REF, await writeCreds({ other_key: "x" }));
    process.env[ENV] = "";
    expect(() => ref.resolve()).toThrow();
    process.env[ENV] = "real-value";
    expect(ref.resolve()).toBe("real-value");
  });
});

describe("SecretRef.require / optional", () => {
  const ref = (creds: string) => new SecretRef(REF, creds, "test.blank-secret");
  const UNSET = [undefined, ...BLANKS];

  test.each(UNSET)(
    "require refuses unset or blank env %j and names the config key",
    async (blank) => {
      if (blank !== undefined) process.env[ENV] = blank;
      const r = ref(await writeCreds({ other_key: "x" }));
      expect(() => r.require()).toThrow(SecretUnsetError);
      expect(() => r.require()).toThrow(/test\.blank-secret .*\$ASTRA_BLANK_TEST_SECRET/);
    },
  );

  test("require refuses when creds file is absent", () => {
    expect(() => ref(join(dir, "absent.json")).require()).toThrow(/unset, blank or unresolvable/);
  });

  test("require refuses a blank OpenBao entry", async () => {
    const creds = await writeCreds({ astra_blank_test_secret: "  " });
    expect(() => ref(creds).require()).toThrow(SecretUnsetError);
  });

  test("require returns a real value verbatim", async () => {
    expect(ref(await writeCreds({ astra_blank_test_secret: "from-bao" })).require()).toBe(
      "from-bao",
    );
    process.env[ENV] = "  padded  ";
    expect(ref(await writeCreds({ other_key: "x" })).require()).toBe("  padded  ");
  });

  test.each(UNSET)("optional reads unset or blank env %j as undefined", async (blank) => {
    if (blank !== undefined) process.env[ENV] = blank;
    const creds = await writeCreds({ other_key: "x", astra_blank_test_secret: "" });
    expect(ref(creds).optional()).toBeUndefined();
  });

  test("optional reads missing creds file as undefined", () => {
    expect(ref(join(dir, "absent.json")).optional()).toBeUndefined();
  });

  test("optional returns a real value", async () => {
    process.env[ENV] = "real-value";
    expect(ref(await writeCreds({ other_key: "x" })).optional()).toBe("real-value");
  });

  test("optional still throws when OpenBao errors (broken OpenBao is not unset)", async () => {
    const creds = await writeCreds({ astra_blank_test_secret: "from-bao" });
    await sendWorker({ type: "set", failStatus: 503 });
    expect(() => ref(creds).optional()).toThrow(/HTTP 503/);
  });

  test("a malformed response never echoes plaintext", async () => {
    const creds = await writeCreds({});
    await sendWorker({ type: "set", rawBody: "PLANTED-SECRET-123 not-json" });
    let err: unknown;
    try {
      ref(creds).require();
    } catch (e) {
      err = e;
    }
    expect(err).toBeInstanceOf(SecretUnsetError);
    const text = `${String(err)} ${String((err as Error).cause)}`;
    expect(text).toMatch(/not valid JSON/);
    expect(text).not.toContain("PLANTED");
  });

  test("loaded refs carry their config key", () => {
    const cfg = loadConfig(join(findRepoRoot(), "fixtures", "config", "config.kdl"));
    expect(cfg.orator.sessionSecret?.configKey).toBe("orator.session-secret");
  });
});
