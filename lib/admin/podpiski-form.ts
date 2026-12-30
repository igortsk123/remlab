// «Подписки» Админа, форма «Оформить подписку по письму клиента»: почему кнопка не нажимается — те же четыре условия, что её отключают.
// Чистая функция без базы: файл уходит в браузер.

export function chegoNeHvataetAdmin(v: { partner: boolean; qtyOk: boolean; dayOk: boolean; firstOk: boolean }): string | null {
  const net = [
    !v.partner && "партнёр",
    !v.qtyOk && "планировок в месяц",
    !v.dayOk && "число месяца",
    !v.firstOk && "месяц первого счёта",
  ].filter((x): x is string => !!x);
  return net.length ? `Чтобы оформить, заполните: ${net.join(", ")}.` : null;
}
