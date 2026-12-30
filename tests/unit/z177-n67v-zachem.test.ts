// Z177-n67в: «Зачем»-тексты, что не вошли в n67а (аудит d1, п.21, 22, 24, 25, 29, 33; замечание a8 «подписывает»). Тест читает исходники (разметка без базы).
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const ROOT = path.resolve(__dirname, "../..");
const read = (p: string) => readFileSync(path.join(ROOT, p), "utf8");

const good: [string, string[]][] = [
  ["components/lk/PredelyDialog.tsx", ["Сколько планировок сайт может прислать за 10 минут", "Поднимите, если партнёр шлёт много сразу и получает «подождите»", "Обычно хватает 3: сайт, пробный, запасной", "Защита от подбора ключей — не меняется"]],
  ["components/lk/AccessDialog.tsx", ["Коды входа сейчас не выдаются (настройка сервера). Напишите в чат разработки.", "бот спросит номер один раз («Поделиться номером»)"]],
  ["components/lk/NachisleniyaDialogs.tsx", ["его сайт больше не сможет отправлять планировки", "Причина — партнёр увидит её в «Истории»", "Причина остановки", "запишется в журнал действий"]],
  ["components/lk/ZavestiPartneraView.tsx", ["его сайт больше не сможет отправлять планировки"]],
  ["components/lk/KeysView.tsx", ["прежний пароль ещё 24 часа действует"]],
  ["components/lk/KeyDialogs.tsx", ["Прежний пароль ещё 24 часа действует"]],
];
const bad: [string, string[]][] = [
  ["components/lk/PredelyDialog.tsx", ["Порог «запросов за 10 минут»", "Защита от перебора ключей"]],
  ["components/lk/AccessDialog.tsx", ["нет ключа подписи кодов", "жмёт «Start»"]],
  ["components/lk/NachisleniyaDialogs.tsx", ["Причина (для журнала)", "API перестанет принимать новые планировки"]],
  ["components/lk/ZavestiPartneraView.tsx", ["API перестанет принимать новые планировки"]],
  ["components/lk/KeysView.tsx", ["пароль подписывает ещё 24 часа"]],
  ["components/lk/KeyDialogs.tsx", ["Прежний пароль подписывает ещё 24 часа"]],
];

describe("Z177-n67в «Зачем»-тексты: что не вошло в n67а", () => {
  for (const [file, texts] of good) {
    it(`${file}: новые слова на месте`, () => {
      const t = read(file);
      for (const x of texts) expect(t, x).toContain(x);
    });
  }
  for (const [file, texts] of bad) {
    it(`${file}: старых слов нет`, () => {
      const t = read(file);
      for (const x of texts) expect(t, x).not.toContain(x);
    });
  }
  it("вход без «Start»: Админ не противоречит боту (n76)", () => {
    expect(read("components/lk/AccessDialog.tsx")).not.toMatch(/жмёт\s*«Start»/);
  });
});
