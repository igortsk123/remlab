import { readFileSync } from "node:fs";

// Z4044 (план Астры №37): форма входа собрана из общих шагов — слова и разметка экрана теперь живут в `components/lk/login/*.tsx`,
// а `components/lk/LoginForm.tsx` держит рамку и обработчики запросов. Тесты, которые сверяют слова с «исходником экрана», читают через этот помощник:
// экран = форма + все шаги. Тест на слово не должен зависеть от того, в каком из этих файлов оно лежит.

export const LOGIN_FORM_FILE = "components/lk/LoginForm.tsx";
export const LOGIN_STEP_FILES = {
  phone: "components/lk/login/PhoneStep.tsx",
  code: "components/lk/login/CodeStep.tsx",
  bot: "components/lk/login/BotStep.tsx",
  perm: "components/lk/login/PermanentStep.tsx",
} as const;

export type LoginStepName = keyof typeof LOGIN_STEP_FILES;

/** Исходник одного шага. */
export const loginStepSource = (step: LoginStepName): string => readFileSync(LOGIN_STEP_FILES[step], "utf8");

/** Исходник рамки и обработчиков (`LoginForm.tsx`). */
export const loginFormSource = (): string => readFileSync(LOGIN_FORM_FILE, "utf8");

export const LOGIN_STATE_FILE = "lib/lk/login-state.ts";

/** Весь экран входа одним текстом: форма, шаги телефон, код, бот, постоянный код и модель состояний (в ней слова ошибок). */
export const loginScreenSource = (): string =>
  [loginFormSource(), ...(Object.keys(LOGIN_STEP_FILES) as LoginStepName[]).map(loginStepSource), readFileSync(LOGIN_STATE_FILE, "utf8")].join("\n");
