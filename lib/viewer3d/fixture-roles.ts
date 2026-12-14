// Виды, у которых есть свой рисунок кодом (`kits/fixtures.ts`); список — данными, его же читает сборка тура на Python.
import data from "@/data/flat3d/fixture-roles.json";

const ROLES: ReadonlySet<string> = new Set(Object.values(data.roles).flat());
export const TABLE_ROLES: ReadonlySet<string> = new Set(data.roles["стол"]);

/** Номер предмета в роли («унитаз 2») не мешает. */
export const isFixtureRole = (role: string): boolean => ROLES.has(role.replace(/\s+\d+$/, ""));
