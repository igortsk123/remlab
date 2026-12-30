import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z177-n83п (п.5 «после кнопки», c5/a14: 768 — таблицы «Счета», «Партнёры», вкладки карточки партнёра прокручивались внутри блока 703 из 408).
// Решение a11: это дефект, не штатно. Таблица (≥ ~780 px) в области справа от меню помещается только с xl (1280): ниже — карточки, как у «Все загрузки» (там — с 2xl).
const FILES = ["SchetaView", "PartnersView", "PartnerPage", "PartnerPanels", "PartnerZhurnal"];

describe("таблицы админки: до xl — карточки, с xl — таблица", () => {
  for (const f of FILES) {
    it(`${f}: таблица «hidden xl:block», карточки «xl:hidden», без md-переключения`, () => {
      const src = readFileSync(`components/lk/${f}.tsx`, "utf8");
      expect(src).toMatch(/className="hidden xl:block"/);
      expect(src).toMatch(/className="flex flex-col gap-[34] xl:hidden"/);
      expect(src).not.toMatch(/className="hidden md:block"/);
      expect(src).not.toMatch(/className="flex flex-col gap-[34] md:hidden"/);
    });
  }
});
