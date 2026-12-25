import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { chitat } from "../../tools/etazhi-stranica/inject-pokaz";
import SLOY from "../../tools/etazhi-stranica/pokaz-sloy.json";
import { obolochkaTura, vidTura, vnutriOboloch } from "../../lib/trial/tour-novyj";

const q = (s: string) => new URLSearchParams(s);

describe("тур /try в новом дизайне", () => {
  it("агент с ключом ДО «Подтвердить планировку» — на страницу мастера (владелец TG 6039/6041, позже TG 5949/5951); после подтверждения и покупатель — оболочка", () => {
    const vid = readFileSync("tools/etazhi-stranica/pokaz-vid.js", "utf8");
    const posts = vid.split("\n").filter((s) => s.includes("type: 'staryj'") && !s.trimStart().startsWith("//"));
    expect(posts).toHaveLength(2);                                                         // клик «Перейти к планировке / Подтвердить» и вход агента до подтверждения
    const auto = posts.find((s) => s.includes("trAwaitCheck()"))!;
    expect(auto).toContain("q.get('k')");                                                 // покупатель (без ключа) — оболочка, не мастер
    expect(auto).toContain("!ushli");                                                     // раз за открытие: без петли
    expect(auto).toContain("plan: true");                                                 // сразу к плану
    expect(SLOY.vid).toContain("trAwaitCheck()) { ushli = true;");                        // и в собранном слое тура (Z124: только неподтверждённого)
  });
  it("собранный слой совпадает с исходниками (пересобрать: inject-pokaz --sloy)", () => {
    expect(SLOY).toEqual(chitat());
  });

  it("человеку — оболочка, рамке — страница тура, ?staryj=1 — прежний тур", () => {
    expect(vidTura(q("lang=ru&k=x"), "document", "ru").rezhim).toBe("obolochka");
    expect(vidTura(q(""), null, "en").rezhim).toBe("obolochka");
    expect(vidTura(q("embed=1&vid=plan"), "iframe", "ru").rezhim).toBe("vnutri");
    expect(vidTura(q("lang=ru"), "iframe", "ru").rezhim).toBe("vnutri");   // страница переписала адрес и перезагрузилась
    expect(vidTura(q("staryj=1"), "document", "ru").rezhim).toBe("staryj");
    expect(vidTura(q("staryj=1&embed=1"), "iframe", "ru").rezhim).toBe("staryj");
  });

  it("откат без сборки: файл tur-staryj в папке данных — прежний тур всем", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "tur-"));
    expect(vidTura(q("lang=ru"), "document", "ru", dir).rezhim).toBe("obolochka");
    writeFileSync(path.join(dir, "tur-staryj"), "");
    expect(vidTura(q("lang=ru"), "document", "ru", dir).rezhim).toBe("staryj");
    expect(vidTura(q("embed=1"), "iframe", "ru", dir).rezhim).toBe("staryj");
  });

  it("оболочка боевая: знает язык, данных показа не требует, чужих имён и адресов в себе не несёт", () => {
    const html = obolochkaTura("en");
    expect(html).toContain('window.POKAZ_PROD={"lang":"en"}');
    expect(html).not.toMatch(/Марина|Соколова|Emma Carter|Ольховский|Alder Lane/);
  });

  it("внутри: адрес запоминается до кода страницы, переходник — перед последним </body>, </script> из адреса не выходит", () => {
    const out = vnutriOboloch('<html><head><script>x="</body>"</script></head><body>тур</body></html>', "a=</script><b>");
    expect(out.indexOf("window.__POKAZ=")).toBeLessThan(out.indexOf('x="</body>"'));
    expect(out).not.toContain("a=</script>");
    expect(out.lastIndexOf("pokaz-vid")).toBeGreaterThan(out.indexOf("тур"));
    expect(out.trimEnd().endsWith("</body></html>")).toBe(true);
  });

  it("переходник и оболочка разбираются как код", () => {
    expect(() => new Function(SLOY.skript)).not.toThrow();
    expect(() => new Function(SLOY.vid)).not.toThrow();
  });

  it("собранный слой входит в образ сайта", () => {
    expect(readFileSync(".dockerignore", "utf8")).toContain("!tools/etazhi-stranica/pokaz-sloy.json");
  });
});
