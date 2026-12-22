import { execFile } from "node:child_process";

// Non-blocking build runner for Blender-backed tests: the event loop stays free, so node:test
// timeouts fire, and the AbortSignal kills a hung build. Rejects with the build output on failure.
// NO_BAKE makes `make shell` refuse, also when the test file runs without `node --test`.
export function run(cmd: string, args: string[], cwd: string, timeoutMs: number): Promise<string> {
  return new Promise((resolve, reject) => {
    execFile(cmd, args, { cwd, env: { ...process.env, NO_BAKE: "1" }, signal: AbortSignal.timeout(timeoutMs), maxBuffer: 64 * 1024 * 1024 }, (err, stdout, stderr) => {
      if (err) reject(new Error(`${cmd} ${args.join(" ")} failed: ${err.message}\n${stdout}\n${stderr}`));
      else resolve(stdout);
    });
  });
}
