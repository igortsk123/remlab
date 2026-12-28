import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { chitat } from "../../tools/etazhi-stranica/inject-pokaz";

// Z177 зона Ж (интерфейс тура): сообщения состояний по плану Astra § 2.5 из одного словаря, покупатель не видит устаревший кадр, нет-модели, метки маяка магазина.
const c = chitat();
const slovar = JSON.parse(c.i18n) as Record<"ru" | "en", Record<string, string>>;
const page = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const stroka = (s: string) => c.skript.split("\n").find((l) => l.startsWith(s))!;

describe("Z177 Ж: тексты состояний — как в плане Astra § 2.5", () => {
  it("оболочка: «Фотография обновляется…», «Для этого предмета пока нет 3D-модели», «Готовим фотографии» — на двух языках", () => {
    expect(slovar.ru.fotoobnovl).toBe("Фотография обновляется после ваших изменений");
    expect(slovar.ru.netmodeli).toBe("Для этого предмета пока нет 3D-модели");
    expect(`${slovar.ru.fotogotovitsya} ${(slovar.ru.fotoNizM ?? "").replace("{n}", "3").replace("{m}", "6")}`).toBe("Готовим фотографии. Готово 3 из 6.");
    expect(slovar.en.fotoobnovl).toBe("The photo is being updated after your changes");
    expect(slovar.en.netmodeli).toBe("There is no 3D model for this item yet");
    expect(c.skript).not.toMatch(/['"`]Фотография обновляется/);   // тексты — только в словаре
  });

  it("страница тура: очередь, пересчёт, «Комната обновлена», отказ, фоновая сборка — слова плана; старых слов нет", () => {
    for (const s of [
      "Комната в очереди на пересчёт", "The room is queued for an update",
      "Пожалуйста, подождите. Комната пересчитывается после корректировок", "Please wait. The room is being updated after your edits",
      "Комната обновлена", "The room is updated",
      "Не удалось обновить комнату. Сохранена предыдущая версия", "We couldn’t update the room. The previous version is kept",
      "Готовим 3D-тур. Вы можете продолжать проверку планировки", "We’re preparing your 3D tour. You can keep checking the layout",
    ]) expect(page, s).toContain(s);
    for (const s of ["Пересчитываем комнату'", "T('Готово','Done')}</b></span>${tcfDoneBtn()}", "3D готовим в фоне — план можно проверять"]) expect(page, s).not.toContain(s);
  });

  it("плашка комнаты: готово — страница подменяется сама, когда сцену не трогали 6 с; иначе тихая кнопка «Показать»", () => {
    const i = page.indexOf("function tcfTick(){");
    const tick = page.slice(i, page.indexOf("\nfunction tcfReload", i));
    expect(tick).toContain("TCF_IDLE_MS");
    expect(tick).toContain("Date.now()-TCF_ACT>TCF_IDLE_MS");
    expect(tick).toContain("!document.querySelector('.tr-ed-back')");   // редактор открыт — не трогаем
    expect(page).toContain("const TCF_IDLE_MS=6000;");
    expect(page).toContain("T('Показать','Show')");
  });
});

describe("Z177 Ж: покупатель не видит устаревший кадр, агент — видит с подписью", () => {
  const kod = [stroka("const fotoSost ="), stroka("const fotoObnovl ="), stroka("const fotoSkryt =")].join("\n");
  const sost = (K: unknown, PROD: boolean, AGENT: boolean) => new Function("K", "PROD", "AGENT", `${kod}\nreturn {fotoObnovl, fotoSkryt};`)(K, PROD, AGENT) as { fotoObnovl: (id: string) => boolean; fotoSkryt: (id: string) => boolean };
  const st = (state: string, extra = {}) => ({ foto_status: { total: 2, ready: 1, rooms: [{ room: "living", state, ...extra }] } });

  it("слова сервера: stale, queued, building или stale=true — обновляется; ready, waiting, refused и нет статуса — нет", () => {
    for (const x of [st("stale"), st("queued"), st("shooting"), st("building"), st("ready", { stale: true })]) expect(sost(x, true, false).fotoObnovl("living")).toBe(true);
    for (const x of [st("ready"), st("none"), st("failed"), st("waiting"), st("refused"), null, {}, { foto_status: { rooms: [] } }]) expect(sost(x, true, false).fotoObnovl("living")).toBe(false);
    expect(sost(st("stale"), true, false).fotoObnovl("kitchen")).toBe(false);   // другая комната
  });

  it("кадр прячется только у покупателя боевого тура (нет ключа правки)", () => {
    expect(sost(st("stale"), true, false).fotoSkryt("living")).toBe(true);
    expect(sost(st("stale"), true, true).fotoSkryt("living")).toBe(false);      // агент: кадр виден, сверху подпись
    expect(sost(st("stale"), false, false).fotoSkryt("living")).toBe(false);    // стенд показа
    expect(sost(st("ready"), true, false).fotoSkryt("living")).toBe(false);
    for (const s of ["none", "queued", "shooting", "stale", "failed", "waiting"]) expect(sost(st(s), true, false).fotoSkryt("living"), s).toBe(true);   // покупателю — только ready актуальной версии (решение директора, п. 7)
    expect(sost(st("ready", { stale: true }), true, false).fotoSkryt("living")).toBe(true);
    expect(sost(null, true, false).fotoSkryt("living")).toBe(false);            // статуса нет — как раньше
  });

  it("платной «Обновить» нет, пока комнату уже обновляет сервер; пустая вкладка «Фото» говорит «обновляется», а не «ещё нет»", () => {
    expect(c.skript).toContain("$('snimok').hidden && !fotoObnovl(r.id) && fotoMozhno(r)");
    expect(c.skript).toContain("if (fotoObnovl(x.room) && fotoBylo(x.room)) return S.tab === 'foto' ? {st: 'hod', text: t('fotoobnovl')} : null;");
    expect(c.skript).toContain("PROD && fotoObnovl(room().id) ? (fotoBylo(room().id) ? 'fotoobnovl' : 'fotogotovitsya')");
  });
});

describe("Z177 Ж: товары и маяк магазина (зона З)", () => {
  it("у «В магазин» и у названия — id товара каталога (`msid`) и домен магазина; метки комнат; без маяка у агента и владельца", () => {
    expect(c.skript).toContain("'data-item': x.msid ? String(x.msid).slice(0, 80) : null");
    expect(c.skript).toContain("'data-shop': /^https:\\/\\//.test(url || '') ? new URL(url).hostname : null");
    expect(c.skript).toContain("...metka}) : null;");
    expect(c.skript).toContain("li.setAttribute('data-usage', 'room:'");
    expect(c.skript).toContain("if (AGENT || q.get('o')) window.__USAGE_OFF = true;");
    expect(c.skript).toContain("const AGENT = !!(PROD && q.get('k'));");
  });

  it("«Ссылка покупателю»: без ключа правки; после копирования и после «Поделиться» — `usage.copied()` (если маяк подключён)", () => {
    const i = c.skript.indexOf("function ssylka()");
    const kus = c.skript.slice(i, c.skript.indexOf("\n// Человек прошёл", i));
    expect(kus).toContain("searchParams.set('quiz', '1')");
    expect(kus).not.toContain("'k'");
    expect(kus.split("window.usage.copied()").length - 1).toBe(2);
    expect(kus).toContain("typeof window.usage.copied === 'function'");
  });

  it("предмет-коробка: «Для этого предмета пока нет 3D-модели» вместо прежней подписи", () => {
    expect(c.skript).toContain("x.nota ? t('netmodeli') : ''");
  });

  it("Ж8: ссылка «Правка» несёт комнату (komnata) и не теряет ключ агента k; возврат с прежнего тура её не стирает", () => {
    const i = c.skript.indexOf("function staryj(plan, sam)");
    const kus = c.skript.slice(i, c.skript.indexOf("\n}", i));
    expect(kus).toContain("const u = new URL(location.href)");                // весь адрес, включая ?k=, остаётся
    expect(kus).toContain("u.searchParams.set(\x27komnata\x27, String(rm.id).slice(0, 80))");
    expect(kus).not.toContain("delete(\x27k\x27)");
    const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
    const j = html.indexOf("function trpV3d()");
    const v = html.slice(j, html.indexOf("\n}", j));
    expect(v).toContain("[\x27staryj\x27,\x27otkat\x27,\x27pd\x27,\x27vkladka\x27]");   // komnata и k в списке удаляемых нет
  });
});
