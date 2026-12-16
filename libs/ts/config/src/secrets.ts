/**
 * Lazy OpenBao secret-ref resolution — the TS twin of `libs/py/config/secrets.py`.
 * Same contract: KDL holds only `ref="bao:<path>#<key>"`; values live in OpenBao's
 * KV v2 engine at `secret/data/<path>` and resolve on `.resolve()`, env var (`KEY`
 * upper-cased) winning over OpenBao.
 *
 * A BLANK value — empty, or only ASCII whitespace — counts as UNSET at both steps.
 * So `resolve()` returns a non-blank value or throws, never `""`. Same rule and same
 * character set as the Python twin.
 *
 * Read a secret through `SecretRef.require()` (load-bearing: throws a `SecretUnsetError`
 * naming the config key) or `SecretRef.optional()` (feature switch: unset → undefined).
 * App code doesn't wrap `resolve()` itself.
 */
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const BAO_SCHEME = "bao:";
const DEFAULT_OPENBAO_ADDR = "http://127.0.0.1:8200";
const HTTP_TIMEOUT_MS = 10_000;

// A blank secret is made only of these characters. An explicit ASCII set rather than
// `String.prototype.trim()`: JS's and Python's Unicode whitespace sets differ, and the
// Python twin must classify every value identically. A real value is returned verbatim.
const BLANK_SECRET = /^[ \t\n\r\f\v]*$/;

/** A required secret is unset, blank or unresolvable. The message never holds a value. */
export class SecretUnsetError extends Error {
  override name = "SecretUnsetError";
}

/** Thrown when a secret is absent, blank, or CLI credentials are absent; `optional()` reads it as "unset". */
class MissingSecretError extends Error {}

/** True when a secret value is absent, empty, or only ASCII whitespace (= unset). */
export function isBlankSecret(value: string | null | undefined): boolean {
  return value == null || BLANK_SECRET.test(value);
}

/** Parse `bao:<path>#<key>` into `{ path, key }`. */
export function parseBaoRef(ref: string): { path: string; key: string } {
  if (!ref.startsWith(BAO_SCHEME)) {
    throw new Error(
      `not an OpenBao ref: ${JSON.stringify(ref)} (expected '${BAO_SCHEME}<path>#<key>')`,
    );
  }
  const body = ref.slice(BAO_SCHEME.length);
  const hash = body.indexOf("#");
  const path = hash >= 0 ? body.slice(0, hash).replaceAll(/^\/+|\/+$/g, "") : "";
  const key = hash >= 0 ? body.slice(hash + 1) : "";
  if (hash < 0 || !path || !key) {
    throw new Error(
      `invalid OpenBao ref: ${JSON.stringify(ref)} (expected '${BAO_SCHEME}<path>#<key>')`,
    );
  }
  return { path, key };
}

/** `$ASTRA_OPENBAO_CREDS` or `~/.config/astra/openbao-read.json`. */
export function defaultCredsFile(): string {
  const override = process.env.ASTRA_OPENBAO_CREDS;
  if (override) return override;
  return join(homedir(), ".config", "astra", "openbao-read.json");
}

// Synchronous HTTP helper using Node's built-in fetch in a short-lived child process;
// credentials pass over stdin (never argv) and error messages never echo secret bodies.
const SYNC_FETCH_SCRIPT = `
let raw = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (c) => { raw += c; });
process.stdin.on("end", async () => {
  try {
    const req = JSON.parse(raw);
    const ac = new AbortController();
    const timer = setTimeout(() => ac.abort(), req.timeoutMs);
    try {
      const res = await fetch(req.url, {
        method: req.method,
        headers: req.headers,
        body: req.body ?? undefined,
        signal: ac.signal,
      });
      const text = await res.text();
      process.stdout.write(JSON.stringify({ status: res.status, text }));
    } finally {
      clearTimeout(timer);
    }
  } catch (err) {
    process.stderr.write(err instanceof Error ? err.message : String(err));
    process.exit(1);
  }
});
`;

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function scalarToString(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}

function parseSyncEnvelope(rawOut: string, path: string): { status: number; text: string } {
  const parsed: unknown = JSON.parse(rawOut);
  if (!isRecord(parsed) || typeof parsed.status !== "number" || typeof parsed.text !== "string") {
    throw new Error(`OpenBao helper returned malformed envelope for ${path}`);
  }
  return { status: parsed.status, text: parsed.text };
}

function syncHttpJson(
  addr: string,
  method: string,
  path: string,
  opts: { token?: string; body?: Record<string, string> } = {},
): { status: number; data: unknown } {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.token) headers["X-Vault-Token"] = opts.token;
  let body: string | null = null;
  if (opts.body !== undefined) {
    body = JSON.stringify(opts.body);
    headers["Content-Type"] = "application/json";
  }
  let rawOut: string;
  try {
    rawOut = execFileSync(process.execPath, ["-e", SYNC_FETCH_SCRIPT], {
      input: JSON.stringify({
        url: `${addr}${path}`,
        method,
        headers,
        body,
        timeoutMs: HTTP_TIMEOUT_MS,
      }),
      encoding: "utf8",
      stdio: ["pipe", "pipe", "pipe"],
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    throw new Error(`OpenBao request to ${addr}${path} failed: ${msg}`, { cause: err });
  }
  const envelope = parseSyncEnvelope(rawOut, path);
  if (!envelope.text.trim()) return { status: envelope.status, data: null };
  try {
    const data: unknown = JSON.parse(envelope.text);
    return { status: envelope.status, data };
  } catch {
    // Never quote response text in error messages (could contain secrets).
    throw new Error(`OpenBao response from ${path} (HTTP ${envelope.status}) is not valid JSON`);
  }
}

const tokenCache = new Map<string, { token: string; expiresAt: number }>();
const secretCache = new Map<string, Record<string, string>>();

/** Clear in-process OpenBao secret and AppRole token caches (tests). */
export function clearSecretCache(): void {
  secretCache.clear();
  tokenCache.clear();
}

function loginAppRole(addr: string, roleId: string, secretId: string): string {
  const cacheKey = `${addr}\0${roleId}`;
  const now = Date.now();
  const cached = tokenCache.get(cacheKey);
  if (cached && cached.expiresAt > now) return cached.token;

  const { status, data } = syncHttpJson(addr, "POST", "/v1/auth/approle/login", {
    body: { role_id: roleId, secret_id: secretId },
  });
  if (status !== 200 || !isRecord(data)) {
    throw new Error(`OpenBao AppRole login failed (HTTP ${status})`);
  }
  const auth = isRecord(data.auth) ? data.auth : null;
  const clientToken = auth?.client_token;
  const lease = auth?.lease_duration;
  if (typeof clientToken !== "string" || !clientToken) {
    throw new Error("OpenBao AppRole login response missing auth.client_token");
  }
  const ttlSec = typeof lease === "number" ? Math.max(10, lease - 30) : 60;
  tokenCache.set(cacheKey, { token: clientToken, expiresAt: now + ttlSec * 1000 });
  return clientToken;
}

function loadCreds(credsFile: string): { addr: string; token: string } {
  if (!existsSync(credsFile)) {
    throw new MissingSecretError(`OpenBao credentials file not found: ${credsFile}`);
  }
  let raw: unknown;
  try {
    raw = JSON.parse(readFileSync(credsFile, "utf8"));
  } catch {
    throw new Error(`OpenBao credentials file is not valid JSON: ${credsFile}`);
  }
  if (!isRecord(raw)) {
    throw new Error(`OpenBao credentials file must be a JSON object: ${credsFile}`);
  }
  const rawAddr = typeof raw.addr === "string" && raw.addr ? raw.addr : undefined;
  const addr = (rawAddr ?? process.env.BAO_ADDR ?? DEFAULT_OPENBAO_ADDR).replace(/\/+$/, "");

  if (typeof raw.token === "string" && !isBlankSecret(raw.token)) {
    return { addr, token: raw.token };
  }

  const roleId = raw.role_id;
  const secretId = raw.secret_id;
  if (typeof roleId !== "string" || typeof secretId !== "string" || !roleId || !secretId) {
    throw new Error(`OpenBao credentials file ${credsFile} needs 'role_id'+'secret_id' or 'token'`);
  }
  return { addr, token: loginAppRole(addr, roleId, secretId) };
}

function fetchKv2Path(credsFile: string, secretPath: string): Record<string, string> {
  const cacheKey = `${credsFile}\0${secretPath}`;
  const cached = secretCache.get(cacheKey);
  if (cached) return cached;

  const { addr, token } = loadCreds(credsFile);
  const { status, data } = syncHttpJson(addr, "GET", `/v1/secret/data/${secretPath}`, { token });
  if (status === 404) {
    secretCache.set(cacheKey, {});
    return {};
  }
  if (status !== 200 || !isRecord(data)) {
    throw new Error(`OpenBao read of secret/data/${secretPath} failed (HTTP ${status})`);
  }
  const outer = isRecord(data.data) ? data.data : null;
  const inner = outer?.data;
  if (inner == null) {
    secretCache.set(cacheKey, {});
    return {};
  }
  if (!isRecord(inner)) {
    throw new Error(`OpenBao secret/data/${secretPath} returned non-object data`);
  }
  const flat: Record<string, string> = {};
  for (const [k, v] of Object.entries(inner)) {
    flat[k] = scalarToString(v);
  }
  secretCache.set(cacheKey, flat);
  return flat;
}

/**
 * Resolve a `bao:<path>#<key>` pointer (env override → OpenBao KV v2). A blank env var or
 * OpenBao entry counts as unset, so this returns a non-blank value or throws.
 */
export function resolveSecretRef(ref: string, credsFile?: string): string {
  const { path: secretPath, key } = parseBaoRef(ref);

  const envValue = process.env[key.toUpperCase()];
  if (envValue !== undefined && !isBlankSecret(envValue)) return envValue;

  const file = credsFile ?? defaultCredsFile();
  const values = fetchKv2Path(file, secretPath);
  const value = values[key];
  if (value === undefined || isBlankSecret(value)) {
    throw new MissingSecretError(
      `secret ${JSON.stringify(key)} is missing or blank at OpenBao secret/data/${secretPath} ` +
        `(and $${key.toUpperCase()} is unset or blank).`,
    );
  }
  return value;
}

/**
 * A deferred secret pointer parsed from KDL (`ref="bao:<path>#<key>"`). Holds only the ref
 * (and the config key it was read from, e.g. `orator.session-secret`); `require()` /
 * `optional()` resolve on demand. `toJSON`/`toString` never leak the value.
 */
export class SecretRef {
  readonly ref: string;
  readonly configKey?: string;
  readonly #credsFile?: string;

  constructor(ref: string, credsFile?: string, configKey?: string) {
    this.ref = ref;
    this.configKey = configKey;
    this.#credsFile = credsFile;
  }

  /** Resolve + return the secret value (throws if absent or blank). */
  resolve(): string {
    return resolveSecretRef(this.ref, this.#credsFile);
  }

  /**
   * The secret's value, or a `SecretUnsetError` naming the config key and env var. Every
   * resolution failure (unset, blank, missing creds, OpenBao error) throws, so a caller
   * can never proceed with an empty secret.
   */
  require(): string {
    try {
      return this.resolve();
    } catch (err) {
      let secretPath = "?";
      let key = this.ref;
      try {
        ({ path: secretPath, key } = parseBaoRef(this.ref));
      } catch {
        // invalid ref handled in error text below
      }
      const env = key.toUpperCase();
      const name = this.configKey ? `config key ${this.configKey} (${this.ref})` : this.ref;
      const cause = err instanceof Error ? err.message : String(err);
      throw new SecretUnsetError(
        `${name} is unset, blank or unresolvable: store ${JSON.stringify(key)} in OpenBao at ` +
          `secret/data/${secretPath} (injected as $${env} in Nomad) or set $${env} (${cause})`,
        { cause: err },
      );
    }
  }

  /**
   * The secret's value, or undefined when it is unset or blank (missing creds count).
   * An OpenBao auth/network/parse failure still throws: a broken OpenBao setup is not unset.
   */
  optional(): string | undefined {
    try {
      return this.resolve();
    } catch (err) {
      if (err instanceof MissingSecretError) return undefined;
      throw err;
    }
  }

  toJSON(): string {
    return `SecretRef(${this.ref})`;
  }

  toString(): string {
    return `SecretRef(${this.ref})`;
  }
}
