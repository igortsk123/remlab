// Z232: каталог конфигуратора не берёт забракованные модели, а без свежего списка сборка стоит (слово Astra).
import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { candidates, loadRejected, REJECTED_MAX_AGE_MS } from "../tools/flat3d/catalogue-select.mjs";

const NOW = Date.parse("2026-12-29T19:00:00Z");
const PLAN = { role: "диван", key: "sofa", wRange: [170, 260], take: 4 };
const item = (mid, price = 20000) => ({ msid: mid, sid: mid, w: 200, d: 90, h: 80, price, shop: "s", style: "x" });
const INDEX = { "1_clean": 1, "2_rejected": 1, "3_kane": 1, "4_other": 1 };

function listFile(over = {}) {
  const base = { generatedAt: "2026-12-29T18:00:00Z", count: 2, ids: ["2_rejected", "3_kane"] };
  const p = join(mkdtempSync(join(tmpdir(), "rej-")), "mesh-rejected.json");
  writeFileSync(p, typeof over === "string" ? over : JSON.stringify({ ...base, ...over }));
  return p;
}

test("забракованная без карантина и owner_reject при ready — отсеяны, чистая остаётся", () => {
  const rejected = loadRejected(listFile(), NOW);
  const feed = [item("1_clean", 10000), item("2_rejected", 11000), item("3_kane", 12000), item("4_other", 13000)];
  const got = candidates(feed, INDEX, PLAN, rejected).map((p) => p.msid);
  assert.deepEqual(got, ["1_clean", "4_other"]);
});

test("прежние отсевы целы: нет в индексе, нет габарита, не та ширина, дубль", () => {
  const rejected = new Set();
  const feed = [item("1_clean"), item("9_noindex"), { ...item("4_other"), w: 0 }, { ...item("2_rejected"), w: 50 }, item("1_clean", 30000)];
  assert.deepEqual(candidates(feed, INDEX, PLAN, rejected).map((p) => p.msid), ["1_clean"]);
});

test("без списка забракованных отбор не работает — молча не пропускаем", () => {
  assert.throws(() => candidates([item("1_clean")], INDEX, PLAN), /список забракованных обязателен/);
  assert.throws(() => candidates([item("1_clean")], INDEX, PLAN, ["2_rejected"]), /обязателен/);
});

test("нет файла — стоп с понятной ошибкой и подсказкой, чем обновить", () => {
  assert.throws(() => loadRejected(join(tmpdir(), "net-takogo-z232", "mesh-rejected.json"), NOW), /нет списка забракованных моделей.*mesh_rejected_export\.py/s);
});

test("файл старше суток — стоп; ровно в пределах суток — читается", () => {
  const old = listFile({ generatedAt: "2026-12-28T18:59:00Z" }); // 24 ч 01 мин
  assert.throws(() => loadRejected(old, NOW), /устарел: ему 24 ч/);
  const edge = listFile({ generatedAt: new Date(NOW - REJECTED_MAX_AGE_MS).toISOString() });
  assert.equal(loadRejected(edge, NOW).size, 2);
});

test("битый файл, пустой список, счётчик не сходится, нет времени — стоп", () => {
  assert.throws(() => loadRejected(listFile("{не json"), NOW), /не читается/);
  assert.throws(() => loadRejected(listFile({ ids: [], count: 0 }), NOW), /пуст или не сходится/);
  assert.throws(() => loadRejected(listFile({ count: 5 }), NOW), /пуст или не сходится/);
  assert.throws(() => loadRejected(listFile({ generatedAt: undefined }), NOW), /нет времени выгрузки/);
});
