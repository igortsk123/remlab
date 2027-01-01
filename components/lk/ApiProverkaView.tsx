"use client";

// «Проверка подключения» (Z177-n43, только тест-сайт; владелец 29.12 07:55: «нормально сделай ссылку, чтобы вставил в браузер и проверял; зачем ключи»).
// Четыре кнопки — «Остаток», «Загрузить планировку», «Статус», «Открыть тур»; запросы идут в `/api/lk/api-proverka/*`, а те — через настоящий
// путь API партнёров служебным ключом компании (`lib/lk/api-proverka.ts`). Ключа браузер не видит ни в каком виде.
// Под каждым ответом — свёрнутый «Показать сырой ответ» (код и JSON ответа API). Владелец сперва выбирает компанию («проверять от имени …»).

import { useRef, useState } from "react";
import { FileTrigger } from "react-aria-components";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { NativeSelect } from "@/components/base/select/select-native";
import { Otvet, Shapka, ZaprosKarta, type Answer, type Raw } from "@/components/lk/api-konsol/Blok";
import { KlyuchPole, type KeySource } from "@/components/lk/api-konsol/KlyuchPole";
import { OWN_KEY_READY } from "@/lib/lk/api-proverka-klyuch";
import { limitText } from "@/lib/lk/api-proverka-text";
import { razmer } from "@/lib/lk/api-proverka-spisat";
import { tekst, type KlyuchTeksta, type Yazyk } from "@/lib/lk/api-proverka-teksty";
import { FILE_DAMAGED } from "@/lib/trial/steps";

type Company = { id: string; name: string; stopped?: boolean; mode?: "test" | "live" };
type Recent = { id: string; ref: string };

// Надписи экрана — из словаря консоли (`lib/lk/api-proverka-teksty.ts`, Z177-r17): здесь только какой ключ к какому ответу; русский по умолчанию — как было.
const STATUS: Record<string, KlyuchTeksta> = { queued: "stage.queued", running: "screen.status.running", ready: "stage.ready", expired: "stage.expired" };
// причины отказа задания — по таблице документа партнёра (`docs/partner-api-v1/README.md`, «Поле error»)
const FAIL: Record<string, KlyuchTeksta> = {
  not_plan: "screen.fail.not_plan", no_plan: "screen.fail.not_plan", unsupported: "screen.fail.unreadable", pdf_unreadable: "screen.fail.pdf",
  too_large: "screen.fail.too_large", timeout: "screen.fail.timeout", read_timeout: "screen.fail.timeout", internal: "screen.fail.internal",
};
// Z177-n47 ч.3: отказы API, которые на этой странице говорим своими словами (поле здесь — «Номер», а не externalRef; без «EXIF»).
// Фразы контракта (`PARTNER_API_ERRORS`, README) для партнёров не меняются; сырой ответ под «Показать сырой ответ» — как есть.
const PAGE: Record<string, (lang: Yazyk) => string> = {
  ref_conflict: (l) => tekst("screen.err.ref_conflict", l),
  file_damaged: (l) => FILE_DAMAGED[l],                                                  // та же фраза, что в /try
};
/** Своё значение словаря-сопоставления (не унаследованное: `constructor`, `toString` из ответа не должны стать текстом). */
const svoj = <T,>(m: Record<string, T>, k: unknown): T | undefined => (typeof k === "string" && Object.prototype.hasOwnProperty.call(m, k) ? m[k] : undefined);
export const PAGE_RU: Record<string, string> = Object.fromEntries(Object.entries(PAGE).map(([k, f]) => [k, f("ru")]));
// отказы самой страницы (не API): вход, роль, частота, нет связи
const OWN: Record<string, KlyuchTeksta> = {
  unauthorized: "err.session", forbidden_role: "screen.err.role", forbidden: "screen.err.forbidden", rate: "screen.err.rate", bad_partner: "screen.err.bad_partner",
  company_stopped: "screen.err.stopped", not_found: "screen.err.off", network: "err.network",
};

const ACCEPT = "image/jpeg,image/png,image/webp,application/pdf,image/heic,image/heif,.heic,.heif";
const stamp = () => { const d = new Date(); const z = (n: number) => String(n).padStart(2, "0"); return `proverka-${d.getFullYear()}${z(d.getMonth() + 1)}${z(d.getDate())}-${z(d.getHours())}${z(d.getMinutes())}${z(d.getSeconds())}`; };
const obj = (b: unknown): Record<string, unknown> => (b && typeof b === "object" ? (b as Record<string, unknown>) : {});
export const message = (raw: Raw, lang: Yazyk = "ru"): string => {
  const b = obj(raw.body);
  const page = svoj(PAGE, b.error), own = svoj(OWN, b.error);
  if (page) return page(lang);
  if (typeof b.message === "string" && b.message) return b.message;                     // фраза API (`PARTNER_API_ERRORS`)
  if (own) return tekst(own, lang);
  return tekst("screen.err.code", lang, { code: raw.status });
};

/** Строка статуса планировки; неизвестный статус или причина — словами, не сырым словом API (r17). */
export function statusText(b: Record<string, unknown>, lang: Yazyk = "ru"): string {
  if (b.status === "failed") return tekst("screen.status.failed", lang, { why: tekst(svoj(FAIL, b.error) ?? "screen.fail.none", lang) });
  return tekst(svoj(STATUS, b.status) ?? "screen.status.other", lang);
}

/** `pick0` — компания из ссылки `?p=<id>` (каркас «Админ»): выбрана сразу, если она есть в списке; чужое/несуществующее — «— выберите —» (Z177-n47). */
export function ApiProverkaView({ appUrl, company, companies, pick0, lang = "ru" }: { appUrl: string; company?: Company; companies?: Company[]; pick0?: string; lang?: Yazyk }) {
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
  const [keySource, setKeySource] = useState<KeySource>("service");
  const [ownKey, setOwnKey] = useState("");                                                  // только в памяти страницы, никуда не пишется (У1)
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
      ? { text: limitText(b, lang), raw }
      : { text: message(raw, lang), bad: true, raw });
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
      const accepted = typeof b.remaining === "number" ? tekst("screen.upload.accepted.left", lang, { ref: number, n: b.remaining }) : tekst("screen.upload.accepted", lang, { ref: number });
      setUpload({ text: raw.status === 201 ? accepted : tekst("screen.upload.again", lang, { ref: number }), raw });
      setRecent((r) => [{ id, ref: number }, ...r.filter((x) => x.id !== id)].slice(0, 5));
      setCurrent(id);
      setStatus(null);
      setTourUrl(null);
    } else setUpload({ text: message(raw, lang), bad: true, raw });
    setBusy(null);
  };

  const onStatus = async () => {
    if (!current) return;
    setBusy("status");
    const raw = await call("status", undefined, `&id=${encodeURIComponent(current)}`);
    const b = obj(raw.body);
    if (raw.status === 200 && typeof b.status === "string") {
      const s = b.status;
      setStatus({ text: statusText(b, lang), raw });
      setTourUrl(s === "ready" && typeof b.tourUrl === "string" ? b.tourUrl : null);
    } else {
      setStatus({ text: message(raw, lang), bad: true, raw });
      setTourUrl(null);
    }
    setBusy(null);
  };

  const base = appUrl || (typeof window !== "undefined" ? window.location.origin : "");
  const tourOk = tourUrl !== null && base !== "" && (tourUrl === base || tourUrl.startsWith(`${base}/`));
  const ready = Boolean(chosen);

  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <Shapka mode={chosen?.mode} companyName={chosen?.name} lang={lang} />

      {companies && (
        <NativeSelect label={tekst("company.pick", lang)} size="md" data-testid="proverka-company" value={pick} selectClassName="w-full min-w-0 truncate pr-9"
          onChange={(e) => { setPick(e.target.value); setLimit(null); setUpload(null); setStatus(null); setRecent([]); setCurrent(""); setTourUrl(null); }}
          options={[{ label: tekst("screen.pick.none", lang), value: "" }, ...companies.map((c) => ({ label: companyLabel(c, companies, lang), value: c.id }))]} />
      )}
      {companies && !chosen && (companies.length === 0
        ? <p className="text-sm text-tertiary" data-testid="proverka-pusto">{tekst("screen.pick.empty", lang)}</p>
        : <p className="text-sm text-tertiary" data-testid="proverka-podskazka">{tekst("screen.pick.hint", lang)}</p>)}
      {chosen && (
        <div data-testid="proverka-kto">
          <p className="break-words text-md text-secondary">{`${tekst("screen.kto", lang)} `}<b className="text-primary">{chosen.name}</b></p>
          {companies && <p className="break-all text-sm text-tertiary" data-testid="proverka-id">{chosen.id}</p>}
        </div>
      )}

      <KlyuchPole source={keySource} onSource={setKeySource} value={ownKey} onChange={setOwnKey} ownKeyReady={OWN_KEY_READY} companyName={chosen?.name} lang={lang} />

      <ZaprosKarta title={tekst("screen.card.limit", lang)} spisyvaet={false} lang={lang}>
        <Button size="xl" color="secondary" className="w-full sm:w-auto" isDisabled={!ready || busy !== null} isLoading={busy === "limit"} onPress={() => void onLimit()}>{tekst("screen.btn.limit", lang)}</Button>
        <Otvet a={limit} lang={lang} />
      </ZaprosKarta>

      <ZaprosKarta title={tekst("screen.card.send", lang)} spisyvaet lang={lang}>
        <FileTrigger acceptedFileTypes={ACCEPT.split(",")} onSelect={(list) => onFile(list?.[0] ?? null)}>
          <Button size="xl" color="secondary" className="w-full sm:w-auto" isDisabled={!ready || busy !== null}>{tekst("btn.pick_file", lang)}</Button>
        </FileTrigger>
        <p className="text-sm text-tertiary">{file ? tekst("screen.file.name", lang, { name: file.name, size: razmer(file.size, lang) }) : tekst("screen.file.types", lang)}</p>
        <Input label={tekst("screen.ref.label", lang)} size="md" value={ref} onChange={(v) => setRef(v)} placeholder={autoRef.current || tekst("screen.ref.placeholder", lang)} maxLength={120} />
        <Button size="xl" color="primary" className="w-full sm:w-auto" isDisabled={!ready || !file || busy !== null} isLoading={busy === "upload"} onPress={() => void onUpload()}>{tekst("screen.btn.send", lang)}</Button>
        <Otvet a={upload} lang={lang} />
      </ZaprosKarta>

      <ZaprosKarta title={tekst("screen.card.status", lang)} spisyvaet={false} lang={lang}>
        {recent.length > 0 ? (
          <NativeSelect label={tekst("screen.recent.label", lang)} size="md" data-testid="proverka-recent" value={current} selectClassName="w-full min-w-0 truncate pr-9"
            onChange={(e) => { setCurrent(e.target.value); setStatus(null); setTourUrl(null); }}
            options={recent.map((r) => ({ label: r.ref, value: r.id }))} />
        ) : <p className="text-sm text-tertiary">{tekst("screen.recent.empty", lang)}</p>}
        <Button size="xl" color="secondary" className="w-full sm:w-auto" isDisabled={!current || busy !== null} isLoading={busy === "status"} onPress={() => void onStatus()}>{tekst("screen.btn.status", lang)}</Button>
        <Otvet a={status} lang={lang} />
      </ZaprosKarta>

      <ZaprosKarta title={tekst("screen.card.tour", lang)} lang={lang}>
        {tourUrl !== null && !tourOk && <p role="alert" className="text-md font-semibold text-error-primary">{tekst("screen.tour.wrong", lang, { url: tourUrl })}</p>}
        <Button size="xl" color="primary" className="w-full sm:w-auto" isDisabled={!tourOk} onPress={() => { if (tourOk && tourUrl) window.open(tourUrl, "_blank", "noopener"); }}>{tekst("btn.open_tour", lang)}</Button>
        <p className="text-sm text-tertiary">{tekst(tourOk ? "tour.new_tab" : "tour.not_ready", lang)}</p>
      </ZaprosKarta>
    </div>
  );
}

/** Строка выбора компании (Z177-n47 ч.3): название целиком, без id — на телефоне «название · id» обрезалось по краю. Номер (id) — серым под выбором;
 *  в списке id дописываем, только если название повторяется (чтобы различить). */
export function companyLabel(c: Company, all: Company[], lang: Yazyk = "ru"): string {
  const twin = all.filter((x) => x.name === c.name).length > 1;
  return `${c.name}${c.stopped ? ` ${tekst("screen.stopped", lang)}` : ""}${twin ? ` · ${c.id}` : ""}`;
}
