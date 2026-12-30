"use client";

import { Button } from "@/components/base/buttons/button";
import { ManualCopyField, useCopyText } from "@/components/ui/ManualCopy";

// Копирование постоянной ссылки на смету (шаринг + возврат к чек-листу).
export function ShareButton() {
  const { copy, copied, manual, closeManual } = useCopyText();
  return (
    <div className="flex flex-col gap-2">
      <Button type="button" color="secondary" size="lg" onClick={() => void copy(window.location.href, "share")}>
        {copied === "share" ? "Ссылка скопирована ✓" : "Поделиться / сохранить ссылку"}
      </Button>
      {manual && <ManualCopyField text={manual.text} label="Ссылка на смету" onClose={closeManual} />}
    </div>
  );
}
