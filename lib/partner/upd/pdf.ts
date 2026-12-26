// PDF-вид УПД (Z139): те же сведения, что в XML. Шрифт с кириллицей встроен (как в счёте, `lib/partner/schet/shrift.ts`). Один вход — один файл:
// даты PDF — дата документа, чтобы выгрузку можно было пересобрать и сверить.

import { PDFDocument, rgb } from "pdf-lib";
import { shrifty } from "@/lib/partner/schet";
import { updNeHvataet, type UpdVhod } from "./dannye";
import { LIST_UPD, razmetkaUpd } from "./razmetka";

/** УПД → PDF (A4 вдоль). Не хватает реквизитов — исключение со списком, как у XML. */
export async function updPdf(v: UpdVhod, schet?: { nomer: string; data: string } | null): Promise<Buffer> {
  const net = updNeHvataet(v);
  if (net.length > 0) throw new Error(`для УПД не хватает: ${net.join("; ")}`);
  const pdf = await PDFDocument.create();
  const { obych, zhir, izm } = await shrifty(pdf);
  const kogda = new Date(`${v.data}T00:00:00Z`);
  pdf.setTitle(`УПД № ${v.nomer} от ${v.data}`);
  pdf.setAuthor(v.prodavec.nazvanie);
  pdf.setSubject(`Покупатель: ${v.pokupatel.nazvanie}`);
  pdf.setCreator("RemLab");
  pdf.setProducer("RemLab");
  pdf.setCreationDate(kogda);
  pdf.setModificationDate(kogda);
  const chern = rgb(0, 0, 0);
  const page = pdf.addPage([LIST_UPD.w, LIST_UPD.h]);
  for (const o of razmetkaUpd(v, izm, schet)) {
    if (o.t === "text") page.drawText(o.s, { x: o.x, y: o.y, size: o.size, font: o.bold ? zhir : obych, color: chern });
    else if (o.t === "line") page.drawLine({ start: { x: o.x1, y: o.y1 }, end: { x: o.x2, y: o.y2 }, thickness: o.w, color: chern });
    else page.drawRectangle({ x: o.x, y: o.y, width: o.w, height: o.h, borderWidth: o.lw, borderColor: chern });
  }
  return Buffer.from(await pdf.save());
}
