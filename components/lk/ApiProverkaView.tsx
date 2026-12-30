"use client";

// «Проверка подключения» (Z177-n43, только тест-сайт; владелец 29.12 07:55: «нормально сделай ссылку, чтобы вставил в браузер и проверял; зачем ключи»).
// Четыре кнопки — «Остаток», «Загрузить планировку», «Статус», «Открыть тур»; запросы идут в `/api/lk/api-proverka/*`, а те — через настоящий
// путь API партнёров служебным ключом компании (`lib/lk/api-proverka.ts`). Ключа браузер не видит ни в каком виде.
// Под каждым ответом — свёрнутый «Показать сырой ответ» (код и JSON ответа API). Владелец сперва выбирает компанию («проверять от имени …»).

import { useRef, useState, type ReactNode } from "react";
import { FileTrigger } from "react-aria-components";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { NativeSelect } from "@/components/base/select/select-native";
import { limitText } from "@/lib/lk/api-proverka-text";
import { FILE_DAMAGED } from "@/lib/trial/steps";

type Company = { id: string; name: string; stopped?: boolean };
type Raw = { status: number; body: unknown };
type Answer = { text: string; bad?: boolean; raw: Raw };
type Recent = { id: string; ref: string };

const STATUS_RU: Record<string, string> = { queued: "В очереди", running: "Строится", ready: "Готово", expired: "Срок хранения вышел" };
// причины отказа задания — по таблице документа партнёра (`docs/partner-api-v1/README.md`, «Поле error»)
const FAIL_RU: Record<string, string> = {
  not_plan: "на файле нет планировки квартиры", no_plan: "на файле нет планировки квартиры",
  unsupported: "файл не читается", pdf_unreadable: "файл не читается (PDF защищён паролем или повреждён)",
  too_large: "картинка слишком большая (больше 40 мегапикселей)", timeout: "не успели прочитать", read_timeout: "не успели прочитать",
  internal: "сбой на нашей стороне",
};
// Z177-n47 ч.3: отказы API, которые на этой странице говорим своими словами (поле здесь — «Номер», а не externalRef; без «EXIF»).
// Фразы контракта (`PARTNER_API_ERRORS`, README) для партнёров не меняются; сырой ответ под «Показать сырой ответ» — как есть.
export const PAGE_RU: Record<string, string> = {
  ref_conflict: "Этот номер уже занят другой планировкой. Впишите другой номер или оставьте поле пустым.",
  file_damaged: FILE_DAMAGED.ru,                                                         // та же фраза, что в /try
};
// отказы самой страницы (не API): вход, роль, частота
const OWN_RU: Record<string, string> = {
  unauthorized: "Вход истёк — войдите в кабинет снова.", forbidden_role: "Проверять API может только администратор кабинета.",
  forbidden: "Запрос пришёл не с этого сайта.", rate: "Слишком часто — подождите немного.", bad_partner: "Выберите компанию.",
  company_stopped: "Работа с компанией остановлена — новые планировки не принимаются.", not_found: "Проверка подключения выключена.",
};

const ACCEPT = "image/jpeg,image/png,image/webp,application/pdf,image/heic,image/heif,.heic,.heif";
const stamp = () => { const d = new Date(); const z = (n: number) => String(n).padStart(2, "0"); return `proverka-${d.getFullYear()}${z(d.getMonth() + 1)}${z(d.getDate())}-${z(d.getHours())}${z(d.getMinutes())}${z(d.getSeconds())}`; };
const obj = (b: unknown): Record<string, unknown> => (b && typeof b === "object" ? (b as Record<string, unknown>) : {});
export const message = (raw: Raw): string => {
  const b = obj(raw.body);
  if (typeof b.error === "string" && PAGE_RU[b.error]) return PAGE_RU[b.error]!;
  if (typeof b.message === "string" && b.message) return b.message;                     // фраза API (`PARTNER_API_ERRORS`)
  if (typeof b.error === "string" && OWN_RU[b.error]) return OWN_RU[b.error]!;
  return `Не получилось (код ${raw.status}).`;
};

/** `pick0` — компания из ссылки `?p=<id>` (каркас «Админ»): выбрана сразу, если она есть в списке; чужое/несуществующее — «— выберите —» (Z177-n47). */
export function ApiProverkaView({ appUrl, company, companies, pick0 }: { appUrl: string; company?: Company; companies?: Company[]; pick0?: string }) {
  const [pick, setPick] = useState<string>(company?.id ?? (pick0 && companies?.some((c) => c.id === pick0) ? pick0 : ""));
  const [busy, setBusy] = useState<"limit" | "upload" | "status" | null>(null);
  const [limit, setLimit] = useState<Answer | null>(null);
  const [upload, setUpload] = useState<Answer | null>(null);
  const [status, setStatus] = useState<Answer | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [ref, setRef] = useState("");
  const [recent, setRecent] = useState<Recent[]>([]);
  const [current, setCurrent] = useState<string>("");
  const [tourUrl, setTourUrl] = useState<string | null>(null);
  const autoRef = useRef("");                                                             // номер по умолчанию — один на выбранный файл: повтор не создаёт второго

  const chosen = company ?? companies?.find((c) => c.id === pick);
  const q = (extra = "") => `${company ? "" : `p=${encodeURIComponent(pick)}`}${extra}`;
  const url = (path: string, extra = "") => { const s = q(extra); return `/api/lk/api-proverka/${path}${s ? `?${s.replace(/^&/, "")}` : ""}`; };
  const call = async (path: string, init?: RequestInit, extra = ""): Promise<Raw> => {
    try {
      const r = await fetch(url(path, extra), { cache: "no-store", ...init });
      return { status: r.status, body: await r.json().catch(() => null) };
    } catch {
      return { status: 0, body: { error: "network" } };
    }
  };

  const onLimit = async () => {
    setBusy("limit");
    const raw = await call("limit");
    const b = obj(raw.body);
    setLimit(raw.status === 200
      ? { text: limitText(b), raw }
      : { text: message(raw), bad: true, raw });
    setBusy(null);
  };

  const onFile = (f: File | null) => {
    setFile(f);
    autoRef.current = f ? stamp() : "";
  };

  const onUpload = async () => {
    if (!file || busy) return;
    setBusy("upload");
    const number = ref.trim() || autoRef.current || stamp();
    const fd = new FormData();
    fd.append("externalRef", number);
    fd.append("file", file, file.name);
    const raw = await call("plans", { method: "POST", body: fd });
    const b = obj(raw.body);
    if ((raw.status === 201 || raw.status === 200) && typeof b.id === "string") {
      const id = b.id;
      const left = typeof b.remaining === "number" ? `, осталось ${b.remaining}` : "";
      setUpload({ text: raw.status === 201 ? `Принято. Номер ${number}${left}.` : `Этот файл с номером ${number} уже принят раньше — второй раз не списано.`, raw });
      setRecent((r) => [{ id, ref: number }, ...r.filter((x) => x.id !== id)].slice(0, 5));
      setCurrent(id);
      setStatus(null);
      setTourUrl(null);
    } else setUpload({ text: message(raw), bad: true, raw });
    setBusy(null);
  };

  const onStatus = async () => {
    if (!current) return;
    setBusy("status");
    const raw = await call("status", undefined, `&id=${encodeURIComponent(current)}`);
    const b = obj(raw.body);
    if (raw.status === 200 && typeof b.status === "string") {
      const s = b.status;
      const text = s === "failed" ? `Не получилось: ${FAIL_RU[String(b.error)] ?? "причина не указана"}.` : (STATUS_RU[s] ?? s);
      setStatus({ text, raw });
      setTourUrl(s === "ready" && typeof b.tourUrl === "string" ? b.tourUrl : null);
    } else {
      setStatus({ text: message(raw), bad: true, raw });
      setTourUrl(null);
    }
    setBusy(null);
  };

  const base = appUrl || (typeof window !== "undefined" ? window.location.origin : "");
  const tourOk = tourUrl !== null && base !== "" && (tourUrl === base || tourUrl.startsWith(`${base}/`));
  const ready = Boolean(chosen);

  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <div>
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Проверка подключения</div>
        <p className="mt-2 text-md text-tertiary">Только на тест-сайте. Кнопки идут через настоящий API — как запросы с сайта партнёра, но без ключей и терминала.</p>
      </div>

      {companies && (
        <NativeSelect label="Проверять от имени компании" size="md" data-testid="proverka-company" value={pick} selectClassName="w-full min-w-0 truncate pr-9"
          onChange={(e) => { setPick(e.target.value); setLimit(null); setUpload(null); setStatus(null); setRecent([]); setCurrent(""); setTourUrl(null); }}
          options={[{ label: "— выберите —", value: "" }, ...companies.map((c) => ({ label: companyLabel(c, companies), value: c.id }))]} />
      )}
      {chosen && (
        <div data-testid="proverka-kto">
          <p className="break-words text-md text-secondary">Проверяем от имени: <b className="text-primary">{chosen.name}</b></p>
          {companies && <p className="break-all text-sm text-tertiary" data-testid="proverka-id">{chosen.id}</p>}
        </div>
      )}

      <Block title="1. Остаток">
        <Button size="xl" color="secondary" className="w-full sm:w-auto" isDisabled={!ready || busy !== null} isLoading={busy === "limit"} onPress={() => void onLimit()}>Остаток</Button>
        <Result a={limit} />
      </Block>

      <Block title="2. Загрузить планировку">
        <FileTrigger acceptedFileTypes={ACCEPT.split(",")} onSelect={(list) => onFile(list?.[0] ?? null)}>
          <Button size="xl" color="secondary" className="w-full sm:w-auto" isDisabled={!ready || busy !== null}>Выбрать файл или снять</Button>
        </FileTrigger>
        <p className="text-sm text-tertiary">{file ? `Файл: ${file.name}` : "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone)"}</p>
        <Input label="Номер (необязательно)" size="md" value={ref} onChange={(v) => setRef(v)} placeholder={autoRef.current || "proverka-<время>"} maxLength={120} />
        <Button size="xl" color="primary" className="w-full sm:w-auto" isDisabled={!ready || !file || busy !== null} isLoading={busy === "upload"} onPress={() => void onUpload()}>Загрузить планировку</Button>
        <Result a={upload} />
      </Block>

      <Block title="3. Статус">
        {recent.length > 0 ? (
          <NativeSelect label="Планировка" size="md" data-testid="proverka-recent" value={current} selectClassName="w-full min-w-0 truncate pr-9"
            onChange={(e) => { setCurrent(e.target.value); setStatus(null); setTourUrl(null); }}
            options={recent.map((r) => ({ label: r.ref, value: r.id }))} />
        ) : <p className="text-sm text-tertiary">Сначала загрузите планировку.</p>}
        <Button size="xl" color="secondary" className="w-full sm:w-auto" isDisabled={!current || busy !== null} isLoading={busy === "status"} onPress={() => void onStatus()}>Статус</Button>
        <Result a={status} />
      </Block>

      <Block title="4. Открыть тур">
        {tourUrl !== null && !tourOk && <p role="alert" className="text-md font-semibold text-error-primary">Ссылка ведёт не на тест-сайт: {tourUrl}</p>}
        <Button size="xl" color="primary" className="w-full sm:w-auto" isDisabled={!tourOk} onPress={() => { if (tourOk && tourUrl) window.open(tourUrl, "_blank", "noopener"); }}>Открыть тур</Button>
        <p className="text-sm text-tertiary">{tourOk ? "Откроется в новой вкладке." : "Кнопка станет активной, когда статус — «Готово»."}</p>
      </Block>
    </div>
  );
}

/** Строка выбора компании (Z177-n47 ч.3): название целиком, без id — на телефоне «название · id» обрезалось по краю. Номер (id) — серым под выбором;
 *  в списке id дописываем, только если название повторяется (чтобы различить). */
export function companyLabel(c: Company, all: Company[]): string {
  const twin = all.filter((x) => x.name === c.name).length > 1;
  return `${c.name}${c.stopped ? " (остановлена)" : ""}${twin ? ` · ${c.id}` : ""}`;
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-secondary bg-primary p-4 sm:p-6">
      <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">{title}</div>
      {children}
    </section>
  );
}

function Result({ a }: { a: Answer | null }) {
  if (!a) return null;
  return (
    <div className="flex flex-col gap-2" data-testid="proverka-otvet">
      <p role={a.bad ? "alert" : "status"} className={a.bad ? "text-lg font-semibold text-error-primary" : "text-lg font-semibold text-primary"}>{a.text}</p>
      <details className="text-sm text-tertiary">
        <summary className="cursor-pointer select-none">Показать сырой ответ</summary>
        <pre className="mt-2 max-w-full overflow-x-auto whitespace-pre-wrap break-all rounded-lg bg-secondary p-3 text-xs text-secondary">{`HTTP ${a.raw.status}\n${JSON.stringify(a.raw.body, null, 2)}`}</pre>
      </details>
    </div>
  );
}
