import assert from "node:assert/strict";
import { test } from "node:test";
import { createClient } from "../scripts/tripo/client.ts";
import { describeShape } from "../scripts/tripo/inspect.ts";
import { FAKE_KEY, MODEL_URL, mockTripo, success } from "./fixtures/tripo-mock.ts";

test("getEnvelope returns the whole envelope over GET only", async () => {
  const mock = mockTripo({ task: [success(30)] });
  const client = createClient({ apiKey: FAKE_KEY, fetch: mock.fetch });
  const env = (await client.getEnvelope("/tasks/task-1")) as { code: number; data: { task_id: string } };
  assert.equal(env.code, 0);
  assert.equal(env.data.task_id, "task-1");
  assert.equal(mock.posts().length, 0);
  await assert.rejects(client.getEnvelope("/generation/text-to-model"), /not allowed/);
  assert.equal(mock.calls.length, 1);
});

test("describeShape prints key paths and types, redacts URL queries, keeps credit numbers", () => {
  const lines = describeShape({
    code: 0,
    data: {
      task_id: "abc",
      output: { pbr_model: `${MODEL_URL}?Signature=xyz&Expires=1`, rendered_image: null },
      consumed_credit: 30,
      progress: 100,
      balance: 1970,
      frozen: 0,
      list: [{ a: 1 }],
      flag: true,
    },
  });
  assert.ok(lines.includes("code: number = 0"));
  assert.ok(lines.includes("data.task_id: string"));
  assert.ok(lines.includes(`data.output.pbr_model: string (https URL ${MODEL_URL}?[query redacted])`));
  assert.ok(lines.includes("data.output.rendered_image: null"));
  assert.ok(lines.includes("data.consumed_credit: number = 30"));
  assert.ok(lines.includes("data.balance: number = 1970"));
  assert.ok(lines.includes("data.frozen: number = 0"));
  assert.ok(lines.includes("data.progress: number"));
  assert.ok(lines.includes("data.list[0].a: number"));
  assert.ok(lines.includes("data.flag: boolean"));
  assert.ok(!lines.join("\n").includes("Signature"));
  assert.ok(!lines.join("\n").includes("abc"));
  const cdn = describeShape({ u: "https://dl.example.test/tcli_0123abcd/20261120/t/model.glb?x=1" });
  assert.deepEqual(cdn, ["u: string (https URL https://dl.example.test/tcli_[redacted]/20261120/t/model.glb?[query redacted])"]);
});

test("describeShape never prints a string that looks like the key", () => {
  const lines = describeShape({ data: { note: FAKE_KEY, status: "success" } });
  assert.ok(!lines.join("\n").includes(FAKE_KEY));
  assert.ok(lines.includes("data.status: string = success"));
});
