// Реестр пайплайнов/сценариев (ADR-0013). Декларативное описание пути: какие шаги, какая модель,
// какой промпт. Сейчас исполнение шагов — в оркестраторе (generation-job); реестр даёт версию пути
// в лог и точку расширения: новый сценарий (или смена модели Nano→GPT→ControlNet) = новая запись тут
// + провайдер под шаг. Меняешь состав/модель/промпт шага → бампни version.

export type PipelineStepDef = {
  name: string;
  kind: "vision" | "image" | "text";
  provider: string; // логический id провайдера под шаг
  promptId: string;
};

export type PipelineDef = {
  id: string;
  version: string;
  title: string;
  steps: PipelineStepDef[];
};

export const DEFAULT_PIPELINE = "preview-v2";

export const PIPELINES: Record<string, PipelineDef> = {
  // v1 — старый одношаговый путь (analyze+restyle+ideas за раз). Оставлен для истории трейсов.
  "preview-v1": {
    id: "preview-v1",
    version: "v1",
    title: "Превью: анализ фото → restyle в стиле → идеи",
    steps: [
      { name: "analyze", kind: "vision", provider: "gemini", promptId: "room-analysis" },
      { name: "restyle", kind: "image", provider: "gemini", promptId: "restyle" },
      { name: "ideas", kind: "text", provider: "gemini", promptId: "ideas" },
    ],
  },
  // v2 — интерактивный флоу: analyze вынесен в отдельный пред-шаг (выбор пользователя), «генерация» =
  // restyle по выбору пользователя + идеи (план interactive-object-selection).
  "preview-v2": {
    id: "preview-v2",
    version: "v2",
    title: "Превью v2: restyle по выбору пользователя → идеи (analyze — отдельный пред-шаг)",
    steps: [
      { name: "restyle", kind: "image", provider: "gemini", promptId: "restyle" },
      { name: "ideas", kind: "text", provider: "gemini", promptId: "ideas" },
    ],
  },
  // /try путём Этажей (план try-skvoznoy-02, С1): шаги пишет воркер DEV выгрузкой в конце задания (`lib/trial/repo-trace.ts`), не рекордер.
  // Шаг = вызов модели; разбор слов человека — только если код `listing.py` разобрал не всё; агент — по подписке ($0).
  "try-etazhi": {
    id: "try-etazhi",
    version: "s1",
    title: "/try: подписи листа → таблица комнат (Э2, «Далее») → агент Этажей → сторож",
    steps: [
      { name: "try_labels5", kind: "vision", provider: "vercel-gateway", promptId: "labels5" },
      { name: "try_labels6", kind: "vision", provider: "vercel-gateway", promptId: "labels6-try" },
      { name: "try_razbor_teksta", kind: "text", provider: "vercel-gateway", promptId: "razbor" },
      { name: "try_agent", kind: "vision", provider: "claude-subscription", promptId: "etazhi-agent" },
    ],
  },
};

export function getPipeline(id: string = DEFAULT_PIPELINE): PipelineDef {
  return PIPELINES[id] ?? PIPELINES[DEFAULT_PIPELINE]!;
}
