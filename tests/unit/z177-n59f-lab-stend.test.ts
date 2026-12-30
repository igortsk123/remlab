// Z177-n59ф (владелец TG 999/1000, 30.12): на ТЕСТОВОМ сайте /lab/* открыты вошедшему администратору без «ключа проверяющего».
// Выключатель — `LAB_OPEN_FOR_ADMIN=1` (`lib/lab/otkryt-adminu.ts`); не задан (прод) — всё как было. Секретов в тесте нет: кука проверяющего не ставится вовсе.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const jar = vi.hoisted(() => ({ reviewer: undefined as string | undefined }));
const admin = vi.hoisted(() => ({ on: false }));

vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (n: string) => (n === "mesh_review" && jar.reviewer ? { value: jar.reviewer } : undefined) }),
  headers: async () => new Headers(),
}));
vi.mock("@/lib/admin/auth", () => ({ isAdminSession: async () => admin.on }));

import { reviewerOk } from "@/lib/mesh-review/auth";
import { LAB_OPEN_FOR_ADMIN_ENV, labOpenForAdmin } from "@/lib/lab/otkryt-adminu";
import { KATALOG_EXTERNAL, adminSectionsFor, katalogExternalFor } from "@/components/lk/menu";

describe("переключатель LAB_OPEN_FOR_ADMIN", () => {
  it("только «1» включает; пусто, 0, true — выключено", () => {
    expect(LAB_OPEN_FOR_ADMIN_ENV).toBe("LAB_OPEN_FOR_ADMIN");
    expect(labOpenForAdmin({})).toBe(false);
    expect(labOpenForAdmin({ LAB_OPEN_FOR_ADMIN: "" })).toBe(false);
    expect(labOpenForAdmin({ LAB_OPEN_FOR_ADMIN: "0" })).toBe(false);
    expect(labOpenForAdmin({ LAB_OPEN_FOR_ADMIN: "true" })).toBe(false);
    expect(labOpenForAdmin({ LAB_OPEN_FOR_ADMIN: "1" })).toBe(true);
  });
});

describe("доступ /lab/* (reviewerOk)", () => {
  beforeEach(() => {
    jar.reviewer = undefined;
    admin.on = false;
  });
  afterEach(() => vi.unstubAllEnvs());

  it("флаг выключен: администратор без куки проверяющего — закрыто (как было)", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "");
    admin.on = true;
    expect(await reviewerOk()).toBe(false);
  });
  it("флаг включён, администратор вошёл: открыто без куки проверяющего", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    admin.on = true;
    expect(await reviewerOk()).toBe(true);
  });
  it("флаг включён, входа нет: закрыто", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    admin.on = false;
    expect(await reviewerOk()).toBe(false);
  });
  it("флаг включён, входа нет, чужая кука проверяющего: закрыто", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    jar.reviewer = "x".repeat(64);
    expect(await reviewerOk()).toBe(false);
  });
});

describe("меню: подсказка про ключ проверяющего", () => {
  const items = (labOpen?: boolean) => adminSectionsFor({ labOpen }).find((s) => s.title === "Каталог")!.items.filter((i) => i.href.startsWith("/lab/"));
  it("по умолчанию (прод) — подсказка у обеих (Приёмка мешей слита в Проверку, Z177-q32)", () => {
    expect(items()).toHaveLength(2);
    for (const i of items()) expect(i.hint).toBe("откроется с вашим ключом проверяющего");
    expect(katalogExternalFor()).toBe(KATALOG_EXTERNAL);
  });
  // Z177-q24 (владелец TG 1169/1170): с флагом страницы открываются ВНУТРИ рамки «Админ» — та же вкладка, пункт подсвечен (было: новая вкладка)
  it("с флагом — подсказки нет, адреса и порядок те же, открываются внутри Админа", () => {
    expect(items(true).map((i) => i.href)).toEqual(KATALOG_EXTERNAL.map((i) => i.href));
    for (const i of items(true)) {
      expect(i.hint).toBeUndefined();
      expect(i.external).toBeUndefined();
      expect(i.lab).toBe(true);
    }
  });
  it("KATALOG_EXTERNAL не изменён флагом", () => {
    katalogExternalFor(true);
    for (const i of KATALOG_EXTERNAL) {
      expect(i.hint).toBe("откроется с вашим ключом проверяющего");
      expect(i.external).toBe(true);
      expect(i.lab).toBeUndefined();
    }
  });
});
