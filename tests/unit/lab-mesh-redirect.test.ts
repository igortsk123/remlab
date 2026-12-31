import { describe, expect, it } from "vitest";
import MeshAuditPage from "@/app/lab/mesh-audit/page";

// Z3035 (план Астры №122, О9): старая ссылка /lab/mesh-audit?page=N — закладки владельца и приёмщиков. Номер страницы при переходе сохранён:
// страница не держит данных, а переводит на «Все товары» единой проверки /lab/mesh-check. Здесь — сама страница с настоящим redirect из Next
// (он бросает ошибку с digest «NEXT_REDIRECT;<способ>;<адрес>;<код>;»), а не просмотр текста файла: сломать перевод нельзя незаметно.

async function kuda(page: string | undefined): Promise<string> {
  try {
    await MeshAuditPage({ searchParams: Promise.resolve(page === undefined ? {} : { page }) });
  } catch (e) {
    const digest = (e as { digest?: string }).digest ?? "";
    const m = /^NEXT_REDIRECT;(?:push|replace);(.*);\d{3};/.exec(digest);
    if (m?.[1] !== undefined) return m[1];
    throw e;
  }
  throw new Error("страница не перенаправила");
}

describe("старая ссылка /lab/mesh-audit?page=N (Z3035, №122)", () => {
  it("номер страницы сохраняется: page=N → /lab/mesh-check?s=all&p=N", async () => {
    for (const n of ["2", "7", "42", "1234", "99999", "100000"]) expect(await kuda(n), n).toBe(`/lab/mesh-check?s=all&p=${n}`);
  });
  it("первая страница — без p; без page, пусто, ноль, минус, не число, слишком длинное и чужой адрес — тоже первая, наружу не уводит", async () => {
    expect(await kuda("1")).toBe("/lab/mesh-check?s=all");
    expect(await kuda(undefined)).toBe("/lab/mesh-check?s=all");
    for (const bad of ["", "0", "-3", "abc", "7;x", "1e3", "07", "1000000", "//evil.example", "https://evil.example", "7&s=other"]) {
      const to = await kuda(bad);
      expect(to, bad).toBe("/lab/mesh-check?s=all");
      expect(to.startsWith("/lab/mesh-check?"), bad).toBe(true);
    }
  });
  it("всегда раздел «Все товары» (s=all) и своя страница проверки, чужие параметры не просачиваются", async () => {
    const to = await kuda("5");
    const u = new URL(to, "http://app");
    expect(u.pathname).toBe("/lab/mesh-check");
    expect([...u.searchParams.keys()].sort()).toEqual(["p", "s"]);
    expect(u.searchParams.get("s")).toBe("all");
    expect(u.searchParams.get("p")).toBe("5");
  });
});
