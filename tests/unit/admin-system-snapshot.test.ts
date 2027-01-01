import { describe, expect, it } from "vitest";
import { SNAPSHOT_STALE_MINUTES, SOURCES, STALE_MINUTES, buildOverview, classifySource, fmtAge, type SourceId } from "@/lib/admin/system-snapshot";

// Блок «Система» (M13, план Астры 987): пропавшие данные не выдаются за благополучие; у устаревшего — время последней успешной проверки.
const NOW = new Date("2027-01-02T12:00:00Z");
const ago = (min: number) => new Date(NOW.getTime() - min * 60_000).toISOString();
const good = (min = 1, podpis = "ok") => ({ proverka: ago(min), uspeh: ago(min), ok: true, podpis, oshibka: null });
const allGood = () => Object.fromEntries(SOURCES.map((id) => [id, good()]));
const snap = (istochniki: Record<string, unknown>, sobrano = ago(1)) => ({ v: 1, sobrano, istochniki });
const rowsOf = (o: ReturnType<typeof buildOverview>) => {
  if (o.kind !== "snimok") throw new Error("ждали снимок: " + o.text);
  return Object.fromEntries(o.rows.map((r) => [r.id, r])) as Record<SourceId, (typeof o.rows)[number]>;
};

describe("сводка системы: снимка нет или он не тот", () => {
  it.each([["нет файла", null], ["не объект", "строка"], ["массив", []], ["чужая версия", { v: 2, sobrano: ago(1), istochniki: {} }], ["без времени сбора", { v: 1, istochniki: {} }], ["время сбора не дата", snap({}, "вчера")], ["без источников", { v: 1, sobrano: ago(1) }]])(
    "%s → «нет снимка», не «тихо»",
    (_n, raw) => {
      const o = buildOverview(raw, NOW);
      expect(o.kind).toBe("net-snimka");
    },
  );
});

describe("сводка системы: всё свежее и подтверждённое", () => {
  it("шесть строк в порядке плана, тихо, подписи сборщика видны", () => {
    const o = buildOverview(snap({ ...allGood(), site: good(1, "версия 7") }), NOW);
    if (o.kind !== "snimok") throw new Error("снимок");
    expect(o.rows.map((r) => r.id)).toEqual(["site", "db", "machines", "spend", "backup", "alarms"]);
    expect(o.overall).toBe("ok");
    expect(o.quiet).toBe(true);
    expect(o.rows[0]?.podpis).toBe("версия 7");
    expect(o.collectorStale).toBe(false);
  });
});

describe("сводка системы: отсутствие источника", () => {
  it("источник, которого нет в снимке или в нём пусто, — «нет источника», сводка не тихая", () => {
    const bezKopii: Record<string, unknown> = allGood();
    delete bezKopii.backup;
    const o = buildOverview(snap({ ...bezKopii, alarms: { proverka: null, uspeh: null, ok: null, podpis: null, oshibka: null } }), NOW);
    const r = rowsOf(o);
    expect(r.backup.state).toBe("net-istochnika");
    expect(r.alarms.state).toBe("net-istochnika");
    expect(r.backup.lastOk).toBe("Успешной проверки не было");
    if (o.kind !== "snimok") throw new Error("снимок");
    expect(o.quiet).toBe(false);
    expect(o.overall).toBe("net-istochnika");
  });

  it("свежий ответ БЕЗ явного ok: true (пусто, null, строка «ok») — не благополучие", () => {
    for (const ok of [null, undefined, "ok", 1, {}]) {
      const row = classifySource("site", { proverka: ago(1), uspeh: ago(1), ok, podpis: "всё хорошо", oshibka: null }, NOW);
      expect(row.state).toBe("net-dannyh");
      expect(row.podpis).toBeNull(); // подпись «всё хорошо» без подтверждения не показываем
    }
  });
});

describe("сводка системы: давность", () => {
  it("граница устаревания: ровно порог — ещё свежо, на минуту больше — «устарело»; у устаревшего видно последнюю успешную проверку", () => {
    for (const id of SOURCES) {
      const lim = STALE_MINUTES[id];
      expect(classifySource(id, good(lim), NOW).state).toBe("ok");
      const old = classifySource(id, good(lim + 1), NOW);
      expect(old.state).toBe("ustarelo");
      expect(old.ageMinutes).toBe(lim + 1);
      expect(old.lastOk).toContain("Последняя успешная проверка: ");
    }
  });

  it("пороги буквальными числами: копия 1500 мин — свежо, 1561 — устарело; сайт 15/16; расход 90/91", () => {
    expect(classifySource("backup", good(1500), NOW).state).toBe("ok");
    expect(classifySource("backup", good(1561), NOW).state).toBe("ustarelo");
    expect(classifySource("backup", good(1560), NOW).state).toBe("ok");
    expect(classifySource("site", good(15), NOW).state).toBe("ok");
    expect(classifySource("site", good(16), NOW).state).toBe("ustarelo");
    expect(classifySource("spend", good(90), NOW).state).toBe("ok");
    expect(classifySource("spend", good(91), NOW).state).toBe("ustarelo");
  });

  it("у устаревшей строки подпись не показывается; возраст и время последней успешной проверки — есть", () => {
    const old = classifySource("site", good(16, "версия 7"), NOW);
    expect(old.podpis).toBeNull();
    expect(old.ageMinutes).toBe(16);
  });

  it("у каждого источника свой порог: 20 минут — расход свеж, сайт устарел", () => {
    expect(classifySource("spend", good(20), NOW).state).toBe("ok");
    expect(classifySource("site", good(20), NOW).state).toBe("ustarelo");
  });

  it("строка давности — в Лондоне, с возрастом: «2 янв, 11:30 (30 мин назад)»", () => {
    expect(classifySource("site", good(30), NOW).lastOk).toBe("Последняя успешная проверка: 2 янв, 11:30 (30 мин назад)");
  });

  it("часы сборщика впереди — возраст 0, не отрицательный", () => {
    const row = classifySource("site", good(-5), NOW);
    expect(row.ageMinutes).toBe(0);
    expect(row.state).toBe("ok");
  });

  it("сам снимок старше порога: строки «ok» не держат сводку тихой", () => {
    const fresh = buildOverview(snap(allGood(), ago(SNAPSHOT_STALE_MINUTES)), NOW);
    const stale = buildOverview(snap(allGood(), ago(SNAPSHOT_STALE_MINUTES + 1)), NOW);
    if (fresh.kind !== "snimok" || stale.kind !== "snimok") throw new Error("снимок");
    expect(fresh.quiet).toBe(true);
    const lit = buildOverview(snap(allGood(), ago(31)), NOW);
    if (lit.kind !== "snimok") throw new Error("снимок");
    expect(lit.quiet).toBe(false); // сборщик 31 минуту назад — буквально не тихо
    expect(buildOverview(snap(allGood(), ago(30)), NOW)).toMatchObject({ quiet: true });
    expect(stale.collectorStale).toBe(true);
    expect(stale.quiet).toBe(false);
    expect(stale.overall).toBe("ustarelo");
  });
});

describe("сводка системы: сбой чтения и беда", () => {
  it("попытка упала: показываем прежнюю успешную проверку и причину не выдаём за успех", () => {
    const row = classifySource("db", { proverka: ago(1), uspeh: ago(200), ok: true, podpis: "отвечает", oshibka: "timeout" }, NOW);
    expect(row.state).toBe("ne-chitaetsya");
    expect(row.ageMinutes).toBe(200);
    expect(row.lastOk).toContain("3 ч назад");
    expect(row.podpis).toBeNull();
  });

  it("попытки были, успеха не было ни разу — «не читается», времени успеха нет", () => {
    const row = classifySource("machines", { proverka: ago(1), uspeh: null, ok: null, oshibka: "нет связи" }, NOW);
    expect(row.state).toBe("ne-chitaetsya");
    expect(row.ageMinutes).toBeNull();
    expect(row.lastOk).toBe("Успешной проверки не было");
  });

  it("попытка была, успеха не было, текста ошибки нет — всё равно «не читается», а не «нет данных» и не «ok»", () => {
    const row = classifySource("alarms", { proverka: ago(1), uspeh: null, ok: true, podpis: "тихо", oshibka: null }, NOW);
    expect(row.state).toBe("ne-chitaetsya");
    expect(row.podpis).toBeNull();
    expect(row.lastOk).toBe("Успешной проверки не было");
  });

  it("свежая проверка показала беду — «беда», с подписью", () => {
    const row = classifySource("db", { proverka: ago(1), uspeh: ago(1), ok: false, podpis: "не отвечает", oshibka: null }, NOW);
    expect(row.state).toBe("beda");
    expect(row.podpis).toBe("не отвечает");
  });

  it("общий вид — худшая строка: беда хуже «нет источника», та хуже «не читается», «устарело», «нет данных»", () => {
    const one = (id: SourceId, raw: unknown) => buildOverview(snap({ ...allGood(), [id]: raw }), NOW);
    const overall = (o: ReturnType<typeof buildOverview>) => (o.kind === "snimok" ? o.overall : "?");
    expect(overall(one("site", { proverka: ago(1), uspeh: ago(1), ok: false }))).toBe("beda");
    expect(overall(one("site", null))).toBe("net-istochnika");
    expect(overall(one("site", { proverka: ago(1), uspeh: ago(1), ok: true, oshibka: "x" }))).toBe("ne-chitaetsya");
    expect(overall(one("site", good(99)))).toBe("ustarelo");
    expect(overall(one("site", { proverka: ago(1), uspeh: ago(1), ok: null }))).toBe("net-dannyh");
    const mix = buildOverview(snap({ ...allGood(), site: good(99), db: { proverka: ago(1), uspeh: ago(1), ok: false }, alarms: null }), NOW);
    expect(overall(mix)).toBe("beda");
  });
});

describe("давность словами", () => {
  it.each([[0, "только что"], [1, "1 мин назад"], [59, "59 мин назад"], [60, "1 ч назад"], [47 * 60 + 59, "47 ч назад"], [48 * 60, "2 дн назад"]])("%i мин → %s", (m, s) => {
    expect(fmtAge(m)).toBe(s);
  });
});
