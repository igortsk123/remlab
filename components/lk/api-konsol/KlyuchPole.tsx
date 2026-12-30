"use client";

// Блок «Ключ» консоли «Проверка API» (Z177-q15, шаг У1; макет d1 кадры 01/02/08, тексты `api-konsol-teksty.md` § 1).
// Ключ — только в состоянии, которое держит родитель (`value`): нигде не сохраняем. Стираем: кнопка «Очистить ключ», 15 минут без действий, уход со страницы.
// «Свой ключ» включается флагом `ownKeyReady` (см. `OWN_KEY_READY`): пока запросы со своим ключом не подключены, пункт серый с объяснением, а не «работает» на словах.

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { RadioButton, RadioGroup } from "@/components/base/radio-buttons/radio-buttons";
import { KEY_IDLE_MS, cleanPaste, keyHint, keyState } from "@/lib/lk/api-proverka-klyuch";

export type KeySource = "service" | "own";

export function KlyuchPole({ source, onSource, value, onChange, ownKeyReady, companyName }: {
  source: KeySource; onSource: (s: KeySource) => void; value: string; onChange: (k: string) => void; ownKeyReady: boolean; companyName?: string;
}) {
  const [notice, setNotice] = useState("");
  const [pasted, setPasted] = useState(false);
  const last = useRef(Date.now());
  const clear = useRef(onChange);
  clear.current = onChange;

  // автоочистка: 15 минут без нажатий и движений — стираем; уход со страницы — стираем сразу
  useEffect(() => {
    if (value === "") return;
    last.current = Date.now();
    const touch = () => { last.current = Date.now(); };
    const timer = window.setInterval(() => {
      if (Date.now() - last.current >= KEY_IDLE_MS) { clear.current(""); setNotice("Мы стёрли ключ: вы долго не нажимали кнопки. Вставьте его снова."); }
    }, 30_000);
    const leave = () => clear.current("");
    for (const e of ["pointerdown", "keydown"]) window.addEventListener(e, touch);
    window.addEventListener("pagehide", leave);
    return () => {
      window.clearInterval(timer);
      for (const e of ["pointerdown", "keydown"]) window.removeEventListener(e, touch);
      window.removeEventListener("pagehide", leave);
    };
  }, [value === ""]);   // eslint-disable-line react-hooks/exhaustive-deps

  const st = keyState(value);
  const using = ownKeyReady && source === "own" && st === "ok"
    ? `Проверяем вашим ключом ${keyHint(value)}${companyName ? ` (компания «${companyName}»)` : ""}`
    : `Проверяем служебным ключом компании${companyName ? ` «${companyName}»` : ""}`;

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-secondary bg-primary p-4 sm:p-6" data-testid="proverka-klyuch">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">Ключ</div>
      <RadioGroup aria-label="Каким ключом проверять" value={source} onChange={(v) => { onSource(v === "own" ? "own" : "service"); setNotice(""); }} className="gap-2">
        <RadioButton value="service" label="Служебный ключ компании" hint="Вставлять ничего не нужно." />
        <RadioButton value="own" label="Свой ключ" isDisabled={!ownKeyReady}
          hint={ownKeyReady ? "Например, тот, что вы отдали программисту." : "Появится на следующем шаге: пока проверяем служебным ключом."} />
      </RadioGroup>
      {source === "own" && ownKeyReady && (
        <div className="flex flex-col gap-2">
          <Input label="Ключ" size="md" type="password" autoComplete="off" value={value} isInvalid={st === "bad"} data-testid="proverka-klyuch-pole"
            placeholder="Вставьте ключ целиком: rl_test_… или rl_live_…"
            onChange={(v) => { const c = cleanPaste(v); setPasted(c !== v.trim()); setNotice(""); onChange(c); }}
            hint={st === "bad" ? "Это не похоже на ключ. Ключ начинается с rl_test_ или rl_live_ и не содержит пробелов." : undefined} />
          {pasted && st !== "empty" && <p className="text-sm text-tertiary">Убрали лишние пробелы и кавычки.</p>}
          <div>
            <Button size="md" color="secondary" className="w-full sm:w-auto" isDisabled={value === ""} onPress={() => { onChange(""); setPasted(false); setNotice("Ключ стёрт. Вставьте новый, когда понадобится."); }}>Очистить ключ</Button>
          </div>
          <p className="text-sm text-tertiary">Ключ нигде не сохраняется: он живёт только на этой странице. Обновили страницу или ушли — вставьте заново. Через 15 минут без действий мы сами его сотрём.</p>
        </div>
      )}
      {notice && <p role="status" className="text-sm text-secondary">{notice}</p>}
      <p className="break-words text-md text-secondary" data-testid="proverka-klyuch-kem">{using}</p>
    </section>
  );
}
