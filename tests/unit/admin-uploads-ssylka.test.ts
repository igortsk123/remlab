// Z144 (владелец TG 6004): «Все загрузки» — админ видит всё, «Ссылка» копирует ссылку агента по клику, клик по строке — подробности, у карточки понятный статус.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { copyAgentLink } from "@/components/lk/agent-link";
import { BUYER_NOT_ACTIVE, DEFAULT_QUERY } from "@/lib/admin/uploads-view";

const read = (p: string) => readFileSync(join(process.cwd(), p), "utf8");
const SECRET_URL = "https://stend.example/try/AbCdEf123456?k=SECRETKEY";

function fakeFetch(status: number, body: unknown, calls: { url: string; method?: string }[] = []): typeof fetch {
  return (async (url: string, init?: RequestInit) => {
    calls.push({ url: String(url), method: init?.method });
    return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  }) as unknown as typeof fetch;
}

describe("копирование ссылки агента по клику", () => {
  it("запрос — POST за ссылкой этого задания; ссылка уходит в буфер, наружу не возвращается", async () => {
    const calls: { url: string; method?: string }[] = [];
    const written: string[] = [];
    const res = await copyAgentLink("AbCdEf123456xyz", { fetchFn: fakeFetch(200, { agentUrl: SECRET_URL }, calls), clipboard: { writeText: async (t) => void written.push(t) } });
    expect(res).toEqual({ ok: true });
    expect(calls).toEqual([{ url: "/api/admin/uploads/AbCdEf123456xyz/link", method: "POST" }]);
    expect(written).toEqual([SECRET_URL]);
    expect(JSON.stringify(res)).not.toContain("SECRETKEY");
  });

  it("Safari: в буфер кладётся обещание ссылки (запись разрешена только в самом клике)", async () => {
    let item: Promise<Blob> | null = null;
    const res = await copyAgentLink("AbCdEf123456xyz", {
      fetchFn: fakeFetch(200, { agentUrl: SECRET_URL }),
      clipboard: { writeText: async () => {}, write: async (items) => void (await (items as unknown as Promise<Blob>[])[0]) },
      makeItem: ((p: Promise<Blob>) => { item = p; return p; }) as never,
    });
    expect(res).toEqual({ ok: true });
    expect(await (await item!).text()).toBe(SECRET_URL);
  });

  it("отказы — человеческими словами, в буфер ничего не пишется", async () => {
    const cases: [number, RegExp][] = [[409, /не сохранялся/], [410, /Срок тура вышел/], [503, /защита ссылок/], [404, /не найдено|закончился/], [500, /Не удалось получить/]];
    for (const [st, re] of cases) {
      const written: string[] = [];
      const res = await copyAgentLink("AbCdEf123456xyz", { fetchFn: fakeFetch(st, { error: "x" }), clipboard: { writeText: async (t) => void written.push(t) } });
      expect(res.ok).toBe(false);
      if (!res.ok) expect(res.message).toMatch(re);
      expect(written).toEqual([]);
    }
  });

  it("нет буфера обмена — ссылку всё равно запрашиваем ОДНИМ запросом по клику и отдаём в окно «Скопируйте вручную» (Z177-n47 ч.6; было: отказ без запроса)", async () => {
    const calls: { url: string }[] = [];
    const res = await copyAgentLink("AbCdEf123456xyz", { fetchFn: fakeFetch(200, { agentUrl: SECRET_URL }, calls), clipboard: undefined as never });
    // без подмены navigator в node буфера нет
    expect(res.ok).toBe(false);
    expect(calls.length).toBe(1);
    expect(res).toMatchObject({ manual: expect.stringContaining("?k=") });
  });
});

describe("страница «Все загрузки»", () => {
  const view = read("components/lk/UploadsView.tsx");

  it("кнопка «Открыть» заменена на «Скопировать ссылку агента» в каждой строке; клик по строке ведёт в подробности", () => {
    expect(view).not.toMatch(/>\s*Открыть\s*</);
    // ПК-таблица — значок (подпись «от 1600» обрезала кнопку: карточка ≤ 1080 на любом экране, Z177-n47 ч.5), подпись — в aria-label; карточка телефона — с подписью
    expect(view).not.toContain("min-[1600px]");
    expect(view).toContain("aria-label={copiedId === u.id ? `Ссылка агента ${u.short} скопирована` : `Скопировать ссылку агента ${u.short}`}");
    expect(view).toContain('{copiedId === u.id ? "Скопировано ✓" : "Скопировать ссылку агента"}');
    expect((view.match(/>\s*Скопировать ссылку агента\s*</g) ?? []).length).toBe(0); // серой кнопки без причины нет (Z177-n81): без ключа кнопки просто нет
    expect(view).toMatch(/className="mt-2 flex flex-col gap-2"/); // на телефоне кнопки одна под другой, не за краем карточки
    // Z177-n54 п.6: переход — общим `Table.Row href` и `RowCard href` (было onAction + router.push в странице)
    expect(view).toContain("<Table.Row id={u.id} href={hrefFor ? hrefFor(u) : undefined}>");
    expect(view).toContain("<RowCard key={u.id} label={`Загрузка ${u.short}`} href={hrefFor ? hrefFor(u) : undefined}>");
  });

  it("ключ агента в списке не светится: ни в данных строки, ни в разметке, ни в запросе списка", () => {
    const server = read("lib/admin/uploads.ts");
    // edit_key_hash — только признак «есть ключ» для активации; edit_key_enc — только да/нет «ключ сохранён» (Z177-n47 ч.6), сам ключ не читается
    expect(server).toContain("(j.edit_key_enc is not null) as link_key");
    expect(server.replace("(j.edit_key_enc is not null) as link_key", "")).not.toMatch(/edit_key(?!_hash)|agent_url|agentUrl|\?k=/);
    expect(view).not.toMatch(/agentUrl|\?k=/);
  });

  it("ссылка покупателя — только в деталях, в списке её нет", () => {
    expect(view).not.toMatch(/buyerUrl|\/try\//);
  });

  it("админ видит ВСЁ: по умолчанию всё время и все партнёры; в запросе нет скрытия тестовых", () => {
    expect(DEFAULT_QUERY).toMatchObject({ period: "all", partner: "all", status: "all", act: "all" });
    const server = read("lib/admin/uploads.ts");
    expect(server).not.toMatch(/mode\s*(=|<>|!=)\s*'?live|mode\s*(=|<>|!=)\s*'?test|not\s+p\.mode/i);
  });

  it("у тестового партнёра в строке метка «тест» (и на телефоне)", () => {
    expect(view).toMatch(/u\.isTest && <Badge[\s\S]{0,120}>тест</);
    expect(view).toContain('" · тест"');
  });
});

describe("карточка загрузки", () => {
  it("статус «не активирована» — простыми словами с названием кнопки агента", () => {
    expect(BUYER_NOT_ACTIVE).toBe("Ссылка покупателя не активирована — агент ещё не нажал «Подтвердить планировку».");
    const card = read("components/lk/UploadCard.tsx");
    expect(card).toMatch(/c\.buyerUrl && c\.activation === "no"[\s\S]{0,120}BUYER_NOT_ACTIVE/);
  });
});
