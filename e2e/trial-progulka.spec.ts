import { promises as fs, readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

// TG 3361: «Развернуться», нажатая сразу после появления, не теряет поворот. Настоящий адаптер pokaz-vid.js в рамке, вместо 3D —
// подставная сцена, которая ведёт себя как боевая: шаг длится 6 с и, пока идёт, сам держит взгляд по пути (любой поворот перетирает).
const SCENA = (shirinaSm: number) => `<!doctype html><meta charset="utf-8"><body style="margin:0">
<div id="shot" class="on"><canvas id="kadr" style="display:block;width:390px;height:700px"></canvas></div>
<script>
  var cur = 0, items = [], D = {rooms_geo: {r: {w: ${shirinaSm}, d: 400}}}, VW = {mode: "walk", sel: null}, vzglyad = 0, shag = null, doshel = false;
  function allVariants() { return [{id: "r"}]; }
  function roomIdOf() { return "r"; }
  function skuOf() { return null; }
  var LIVE = {state: "ready", scene: {turn: function (d) { vzglyad += d; }, itemAt: function () { return -1; },
    pose: function () { return {x: cam.position.x * 100, y: 200, yaw: 90}; }}};   // см и курс как у вьюера: 90 — взгляд к +x, комната 0…ширина по x
</script>
<script>
  // кадры раз в ?kadr мс, таймеры идут как обычно — так выглядит перегруженный телефон
  var ochered = [];
  window.requestAnimationFrame = function (f) { return ochered.push(f); };
  setInterval(function () { ochered.splice(0).forEach(function (f) { f(performance.now()); }); }, +new URLSearchParams(location.search).get("kadr"));
</script>
<script src="/pokaz-vid.js"></script>
<script>
  var el = document.getElementById("kadr");
  var cam = {isPerspectiveCamera: true, aspect: 390 / 700, position: {x: 0, y: 1.6, z: 0}, matrixWorld: {elements: new Array(16).fill(0)}};
  var risovalka = {domElement: el, setClearColor: function () {}, render: function () {}};
  window.__THREE_DEVTOOLS__.dispatchEvent(new CustomEvent("observe", {detail: risovalka}));
  el.addEventListener("pointerup", function () { shag = performance.now(); });
  (function kadrovka() {
    if (shag !== null && !doshel) {
      var dolya = Math.min(1, (performance.now() - shag) / 6000);
      cam.position.x = 5 * dolya;
      vzglyad = 0;                       // на ходу взгляд ведёт сам шаг
      doshel = dolya === 1;
    }
    risovalka.render(null, cam);
    requestAnimationFrame(kadrovka);
  })();
</script>`;

// Правило «только у стены» (владелец TG 6070/6275) читает адаптер из `razvernutsya-u-steny.json`; сборка вставляет его вместо /*RAZV*/null.
const PRAVILO = JSON.stringify(Object.fromEntries(Object.entries(JSON.parse(readFileSync("tools/scout/rules/razvernutsya-u-steny.json", "utf8")) as Record<string, unknown>)
  .filter(([k]) => !k.startsWith("_"))));

// Шаг длится 6 с и кончается в x = 500 см, курс к +x. Ширина комнаты 560 — впереди стена в 60 см, сзади 500 (кнопка есть);
// ширина 1000 — впереди 500 см (середина комнаты, кнопки нет).
async function proyti(page: Page, kadr: number, shirinaSm: number) {
  const adapter = (await fs.readFile("tools/etazhi-stranica/pokaz-vid.js", "utf8")).replace("/*RAZV*/null", () => PRAVILO);
  await page.route("http://progulka.test/**", async (route) => {
    const put = new URL(route.request().url()).pathname;
    if (put === "/pokaz-vid.js") return route.fulfill({ contentType: "text/javascript; charset=utf-8", body: adapter });
    const body = put === "/scena" ? SCENA(shirinaSm) : `<!doctype html><iframe src="/scena?embed=1&kadr=${kadr}" style="width:390px;height:700px;border:0"></iframe>`;
    return route.fulfill({ contentType: "text/html; charset=utf-8", body });
  });
  await page.goto("http://progulka.test/");
  const ramka = page.frameLocator("iframe");
  const scena = page.frames().find((f) => f.url().includes("/scena"))!;
  await scena.waitForFunction("document.querySelector('canvas') && performance.now() > 500");
  await ramka.locator("#kadr").click({ position: { x: 100, y: 500 } });
  return { ramka, scena };
}

for (const kadr of [16, 1400]) test(`прогулка у стены, кадр раз в ${kadr} мс: «Развернуться», нажатая как только появилась, разворачивает взгляд (TG 3361)`, async ({ page }) => {
  const { ramka, scena } = await proyti(page, kadr, 560);
  await ramka.locator(".pokaz-razv.on button").first().click();
  await scena.waitForFunction("doshel");
  await page.waitForTimeout(2 * kadr);
  expect(await scena.evaluate("vzglyad")).toBe(180);
});

test("прогулка в середине комнаты: кнопки «Развернуться» нет (стена дальше 1 м)", async ({ page }) => {
  const { ramka, scena } = await proyti(page, 16, 1000);
  await scena.waitForFunction("doshel");
  await page.waitForTimeout(1500);                              // кнопка показывается сразу, как шаг кончился (и гаснет через 2 с)
  await expect(ramka.locator(".pokaz-razv.on button")).toHaveCount(0);
  expect(await scena.evaluate("vzglyad")).toBe(0);
});
