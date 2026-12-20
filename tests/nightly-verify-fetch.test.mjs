// Ночь 20.12: сверка памяти упала за 0,3 с — `git fetch` не разрешил github.com (сети не было всю ночь), а первая же
// ошибка сети считалась ошибкой запуска. Тест — настоящий git с подменным ssh (GIT_SSH_COMMAND), без сети и без ожидания.
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync, chmodSync, existsSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import * as nv from "../tools/nightly-verify/nightly-verify.mjs";

const DNS = "ssh: Could not resolve hostname github.com: Temporary failure in name resolution";

function project(t, { fails, message = DNS }) {
  const dir = mkdtempSync(join(tmpdir(), "nv-net-"));
  const root = join(dir, "proj");
  const bare = join(dir, "origin.git");
  const git = (...a) => execFileSync("git", ["-C", root, "-c", "user.name=t", "-c", "user.email=t@t", ...a], { encoding: "utf8" });
  mkdirSync(join(root, ".memory_bank"), { recursive: true });
  execFileSync("git", ["init", "-q", "--bare", "-b", "main", bare]);
  git("init", "-q", "-b", "main");
  writeFileSync(join(root, ".memory_bank", "a.md"), "a\n");
  git("add", "-A");
  git("commit", "-q", "-m", "init");
  git("push", "-q", bare, "main");
  git("remote", "add", "origin", "git@fake.invalid:repo.git");
  // первые `fails` вызовов — обрыв; дальше ssh «соединяется»: запускает upload-pack по локальному голому репозиторию
  const count = join(dir, "count");
  const ssh = join(dir, "ssh.sh");
  writeFileSync(ssh, [
    "#!/bin/sh",
    `echo x >> "${count}"`,
    `if [ "$(wc -l < "${count}")" -le ${fails} ]; then echo "${message}" >&2; exit 255; fi`,
    `exec git-upload-pack "${bare}"`,
    "",
  ].join("\n"));
  chmodSync(ssh, 0o755);
  const env = { GIT_SSH_COMMAND: ssh, GIT_SSH_VARIANT: "simple", NIGHTLY_VERIFY_LOCKED: "1" };
  const old = Object.fromEntries(Object.keys(env).map((k) => [k, process.env[k]]));
  Object.assign(process.env, env);
  t.after(() => {
    for (const [k, v] of Object.entries(old)) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
    rmSync(dir, { recursive: true, force: true });
  });
  let clock = 0;
  const slept = [];
  const deps = { now: () => clock, sleep: async (ms) => { slept.push(ms / 1000); clock += ms; }, log: () => {} };
  const calls = () => (existsSync(count) ? readFileSync(count, "utf8").trim().split("\n").length : 0);
  return { root, deps, slept, calls };
}

test("сеть вернулась — fetch проходит после повторов с растущей паузой", async (t) => {
  const p = project(t, { fails: 3 });
  assert.equal(await nv.fetchWithRetry(p.root, "origin", "main", { waitMin: 120, ...p.deps }), 4);
  assert.deepEqual(p.slept, [60, 120, 240]);
});

test("сети нет весь срок — NoNetwork ровно через waitMin, пауза не больше 15 мин", async (t) => {
  const p = project(t, { fails: 1000 });
  await assert.rejects(nv.fetchWithRetry(p.root, "origin", "main", { waitMin: 60, ...p.deps }), nv.NoNetwork);
  assert.equal(p.slept.reduce((a, b) => a + b, 0), 3600);
  assert.equal(Math.max(...p.slept), 900);
});

test("не сетевая ошибка не повторяется: сразу ошибка запуска", async (t) => {
  const p = project(t, { fails: 1000, message: "git@github.com: Permission denied (publickey)." });
  await assert.rejects(nv.fetchWithRetry(p.root, "origin", "main", { waitMin: 60, ...p.deps }), (e) => !(e instanceof nv.NoNetwork) && /Permission denied/.test(e.message));
  assert.equal(p.calls(), 1);
});

test("main без сети: код 75 вместо 2, копия и ветка не созданы, строка в журнале", async (t) => {
  const p = project(t, { fails: 1000 });
  t.mock.method(console, "error", () => {});
  assert.equal(await nv.main(["--root", p.root], p.deps), 75);
  assert.equal(p.slept.reduce((a, b) => a + b, 0), nv.DEFAULTS.fetch_wait_min * 60);
  assert.equal(existsSync(join(p.root, ".nightly-verify")), false);
  assert.match(readFileSync(join(p.root, ".git", "memory-bank", "nightly-verify.log"), "utf8"), /\tno-network\t/);
});
