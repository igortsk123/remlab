"use client";

// «Подключение сайта» кабинета партнёра (макет T-20261223-lk-dizajn, кадры 3 и 3б; правка владельца 4, TG 5225: «Ключи API» → «секрет подписи сообщений», одной строкой — зачем).
// Первый блок — адрес для сообщений о готовности и секрет подписи (по нему программа сайта проверяет, что сообщение правда от нас; виден один раз).
// Второй — ключи сайта: список, «Создать ключ» (виден один раз), «Отозвать». Состояния: загрузка, ошибка с «Повторить», ключей нет, список.

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { LoadingIndicator } from "@/components/application/loading-indicator/loading-indicator";
import { KEY_ERRORS, NewKeyDialog, RevokeKeyDialog, RotateSecretDialog, ShownDialog, call, type Shown } from "@/components/lk/KeyDialogs";
import { Pill } from "@/components/lk/upload-bits";
import type { KeysData } from "@/lib/lk/keys";
import { cleanWebhookUrl } from "@/lib/lk/keys-view";
import { fmtCreated, fmtDate, fmtStamp } from "@/lib/lk/plans-view";

export function KeysView() {
  const [data, setData] = useState<KeysData | null>(null);
  const [failed, setFailed] = useState(false);
  const [url, setUrl] = useState("");
  const [savedUrl, setSavedUrl] = useState("");
  const [busy, setBusy] = useState<"url" | "secret" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [urlError, setUrlError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [shown, setShown] = useState<Shown | null>(null);
  const [creating, setCreating] = useState(false);
  const [revoke, setRevoke] = useState<{ id: string; label: string; service?: boolean } | null>(null);
  const [rotateUntil, setRotateUntil] = useState<string | null>(null);   // «25.12, 19:32» — до какого часа ещё подписывает прежний секрет; не null = окно подтверждения открыто

  const load = useCallback(async (keepUrl = false) => {
    setFailed(false);
    try {
      const r = await fetch("/api/lk/keys", { cache: "no-store" });
      if (r.status === 401) {
        window.location.assign("/lk/vhod");
        return;
      }
      if (!r.ok) throw new Error(String(r.status));
      const d = (await r.json()) as KeysData;
      setData(d);
      setSavedUrl(d.webhook.url ?? "");
      if (!keepUrl) setUrl(d.webhook.url ?? "");
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const header = (
    <div>
      <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Подключение сайта</div>
    </div>
  );

  if (failed && !data) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div role="alert" className="card flex flex-col items-start gap-3">
          <p className="text-md font-semibold text-primary">Не получилось загрузить</p>
          <p className="text-sm text-tertiary">Проверьте соединение и попробуйте ещё раз.</p>
          <Button size="md" color="secondary" onPress={() => void load()}>Повторить</Button>
        </div>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <div className="flex justify-center py-16">
          <LoadingIndicator type="line-spinner" size="md" label="Загружаем…" />
        </div>
      </div>
    );
  }

  const clean = cleanWebhookUrl(url);
  const urlProblem = clean === undefined ? "Нужен адрес с https://, без пробелов." : urlError;
  const changed = url.trim() !== savedUrl;
  const hasSecret = data.webhook.hasSecret;
  const hasUrl = !!data.webhook.url;

  async function saveUrl() {
    if (clean === undefined) return;
    setBusy("url");
    setError(null);
    setUrlError(null);
    setNotice(null);
    const r = await call<{ secret?: string }>("/api/lk/webhook", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: clean ?? "" }) });
    setBusy(null);
    if (!r.ok) {
      if (r.error === KEY_ERRORS.bad_url) setUrlError(r.error);   // про адрес — под полем адреса, остальное — внизу формы
      else setError(r.error);
      return;
    }
    if (r.data.secret) setShown({ kind: "secret", value: r.data.secret });
    else setNotice(clean ? "Адрес сохранён." : "Адрес убран: сообщения не отправляются.");
    await load();
  }

  async function rotate(revokeOld: boolean) {
    setBusy("secret");
    setError(null);
    setNotice(null);
    const r = await call<{ secret: string }>("/api/lk/webhook", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ revokeOld }) });
    setBusy(null);
    if (!r.ok) {
      setError(r.error);
      return;
    }
    setShown({ kind: "secret", value: r.data.secret });
    await load(true);
  }

  const active = data.keys.filter((k) => k.active).length;

  return (
    <div className="flex flex-col gap-6">
      {header}

      <section aria-label="Ключи для сайта" className="card flex flex-col gap-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <div role="heading" aria-level={2} className="text-md font-semibold text-primary">Ключи для сайта — по ним мы узнаём ваш сайт</div>
            <p className="mt-1 max-w-[65ch] text-sm text-tertiary">Ключ нужен сайту, чтобы отправлять планировки. Виден один раз — при создании: потерянный не вернуть, создайте новый.</p>
            <p className="mt-1 text-sm text-tertiary">Действующих ключей: {active} из {data.keysMax}</p>
          </div>
          <Button size="md" color="primary" onPress={() => setCreating(true)} isDisabled={active >= data.keysMax} className="w-full sm:w-auto">Создать ключ</Button>
        </div>
        {active >= data.keysMax && (
          <div role="status" className="rounded-lg border border-[var(--color-yellow-300)] bg-[var(--color-bg-warning-primary)] p-4">
            <p className="text-sm font-semibold text-primary">Новый ключ создать нельзя</p>
            <p className="mt-0.5 text-sm text-tertiary">Достигнут предел. Отзовите ненужный ключ или напишите нам — мы увеличим.</p>
          </div>
        )}
        {data.keys.length === 0 ? (
          <div className="rounded-lg bg-secondary p-4">
            <p className="text-sm font-semibold text-primary">Ключей пока нет</p>
            <p className="mt-0.5 text-sm text-tertiary">Создайте первый ключ и поставьте его в настройки сайта.</p>
          </div>
        ) : (
          <ul className="flex flex-col divide-y divide-secondary rounded-lg border border-secondary">
            {data.keys.map((k) => {
              const name = k.label ?? `Ключ от ${fmtCreated(k.createdAt)}`;
              return (
                <li key={k.id} className="flex flex-col gap-2 p-4 sm:flex-row sm:items-center sm:gap-4">
                  <div className="min-w-0 flex-1">
                    <p className={`break-words text-sm font-semibold ${k.active ? "text-primary" : "text-tertiary"}`}>{name}</p>
                    <p className="mt-0.5 break-words text-sm text-tertiary">
                      {k.hint && <span className="font-mono">{k.hint}<span aria-hidden> · </span></span>}
                      {k.hint ? "создан" : "Создан"} {fmtDate(k.createdAt)}
                      {k.staffId !== null && <span className="ml-2 inline-block"><Pill color="gray">{`Личный ключ${k.staffName ? ` · ${k.staffName}` : ""}`}</Pill></span>}
                      {k.testInLive && <span className="ml-2 inline-block"><Pill color="warning">Рабочий ключ (выдан на пробу) — можно оставить</Pill></span>}
                    </p>
                  </div>
                  <div className="flex items-center justify-between gap-4 sm:justify-end">
                    <span className="sm:w-28"><Pill color={k.active ? "success" : "gray"}>{k.active ? "Действует" : "Отозван"}</Pill></span>
                    <span className="flex min-h-11 w-24 items-center justify-end">
                      {k.active && <Button size="md" color="link-destructive" onPress={() => setRevoke({ id: k.id, label: name, service: k.service === true })} aria-label={`Отозвать ключ ${name}`}>Отозвать</Button>}
                    </span>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {active === 0 && data.keys.length > 0 && <p className="text-sm text-tertiary">Действующих ключей нет — сайт не сможет отправлять планировки.</p>}
      </section>

      <section aria-label="Сообщения о готовности" className="card flex flex-col gap-4">
        <div>
          <div role="heading" aria-level={2} className="text-md font-semibold text-primary">Сообщения о готовности</div>
          <p className="mt-1 max-w-[65ch] text-sm text-tertiary">Когда тур готов или задание не удалось, мы отправим сообщение на адрес вашего сайта. Пароль для сообщений нужен, чтобы ваш сайт проверял: сообщение правда от нас.</p>
        </div>
        <form
          noValidate
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (changed) void saveUrl();
          }}
        >
          <Input label="Адрес для сообщений" placeholder="https://example.com/remlab/webhook" value={url} onChange={(v) => { setUrl(v); setError(null); setUrlError(null); setNotice(null); }} isInvalid={!!urlProblem} hint={urlProblem ?? "Адрес на вашем сайте, куда слать сообщения «тур готов». Начинается с https://"} />
          <div className="flex flex-col gap-1">
            <span className="text-sm font-medium text-secondary">Пароль для сообщений</span>
            <span className="text-xs text-tertiary">По нему ваш сайт проверяет, что сообщение пришло от нас</span>
            {hasSecret ? (
              <>
                <p className="flex min-h-11 flex-wrap items-center gap-x-2 rounded-lg bg-secondary px-4 py-2 text-sm text-primary" aria-live="polite">
                  <span>{data.webhook.secretAt ? `Выдан ${fmtStamp(data.webhook.secretAt)}` : "Выдан раньше"}</span>
                  {data.webhook.secretHint && <span className="font-mono text-tertiary"><span aria-hidden className="hidden sm:inline">· </span>{data.webhook.secretHint}</span>}
                </p>
                {data.webhook.prevUntil && (
                  <p className="mt-1 self-start rounded-2xl bg-utility-yellow-50 px-3 py-1.5 text-sm font-medium text-utility-yellow-700 ring-1 ring-inset ring-utility-yellow-200">{`Прежний пароль работает до ${fmtCreated(data.webhook.prevUntil)} (по Москве)`}</p>
                )}
                <p className="max-w-[65ch] text-sm text-tertiary">Виден один раз — при выдаче. Потеряли — смените: прежний пароль ещё 24 часа действует.</p>
              </>
            ) : (
              <p className="max-w-[65ch] text-sm text-tertiary">Выдадим после сохранения адреса и покажем один раз.</p>
            )}
          </div>
          {error && <p role="alert" className="text-sm font-medium text-error-primary">{error}</p>}
          {notice && <p role="status" className="text-sm font-medium text-success-primary">{notice}</p>}
          <div className="flex flex-col gap-3 sm:flex-row">
            <Button type="submit" size="md" color="primary" isDisabled={!changed || clean === undefined} isLoading={busy === "url"} className="w-full sm:w-auto">{hasSecret ? "Сохранить адрес" : "Сохранить и выдать пароль"}</Button>
            {hasSecret && (
              <Button type="button" size="md" color="secondary" isDisabled={!hasUrl || changed} isLoading={busy === "secret"} onPress={() => setRotateUntil(fmtCreated(new Date(Date.now() + 24 * 3600_000).toISOString()))} className="w-full sm:w-auto">Сменить пароль сообщений</Button>
            )}
          </div>
        </form>
      </section>

      <ShownDialog shown={shown} onClose={() => setShown(null)} />
      <RotateSecretDialog
        until={rotateUntil}
        onClose={() => setRotateUntil(null)}
        onConfirm={(revokeOld) => {
          setRotateUntil(null);
          void rotate(revokeOld);
        }}
      />
      <NewKeyDialog
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(key) => {
          setCreating(false);
          setShown({ kind: "key", value: key });
          void load(true);
        }}
      />
      <RevokeKeyDialog
        target={revoke}
        onClose={() => setRevoke(null)}
        onDone={() => {
          setRevoke(null);
          void load(true);
        }}
      />
    </div>
  );
}
