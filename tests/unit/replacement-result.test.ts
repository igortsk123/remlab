import { describe, expect, it } from "vitest";
import type { ReplacementResult as ReplacementDecision } from "@/contracts/product-replacement";
import {
  appliedReplacement,
  replacementDisagreements,
  replacementHistoryText,
  type AppliedReplacement,
} from "@/contracts/replacement-result";

// Z4205 · плана Астры №1056: результат замены, который №5 передаёт кабинету. Замена бесплатна (TG 2000); поставить можно только то, что встало;
// «подходящей нет» — ответ, а не ошибка; молчание сайта не повод снимать товар; запись обязана совпадать с решением подбора (№1052).

const T = "2027-01-01T15:00:00Z";
const done = (over: Partial<AppliedReplacement> = {}): AppliedReplacement => ({
  request_id: "req-00000001",
  room_id: "room-1",
  previous: { product_id: "P-100", model_version: "v3", availability: "out_of_stock" },
  outcome: "chosen",
  replacement: { product_id: "P-200", model_version: "v1" },
  choice_reasons: ["style_match", "size_fit"],
  exclusion_reasons: [],
  placement: "fits",
  decided_at: T,
  billing: { units: 0 },
  ...over,
});
const none = (over: Partial<AppliedReplacement> = {}): AppliedReplacement =>
  done({ outcome: "none_suitable", replacement: null, choice_reasons: [], exclusion_reasons: ["size_mismatch", "not_ready"], placement: "not_checked", ...over });
const ok = (v: unknown) => appliedReplacement.safeParse(v).success;

const decision = (over: Partial<ReplacementDecision> = {}): ReplacementDecision => ({
  request_id: "req-00000001",
  criteria: {
    original_product_id: "P-100",
    region: "RU-MOW",
    room_id: "room-1",
    role: "sofa",
    footprint_mm: { width: 2100, depth: 950, height: 850 },
    style: "loft",
    require: { accepted: true, ready: true, available: true },
  },
  outcome: "chosen",
  chosen_product_id: "P-200",
  candidates: [
    { product_id: "P-100", model_version: "v3", availability: "out_of_stock", decision: "excluded", reasons: ["same_product"] },
    { product_id: "P-200", model_version: "v1", availability: "in_stock", decision: "chosen", reasons: [] },
  ],
  catalog_version: "cat-2027-01-01",
  decided_at: T,
  billing: { units: 0 },
  ...over,
});
const noneDecision = (): ReplacementDecision =>
  decision({
    outcome: "none_suitable",
    chosen_product_id: null,
    candidates: [
      { product_id: "P-300", model_version: null, availability: "in_stock", decision: "excluded", reasons: ["size_mismatch"] },
      { product_id: "P-301", model_version: null, availability: "in_stock", decision: "excluded", reasons: ["not_ready"] },
    ],
  });

describe("запись о замене: нормальные случаи", () => {
  it("замена выполнена: прежний и новый товар, версии моделей, комната, причина выбора, размещение «встал»", () => {
    expect(ok(done())).toBe(true);
  });
  it("подходящей замены нет — ответ, а не ошибка: нового товара нет, причины исключения видны", () => {
    expect(ok(none())).toBe(true);
  });
  it("подходящей нет и кандидатов не было вовсе: причин исключения нет, это допустимо", () => {
    expect(ok(none({ exclusion_reasons: [] }))).toBe(true);
  });
  it("размещение при «подходящей нет» — любое, кроме «встал»: не встал, либо не проверяли", () => {
    for (const p of ["not_checked", "overlap", "blocks_passage", "out_of_room"] as const) expect(ok(none({ placement: p }))).toBe(true);
  });
  it("прежний товар снят по «страницы больше нет» — тоже подтверждённое отсутствие", () => {
    expect(ok(done({ previous: { product_id: "P-100", model_version: "v3", availability: "page_gone" } }))).toBe(true);
  });
});

describe("замена бесплатна (TG 2000)", () => {
  it("расход единиц пакета — только 0; иначе запись не принимается", () => {
    expect(ok(done({ billing: { units: 1 } as never }))).toBe(false);
    expect(ok(done({ billing: { units: -1 } as never }))).toBe(false);
    expect(ok(none({ billing: { units: 1 } as never }))).toBe(false);
  });
  it("без поля расхода запись не принимается: «молчит» не значит «бесплатно»", () => {
    const { billing: _b, ...rest } = done();
    void _b;
    expect(ok(rest)).toBe(false);
  });
});

describe("замена найдена: что обязательно", () => {
  it("нового товара нет при итоге «замена выполнена» — отказ", () => {
    expect(ok(done({ replacement: null }))).toBe(false);
  });
  it("замена не может быть самим снятым товаром", () => {
    expect(ok(done({ replacement: { product_id: "P-100", model_version: "v9" } }))).toBe(false);
  });
  it("выбор без причины — отказ: владелец не поймёт, почему этот товар", () => {
    expect(ok(done({ choice_reasons: [] }))).toBe(false);
  });
  it("при найденной замене причин исключения в записи нет", () => {
    expect(ok(done({ exclusion_reasons: ["size_mismatch"] }))).toBe(false);
  });
  it("товар ставится только после проверки: любой итог размещения, кроме «встал», — отказ", () => {
    for (const p of ["overlap", "blocks_passage", "out_of_room", "not_checked"] as const) expect(ok(done({ placement: p }))).toBe(false);
  });
  it("у нового товара версия модели обязательна и не пустая; у прежнего тоже", () => {
    expect(ok(done({ replacement: { product_id: "P-200", model_version: "" } }))).toBe(false);
    expect(ok(done({ replacement: { product_id: "P-200", model_version: null } as never }))).toBe(false);
    expect(ok(done({ previous: { product_id: "P-100", model_version: "", availability: "out_of_stock" } }))).toBe(false);
  });
});

describe("подходящей замены нет: что запрещено", () => {
  it("новый товар при ответе «нет подходящей» — отказ", () => {
    expect(ok(none({ replacement: { product_id: "P-200", model_version: "v1" } }))).toBe(false);
  });
  it("причины выбора при ответе «нет подходящей» — отказ", () => {
    expect(ok(none({ choice_reasons: ["only_candidate"] }))).toBe(false);
  });
  it("размещение «встал» при ответе «нет подходящей» — противоречие, отказ", () => {
    expect(ok(none({ placement: "fits" }))).toBe(false);
  });
});

describe("прежний товар снимают только по подтверждённому отсутствию", () => {
  it("«в наличии», «сайт молчит», «не проверяли» как причина снятия — отказ", () => {
    for (const a of ["in_stock", "site_silent", "unchecked"]) expect(ok(done({ previous: { product_id: "P-100", model_version: "v3", availability: a as never } }))).toBe(false);
  });
});

describe("строгая форма", () => {
  it("лишнее поле (свой «балл» кабинета) не пропускается: кабинет оценку не считает", () => {
    expect(ok({ ...done(), score: 0.93 })).toBe(false);
    expect(ok(done({ replacement: { product_id: "P-200", model_version: "v1", score: 1 } as never }))).toBe(false);
  });
  it("повторы в причинах — отказ; неизвестная причина — отказ", () => {
    expect(ok(done({ choice_reasons: ["style_match", "style_match"] }))).toBe(false);
    expect(ok(none({ exclusion_reasons: ["size_mismatch", "size_mismatch"] }))).toBe(false);
    expect(ok(done({ choice_reasons: ["потому что"] as never }))).toBe(false);
  });
  it("номер запроса и время — по формату", () => {
    expect(ok(done({ request_id: "короткий" }))).toBe(false);
    expect(ok(done({ decided_at: "вчера" }))).toBe(false);
    expect(ok(done({ room_id: "комната 1" }))).toBe(false);
  });
});

describe("сверка записи с решением подбора (№1052)", () => {
  it("всё совпало — расхождений нет (и для найденной замены, и для «подходящей нет»)", () => {
    expect(replacementDisagreements(done(), decision())).toEqual([]);
    expect(replacementDisagreements(none(), noneDecision())).toEqual([]);
  });
  it("номер запроса, комната, прежний товар — каждое расхождение названо", () => {
    expect(replacementDisagreements(done({ request_id: "req-99999999" }), decision())).toEqual(["номер запроса другой"]);
    expect(replacementDisagreements(done({ room_id: "room-2" }), decision())).toEqual(["комната другая"]);
    expect(replacementDisagreements(done({ previous: { product_id: "P-101", model_version: "v3", availability: "out_of_stock" } }), decision())).toEqual(["прежний товар другой"]);
  });
  it("поставили не тот товар, что выбран; или не ту версию его модели", () => {
    expect(replacementDisagreements(done({ replacement: { product_id: "P-999", model_version: "v1" } }), decision())).toEqual(["новый товар не тот, что выбран"]);
    expect(replacementDisagreements(done({ replacement: { product_id: "P-200", model_version: "v2" } }), decision())).toEqual(["версия модели нового товара не та, что выбрана"]);
  });
  it("записали «подходящей нет», а решение — «замена выбрана» (и наоборот)", () => {
    const d1 = replacementDisagreements(none(), decision());
    expect(d1).toContain("итог другой");
    expect(d1).toContain("новый товар не тот, что выбран");
    const d2 = replacementDisagreements(done(), noneDecision());
    expect(d2).toContain("итог другой");
    expect(d2).toContain("новый товар не тот, что выбран");
  });
  it("«подходящей нет»: причины исключения должны совпасть с решением — лишняя и недостающая причина видны", () => {
    expect(replacementDisagreements(none({ exclusion_reasons: ["size_mismatch"] }), noneDecision())).toEqual(["причины исключения не совпадают с решением"]);
    expect(replacementDisagreements(none({ exclusion_reasons: ["size_mismatch", "not_ready", "not_accepted"] }), noneDecision())).toEqual(["причины исключения не совпадают с решением"]);
    expect(replacementDisagreements(none({ exclusion_reasons: ["not_ready", "size_mismatch"] }), noneDecision())).toEqual([]); // порядок не важен
  });
});

describe("строка для истории тура", () => {
  const name = (id: string) => ({ "P-100": "Диван Альфа", "P-200": "Диван Бета" })[id] ?? id;
  it("замена выполнена: кто на кого, причина, почему выбран, без списаний", () => {
    expect(replacementHistoryText(done(), name)).toBe(
      "«Диван Альфа» заменён на «Диван Бета». Причина — прежнего товара нет в наличии. Выбран: подходит по стилю комнаты, близок по размерам, расстановка сохранилась. Дополнительных списаний нет.",
    );
  });
  it("страницы прежнего товара нет — причина сказана иначе", () => {
    const t = replacementHistoryText(done({ previous: { product_id: "P-100", model_version: "v3", availability: "page_gone" } }), name);
    expect(t).toContain("страницы прежнего товара в магазине больше нет");
    expect(t).not.toContain("нет в наличии");
  });
  it("подходящей замены нет: говорит, что тур остался прежним, и что товар не подставлен", () => {
    const t = replacementHistoryText(none(), name);
    expect(t).toBe("Для «Диван Альфа» подходящей замены пока нет (прежнего товара нет в наличии). Тур остаётся с прежней расстановкой. Дополнительных списаний нет.");
    expect(t).not.toContain("заменён");
  });
});
