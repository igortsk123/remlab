// Z177 · зона Г (авторизованный редактор /try): чистые куски без базы — какие задания редактируемые, кто что может, ссылка редактора по сессии. Живая база — z177-g-redaktor-db.test.ts.
import { describe, expect, it } from "vitest";
import { agentLinkOf, emitPublishedByConfirm, mayEdit, type AgentActor, type AgentLinkDeps, type EditJob } from "@/lib/trial/agent-link";
import { tryLoginOn } from "@/lib/trial/agent-switch";
import { editKeyHash } from "@/lib/trial/edit-key";
import { isEditableJob } from "@/lib/trial/open-id";
import { editorGate, type EditorGateDeps, type StaffNow } from "@/lib/trial/editor-gate";

const ID = "Z177gEditor01234567890";
const K = "AgentKey_0123456789-ab";
const job = (over: Partial<EditJob> = {}): EditJob => ({
  id: ID, status: "done", partner_id: "acme", source_channel: "try", created_by_staff_id: 7, edit_key_hash: editKeyHash(K), edit_key_enc: "box",
  revoked: false, past_term: false, legacy: false, ...over,
});
const admin: AgentActor = { partnerId: "acme", staffId: 1, role: "admin" };
const own: AgentActor = { partnerId: "acme", staffId: 7, role: "agent" };
const other: AgentActor = { partnerId: "acme", staffId: 8, role: "agent" };
const acc: AgentActor = { partnerId: "acme", staffId: 9, role: "accountant" };
const alien: AgentActor = { partnerId: "other-co", staffId: 7, role: "admin" };

type Ev = { name: string; fields: unknown };
function deps(j: EditJob | undefined, over: Partial<AgentLinkDeps> = {}): { d: AgentLinkDeps; events: Ev[] } {
  const events: Ev[] = [];
  return { events, d: { load: async () => j, openKey: () => K, boxOn: () => true, emit: async (name, fields) => { events.push({ name, fields }); }, ...over } };
}

describe("Z177 Г: что такое редактируемое задание", () => {
  it("партнёрское задание канала lk и try — да; api, public, без канала и не партнёрское — нет", () => {
    expect(isEditableJob({ partner_id: "acme", source_channel: "lk" })).toBe(true);
    expect(isEditableJob({ partner_id: "acme", source_channel: "try" })).toBe(true);
    for (const c of ["api", "public", "", null, undefined, "LK", "lk "]) expect(isEditableJob({ partner_id: "acme", source_channel: c })).toBe(false);
    expect(isEditableJob({ partner_id: null, source_channel: "try" })).toBe(false);
    expect(isEditableJob({ source_channel: "lk" })).toBe(false);
    expect(isEditableJob({ partner_id: "acme", source_channel: "lk", legacy: true })).toBe(false);      // старое задание до миграции 095 (п. 3)
    expect(isEditableJob({ partner_id: "acme", source_channel: "try", legacy: false })).toBe(true);
  });
  it("выключатель входа — один: TRY_LOGIN=1 сам по себе включает; PARTNER_API его не включает (решение директора №2, п. 1)", () => {
    expect(tryLoginOn({ PARTNER_API: "1", TRY_LOGIN: "1" })).toBe(true);
    expect(tryLoginOn({ TRY_LOGIN: "1" })).toBe(true);
    expect(tryLoginOn({ PARTNER_API: "1" })).toBe(false);
    expect(tryLoginOn({ PARTNER_API: "1", TRY_LOGIN: "0" })).toBe(false);
    expect(tryLoginOn({})).toBe(false);
  });
});

describe("Z177 Г: кто может править задание", () => {
  const j = { partner_id: "acme", created_by_staff_id: 7 };
  it("админ компании — любое её задание; агент — только своё; бухгалтер — нет; чужая компания — «нет такого»", () => {
    expect(mayEdit(admin, j)).toBe("ok");
    expect(mayEdit(own, j)).toBe("ok");
    expect(mayEdit(other, j)).toBe("forbidden");
    expect(mayEdit(acc, j)).toBe("forbidden");
    expect(mayEdit(alien, j)).toBe("none");
    expect(mayEdit(admin, { partner_id: null, created_by_staff_id: null })).toBe("none");
  });
  it("агент без номера сотрудника и задание без автора не совпадают (null ≠ null)", () => {
    expect(mayEdit({ partnerId: "acme", staffId: null, role: "agent" }, { partner_id: "acme", created_by_staff_id: null })).toBe("forbidden");
  });
});

describe("Z177 Г: ссылка редактора по сессии", () => {
  it("свой агент и админ получают /try/<id>?k=…; событие agent.open_editor без ключа", async () => {
    for (const who of [own, admin]) {
      const { d, events } = deps(job());
      expect(await agentLinkOf(ID, who, d)).toEqual({ ok: true, url: `/try/${ID}?k=${K}` });
      expect(events.map((e) => e.name)).toEqual(["agent.open_editor"]);
      expect(JSON.stringify(events)).not.toContain(K);                           // ключ в события не попадает
      expect(events[0]!.fields).toMatchObject({ partnerId: "acme", staffId: who.staffId, jobId: ID, channel: "try" });
    }
  });
  it("отказы: чужой агент и бухгалтер 403; чужая компания и нет задания и кривой номер 404; события нет", async () => {
    const cases: [AgentActor, EditJob | undefined, string, number, string][] = [
      [other, job(), ID, 403, "forbidden"], [acc, job(), ID, 403, "forbidden"], [alien, job(), ID, 404, "not_found"],
      [own, undefined, ID, 404, "not_found"], [own, job(), "short", 404, "not_found"],
    ];
    for (const [who, j, id, status, error] of cases) {
      const { d, events } = deps(j);
      expect(await agentLinkOf(id, who, d)).toEqual({ ok: false, status, error });
      expect(events).toEqual([]);
    }
  });
  it("канал api — 409 not_editable; снято партнёром, срок вышел, expired — 410", async () => {
    expect(await agentLinkOf(ID, admin, deps(job({ source_channel: "api" })).d)).toEqual({ ok: false, status: 409, error: "not_editable" });
    expect(await agentLinkOf(ID, admin, deps(job({ source_channel: null })).d)).toEqual({ ok: false, status: 409, error: "not_editable" });
    for (const over of [{ revoked: true }, { past_term: true }, { status: "expired" }]) {
      const { d, events } = deps(job(over));
      expect(await agentLinkOf(ID, own, d)).toEqual({ ok: false, status: 410, error: "gone" });
      expect(events).toEqual([]);
    }
  });
  it("нет секрета шифра — 503 keys_not_configured; нет шифра в задании — 409 not_saved (ключ НЕ перевыпускается); чужой ключ — 503 no_secret", async () => {
    expect(await agentLinkOf(ID, own, deps(job(), { boxOn: () => false }).d)).toEqual({ ok: false, status: 503, error: "keys_not_configured" });
    expect(await agentLinkOf(ID, own, deps(job({ edit_key_enc: null })).d)).toEqual({ ok: false, status: 409, error: "not_saved" });
    expect(await agentLinkOf(ID, own, deps(job({ edit_key_hash: null })).d)).toEqual({ ok: false, status: 409, error: "not_saved" });
    expect(await agentLinkOf(ID, own, deps(job(), { openKey: () => null }).d)).toEqual({ ok: false, status: 503, error: "no_secret" });
    expect(await agentLinkOf(ID, own, deps(job(), { openKey: () => "x".repeat(22) }).d)).toEqual({ ok: false, status: 503, error: "no_secret" });
  });
  it("порядок проверок: чужому о состоянии задания не сообщаем — снятое задание чужой компании «не найдено», чужого агента — 403", async () => {
    expect(await agentLinkOf(ID, alien, deps(job({ revoked: true, source_channel: "api" })).d)).toEqual({ ok: false, status: 404, error: "not_found" });
    expect(await agentLinkOf(ID, other, deps(job({ revoked: true })).d)).toEqual({ ok: false, status: 403, error: "forbidden" });
  });
});

describe("Z177 Г: права при каждом обращении (editorGate)", () => {
  const staff = (actor: AgentActor, o: Partial<StaffNow> = {}): StaffNow => ({ actor, active: true, companyStopped: false, ...o });
  const gate = (j: EditJob | undefined, s: StaffNow | null, method = "POST"): Promise<Response | null> => {
    const deps: EditorGateDeps = { load: async () => j, staff: async () => s };
    return editorGate(new Request("http://app/api/trial/x/confirm", { method }), ID, deps);
  };
  const withLogin = async <T,>(on: boolean, f: () => Promise<T>): Promise<T> => {
    const was = process.env.TRY_LOGIN;
    if (on) process.env.TRY_LOGIN = "1"; else delete process.env.TRY_LOGIN;
    try { return await f(); } finally { if (was === undefined) delete process.env.TRY_LOGIN; else process.env.TRY_LOGIN = was; }
  };
  const code = async (r: Response | null): Promise<number | null> => (r ? r.status : null);

  it("выключено — не смотрит ни базу, ни сессию", () => withLogin(false, async () => {
    let touched = 0;
    const deps: EditorGateDeps = { load: async () => { touched++; return job(); }, staff: async () => { touched++; return null; } };
    expect(await editorGate(new Request("http://app/x", { method: "POST" }), ID, deps)).toBeNull();
    expect(touched).toBe(0);
  }));
  it("обычное задание /try (без партнёра), api и legacy — не здесь (пускает как раньше; закрытые закрывает openTrialId)", () => withLogin(true, async () => {
    for (const j of [undefined, job({ partner_id: null }), job({ source_channel: "api" }), job({ legacy: true })]) expect(await gate(j, null)).toBeNull();
  }));
  it("нет входа — 401; сотрудник остановлен — 403 и чтение тоже; чужая компания — 404", () => withLogin(true, async () => {
    expect(await code(await gate(job(), null))).toBe(401);
    expect(await code(await gate(job(), staff(own, { active: false }), "GET"))).toBe(403);
    expect(await code(await gate(job(), staff(alien)))).toBe(404);
  }));
  it("свой агент и админ — пускает; чужой агент и бухгалтер — 403 (даже с верным ключом правки)", () => withLogin(true, async () => {
    expect(await gate(job(), staff(own))).toBeNull();
    expect(await gate(job(), staff(admin))).toBeNull();
    expect(await code(await gate(job(), staff(other)))).toBe(403);
    expect(await code(await gate(job(), staff(acc)))).toBe(403);
  }));
  it("компания остановлена: чтение (GET) — можно, любая правка — 403 company_stopped", () => withLogin(true, async () => {
    expect(await gate(job(), staff(own, { companyStopped: true }), "GET")).toBeNull();
    for (const m of ["POST", "PUT", "PATCH", "DELETE"]) {
      const r = await gate(job(), staff(own, { companyStopped: true }), m);
      expect(r?.status).toBe(403);
      expect(await r!.json()).toMatchObject({ ok: false, error: "company_stopped" });
    }
  }));
  it("права сверяются при КАЖДОМ запросе: тот же ключ и та же ссылка, но сотрудника остановили — второй запрос уже отказ", () => withLogin(true, async () => {
    let s: StaffNow | null = staff(own);
    const deps: EditorGateDeps = { load: async () => job(), staff: async () => s };
    const call = () => editorGate(new Request("http://app/x", { method: "POST" }), ID, deps);
    expect(await call()).toBeNull();
    s = staff(own, { active: false });
    expect((await call())?.status).toBe(403);
  }));
});

describe("Z177 Г: событие «ссылка покупателя открыта»", () => {
  it("только для редактируемого партнёрского задания; ошибка приёмника ответ не роняет", async () => {
    const got: Ev[] = [];
    const emit: AgentLinkDeps["emit"] = async (name, fields) => { got.push({ name, fields }); };
    await emitPublishedByConfirm(ID, async () => job(), emit);
    await emitPublishedByConfirm(ID, async () => job({ source_channel: "api" }), emit);
    await emitPublishedByConfirm(ID, async () => undefined, emit);
    expect(got).toEqual([{ name: "tour.published", fields: { partnerId: "acme", staffId: 7, jobId: ID, channel: "try", detail: { by: "confirm" } } }]);
    await expect(emitPublishedByConfirm(ID, async () => { throw new Error("db down"); }, emit)).resolves.toBeUndefined();
    await expect(emitPublishedByConfirm(ID, async () => job(), async () => { throw new Error("sink down"); })).resolves.toBeUndefined();
  });
});
