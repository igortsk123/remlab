import { describe, expect, it } from "vitest";
import { KEYS_HREF, primeryVhod, type PrimeryKeys } from "@/lib/lk/primery-vhod";
import type { Perm } from "@/lib/access/roles";

// Z4240 (план Астры №629, тип Б, M7 «Инструкция для программиста», состояние d-spisok): плашка ключа над «Примерами кода» строится по настоящему списку ключей
// и по правам человека. Эталоны записаны руками (не вычисляются кодом). Права — как у ролей (`lib/access/roles.ts`): администратор — все, бухгалтер и агент с API
// видят документацию, но ключей компании не видят, остановленная компания — только чтение (права на ключи нет).
const ADMIN: readonly Perm[] = ["company.manage", "staff.manage", "keys.company", "finance.view", "finance.invoice", "balance.can_generate", "plans.create.try", "plans.create.lk", "plans.create.api", "plans.view.all", "plans.view.own", "plans.edit", "plans.extend", "plans.revoke", "docs.view"];
const ADMIN_STOPPED: readonly Perm[] = ["finance.view", "plans.view.all", "plans.view.own", "docs.view"];
const ACCOUNTANT: readonly Perm[] = ["finance.view", "finance.invoice", "balance.can_generate", "plans.view.all", "docs.view"];
const AGENT_API: readonly Perm[] = ["balance.can_generate", "plans.view.own", "plans.edit", "plans.create.api", "docs.view"];

const key = (over: Partial<PrimeryKeys["keys"][number]> = {}) => ({ active: true, service: false, ...over });
const ONE_KEY: PrimeryKeys = { keys: [key()] };
const NO_KEYS: PrimeryKeys = { keys: [] };

describe("Z4240 primeryVhod: плашка ключа по правам и настоящему списку", () => {
  it("администратор, есть действующий ключ сайта: «ВАШ_КЛЮЧ → ваш ключ» и ссылка «Ключи →», создавать не нужно", () => {
    expect(primeryVhod(ADMIN, ONE_KEY)).toEqual({ serverNone: false, canCreate: false, keysHref: "/lk/klyuchi" });
  });

  it("администратор, ключей нет вовсе: «Ключа нет» и кнопка «Создать ключ», ссылка на «Ключи» тоже есть", () => {
    expect(primeryVhod(ADMIN, NO_KEYS)).toEqual({ serverNone: true, canCreate: true, keysHref: "/lk/klyuchi" });
  });

  it("отозванные ключи не считаются: остались только отозванные — «Ключа нет»", () => {
    expect(primeryVhod(ADMIN, { keys: [key({ active: false }), key({ active: false })] })).toEqual({ serverNone: true, canCreate: true, keysHref: "/lk/klyuchi" });
  });

  it("служебный ключ «Проверки подключения» ключом сайта не считается: один он — «Ключа нет»; рядом с настоящим — «ключ есть»", () => {
    expect(primeryVhod(ADMIN, { keys: [key({ service: true })] })).toEqual({ serverNone: true, canCreate: true, keysHref: "/lk/klyuchi" });
    expect(primeryVhod(ADMIN, { keys: [key({ service: true }), key()] })).toEqual({ serverNone: false, canCreate: false, keysHref: "/lk/klyuchi" });
    expect(primeryVhod(ADMIN, { keys: [key({ service: true }), key({ active: false })] })).toEqual({ serverNone: true, canCreate: true, keysHref: "/lk/klyuchi" });
  });

  it("достаточно одного действующего ключа среди многих отозванных", () => {
    expect(primeryVhod(ADMIN, { keys: [key({ active: false }), key({ active: false }), key()] }).serverNone).toBe(false);
  });

  it("список не получен (партнёр не найден): ничего не выдумываем — не «ключа нет» и не «создать», но ссылка на ключи у администратора остаётся", () => {
    expect(primeryVhod(ADMIN, null)).toEqual({ serverNone: false, canCreate: false, keysHref: "/lk/klyuchi" });
  });

  it("бухгалтер и агент с API без права на ключи: никаких кнопок и ссылки, даже если список пришёл пустым", () => {
    for (const perms of [ACCOUNTANT, AGENT_API]) {
      expect(primeryVhod(perms, null)).toEqual({ serverNone: false, canCreate: false, keysHref: null });
      expect(primeryVhod(perms, NO_KEYS)).toEqual({ serverNone: false, canCreate: false, keysHref: null });
      expect(primeryVhod(perms, ONE_KEY)).toEqual({ serverNone: false, canCreate: false, keysHref: null });
    }
  });

  it("остановленная компания (права — только чтение): ключей не видно и создать нельзя, как у бухгалтера", () => {
    expect(primeryVhod(ADMIN_STOPPED, NO_KEYS)).toEqual({ serverNone: false, canCreate: false, keysHref: null });
  });

  it("без единого права — ничего нет", () => {
    expect(primeryVhod([], NO_KEYS)).toEqual({ serverNone: false, canCreate: false, keysHref: null });
  });

  it("одно право «keys.company» достаточно: остальные права на вид плашки не влияют", () => {
    expect(primeryVhod(["keys.company"], NO_KEYS)).toEqual({ serverNone: true, canCreate: true, keysHref: "/lk/klyuchi" });
    expect(primeryVhod(["keys.company"], ONE_KEY)).toEqual({ serverNone: false, canCreate: false, keysHref: "/lk/klyuchi" });
  });

  it("адрес «Ключей» записан как есть, а не только равен самому себе", () => {
    expect(KEYS_HREF).toBe("/lk/klyuchi");
  });

  it("функция не меняет входное: список и права остаются прежними", () => {
    const ks: PrimeryKeys = { keys: [key({ active: false })] };
    const snap = JSON.stringify(ks);
    const perms: Perm[] = ["keys.company"];
    primeryVhod(perms, ks);
    expect(JSON.stringify(ks)).toBe(snap);
    expect(perms).toEqual(["keys.company"]);
  });
});
