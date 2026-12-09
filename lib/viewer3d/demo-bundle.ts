// Вход бандла движка сцены для статической страницы демо (план demo-01 п.1): `tools/flat3d/build-scene-bundle.mjs`
// собирает его ES-модулем `lib/scene.<версия>.js` рядом с демо, страница грузит его `import()`. Демо остаётся одним html без
// сборки (ADR-0158); `/flat` берёт тот же исходник через Next — версия движка у обоих одна (`build` = отпечаток входов).

declare const __ENGINE_BUILD__: string;

export const build: string = typeof __ENGINE_BUILD__ === "string" ? __ENGINE_BUILD__ : "dev";
export { carrierWhere, createDemoScene, liveApartment, sceneAssetUrls, sceneMeshUrls, wallArtWhere } from "@/lib/viewer3d/demo-scene";
// вся квартира тура одной сценой: виды «Сверху» и «Аксонометрия», нажатие на комнату (T-20261209-04 п.9)
export { createFlatScene, tourApartment } from "@/lib/viewer3d/flat-scene";
// куда идёт деньга выбора (сертификат / доплата застройщику / цена квартиры) — то же ядро, что у /flat (demo-06)
export { settle } from "@/lib/configurator/settlement";
export { setDoorLeafDeg } from "@/lib/viewer3d/opening-ir";
// площади комнат: пересчёт примерных при правке на 2D (Н7, a5 Н8) — страница берёт из бандла по требованию
export { editArea, recalcApprox } from "@/lib/trial/areas-approx";
