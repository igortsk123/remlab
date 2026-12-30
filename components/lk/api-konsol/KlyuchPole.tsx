"use client";

// Блок «Ключ» консоли «Проверка API» (Z177-q15, шаг У1; макет d1 кадры 01/02/08, тексты `api-konsol-teksty.md` § 1).
// Ключ — только в состоянии, которое держит родитель (`value`): нигде не сохраняем. Стираем: «Очистить», 15 минут без действий, уход со страницы.
// Поле — обычное текстовое, а не `type=password`: на пароль браузер предложит «сохранить» и ключ уйдёт в его менеджер паролей. Точки — видом (`text-security`).
// Надписи — из словаря консоли (`lib/lk/api-proverka-teksty.ts`, r17), русский по умолчанию.
// «Свой ключ» включается флагом `ownKeyReady` (см. `OWN_KEY_READY`): пока запросы со своим ключом не подключены, пункт серый с объяснением, а не «работает» на словах.

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { RadioButton, RadioGroup } from "@/components/base/radio-buttons/radio-buttons";
import { KEY_IDLE_MS, cleanPaste, keyHint, keyState } from "@/lib/lk/api-proverka-klyuch";
import { tekst, type Yazyk } from "@/lib/lk/api-proverka-teksty";

export type KeySource = "service" | "own";

export function KlyuchPole({ source, onSource, value, onChange, ownKeyReady, companyName, lang = "ru" }: {
  source: KeySource; onSource: (s: KeySource) => void; value: string; onChange: (k: string) => void; ownKeyReady: boolean; companyName?: string; lang?: Yazyk;
}) {
  const [notice, setNotice] = useState("");
  const [pasted, setPasted] = useState(false);
  const [shown, setShown] = useState(false);
  const last = useRef(Date.now());
  const ryad = useRef<HTMLDivElement>(null);
  const clear = useRef(onChange);
  clear.current = onChange;

  // автоочистка: 15 минут без нажатий и движений — стираем; уход со страницы — стираем сразу
  useEffect(() => {
    if (value === "") return;
    last.current = Date.now();
    const touch = () => { last.current = Date.now(); };
    const timer = window.setInterval(() => {
      if (Date.now() - last.current >= KEY_IDLE_MS) { clear.current(""); setShown(false); setNotice(tekst("key.idle", lang)); }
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

  // Input не пропускает эти два признака к настоящему полю — ставим сами: без них телефон делает из «rl_» «Rl_» и «исправляет» ключ.
  useEffect(() => {
    const f = ryad.current?.querySelector("input");
    f?.setAttribute("autocapitalize", "off");
    f?.setAttribute("autocorrect", "off");
  }, [source, ownKeyReady]);

  const st = keyState(value);
  const using = ownKeyReady && source === "own" && st === "ok"
    ? tekst(companyName ? "screen.key.using.own.company" : "screen.key.using.own", lang, { hint: keyHint(value), name: companyName ?? "" })
    : companyName ? tekst("key.using.service", lang, { name: companyName }) : tekst("screen.key.using.service", lang);

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-secondary bg-primary p-4 sm:p-6" data-testid="proverka-klyuch">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">{tekst("key.label", lang)}</div>
      <RadioGroup aria-label={tekst("screen.key.group", lang)} value={source} onChange={(v) => { onSource(v === "own" ? "own" : "service"); setNotice(""); }} className="gap-2">
        <RadioButton value="service" label={tekst("screen.key.service", lang)} hint={tekst("screen.key.service.hint", lang)} />
        <RadioButton value="own" label={tekst("screen.key.own", lang)} isDisabled={!ownKeyReady}
          hint={tekst(ownKeyReady ? "screen.key.own.hint" : "screen.key.own.later", lang)} />
      </RadioGroup>
      {source === "own" && ownKeyReady && (
        <div className="flex flex-col gap-2">
          <div ref={ryad} className="relative" data-testid="proverka-klyuch-ryad">
            <Input aria-label={tekst("key.label", lang)} size="md" type="text" autoComplete="off" value={value} isInvalid={st === "bad"} data-testid="proverka-klyuch-pole"
              spellCheck="false"
              inputClassName={`pr-44 ${shown ? "" : "[-webkit-text-security:disc]"}`}
              placeholder={tekst("key.placeholder", lang)}
              onChange={(v) => { const c = cleanPaste(v); setPasted(c !== v.trim()); setNotice(""); onChange(c); }} />
            <div className="absolute inset-y-0 right-1 flex items-center gap-1">
              <Button size="sm" color="tertiary" isDisabled={value === ""} aria-pressed={shown} onPress={() => setShown((s) => !s)}>{tekst(shown ? "key.hide" : "key.show", lang)}</Button>
              <Button size="sm" color="tertiary" aria-label={tekst("key.clear", lang)} isDisabled={value === ""} onPress={() => { onChange(""); setShown(false); setPasted(false); setNotice(tekst("key.cleared", lang)); }}>{tekst("screen.key.clear", lang)}</Button>
            </div>
          </div>
          {st === "bad" && <p className="text-sm text-error-primary">{tekst("key.bad_format", lang)}</p>}
          {pasted && st !== "empty" && <p className="text-sm text-tertiary">{tekst("key.paste_cleaned", lang)}</p>}
          <p className="text-sm text-tertiary">{tekst("key.note", lang)}</p>
        </div>
      )}
      {notice && <p role="status" className="text-sm text-secondary">{notice}</p>}
      <p className="break-words text-md text-secondary" data-testid="proverka-klyuch-kem">{using}</p>
    </section>
  );
}
