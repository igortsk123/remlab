"use client";

// «Примеры кода» в документации API (Z177-n55, макет v3, владелец TG 656): плашка ключа (три вида), вкладки языков, четыре шага с подсветкой строк,
// «Копировать» (главное) и «Скачать» (вторично) + «Все языки · .zip», вывод со стенда. Всё собрано из общих кнопок и вкладок кабинета; считает `lib/partner-api/primery-koda.ts`.
// Ключ: «Создать ключ» делает его тем же запросом, что окно «Новый ключ», и держит в sessionStorage до закрытия вкладки — не в базе и не на диске.

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ManualCopyPanel, useCopy } from "@/components/base/copy-button/copy-button";
import { Check, Copy01, Download01 } from "@untitledui/icons";
import { Tab, TabList, Tabs } from "@/components/application/tabs/tabs";
import { Button } from "@/components/base/buttons/button";
import {
  copyText, DEFAULT_LANG, fileText, inStep, isLang, keyBar, keyOk, langInfo, LANGS, linesOf, makeZip, PRIMERY_KEY_MARK, PRIMERY_KEY_STORE, splitKey, STAND_OUTPUT, STAND_OUTPUT_LABEL, STEP_LINES,
  STEPS, zipFiles, ZIP_NAME, type Lang, type Step,
} from "@/lib/partner-api/primery-koda";

export type PrimeryKodaProps = {
  /** У партнёра нет ни одного действующего ключа сайта (знает только страница кабинета; на открытой странице — false). */
  serverNone: boolean;
  /** Можно создать ключ отсюда (администратор компании). */
  canCreate: boolean;
  /** Куда ведёт «Ключи →» (раздел «Ключи и секрет»); без входа — null. */
  keysHref: string | null;
  initialLang?: Lang;
  initialStep?: Step;
  /** Только для проверки разметки: ключ уже подставлен. В жизни берётся из sessionStorage. */
  initialKey?: string | null;
};

const KEY_LABEL = "Примеры кода";

function download(name: string, mime: string, data: BlobPart) {
  const url = URL.createObjectURL(new Blob([data], { type: mime }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const STR = /"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/g;

/** Строка кода: целиком комментарий — серым курсивом; строки в кавычках — зелёным; ключ — плашкой. */
function Code({ line, apiKey }: { line: string; apiKey: string | null }) {
  const keyPart = (t: string, k: number): ReactNode =>
    splitKey(t, apiKey).map((p, i) =>
      p.key ? (
        <mark key={`${k}.${i}`} className={`rounded px-0.5 font-semibold ${apiKey ? "bg-success-primary text-success-primary" : "bg-brand-secondary text-brand-secondary"}`}>
          {p.t}
        </mark>
      ) : (
        <span key={`${k}.${i}`}>{p.t}</span>
      ),
    );
  if (/^\s*(#(?!!)|\/\/)/.test(line)) return <span className="text-quaternary italic">{keyPart(line, 0)}</span>;
  const out: ReactNode[] = [];
  let last = 0;
  let n = 0;
  for (const m of line.matchAll(STR)) {
    if (m.index > last) out.push(<span key={`t${n}`}>{line.slice(last, m.index)}</span>);
    out.push(
      <span key={`s${n}`} className="text-success-primary">
        {keyPart(m[0], n)}
      </span>,
    );
    last = m.index + m[0].length;
    n++;
  }
  if (last < line.length) out.push(<span key="end">{line.slice(last)}</span>);
  return <>{out}</>;
}

export function PrimeryKoda({ serverNone, canCreate, keysHref, initialLang = DEFAULT_LANG, initialStep = 1, initialKey = null }: PrimeryKodaProps) {
  const [lang, setLang] = useState<Lang>(initialLang);
  const [step, setStep] = useState<Step>(initialStep);
  const [apiKey, setApiKey] = useState<string | null>(initialKey);
  const [created, setCreated] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // «Копировать»: общий путь с запасными (execCommand, окно Ctrl+C), `components/base/copy-button`
  const getCopyText = useCallback(() => copyText(lang, apiKey), [lang, apiKey]);
  const { copy, done: copied, manual, closeManual, reset: resetCopy } = useCopy(getCopyText);
  const codeRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    try {
      const k = sessionStorage.getItem(PRIMERY_KEY_STORE);
      if (k && keyOk(k)) setApiKey(k);
    } catch { /* нет хранилища — метка остаётся */ }
  }, []);

  // выбран шаг или язык — код прокручен к строкам шага (как в макете)
  useEffect(() => {
    const box = codeRef.current;
    const first = box?.querySelector<HTMLElement>("[data-hl]");
    if (box && first) box.scrollTop = Math.max(first.offsetTop - 8, 0);
  }, [lang, step]);

  const info = langInfo(lang);
  const bar = keyBar({ key: apiKey, serverNone, created });
  const lines = linesOf(lang);

  async function create() {
    setBusy(true);
    setError(null);
    try {
      const r = await fetch("/api/lk/keys", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ label: KEY_LABEL }) });
      const d = (await r.json().catch(() => ({}))) as { key?: string; error?: string };
      if (!r.ok || !keyOk(d.key)) {
        setError(d.error === "too_many" ? "Ключей уже максимум — уберите лишний в «Ключах»" : "Ключ не создался — попробуйте ещё раз");
        return;
      }
      try { sessionStorage.setItem(PRIMERY_KEY_STORE, d.key); } catch { /* ключ останется до перезагрузки страницы */ }
      setApiKey(d.key);
      setCreated(true);
    } catch {
      setError("Нет связи — попробуйте ещё раз");
    } finally {
      setBusy(false);
    }
  }

  function removeKey() {
    try { sessionStorage.removeItem(PRIMERY_KEY_STORE); } catch { /* нет хранилища */ }
    setApiKey(null);
  }


  return (
    <div className="flex flex-col gap-4">
      {/* плашка ключа */}
      <div
        className={`flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg px-3.5 py-2.5 text-sm text-secondary ${bar === "none" ? "bg-warning-primary" : bar === "filled" ? "bg-success-primary" : "bg-secondary"}`}
      >
        <span aria-hidden className={`size-2 flex-none rounded-full ${bar === "none" ? "bg-fg-warning-secondary" : bar === "filled" ? "bg-fg-success-secondary" : "bg-quaternary"}`} />
        <span className="min-w-0 flex-1" title={bar === "have" ? "Или переменная REMONTLAB_API_KEY. Ключ показываем один раз, не храним" : undefined}>
          {bar === "have" && (
            <>
              <mark className="rounded bg-brand-secondary px-0.5 font-semibold text-brand-secondary">{PRIMERY_KEY_MARK}</mark> → ваш ключ
            </>
          )}
          {bar === "none" && <b className="font-semibold text-primary">Ключа нет</b>}
          {bar === "filled" && (
            <>
              <b className="font-semibold text-primary">Ключ подставлен</b> · до закрытия вкладки
            </>
          )}
        </span>
        {bar === "have" && keysHref && (
          <Button color="link-color" size="sm" href={keysHref}>
            Ключи →
          </Button>
        )}
        {bar === "none" && canCreate && (
          <Button color="primary" size="sm" isLoading={busy} onPress={() => void create()}>
            Создать ключ
          </Button>
        )}
        {bar === "none" && !canCreate && keysHref && (
          <Button color="link-color" size="sm" href={keysHref}>
            Ключи →
          </Button>
        )}
        {bar === "filled" && (
          <Button color="link-color" size="sm" onPress={removeKey}>
            Убрать ключ
          </Button>
        )}
      </div>
      {error && (
        <div role="alert" className="text-sm text-error-primary">
          {error}
        </div>
      )}

      {/* языки */}
      <Tabs selectedKey={lang} onSelectionChange={(k) => isLang(k) && (setLang(k), resetCopy())}>
        <TabList type="underline" size="sm" aria-label="Язык примера" className="overflow-x-auto">
          {LANGS.map((l) => (
            <Tab key={l.id} id={l.id}>
              {l.tab}
            </Tab>
          ))}
        </TabList>
      </Tabs>

      <div className="grid min-w-0 gap-3 md:grid-cols-[260px_minmax(0,1fr)] md:items-start md:gap-5">
        {/* шаги: на ПК столбик, на телефоне ряд с прокруткой и «Шаг N из 4» */}
        <div className="flex min-w-0 flex-col gap-2">
          {/* div, не ol/li: общие стили сайта вне слоёв возвращают цифры и отступы списка — как в «Документации API» у абзацев */}
          <div role="list" className="flex gap-1.5 overflow-x-auto md:flex-col md:overflow-visible">
            {STEPS.map((s) => {
              const cur = s.n === step;
              return (
                <div role="listitem" key={s.n} className="flex-none md:flex-auto">
                  <button
                    type="button"
                    aria-current={cur ? "step" : undefined}
                    onClick={() => setStep(s.n)}
                    className={`flex min-h-11 w-[220px] cursor-pointer flex-col gap-1 rounded-lg px-3 py-2.5 text-left outline-focus-ring focus-visible:outline-2 md:w-full ${cur ? "bg-brand-primary" : "ring-1 ring-secondary ring-inset hover:bg-secondary md:ring-0"}`}
                  >
                    <span className={`flex items-center gap-2 text-sm font-semibold ${cur ? "text-brand-secondary" : "text-secondary"}`}>
                      <span className={`flex size-[22px] flex-none items-center justify-center rounded-full text-xs ${cur ? "bg-brand-solid text-white" : "bg-primary ring-1 ring-primary ring-inset"}`}>{s.n}</span>
                      {s.title}
                    </span>
                    <span className="pl-[30px] text-xs text-tertiary">{s.why}</span>
                  </button>
                </div>
              );
            })}
          </div>
          <div aria-hidden className="flex items-center gap-1.5 text-xs text-tertiary md:hidden">
            <b className="mr-1 font-semibold text-secondary">Шаг {step} из 4</b>
            {STEPS.map((s) => (
              <i key={s.n} className={`h-[7px] rounded-full ${s.n === step ? "w-[18px] bg-brand-solid" : "w-[7px] bg-quaternary/40"}`} />
            ))}
            <span className="ml-auto">листайте →</span>
          </div>
        </div>

        {/* код */}
        <div className="min-w-0 overflow-hidden rounded-xl border border-secondary bg-primary">
          <div className="flex items-center justify-between gap-2 border-b border-secondary bg-secondary py-2 pr-2 pl-3.5">
            <span className="font-mono text-xs font-semibold text-secondary">{info.file}</span>
            <Button color="secondary" size="sm" iconLeading={copied ? Check : Copy01} onPress={() => void copy()}>
              <span aria-live="polite">{copied ? "Скопировано" : "Копировать"}</span>
            </Button>
          </div>
          {manual !== null && <div className="border-b border-secondary p-3"><ManualCopyPanel text={manual} onClose={closeManual} /></div>}
          <div ref={codeRef} tabIndex={0} aria-label={`Код примера на ${info.aria}`} className="relative max-h-[360px] overflow-auto py-2 font-mono text-xs leading-5 md:max-h-[420px]">
            {lines.map((ln, i) => {
              const n = i + 1;
              const hl = inStep(lang, step, n);
              return (
                <div key={n} data-hl={hl && n === STEP_LINES[lang][step][0] ? "" : undefined} className={`flex min-w-max border-l-[3px] pr-4 whitespace-pre ${hl ? "border-brand bg-brand-primary" : "border-transparent"}`}>
                  <span aria-hidden className="w-10 flex-none pr-3 text-right text-quaternary select-none">
                    {n}
                  </span>
                  <code>{ln === "" ? " " : <Code line={ln} apiKey={apiKey} />}</code>
                </div>
              );
            })}
          </div>
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5 border-t border-secondary px-3.5 py-2.5 text-sm">
            <span className="font-semibold text-secondary">Запуск</span>
            <code className="rounded-md bg-secondary px-1.5 py-0.5 font-mono text-xs break-words text-primary">{info.run}</code>
            <span className="text-xs text-tertiary">{info.need}</span>
          </div>
        </div>
      </div>

      {/* скачать */}
      <div className="flex flex-col gap-2 md:flex-row md:flex-wrap md:items-center md:gap-x-4">
        <Button color="secondary" size="md" iconLeading={Download01} onPress={() => download(info.file, info.mime + ";charset=utf-8", fileText(lang, apiKey))} className="min-h-11 w-full md:min-h-0 md:w-auto">
          Скачать {info.file}
        </Button>
        <Button color="link-color" size="md" onPress={() => download(ZIP_NAME, "application/zip", makeZip(zipFiles(apiKey)) as BlobPart)} className="min-h-11 w-full md:min-h-0 md:w-auto">
          Все языки · .zip
        </Button>
      </div>

      {info.withOutput && (
        <div className="border-t border-secondary pt-3.5">
          <div className="text-xs font-semibold tracking-wide text-quaternary uppercase">{STAND_OUTPUT_LABEL}</div>
          <pre className="mt-1.5 overflow-x-auto rounded-lg bg-primary-solid px-3.5 py-3 font-mono text-xs leading-6 text-white">{STAND_OUTPUT}</pre>
        </div>
      )}
    </div>
  );
}
