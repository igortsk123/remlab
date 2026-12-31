import { describe, expect, it } from "vitest";
import { buildMagaziny } from "@/lib/admin/magaziny/view";
import {
  NOW,
  OZHIDAEMYE_PLITKI,
  OZHIDAEMYE_STROKI,
  PLITKI_V_MAKETE,
  PORYADOK_SPISKA,
  SNIMOK,
  chislo,
  vidSpiska,
  zapuskPodpis,
} from "@/tests/unit/fixtures/lk/m4/spisok";

// План Астры №151 (Z3089): данные состояния «Магазины · spisok» собираются из известного входного снимка, вид предсказуем.
describe("M4 · Магазины · spisok — фикстура", () => {
  it("вход известен: шесть магазинов, снимок 30.12 06:00, настоящих людей и ключей в нём нет", () => {
    expect(SNIMOK.magaziny.map((m) => m.magazin)).toEqual(["hoff.ru", "divan.ru", "tvoydom.ru", "mdm-complect.ru", "h-f-l.ru", "novyj.example"]);
    expect(SNIMOK.sdelano).toBe("2026-12-30T06:00:00Z");
    expect(JSON.stringify(SNIMOK)).not.toMatch(/@|\+7|token|key|password|\?k=/i);
    for (const m of SNIMOK.magaziny) {
      const s = m.sostoyaniya;
      expect(s.model_est + s.goden_net_modeli + s.ne_goden + s.ne_nuzhna, m.magazin).toBe(m.tovarov);
    }
  });

  it("каждая строка таблицы совпадает с макетом: числа, «нет данных», подпись запуска, статусы", () => {
    const { vid } = vidSpiska();
    expect(vid.stroki).toHaveLength(6);
    for (const s of vid.stroki) expect(s, s.magazin).toEqual(OZHIDAEMYE_STROKI[s.magazin]);
  });

  it("порядок на экране: хуже статус — выше, дальше по числу товаров (в макете порядок другой)", () => {
    expect(vidSpiska().vid.stroki.map((s) => s.magazin)).toEqual(PORYADOK_SPISKA);
  });

  it("плитки равны сумме строк: 45 903 · 3 285 · принято 55 · требуют внимания 3", () => {
    const { vid } = vidSpiska();
    expect(vid.plitki).toEqual(OZHIDAEMYE_PLITKI);
    expect(vid.dannyeNa).toBe("Данные на 30.12 06:00");
  });

  it("предсказуемость: тот же снимок и то же «сейчас» дают тот же вид; вход не меняется", () => {
    const before = JSON.stringify(SNIMOK);
    expect(vidSpiska()).toEqual(vidSpiska());
    expect(JSON.stringify(SNIMOK)).toBe(before);
  });

  it("подписи запуска считаются от «сейчас»: завтра те же даты стали бы «2 дня назад» — не «вчера»", () => {
    expect(zapuskPodpis("2026-12-29T10:40:00Z", NOW)).toBe("вчера");
    expect(zapuskPodpis("2026-12-30T05:00:00Z", NOW)).toBe("сегодня");
    expect(zapuskPodpis("2026-12-28T10:40:00Z", NOW)).toBe("28 дек");
    expect(zapuskPodpis("2026-12-29T10:40:00Z", NOW + 86_400_000)).toBe("29 дек");
    expect(zapuskPodpis(null, NOW)).toBe("нет успеха");
  });

  it("«нет данных» — только там, где фид не отдаёт наличие (активные есть, в наличии 0); просто 0 остаётся нулём", () => {
    const { otvet } = vidSpiska();
    const by = Object.fromEntries(otvet.magaziny.map((m) => [m.domain, m]));
    expect(by["hoff.ru"]!.v_nalichii).toBeNull();
    expect(by["mdm-complect.ru"]!.v_nalichii).toBeNull();
    expect(by["h-f-l.ru"]!.v_nalichii).toBe(0);
    expect(by["novyj.example"]!.v_nalichii).toBe(0);
  });

  it("известное расхождение самого макета (для автора макета, не для кода): «Модель есть» 2 545 и «Требуют внимания» 4 не сходятся с его строками", () => {
    expect(PLITKI_V_MAKETE.modelEst).not.toBe(OZHIDAEMYE_PLITKI.modelEst);
    expect(PLITKI_V_MAKETE.trebuyutVnimaniya).not.toBe(OZHIDAEMYE_PLITKI.trebuyutVnimaniya);
    // сумма «Модель есть» по строкам макета: 740 + 1 805 + 740 — не 2 545
    const summa = Object.values(OZHIDAEMYE_STROKI).reduce((a, s) => a + Number(s.modelEst.replace(/ /g, "")), 0);
    expect(chislo(summa)).toBe("3 285");
    // не «Успех»: hoff.ru, h-f-l.ru, novyj.example — три магазина
    expect(Object.values(OZHIDAEMYE_STROKI).filter((s) => !s.statusy.includes("Успех")).length).toBe(3);
  });

  it("магазин «Успех», но фид пустой: один значок «Пусто», а не два (у h-f-l.ru два: «Давно не обновлялся» и «Пусто»)", () => {
    const ne = { ...SNIMOK, magaziny: SNIMOK.magaziny.map((m) => (m.magazin === "mdm-complect.ru" ? { ...m, pusto: true } : m)) };
    expect(vidSpiska(ne).vid.stroki.find((s) => s.magazin === "mdm-complect.ru")!.statusy).toEqual(["Пусто"]);
    expect(vidSpiska(ne).vid.plitki.trebuyutVnimaniya).toBe("4");
  });

  it("отличает правильное от неправильного: другой снимок — другой вид", () => {
    const ne = { ...SNIMOK, magaziny: SNIMOK.magaziny.map((m) => (m.magazin === "divan.ru" ? { ...m, tovarov: m.tovarov + 1, sostoyaniya: { ...m.sostoyaniya, goden_net_modeli: m.sostoyaniya.goden_net_modeli + 1 } } : m)) };
    const { vid } = vidSpiska(ne);
    expect(vid.plitki.tovarov).toBe("45 904");
    expect(vid.stroki.find((s) => s.magazin === "divan.ru")!.tovarov).toBe("9 976");
    expect(vid.stroki.find((s) => s.magazin === "divan.ru")).not.toEqual(OZHIDAEMYE_STROKI["divan.ru"]);
    // и без снимка — пустой вид, не падение
    expect(buildMagaziny(null, NOW).magaziny).toEqual([]);
  });
});
