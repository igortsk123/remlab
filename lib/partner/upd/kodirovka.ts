// Кодировка windows-1251 для файла УПД (Z139): формат ФНС 5.03 передают в `windows-1251` (в первой строке файла так и сказано).
// Библиотек кодировки в проекте нет, а нужны только кириллица, цифры и знаки препинания — таблица маленькая, неизвестный знак — ошибка, а не «?».

const DOP: Record<number, number> = {
  0x0401: 0xa8, // Ё
  0x0451: 0xb8, // ё
  0x2116: 0xb9, // №
  0x00ab: 0xab, // «
  0x00bb: 0xbb, // »
  0x2013: 0x96, // –
  0x2014: 0x97, // —
  0x2018: 0x91,
  0x2019: 0x92,
  0x201c: 0x93,
  0x201d: 0x94,
  0x2026: 0x85, // …
  0x00a0: 0xa0, // неразрывный пробел
  0x20bd: 0x88, // ₽ в windows-1251 нет — подменим «руб.» на уровне текста, здесь не пропускаем
};

/** Строка → байты windows-1251; знак вне таблицы — исключение с самим знаком (ломать документ молча нельзя). */
export function vWin1251(s: string): Buffer {
  const out: number[] = [];
  for (const ch of s) {
    const c = ch.codePointAt(0)!;
    if (c < 0x80) out.push(c);
    else if (c >= 0x0410 && c <= 0x044f) out.push(c - 0x0410 + 0xc0);
    else if (c === 0x20bd) throw new Error("в windows-1251 нет знака «₽»: пишите «руб.»");
    else if (DOP[c] !== undefined) out.push(DOP[c]);
    else throw new Error(`знак «${ch}» (U+${c.toString(16).toUpperCase().padStart(4, "0")}) не передать в windows-1251`);
  }
  return Buffer.from(out);
}
