"use client";

// Вход партнёра по телефону (владелец, TG 5225/5226): телефон → код из Телеграм-бота; второй способ — постоянный код из 6 цифр.
// Та же форма служит входом в «Админ» (`admin`, Z144, TG 5762): другие адреса запросов и два текста; ничего больше не отличается.
// Z4044 (план Астры №37, О3 «Вход»): форма СОБРАНА из общих шагов `components/lk/login/*` (телефон 033, код 034, постоянный код 035, бот 036) и общей модели
// состояний `lib/lk/login-state.ts` (031). Здесь остались только: рамка (знак, карточка), часы, и «обработчики» — запрос кода и проверка кода; у кабинета и у «Админ»
// они разные (адреса и тело запроса), шаги одни. Слова экрана живут в шагах и в `LOGIN_ERRORS`, не здесь. Состояния: «телефон», «код из Телеграма»,
// «подключите бота» (человек ещё не открывал бота), «постоянный код».
// Экран не выдаёт, подключён ли телефон: «неверный телефон или код» — одна фраза. Кнопка всегда активна: пустое поле — подсказка у поля.
// Дизайнер d1, круг 1 (24.12): на шаге кода — «Неверный код»; закрытый вход — не ошибка поля, а плашка со временем и неактивной кнопкой;
// бот открывается кнопкой; номер везде одного вида «+7 900 123-45-67»; вход сам на 6-й цифре.

import { useEffect, useReducer, useState } from "react";
import { BrandMark } from "@/components/lk/BrandMark";
import { BotStep } from "@/components/lk/login/BotStep";
import { CodeStep } from "@/components/lk/login/CodeStep";
import { PermanentStep } from "@/components/lk/login/PermanentStep";
import { PhoneStep, clock, phoneAfterBlur } from "@/components/lk/login/PhoneStep";
import { LK_BOT_LABEL } from "@/lib/lk/bot-name";
import { initialLoginState, reduceLogin, type LoginEvent, type LoginRequest, type LoginStep, type LoginWay } from "@/lib/lk/login-state";
import { normalizePhone } from "@/lib/lk/phone";

/** Запрос к серверу: статус и тело ответа (не JSON — пустой объект). Подменяется в тестах. */
export type LoginPost = (url: string, body: unknown) => Promise<{ status: number; json: Record<string, unknown> }>;

export const loginPost: LoginPost = async (url, body) => {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return { status: r.status, json: (await r.json().catch(() => ({}))) as Record<string, unknown> };
};

/** Ответ сервера не 200 → событие формы. Поля — как в ответе (`retryAfterSec`, `error: "locked"`); `way` — каким способом вводили код (для текста 401). */
function failedEvent(status: number, json: Record<string, unknown>, way: LoginWay | null, during: LoginRequest, now: number): LoginEvent {
  const retry = Number(json.retryAfterSec);
  return { type: "failed", status, now, retryAfterSec: Number.isFinite(retry) && retry > 0 ? retry : undefined, locked: json.error === "locked", way, during };
}

/**
 * Обработчик «запросить код в Телеграм» (шаг телефона и «Отправить код ещё раз»): у кабинета — `/api/lk/login`, у «Админ» — `/admin/enter` (`action: "request"`).
 * Ответ «ушёл» → шаг кода; «нужен бот» → шаг бота; «бота нет» → постоянный код (`botOff`); иначе — ошибка или закрытый вход.
 */
export async function requestCodeFlow(o: { admin: boolean; phoneText: string; post: LoginPost; now: () => number }): Promise<{ events: LoginEvent[]; botOff: boolean }> {
  try {
    const { status, json } = o.admin ? await o.post("/admin/enter", { action: "request", phone: o.phoneText }) : await o.post("/api/lk/login", { phone: o.phoneText });
    if (status === 200) {
      if (json.state === "sent") return { events: [{ type: "code-sent" }], botOff: false };
      if (json.state === "need_bot") return { events: [{ type: "need-bot" }], botOff: false };
      return { events: [{ type: "bot-off" }], botOff: true };
    }
    return { events: [failedEvent(status, json, null, "request", o.now())], botOff: false };
  } catch {
    return { events: [{ type: "network-error" }], botOff: false };
  }
}

/**
 * Обработчик «проверить код»: у кабинета — `/api/lk/login/verify` (и проверенный путь возврата `next`), у «Админ» — `/admin/enter` (`action: "verify"`).
 * Вход удался — `goto` (куда перейти), событий нет; иначе — событие ошибки или закрытого входа.
 */
export async function verifyCodeFlow(o: { admin: boolean; next: string | null; phoneText: string; code: string; way: LoginWay; post: LoginPost; now: () => number }): Promise<{ events: LoginEvent[]; goto: string | null }> {
  try {
    const { status, json } = o.admin
      ? await o.post("/admin/enter", { action: "verify", phone: o.phoneText, code: o.code, kind: o.way })
      : await o.post("/api/lk/login/verify", { phone: o.phoneText, code: o.code, kind: o.way, ...(o.next ? { next: o.next } : {}) });
    if (status === 200 && typeof json.next === "string") return { events: [], goto: json.next };
    return { events: [failedEvent(status, json, o.way, "check", o.now())], goto: null };
  } catch {
    return { events: [{ type: "network-error" }], goto: null };
  }
}

function Logo({ admin }: { admin: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <BrandMark className="size-7 text-md" />
      <span className="text-lg font-semibold text-primary">{admin ? "RemLab Админ" : "RemLab ЛК"}</span>
    </div>
  );
}

const CARD = "flex w-full max-w-[420px] flex-col gap-5 rounded-2xl border border-secondary bg-white p-6 shadow-xs sm:p-8";

export function LoginForm({ contact, botLink, admin = false, next = null }: { contact: string | null; botLink: string | null; admin?: boolean; /** Проверенный путь возврата после входа партнёра (`safeNext`); у «Админ» не используется. */ next?: string | null }) {
  const [s, dispatch] = useReducer(reduceLogin, initialLoginState);
  const [phoneText, setPhoneText] = useState("");
  const [code, setCode] = useState("");
  const [botOff, setBotOff] = useState(false);
  const [now, setNow] = useState(0);
  const ticking = s.resendIn > 0 || s.blockedUntil !== null;

  useEffect(() => {
    if (!ticking) return;
    const t = setInterval(() => {
      const n = Date.now();
      setNow(n);
      dispatch({ type: "tick", now: n });
    }, 1000);
    return () => clearInterval(t);
  }, [ticking]);

  const go = (step: LoginStep) => {
    setCode("");
    dispatch({ type: "go", step });
  };
  /** Правка поля убирает ошибку поля (как было в форме). */
  const clearError = () => {
    if (s.error !== null) dispatch({ type: "go", step: s.step });
  };

  /** Запросить код в Телеграм (`resend` — кнопка «Отправить код ещё раз»). Модель решает, можно ли слать: пустой и неверный номер, запрос в пути, закрытый вход — запрос не уходит. */
  async function requestCode(resend = false) {
    const ev: LoginEvent = resend ? { type: "resend", now: Date.now() } : { type: "submit-phone", phoneText, now: Date.now() };
    const after = reduceLogin(s, ev);
    dispatch(ev);
    if (!after.waiting || s.waiting) return;
    const r = await requestCodeFlow({ admin, phoneText, post: loginPost, now: Date.now });
    if (r.botOff) setBotOff(true);
    if (r.events.some((e) => e.type === "code-sent")) setCode("");
    setNow(Date.now());
    for (const e of r.events) dispatch(e);
  }

  /** Проверить код: `tg` — поле шага кода (принимает и постоянный), `perm` — шаг постоянного кода. */
  async function enter(way: LoginWay, value: string) {
    if (!normalizePhone(phoneText)) {
      dispatch({ type: "submit-phone", phoneText, now: Date.now() });   // номер неверный — ошибка поля номера, запрос не уходит
      return;
    }
    const ev: LoginEvent = { type: "submit-code", code: value, now: Date.now() };
    const after = reduceLogin(s, ev);
    dispatch(ev);
    if (!after.waiting || s.waiting) return;
    const r = await verifyCodeFlow({ admin, next, phoneText, code: value.trim(), way, post: loginPost, now: Date.now });
    if (r.goto !== null) {
      window.location.assign(r.goto);
      return;
    }
    setNow(Date.now());
    for (const e of r.events) dispatch(e);
  }

  const blockedAt = s.blockedUntil !== null ? clock(s.blockedUntil) : "";
  const step =
    s.step === "code" ? (
      <CodeStep
        state={s}
        now={now}
        phoneText={phoneText}
        botLabel={LK_BOT_LABEL}
        botLink={botLink}
        blockedAt={blockedAt}
        code={code}
        onCodeChange={(d) => {
          setCode(d);
          clearError();
        }}
        onSubmit={(c) => void enter("tg", c)}
        onResend={() => void requestCode(true)}
        onChangePhone={() => go("phone")}
        onPerm={() => go("perm")}
      />
    ) : s.step === "bot" ? (
      <BotStep state={s} now={now} botLabel={LK_BOT_LABEL} botLink={botLink} blockedAt={blockedAt} onReady={() => void requestCode()} onChangePhone={() => go("phone")} onPerm={() => go("perm")} />
    ) : s.step === "perm" ? (
      <PermanentStep
        state={s}
        now={now}
        botOff={botOff}
        phoneText={phoneText}
        onPhoneChange={(t) => {
          setPhoneText(t);
          clearError();
        }}
        code={code}
        onCodeChange={(d) => {
          setCode(d);
          clearError();
        }}
        onSubmit={(_phone, c) => void enter("perm", c)}
        onInvalid={(key) => dispatch(key === "emptyPhone" || key === "badPhone" ? { type: "submit-phone", phoneText, now: Date.now() } : { type: "submit-code", code, now: Date.now() })}
        onGetTg={() => go("phone")}
        contact={contact}
        blockedAt={blockedAt}
      />
    ) : (
      <PhoneStep
        admin={admin}
        state={s}
        now={now}
        phoneText={phoneText}
        onPhoneChange={(t) => {
          setPhoneText(t);
          clearError();
        }}
        onPhoneBlur={() => setPhoneText(phoneAfterBlur(phoneText))}
        onSubmit={() => void requestCode()}
        onPermanent={() => go("perm")}
        contact={contact}
      />
    );

  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
      <Logo admin={admin} />
      <div className={CARD}>{step}</div>
    </div>
  );
}
