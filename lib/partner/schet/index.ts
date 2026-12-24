// Счёт на оплату PDF для кабинета партнёра (Z120, владелец TG 5225): `schet(dannye)` → Buffer с PDF.
// Формат — образец счёта РФ как в 1С (см. `razmetka.ts`), шрифт с кириллицей встроен (`shrift.ts`, урезанный Liberation Sans).
// Данные проверяет `SchetSchema` (ИНН, БИК, счета — по числу цифр; цена — до копеек); ошибка — исключение с понятным текстом.
// Один и тот же вход → один и тот же файл (даты PDF — дата счёта), чтобы счёт можно было пересобрать и сверить.

import fontkit from "@pdf-lib/fontkit";
import { PDFDocument, rgb, type PDFFont } from "pdf-lib";
import { SchetSchema, type SchetVhod } from "./dannye";
import { dannyeSchetaPartneru, type SchetPartneruVhod } from "./nastrojki";
import { LIST, razmetka, type Izmerit } from "./razmetka";
import { SHRIFT_OBYCHNYJ_B64, SHRIFT_ZHIRNYJ_B64 } from "./shrift";

export { poschitat, rubli, SchetSchema, type Itogi, type Schet, type SchetVhod } from "./dannye";
export { summaPropisyu } from "./propis";
export { nastrojkiScheta, nomerScheta, dannyeSchetaPartneru, type Nastrojki, type SchetPartneruVhod } from "./nastrojki";

/** Шрифты счёта в документе: обычный и жирный, с урезкой до нужных букв. */
export async function shrifty(pdf: PDFDocument): Promise<{ obych: PDFFont; zhir: PDFFont; izm: Izmerit }> {
  pdf.registerFontkit(fontkit);
  const obych = await pdf.embedFont(Buffer.from(SHRIFT_OBYCHNYJ_B64, "base64"), { subset: true });
  const zhir = await pdf.embedFont(Buffer.from(SHRIFT_ZHIRNYJ_B64, "base64"), { subset: true });
  return { obych, zhir, izm: (s, size, bold) => (bold ? zhir : obych).widthOfTextAtSize(s, size) };
}

/** Счёт на оплату → PDF (A4, один или несколько листов). */
export async function schet(dannye: SchetVhod): Promise<Buffer> {
  const s = SchetSchema.parse(dannye);
  const pdf = await PDFDocument.create();
  const { obych, zhir, izm } = await shrifty(pdf);
  const kogda = new Date(`${s.data}T00:00:00Z`);
  pdf.setTitle(`Счет на оплату № ${s.nomer}`);
  pdf.setAuthor(s.postavshchik.nazvanie);
  pdf.setSubject(`Покупатель: ${s.pokupatel.nazvanie}`);
  pdf.setCreator("RemLab");
  pdf.setProducer("RemLab");
  pdf.setCreationDate(kogda);
  pdf.setModificationDate(kogda);
  const chern = rgb(0, 0, 0);
  for (const ops of razmetka(s, izm)) {
    const page = pdf.addPage([LIST.w, LIST.h]);
    for (const o of ops) {
      if (o.t === "text") page.drawText(o.s, { x: o.x, y: o.y, size: o.size, font: o.bold ? zhir : obych, color: chern });
      else if (o.t === "line") page.drawLine({ start: { x: o.x1, y: o.y1 }, end: { x: o.x2, y: o.y2 }, thickness: o.w, color: chern });
      else page.drawRectangle({ x: o.x, y: o.y, width: o.w, height: o.h, borderWidth: o.lw, borderColor: chern });
    }
  }
  return Buffer.from(await pdf.save());
}

/** Счёт партнёру из кабинета: реквизиты продавца, банк, НДС, нумерация и подписи — из настройки `nastrojki.json`. */
export async function schetPartneru(v: SchetPartneruVhod): Promise<Buffer> {
  return schet(dannyeSchetaPartneru(v));
}
