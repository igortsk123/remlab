import { execFileSync } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import { basename } from "node:path";
import { describe, expect, it } from "vitest";

// СКРИПТЫ ТАЙМЕРОВ ЕДУТ НА СЕРВЕР С ВЫКЛАДКОЙ (T-20261020-02). Таймер systemd запускает файл из
// /opt/remlab/scripts/, а туда его кладёт только выкладка (`deploy.yml` и ручной `deploy.sh`). Забытый
// в списке скрипт молча работает по старой серверной версии — так было с ночной копией базы db-backup.sh.
const UNITS = "infra/server/systemd";
const execScripts = readdirSync(UNITS)
  .filter((f) => f.endsWith(".service"))
  .flatMap((f) => [...readFileSync(`${UNITS}/${f}`, "utf8").matchAll(/^ExecStart=.*?\/opt\/remlab\/scripts\/(\S+)/gm)])
  .map((m) => m[1]);

// Строка копирования: `scp <файлы репо> "<сервер>:<каталог>/scripts/"`; строка прав: `chmod +x <пути на сервере>`.
function deployLists(path: string) {
  const text = readFileSync(path, "utf8");
  const scp = text.split("\n").find((l) => /^\s*scp .*\/scripts\/"\s*$/.test(l));
  const chmod = text.split("\n").find((l) => /ssh .*"chmod \+x .*\/scripts\//.test(l));
  return {
    copied: (scp ?? "").trim().split(/\s+/).slice(1, -1),
    executable: [...(chmod ?? "").matchAll(/\/scripts\/([^\s"]+)/g)].map((m) => m[1]),
  };
}

// Z172-n1 (28.12, слово владельца TG 7549–7560: «на основной сайт — только когда я согласую»): пути на прод не открываются сами.
// Поведение deploy.sh и deploy.yml проверяет tools/ops/tests/test_deploy_vorota.py (настоящий запуск с подписью); здесь — дешёвая страховка в быстром наборе:
// кто-то вернул автозапуск или убрал ворота из deploy.sh — красный сразу.
const bezKomment = (path: string) =>
  readFileSync(path, "utf8")
    .split("\n")
    .filter((l) => !l.trimStart().startsWith("#"))
    .join("\n");

describe("прод меняется только по слову владельца (Z172-n1)", () => {
  const wf = bezKomment(".github/workflows/deploy.yml");

  it("deploy.yml: нет автозапуска — только workflow_dispatch", () => {
    expect(wf).not.toMatch(/workflow_run|schedule:|pull_request|^ {2}push:/m); // `push: true` у шага сборки образа кадров — не триггер
    expect(wf).toMatch(/^on:\s*\n\s+workflow_dispatch:/m);
  });

  it("deploy.yml: без слова владельца job не идёт, digest обязателен", () => {
    expect(wf).toContain("inputs.podtverzhdenie == 'vladelec-razreshil'");
    expect(wf).toMatch(/digest:\s*\n(?:\s+.*\n)*?\s+required: true/);
    expect(wf).toContain("${IMAGE}@${TARGET_DIGEST}");
  });

  it("deploy.sh: ворота (флаг + подписанное решение) раньше любого docker/ssh/scp", () => {
    const sh = bezKomment("deploy.sh");
    const gate = sh.indexOf("--vladelec-razreshil");
    expect(gate).toBeGreaterThan(-1);
    expect(sh.indexOf("proverit_ruchnoj.py")).toBeGreaterThan(gate);
    for (const cmd of ["docker ", "ssh ", "scp ", "rsync "]) {
      expect(sh.indexOf(cmd), cmd).toBeGreaterThan(sh.indexOf("proverit_ruchnoj.py"));
    }
  });

  it("ключ входа на прод — только в deploy.yml", () => {
    for (const f of readdirSync(".github/workflows").filter((n) => /\.ya?ml$/.test(n))) {
      const has = readFileSync(`.github/workflows/${f}`, "utf8").includes("DEPLOY_SSH_KEY");
      expect(has, f).toBe(f === "deploy.yml");
    }
  });
});

// Z172-n5 (шаги 7 и 8 плана Astra): ветка `test` обновляет ТОЛЬКО стенд; сборка образа для теста не зависит от состояния прода.
describe("ветка test и сборка для теста (Z172-n5)", () => {
  const ci = bezKomment(".github/workflows/ci.yml");
  const SHA = "a".repeat(40);
  const need = (args: string[], env: Record<string, string> = {}) => {
    try {
      const out = execFileSync("bash", ["tools/ops/deploy-need.sh", ...args], {
        encoding: "utf8",
        stdio: ["ignore", "pipe", "pipe"],
        env: { ...process.env, SITE: "http://127.0.0.1:9", ...env },
      });
      return { code: 0, out };
    } catch (e) {
      const err = e as { status: number; stdout: string };
      return { code: err.status, out: err.stdout };
    }
  };

  it("ci.yml: push в main и test; образы собираются на обеих ветках и только на push", () => {
    expect(ci).toMatch(/^on:\s*\n\s+push:\s*\n\s+branches: \[main, test\]/m);
    const guards = ci.match(/if: \$\{\{ github\.event_name == 'push' && contains\(fromJSON\('\["refs\/heads\/main","refs\/heads\/test"\]'\), github\.ref\) \}\}/g);
    expect(guards?.length, "image и image-amd64").toBe(2);
    expect(ci).not.toMatch(/github\.ref == 'refs\/heads\/main'/);
  });

  it("push в test прод не трогает: ключа входа на прод в ci.yml нет, `latest` не ставится", () => {
    expect(ci).not.toContain("DEPLOY_SSH_KEY");
    expect(ci).not.toMatch(/:latest\b/);
    expect(ci).not.toMatch(/deploy\.sh|workflow_dispatch:\s*\n\s+inputs:\s*\n\s+podtverzhdenie/);
  });

  it("сборка образов — `deploy-need.sh --sborka` (прод не смотрим); решение о проде в ci.yml не вызывается", () => {
    const calls = [...ci.matchAll(/deploy-need\.sh\s+(\S+)/g)].map((m) => m[1]);
    expect(calls.filter((c) => c === "--sborka").length, "image и image-amd64").toBe(2);
    expect(calls.filter((c) => c === "--selftest").length).toBe(1);
    expect(calls.filter((c) => c !== "--sborka" && c !== "--selftest")).toEqual([]);
  });

  it("--sborka: deploy=true при любом состоянии прода (сайт молчит, прод новее, прод не здоров)", () => {
    const sostoyaniya: Record<string, string>[] = [{}, { HEALTH_JSON: "", DRAFT_JSON: "" }, { HEALTH_JSON: `{"ok":true,"version":"${"b".repeat(40)}"}` }, { HEALTH_JSON: '{"ok":false}' }];
    for (const env of sostoyaniya) {
      const r = need(["--sborka", SHA], env);
      expect(r.code, JSON.stringify(env)).toBe(0);
      expect(r.out.trim()).toBe("deploy=true");
    }
  });

  it("--sborka: не-коммит (пусто, короткий, мусор) — deploy=false и код 2, образ не собирается", () => {
    for (const bad of [[], ["xyz"], ["a".repeat(39)], ["../etc"]]) {
      const r = need(["--sborka", ...bad]);
      expect(r.code, bad.join(" ")).toBe(2);
      expect(r.out.trim()).toBe("deploy=false");
    }
  });

  it("режимы раздельны: решение о проде (deploy-need.sh <SHA>) читает прод, а --sborka при том же состоянии прода — всегда true", () => {
    const prod = "b".repeat(40);
    const env = { HEALTH_JSON: `{"ok":true,"version":"${prod}"}`, DRAFT_JSON: `{"ok":true,"version":"${prod}"}` };
    expect(need([SHA], env).out.trim()).toMatch(/^deploy=(true|false)$/); // зависит от прода (нет такого коммита в репо — «deploy»); главное — режимы раздельны
    expect(need(["--sborka", SHA], env).out.trim()).toBe("deploy=true");
  });
});

describe("выкладка возит скрипты, которые запускают таймеры сервера", () => {
  it("таймеры найдены (среди них ночная копия базы)", () => {
    expect(execScripts).toContain("db-backup.sh");
  });

  for (const path of ["deploy.sh", ".github/workflows/deploy.yml"]) {
    describe(path, () => {
      const { copied, executable } = deployLists(path);
      for (const script of execScripts) {
        it(`${script}: копируется из репо и получает право на запуск`, () => {
          const src = copied.find((f) => basename(f) === script);
          expect(src, `нет в строке scp ${path}`).toBeDefined();
          expect(() => readFileSync(src!)).not.toThrow();
          expect(executable, `нет в chmod +x ${path}`).toContain(script);
        });
      }
    });
  }
});
