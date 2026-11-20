// Scripted stand-in for the Tripo3D v3 API. No network: every request is answered from the script
// and recorded, so tests can assert order, headers and bodies.

export interface Call {
  method: string;
  url: string;
  headers: Record<string, string>;
  body: string | null;
}

export type Reply = { status: number; body?: unknown; headers?: Record<string, string> } | { throws: Error };

export interface MockScript {
  balance?: { balance: number; frozen: number };
  create?: Reply[];
  task?: Reply[];
  download?: { status: number; bytes: Uint8Array };
}

export interface Mock {
  fetch: typeof fetch;
  calls: Call[];
  posts(): Call[];
}

export const FAKE_KEY = "tsk_FAKEKEY_do_not_leak_0123456789abcdef";
export const MODEL_URL = "https://cdn.example.test/model.glb";

export function glbBytes(): Uint8Array {
  const json = Buffer.from(JSON.stringify({ asset: { version: "2.0" } }).padEnd(28, " "));
  const out = Buffer.alloc(12 + 8 + json.length);
  out.write("glTF", 0, "latin1");
  out.writeUInt32LE(2, 4);
  out.writeUInt32LE(out.length, 8);
  out.writeUInt32LE(json.length, 12);
  out.write("JSON", 16, "latin1");
  json.copy(out, 20);
  return new Uint8Array(out);
}

export const ok = (data: unknown): Reply => ({ status: 200, body: { code: 0, data } });
export const taskReply = (status: string, extra: Record<string, unknown> = {}): Reply =>
  ok({ task_id: "task-1", status, ...extra });
export const success = (credits: number): Reply =>
  taskReply("success", { output: { model_url: MODEL_URL }, credits_consumed: credits });

function headersOf(init: RequestInit | undefined): Record<string, string> {
  const out: Record<string, string> = {};
  new Headers(init?.headers).forEach((v, k) => {
    out[k] = v;
  });
  return out;
}

function respond(r: Reply): Response {
  if ("throws" in r) throw r.throws;
  return new Response(JSON.stringify(r.body ?? {}), { status: r.status, headers: { "content-type": "application/json", ...r.headers } });
}

export function mockTripo(script: MockScript): Mock {
  const calls: Call[] = [];
  const create = [...(script.create ?? [ok({ task_id: "task-1" })])];
  const task = [...(script.task ?? [success(30)])];
  const fetchImpl = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ method, url, headers: headersOf(init), body: typeof init?.body === "string" ? init.body : init?.body ? "[binary]" : null });
    if (url === MODEL_URL) {
      const d = script.download ?? { status: 200, bytes: glbBytes() };
      return new Response(d.bytes as BodyInit, { status: d.status });
    }
    const path = new URL(url).pathname;
    if (path.endsWith("/account/balance")) return respond(ok(script.balance ?? { balance: 2000, frozen: 0 }));
    if (method === "POST" && path.includes("/generation/")) return respond(create.length > 1 ? (create.shift() as Reply) : (create[0] as Reply));
    if (method === "POST" && path.endsWith("/files")) return respond(ok({ file_token: "ft-1" }));
    if (path.includes("/tasks/")) return respond(task.length > 1 ? (task.shift() as Reply) : (task[0] as Reply));
    return respond({ status: 404, body: { code: 404, message: "not found" } });
  };
  return { fetch: fetchImpl as typeof fetch, calls, posts: () => calls.filter((c) => c.method === "POST") };
}
