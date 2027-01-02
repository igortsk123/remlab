import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { loginScreenSource, loginStepSource } from "./_lk-login-source";
import {
  KOD_BLOK_VKHOD,
  ZAPAS_POVTOR_SEK,
  ZAPAS_ZAKRYT_SEK,
  chasy,
  kodBlokVid,
  zakrytoDo,
  type KodBlokInput,
  type KodBlokVid,
} from "./fixtures/lk/vhod/kod-blok";

// Z3152 (план Астры №853, «Вход в Админ», состояние kod-blok): данные собираются из известных входных, результат предсказуем.
// Ожидаемый вид ниже записан ВРУЧНУЮ, дословно по макету `vozdukh/vhod` (блок BLOK) и `izvlecheno.json` (vhod / kod-blok) — не считается функцией, с ней только сверяется.

const OZHIDAEMYJ: KodBlokVid = {
  marka: "RemLab Админ",
  zagolovok: "Код из Телеграма",
  podzagolovok: "Отправили на +7 900 123-45-67",
  podskazka: "Код действует 10 минут и сработает один раз. Не пришёл? Откройте бота: код уже в чате. Подойдёт и постоянный код.",
  pole: { podpis: "Код", podskazkaVvoda: "6 цифр", oshibka: false },
  plashka: { tekst: "Слишком много попыток. Вход откроется в 14:35.", rol: "alert" },
  vojti: { podpis: "Войти", neaktivna: true },
  knopkaBot: "Открыть бота",
  ssylki: ["Изменить номер", "Войти постоянным кодом"],
  primechanie: "Макет · данные условные",
  schetchiki: { zakryto: true, sekundDoOtkrytiya: 300, minutDoOtkrytiya: 5, otkroetsyaISO: "2027-01-01T11:35:00.000Z" },
};

const s = (over: Partial<KodBlokInput>): KodBlokInput => ({ ...KOD_BLOK_VKHOD, ...over });
const DO = KOD_BLOK_VKHOD.now + 300_000; // момент открытия из входных данных

describe("Z3152 · фикстура «Вход в Админ · kod-blok»: вид собирается из входных данных", () => {
  it("известный вход даёт ровно тот вид, что в макете: подписи, плашка «Вход откроется в 14:35», неактивная «Войти», счётчики", () => {
    expect(kodBlokVid(KOD_BLOK_VKHOD)).toEqual(OZHIDAEMYJ);
  });

  it("воспроизводимо: повторный расчёт даёт то же, вход не меняется, часов и случайности нет", () => {
    const before = structuredClone(KOD_BLOK_VKHOD);
    const a = kodBlokVid(KOD_BLOK_VKHOD);
    const b = kodBlokVid(KOD_BLOK_VKHOD);
    expect(b).toEqual(a);
    expect(KOD_BLOK_VKHOD).toEqual(before);
    expect(a).not.toBe(b);
  });

  it("время на плашке зависит от заданного пояса, а не от пояса машины: 11:35 UTC — это 14:35 Москва, 11:35 UTC, 20:35 Токио, 06:35 Нью-Йорк", () => {
    const vremya = (timeZone: string) => kodBlokVid(s({ timeZone })).plashka?.tekst;
    expect(vremya("Europe/Moscow")).toBe("Слишком много попыток. Вход откроется в 14:35.");
    expect(vremya("UTC")).toBe("Слишком много попыток. Вход откроется в 11:35.");
    expect(vremya("Asia/Tokyo")).toBe("Слишком много попыток. Вход откроется в 20:35.");
    expect(vremya("America/New_York")).toBe("Слишком много попыток. Вход откроется в 06:35.");
  });

  it("часы и минуты — всегда две цифры: 06:05, 00:00", () => {
    expect(chasy(Date.UTC(2027, 0, 1, 6, 5), "UTC")).toBe("06:05");
    expect(chasy(Date.UTC(2027, 0, 1, 0, 0), "UTC")).toBe("00:00");
    expect(chasy(Date.UTC(2027, 0, 1, 23, 59), "UTC")).toBe("23:59");
  });

  it("полночь в чужом поясе — «00:00», а не «24:00»; вид не зависит от локали машины: только цифры и двоеточие", () => {
    expect(chasy(Date.UTC(2027, 0, 1, 21, 0), "Europe/Moscow")).toBe("00:00");
    expect(chasy(Date.UTC(2027, 0, 1, 21, 5), "Europe/Moscow")).toBe("00:05");
    expect(chasy(Date.UTC(2027, 0, 1, 15, 0), "Asia/Tokyo")).toBe("00:00");
    for (const h of [0, 1, 9, 10, 12, 13, 23]) {
      for (const m of [0, 5, 59]) expect(chasy(Date.UTC(2027, 0, 1, h, m), "UTC"), `${h}:${m}`).toMatch(/^\d\d:\d\d$/);
    }
    // пояс с получасовым сдвигом и летнее время: часть «минуты» берётся из пояса, а не из UTC
    expect(chasy(Date.UTC(2027, 0, 1, 11, 35), "Asia/Kolkata")).toBe("17:05");
    expect(chasy(Date.UTC(2027, 6, 1, 11, 35), "America/New_York")).toBe("07:35");
  });
});

describe("Z3152 · фикстура kod-blok: граница закрытия и счётчики", () => {
  it("за миллисекунду до открытия ещё закрыто: плашка есть, кнопка неактивна, осталась 1 секунда и 1 минута", () => {
    const v = kodBlokVid(s({ now: DO - 1 }));
    expect(v.schetchiki).toMatchObject({ zakryto: true, sekundDoOtkrytiya: 1, minutDoOtkrytiya: 1 });
    expect(v.plashka).not.toBeNull();
    expect(v.vojti.neaktivna).toBe(true);
  });

  it("в момент открытия и позже — открыто: плашки нет, «Войти» активна, счётчики нули; остальной вид тот же", () => {
    const zakrytyj = kodBlokVid(KOD_BLOK_VKHOD);
    for (const now of [DO, DO + 1, DO + 3_600_000]) {
      const v = kodBlokVid(s({ now }));
      expect(v.plashka, String(now)).toBeNull();
      expect(v.vojti, String(now)).toEqual({ podpis: "Войти", neaktivna: false });
      expect(v.schetchiki, String(now)).toEqual({ zakryto: false, sekundDoOtkrytiya: 0, minutDoOtkrytiya: 0, otkroetsyaISO: "2027-01-01T11:35:00.000Z" });
      expect({ ...v, plashka: null, vojti: zakrytyj.vojti, schetchiki: zakrytyj.schetchiki }).toEqual({ ...zakrytyj, plashka: null });
    }
  });

  it("момент ответа 429 и «сейчас» — разные вещи: прошла минута из пяти — осталось 240 с и 4 мин, время открытия прежнее", () => {
    const v = kodBlokVid(s({ now: KOD_BLOK_VKHOD.otvetV + 60_000 }));
    expect(v.schetchiki).toEqual({ zakryto: true, sekundDoOtkrytiya: 240, minutDoOtkrytiya: 4, otkroetsyaISO: "2027-01-01T11:35:00.000Z" });
    expect(v.plashka?.tekst).toBe("Слишком много попыток. Вход откроется в 14:35.");
  });

  it("счётчики округляются вверх: 1 с → 1 с и 1 мин; 60 с → 60 с и 1 мин; 61 с → 61 с и 2 мин; 5 мин → 300 с и 5 мин", () => {
    const sch = (sec: number) => kodBlokVid(s({ otvet: { retryAfterSec: sec } })).schetchiki; // now = момент ответа
    expect(sch(1)).toMatchObject({ sekundDoOtkrytiya: 1, minutDoOtkrytiya: 1 });
    expect(sch(60)).toMatchObject({ sekundDoOtkrytiya: 60, minutDoOtkrytiya: 1 });
    expect(sch(61)).toMatchObject({ sekundDoOtkrytiya: 61, minutDoOtkrytiya: 2 });
    expect(sch(300)).toMatchObject({ sekundDoOtkrytiya: 300, minutDoOtkrytiya: 5 });
  });
});

describe("Z3152 · фикстура kod-blok: сколько закрыто после ответа 429 (как в форме)", () => {
  const now = KOD_BLOK_VKHOD.now;
  it("сервер назвал секунды — берём их", () => {
    expect(zakrytoDo(now, { retryAfterSec: 300 })).toBe(now + 300_000);
    expect(zakrytoDo(now, { retryAfterSec: 42, error: "locked" })).toBe(now + 42_000);
  });

  it("не назвал: закрыт по числу попыток — 15 минут, иначе 60 секунд", () => {
    expect(ZAPAS_ZAKRYT_SEK).toBe(900);
    expect(ZAPAS_POVTOR_SEK).toBe(60);
    expect(zakrytoDo(now, { error: "locked" })).toBe(now + 900_000);
    expect(zakrytoDo(now, {})).toBe(now + 60_000);
    expect(zakrytoDo(now, { error: "rate" })).toBe(now + 60_000);
  });

  it("ноль и мусор вместо секунд — как «не назвал»; отрицательное — хотя бы 1 секунда", () => {
    expect(zakrytoDo(now, { retryAfterSec: 0, error: "locked" })).toBe(now + 900_000);
    expect(zakrytoDo(now, { retryAfterSec: Number.NaN })).toBe(now + 60_000);
    expect(zakrytoDo(now, { retryAfterSec: -5 })).toBe(now + 1_000);
  });
});

describe("Z3152 · фикстура kod-blok: совпадает с кодом формы и не содержит лишнего", () => {
  // Z4044 (№37): форма собрана из общих шагов — правило закрытия живёт в модели `lib/lk/login-state.ts`, плашка — в шаге кода, время — в шаге «Телефон».
  const forma = loginScreenSource();
  const model = readFileSync("lib/lk/login-state.ts", "utf8");

  it("плашка, запасное время и условие закрытия в форме те же, что в фикстуре", () => {
    expect(loginStepSource("code")).toContain("`Слишком много попыток. Вход откроется в ${at}.`");
    expect(model).toContain("export const LOCK_FALLBACK_SEC = 15 * 60;");
    expect(model).toContain("export const TOO_MANY_FALLBACK_SEC = 60;");
    expect(model).toContain("Math.max(1, Number(e.retryAfterSec) || (e.locked ? LOCK_FALLBACK_SEC : TOO_MANY_FALLBACK_SEC))");
    expect(model).toContain("s.blockedUntil !== null && now < s.blockedUntil");
    expect(model).toContain("blockedUntil: e.now + sec * 1000");
    expect(loginStepSource("phone")).toContain('toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })');
  });

  it("подписи ссылок и кнопки, которые есть и в макете, и в форме, совпадают дословно", () => {
    for (const t of OZHIDAEMYJ.ssylki) expect(forma, t).toContain(t);
    expect(loginStepSource("code")).toContain(`submit: "${OZHIDAEMYJ.vojti.podpis}"`);
    expect(loginStepSource("phone")).toContain(`label: "Телефон"`);
    expect(forma).toContain(OZHIDAEMYJ.pole.podskazkaVvoda);
  });

  it("номер — условный пример из самой формы, настоящих людей и секретов нет: ни почты, ни длинных цифр, ни ключей", () => {
    expect(KOD_BLOK_VKHOD.phone).toBe("+7 900 123-45-67");
    expect(forma).toContain(KOD_BLOK_VKHOD.phone);
    const text = JSON.stringify([KOD_BLOK_VKHOD.phone, KOD_BLOK_VKHOD.otvet, kodBlokVid(KOD_BLOK_VKHOD)]); // моменты времени в мс — 13 цифр, в текст не входят
    expect(text).not.toMatch(/@/);
    expect(text).not.toMatch(/\d{12,}/);
    expect(text).not.toMatch(/token|secret|key|пароль/i);
  });
});
