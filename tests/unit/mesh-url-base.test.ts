import { afterEach, describe, expect, it } from "vitest";

import { meshUrl, RUNTIME_BASE, setRuntimeMeshes } from "@/lib/configurator/mesh-url";

describe("meshUrl: своя папка копий у записи", () => {
  afterEach(() => setRuntimeMeshes({}));

  it("запись с base отдаёт копии из своей папки, без base — из боевой", () => {
    setRuntimeMeshes({
      own: { size: 10, "size-lite": 5, src_sha: "a", base: "/test/x/rt/" },
      prod: { size: 10 },
    });
    expect(meshUrl("own")).toBe("/test/x/rt/own.glb?v=a");
    expect(meshUrl("own", undefined, true)).toBe("/test/x/rt/own-lite.glb");
    expect(meshUrl("prod")).toBe(`${RUNTIME_BASE}prod.glb`);
  });
});
