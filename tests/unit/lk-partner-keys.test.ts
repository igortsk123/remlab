import { describe, expect, it } from "vitest";
import { KEY_LABEL_MAX, URL_MAX, cleanKeyLabel, cleanWebhookUrl } from "@/lib/lk/keys-view";

// «Секрет подписи» кабинета партнёра — чистые правила ввода (без базы): название ключа и адрес для сообщений.

describe("название ключа сайта", () => {
  it("пусто или не задано — «Ключ сайта»; пробелы схлопываются", () => {
    expect(cleanKeyLabel(undefined)).toBe("Ключ сайта");
    expect(cleanKeyLabel(null)).toBe("Ключ сайта");
    expect(cleanKeyLabel("   ")).toBe("Ключ сайта");
    expect(cleanKeyLabel("  Сайт   боевой ")).toBe("Сайт боевой");
  });
  it("слишком длинное, с переносом, знаками < > и не текст — отказ", () => {
    expect(cleanKeyLabel("а".repeat(KEY_LABEL_MAX))).toHaveLength(KEY_LABEL_MAX);
    expect(cleanKeyLabel("а".repeat(KEY_LABEL_MAX + 1))).toBeUndefined();
    expect(cleanKeyLabel("a\u0000b")).toBeUndefined();
    expect(cleanKeyLabel("<b>x</b>")).toBeUndefined();
    expect(cleanKeyLabel(5)).toBeUndefined();
  });
});

describe("адрес для сообщений", () => {
  it("https — как есть без пробелов по краям; пусто — «убрать адрес» (null)", () => {
    expect(cleanWebhookUrl(" https://example.com/remlab/webhook ")).toBe("https://example.com/remlab/webhook");
    expect(cleanWebhookUrl("")).toBeNull();
    expect(cleanWebhookUrl("   ")).toBeNull();
  });
  it("не https, с пробелом внутри, слишком длинный, не текст — отказ", () => {
    expect(cleanWebhookUrl("http://example.com/x")).toBeUndefined();
    expect(cleanWebhookUrl("example.com")).toBeUndefined();
    expect(cleanWebhookUrl("https://exa mple.com")).toBeUndefined();
    expect(cleanWebhookUrl("https://e.com/" + "a".repeat(URL_MAX))).toBeUndefined();
    expect(cleanWebhookUrl(undefined)).toBeUndefined();
  });
});
