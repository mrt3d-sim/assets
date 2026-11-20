// Tripo3D v3 HTTP client. The API key is used only in the Authorization header of requests to
// baseUrl; it never enters an error message, a log line or a file (every message passes redact()).

export const BASE_URL = "https://openapi.tripo3d.ai/v3";
const MAX_429_RETRIES = 5;
const DEFAULT_RETRY_MS = 2000;
const MAX_RETRY_AFTER_S = 60;

export type GenType = "text_to_model" | "image_to_model" | "multiview_to_model";

export type ApiStatus = "queued" | "running" | "success" | "failed" | "cancelled" | "banned" | "expired" | "unknown";

export interface TaskStatus {
  taskId: string;
  status: ApiStatus;
  modelUrl?: string;
  credits: number | null;
}

export interface TripoClient {
  balance(): Promise<{ balance: number; frozen: number }>;
  upload(file: Buffer, name: string): Promise<string>;
  createTask(type: GenType, body: object): Promise<string>;
  getTask(id: string): Promise<TaskStatus>;
  download(url: string): Promise<Buffer>;
  getEnvelope(path: string): Promise<unknown>;
}

export class TripoError extends Error {
  readonly httpStatus: number | null;
  readonly code: number | null;
  constructor(message: string, httpStatus: number | null, code: number | null) {
    super(message);
    this.name = "TripoError";
    this.httpStatus = httpStatus;
    this.code = code;
  }
}

export function makeRedactor(apiKey: string): (s: string) => string {
  return (s: string): string => {
    let out = s.replace(/Bearer\s+[^\s"',}]+/gi, "Bearer [redacted]");
    if (apiKey) out = out.split(apiKey).join("[redacted]");
    return out;
  };
}

const errText = (err: unknown): string => (err instanceof Error ? err.message : String(err));
const noQuery = (url: string): string => url.split("?")[0] as string;

export function createClient(opts: { apiKey: string; fetch: typeof fetch; baseUrl?: string; sleep?: (ms: number) => Promise<void> }): TripoClient {
  const base = opts.baseUrl ?? BASE_URL;
  const redact = makeRedactor(opts.apiKey);
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));

  async function request(method: "GET" | "POST", path: string, body?: object | FormData): Promise<Record<string, unknown>> {
    return ((await send(method, path, body)).data ?? {}) as Record<string, unknown>;
  }

  async function send(method: "GET" | "POST", path: string, body?: object | FormData): Promise<{ code?: number; message?: string; data?: unknown }> {
    const headers: Record<string, string> = { authorization: `Bearer ${opts.apiKey}` };
    if (body && !(body instanceof FormData)) headers["content-type"] = "application/json";
    const payload = body instanceof FormData ? body : body ? JSON.stringify(body) : undefined;
    for (let attempt = 0; ; attempt++) {
      let res: Response;
      try {
        res = await opts.fetch(`${base}${path}`, { method, headers, body: payload });
      } catch (err) {
        throw new TripoError(`${method} ${path}: network error: ${redact(errText(err))}`, null, null);
      }
      const env = (await res.json().catch(() => null)) as { code?: number; message?: string; data?: Record<string, unknown> } | null;
      const code = typeof env?.code === "number" ? env.code : null;
      if (res.status === 429 && attempt < MAX_429_RETRIES) {
        const after = Number(res.headers.get("retry-after"));
        await sleep(Number.isFinite(after) && after > 0 ? Math.min(after, MAX_RETRY_AFTER_S) * 1000 : DEFAULT_RETRY_MS);
        continue;
      }
      if (!res.ok || code !== 0) {
        const msg = redact(String(env?.message ?? res.statusText ?? "")).slice(0, 200);
        throw new TripoError(`${method} ${path}: HTTP ${res.status} code ${code ?? "none"} ${msg}`.trimEnd(), res.status, code);
      }
      return env ?? {};
    }
  }

  return {
    async balance() {
      const d = await request("GET", "/account/balance");
      return { balance: Number(d.balance ?? 0), frozen: Number(d.frozen ?? 0) };
    },
    async upload(file, name) {
      const form = new FormData();
      form.append("file", new Blob([new Uint8Array(file)]), name);
      const d = await request("POST", "/files", form);
      if (typeof d.file_token !== "string") throw new TripoError("POST /files: response has no file_token", 200, 0);
      return d.file_token;
    },
    async createTask(type, body) {
      if (!/^(text|image|multiview)_to_model$/.test(type)) throw new TripoError(`createTask: invalid type "${type}"`, null, null);
      const path = `/generation/${type.replaceAll("_", "-")}`;
      const d = await request("POST", path, body);
      if (typeof d.task_id !== "string" || d.task_id.length === 0) throw new TripoError(`POST ${path}: response has no task_id`, 200, 0);
      return d.task_id;
    },
    async getTask(id) {
      const d = await request("GET", `/tasks/${encodeURIComponent(id)}`);
      const output = (d.output ?? {}) as { model_url?: unknown };
      return {
        taskId: id,
        status: String(d.status ?? "unknown") as ApiStatus,
        modelUrl: typeof output.model_url === "string" ? output.model_url : undefined,
        credits: typeof d.credits_consumed === "number" && Number.isFinite(d.credits_consumed) ? d.credits_consumed : null,
      };
    },
    // Read-only inspection: whole envelope of a task or balance GET; generation paths are refused.
    async getEnvelope(path) {
      if (!/^\/(tasks\/[A-Za-z0-9-]+|account\/balance)$/.test(path)) throw new TripoError(`getEnvelope: path ${path} not allowed`, null, null);
      return send("GET", path);
    },
    async download(url) {
      if (!/^https:\/\//.test(url)) throw new TripoError(`download: refusing non-https URL ${noQuery(url)}`, null, null);
      let res: Response;
      try {
        res = await opts.fetch(url, { method: "GET" });
      } catch (err) {
        throw new TripoError(`download ${noQuery(url)}: network error: ${redact(errText(err))}`, null, null);
      }
      if (!res.ok) throw new TripoError(`download ${noQuery(url)}: HTTP ${res.status}`, res.status, null);
      return Buffer.from(await res.arrayBuffer());
    },
  };
}
