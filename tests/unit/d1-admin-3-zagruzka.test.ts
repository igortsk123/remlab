// Обход Админа d1 (d1-admin-3, карточка загрузки): откуда пришла загрузка — теми же словами, что в списке «Все загрузки» (ORIGIN_LABEL), а не «Канал: API».
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { ORIGIN_LABEL } from "@/lib/admin/uploads-view";

const src = readFileSync("components/lk/UploadCard.tsx", "utf8");

describe("Обход Админа: карточка загрузки, «Откуда»", () => {
  it("строка «Откуда» берёт ORIGIN_LABEL — одно слово на одно понятие со списком", () => {
    expect(src).toContain('<Row label="Откуда">{c.channel ? ORIGIN_LABEL[c.channel] : "—"}</Row>');
    expect(src).not.toContain('<Row label="Канал">');
    expect(ORIGIN_LABEL.api).toBe("API-ключ партнёра");
  });
});
