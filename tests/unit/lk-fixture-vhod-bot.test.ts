import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { LK_BOT_LABEL } from "@/lib/lk/bot-name";
import { loginFormSource, loginScreenSource, loginStepSource } from "./_lk-login-source";
import { BOT_TEXT, MAKET_BOT, RASKHOZHDENIYA, VHOD_BOT_CASES, vhodBotView, type VhodBotInput } from "./fixtures/lk/vhod/bot";

// Z3154 (план Астры №856, тип А): данные состояния «bot» входа в Админ — чистая функция «входные → ожидаемый вид» + сверка с настоящим экраном и макетом.
// Без базы, сети и времени. Тест должен отличать правильное от неправильного: поломка текста, порядка кнопок, счётчиков или расхождение с экраном — красный.

const LINK = "https://t.me/Remlabenter_bot?start=lk";
// Z4044 (№37): форма входа собрана из общих шагов — «файл экрана» = форма + шаги + модель слов (см. `_lk-login-source.ts`).
const screenSource = loginScreenSource();
const botStepSource = loginStepSource("bot");
const labels = (v: ReturnType<typeof vhodBotView>) => v.buttons.map((b) => b.label);

describe("vhodBotView: ожидаемый вид по входным", () => {
  it("обычное состояние (админ, ссылка есть): заголовок, подпись, три шага, четыре кнопки по порядку, плашек нет", () => {
    expect(vhodBotView(VHOD_BOT_CASES.obychnoe)).toEqual({
      brand: "RemLab Админ",
      title: "Подключите Телеграм-бота",
      lead: "Один раз — чтобы бот знал, куда присылать коды. Номер в боте должен совпадать с тем, который вы дали нам.",
      steps: [`Откройте в Телеграме бота ${LK_BOT_LABEL}.`, "Нажмите «Start» (или «Запустить»).", "Нажмите «Поделиться номером»."],
      buttons: [
        { label: "Открыть бота в Телеграме", kind: "link", disabled: false, href: LINK },
        { label: "Готово — получить код", kind: "submit", disabled: false, href: null },
        { label: "Изменить номер", kind: "text", disabled: false, href: null },
        { label: "Войти постоянным кодом", kind: "text", disabled: false, href: null },
      ],
      alerts: [],
      counters: { steps: 3, buttons: 4, alerts: 0, links: 1 },
    });
  });

  it("имя бота в первом шаге — публичное из lib/lk/bot-name, не выдуманное", () => {
    expect(LK_BOT_LABEL).toBe("@Remlabenter_bot");
    expect(vhodBotView(VHOD_BOT_CASES.obychnoe).steps[0]).toContain("@Remlabenter_bot");
  });

  it("пусто (ссылки на бота нет): кнопки «Открыть бота» нет, остальные три на месте, счётчик ссылок 0", () => {
    const v = vhodBotView(VHOD_BOT_CASES.bezSsylki);
    expect(labels(v)).toEqual(["Готово — получить код", "Изменить номер", "Войти постоянным кодом"]);
    expect(v.counters).toEqual({ steps: 3, buttons: 3, alerts: 0, links: 0 });
    expect(v.buttons.every((b) => b.href === null)).toBe(true);
  });

  it("ошибка сервера: одна плашка «Не получилось…», кнопка «Готово» остаётся активной", () => {
    const v = vhodBotView(VHOD_BOT_CASES.oshibka);
    expect(v.alerts).toEqual(["Не получилось. Попробуйте ещё раз."]);
    expect(v.counters.alerts).toBe(1);
    expect(v.buttons.find((b) => b.kind === "submit")!.disabled).toBe(false);
  });

  it("закрытый вход: плашка со временем, кнопка «Готово» неактивна, остальные активны; ошибка и закрытие вместе — две плашки, ошибка выше", () => {
    const v = vhodBotView(VHOD_BOT_CASES.zakryt);
    expect(v.alerts).toEqual(["Слишком много попыток. Вход откроется в 14:05."]);
    expect(v.buttons.filter((b) => b.disabled).map((b) => b.label)).toEqual(["Готово — получить код"]);
    const both = vhodBotView({ ...VHOD_BOT_CASES.zakryt, error: "server" });
    expect(both.alerts).toEqual(["Не получилось. Попробуйте ещё раз.", "Слишком много попыток. Вход откроется в 14:05."]);
    expect(both.counters.alerts).toBe(2);
  });

  it("вход партнёра отличается только надписью над формой", () => {
    const a = vhodBotView({ admin: true, botLink: LINK });
    const p = vhodBotView({ admin: false, botLink: LINK });
    expect(a.brand).toBe("RemLab Админ");
    expect(p.brand).toBe("RemLab ЛК");
    expect({ ...a, brand: "" }).toEqual({ ...p, brand: "" });
  });

  it("предсказуемо: повтор даёт то же, входные не меняются, результаты независимы друг от друга", () => {
    for (const input of Object.values(VHOD_BOT_CASES) as VhodBotInput[]) {
      const frozen = Object.freeze({ ...input });
      const before = JSON.stringify(frozen);
      const one = vhodBotView(frozen);
      const two = vhodBotView(frozen);
      expect(JSON.stringify(one)).toBe(JSON.stringify(two));
      expect(JSON.stringify(frozen)).toBe(before);
      one.steps.push("лишнее");
      one.buttons.length = 0;
      expect(vhodBotView(frozen).steps).toHaveLength(3);
      expect(vhodBotView(frozen).buttons.length).toBeGreaterThanOrEqual(3);
    }
  });

  it("негодные входные — отказ с понятной причиной: чужая ссылка, время не «ЧЧ:ММ»", () => {
    expect(() => vhodBotView({ admin: true, botLink: "http://evil.example/x" })).toThrow(/ссылка на бота/);
    expect(() => vhodBotView({ admin: true, botLink: "https://t.me/" })).toThrow(/ссылка на бота/);
    expect(() => vhodBotView({ admin: true, botLink: LINK, blockedAt: "25:99" })).toThrow(/ЧЧ:ММ/);
    expect(() => vhodBotView({ admin: true, botLink: LINK, blockedAt: "9:05" })).toThrow(/ЧЧ:ММ/);
  });
});

describe("сверка с настоящим экраном (components/lk/LoginForm.tsx)", () => {
  it.each(Object.entries(BOT_TEXT))("текст «%s» стоит в файле экрана", (_k, text) => {
    expect(screenSource, `нет в LoginForm.tsx: ${text}`).toContain(text);
  });

  // Z4044 (№37): шаг «bot» теперь в общем файле `components/lk/login/BotStep.tsx`; порядок проверяем по его разметке.
  it("шаг «bot» на экране: три шага и порядок кнопок — ссылка на бота, «Готово», «Изменить номер», «Войти постоянным кодом»", () => {
    const block = botStepSource;
    expect(block.indexOf("<form")).toBeGreaterThan(0);
    expect(block.match(/BOT_STEP_TEXT\.steps\(p\.botLabel\)\.map/g)).toHaveLength(1);
    expect(block.match(/<StepNo n=\{i \+ 1\} \/>/g)).toHaveLength(1);
    expect(block).toMatch(/steps: \(botLabel: string\): readonly string\[\] => \[[^\]]*\]/);
    expect((block.match(/steps: \(botLabel: string\)[^\n]*/)![0].match(/`[^`]*`|"[^"]*"/g) ?? []).length).toBe(3);
    const pos = [block.indexOf("{BOT_STEP_TEXT.openBot}"), block.indexOf("{BOT_STEP_TEXT.submit}"), block.indexOf("{BOT_STEP_TEXT.changePhone}"), block.indexOf("{BOT_STEP_TEXT.perm}")];
    expect(pos.every((p) => p > 0)).toBe(true);
    expect([...pos].sort((x, y) => x - y)).toEqual(pos);
    expect(block.indexOf("{m.error &&")).toBeLessThan(block.indexOf("{m.blocked &&"));
  });

  // Z3907 (доделка Z3154, выжившая поломка s4): «Готово» при закрытом входе должна гаснуть ИМЕННО на экране, а не только в данных фикстуры.
  it("«Готово» гаснет при закрытом входе: кнопка-отправка на экране — одна, с isDisabled={blocked}, а «blocked» — «сейчас раньше времени открытия»", () => {
    const at = botStepSource.indexOf('<Button type="submit"');
    expect(at, "в BotStep.tsx нет кнопки-отправки").toBeGreaterThan(0);
    const def = botStepSource.slice(at, botStepSource.indexOf("</Button>", at));
    expect(def).toContain('type="submit"');
    expect(def).toContain("isDisabled={m.submitDisabled}");
    expect(def).toContain("{BOT_STEP_TEXT.submit}");
    expect(botStepSource.match(/type="submit"/g), "других кнопок-отправок в шаге нет").toHaveLength(1);
    expect(botStepSource).toContain('const blocked = v.view === "blocked";');
    expect(botStepSource).toContain("submitDisabled: blocked");
    expect(readFileSync("lib/lk/login-state.ts", "utf8")).toContain("s.blockedUntil !== null && now < s.blockedUntil");
  });

  it("шаг «bot» рисует «Готово — получить код» одной кнопкой-отправкой; данные фикстуры согласны с экраном: гаснет только при закрытом входе", () => {
    expect(BOT_TEXT.submit).toBe("Готово — получить код");
    expect(botStepSource.match(/\{BOT_STEP_TEXT\.submit\}/g)).toHaveLength(1);
    expect(loginFormSource()).toContain("<BotStep");
    const gotovo = (i: VhodBotInput) => vhodBotView(i).buttons.find((b) => b.kind === "submit")!;
    expect(gotovo(VHOD_BOT_CASES.obychnoe).disabled).toBe(false);
    expect(gotovo(VHOD_BOT_CASES.zakryt).disabled).toBe(true);
  });
});

describe("сверка с макетом (maket-vse … izvlecheno.json, vhod: bot + bot-podskazka)", () => {
  const screenTexts = (): string[] => {
    const v = vhodBotView({ admin: true, botLink: LINK });
    return [v.brand, v.title, v.lead, ...v.steps, ...labels(v)];
  };

  it("каждая строка макета есть на экране дословно или названа в расхождениях; лишних расхождений нет", () => {
    const onScreen = new Set(screenTexts());
    const listed = new Set(RASKHOZHDENIYA.map((r) => r.maket));
    for (const t of MAKET_BOT) expect(onScreen.has(t) || listed.has(t), `строка макета без пары: «${t}»`).toBe(true);
    for (const r of RASKHOZHDENIYA) {
      expect(MAKET_BOT.includes(r.maket), `расхождение про строку, которой нет в макете: «${r.maket}»`).toBe(true);
      expect(onScreen.has(r.maket), `«${r.maket}» совпадает с экраном — это не расхождение`).toBe(false);
    }
  });

  it("расхождений ровно 8: 5 переформулированных и 3 строки макета, которых на экране нет (значок «?», «Макет · данные условные»)", () => {
    expect(RASKHOZHDENIYA).toHaveLength(8);
    expect(RASKHOZHDENIYA.filter((r) => r.ekran !== null)).toHaveLength(5);
    for (const r of RASKHOZHDENIYA.filter((x) => x.ekran !== null)) expect(screenTexts().includes(r.ekran!), `нет на экране: «${r.ekran}»`).toBe(true);
    // строки «без пары на экране» в файле экрана не стоят: пометка макета и значок «?» — только в макете
    for (const r of RASKHOZHDENIYA.filter((x) => x.ekran === null && x.maket !== "Номер в боте должен совпадать с тем, который вы дали нам.")) expect(screenSource.includes(r.maket), `«${r.maket}» есть в экране`).toBe(false);
  });

  it("подсказка макета «Номер в боте должен совпадать…» на экране — последнее предложение подписи под заголовком, а не отдельный значок «?»", () => {
    const hint = "Номер в боте должен совпадать с тем, который вы дали нам.";
    expect(vhodBotView({ admin: true, botLink: LINK }).lead.endsWith(hint)).toBe(true);
    expect(screenSource).not.toContain('aria-label="Подсказка"');
  });
});
