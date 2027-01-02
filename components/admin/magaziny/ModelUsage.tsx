// «Где используется версия модели» (план Астры №1046, задача Z4134): в каких тестовых квартирах и комнатах стоит эта версия; из квартиры — к её исходному товару.
// Данные приходят готовыми из `lib/admin/model-usage.ts` (`ispolzovanieModeli`); здесь только показ. Только токены дизайн-системы, новых цветов нет.
// Зачем: владелец принимает модель и должен видеть, где она уже стоит, — и открыть товар, из которого она собрана.

import { Button } from "@/components/base/buttons/button";
import { Pill, Stats } from "@/components/admin/magaziny/bits";
import type { ModelUsageView } from "@/lib/admin/model-usage";

/** Склонение по числу: 1 квартира, 2 квартиры, 5 квартир. */
export function plural(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100, b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b === 1) return one;
  if (b >= 2 && b <= 4) return few;
  return many;
}

export function ModelUsage({ view, tovarNazvanie }: { view: ModelUsageView; tovarNazvanie?: string }) {
  const net = view.kvartiry.length === 0;
  return (
    <section className="card flex flex-col gap-4" data-testid="model-usage" aria-labelledby="model-usage-title">
      <div className="flex flex-col gap-1">
        <h2 id="model-usage-title" className="text-lg font-semibold text-primary">{`Где стоит версия ${view.modelVersiya}`}</h2>
        <p className="text-sm text-tertiary" data-testid="model-usage-tovar">{tovarNazvanie ?? view.klyuchTovara}</p>
      </div>

      <Stats items={[
        { label: "Тестовых квартир", value: String(view.kvartir) },
        { label: "Мест в комнатах", value: String(view.komnat) },
      ]} />

      {view.konflikty.length > 0 && (
        <p role="alert" className="text-sm font-semibold text-error-primary" data-testid="model-usage-konflikt">
          {`Сбой данных: в ${view.konflikty.length} ${plural(view.konflikty.length, "комнате", "комнатах", "комнатах")} стоят сразу две версии этой модели (${view.konflikty.map((k) => `квартира №${k.kvartira_id}, версия ${k.kvartira_versiya}, комната №${k.komnata_id}: версии ${k.versii_modeli.join(" и ")}`).join("; ")}).`}
        </p>
      )}

      {net ? (
        <p className="text-sm text-tertiary" data-testid="model-usage-pusto">Эта версия модели не стоит ни в одной тестовой квартире.</p>
      ) : (
        <ul className="flex flex-col gap-3" data-testid="model-usage-spisok">
          {view.kvartiry.map((k) => (
            <li key={`${k.kvartiraId}/${k.kvartiraVersiya}`} className="flex flex-col gap-2 rounded-xl border border-secondary p-3" data-testid="model-usage-kvartira">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-md font-semibold text-primary">{`${k.nazvanie} · версия квартиры ${k.kvartiraVersiya}`}</p>
                <Button href={k.tovarHref} size="md" color="secondary" data-testid="model-usage-tovar-link">Открыть исходный товар</Button>
              </div>
              <ul className="flex flex-wrap gap-2" aria-label="Комнаты">
                {k.komnaty.map((r) => (
                  <li key={r.komnataId} data-testid="model-usage-komnata"><Pill color={r.neizvestna ? "gray" : "success"}>{r.nazvanie}</Pill></li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}

      {view.drugieVersii.length > 0 && (
        <p className="text-sm text-tertiary" data-testid="model-usage-drugie">{`Другие версии этого товара тоже стоят в квартирах: ${view.drugieVersii.map((v) => `версия ${v}`).join(", ")}.`}</p>
      )}
      {view.skrytoNeTestovyh > 0 && (
        <p className="text-sm text-tertiary" data-testid="model-usage-skryto">{`Не показаны ${view.skrytoNeTestovyh} ${plural(view.skrytoNeTestovyh, "связь", "связи", "связей")} в квартирах, которые не тестовые.`}</p>
      )}
    </section>
  );
}
