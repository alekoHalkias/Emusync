import { existsSync, linkSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { renameGameFiles } from "./renameGameFiles";

let tmp: string;
beforeEach(() => { tmp = mkdtempSync(join(tmpdir(), "emusync-rename-")); });
afterEach(() => { rmSync(tmp, { recursive: true, force: true }); });

function write(...parts: string[]): string {
  const p = join(tmp, ...parts);
  mkdirSync(dirname(p), { recursive: true });
  writeFileSync(p, p);   // content = original path, so a moved file is identifiable
  return p;
}
const rename = (romPath: string, savePath: string, stateFolder = "") =>
  renameGameFiles({ romPath, savePath, stateFolder, newBase: "New Name", reorganize: false });

// Save folders named by the emulator (#764).
const PROFILE = "0123456789ABCDEF0123456789ABCDEF";
const TITLE_FOLDERS: [string, string][] = [
  ["Switch", `eden/nand/user/save/0000000000000000/${PROFILE}/01007EF00011E000`],
  ["Wii", "dolphin-emu/Wii/title/00010000/52534245/data"],
  ["PS3", "rpcs3/dev_hdd0/home/00000001/savedata/BLUS30443-SAVE"],
];

describe.each(TITLE_FOLDERS)("%s title folder", (_name, rel) => {
  test("stays in place when it exists", () => {
    const rom = write("roms", "Old.iso");
    const inside = write(rel, "save.bin");
    const save = join(tmp, rel);
    const res = rename(rom, save);
    expect(res).toMatchObject({ ok: true, newSavePath: save, newRomPath: join(tmp, "roms", "New Name.iso") });
    expect(readFileSync(inside, "utf-8")).toBe(inside);
    expect(existsSync(res.newRomPath)).toBe(true);
    expect(readdirSync(dirname(dirname(save)))).not.toContain("New Name");
  });

  test("not created yet: nothing is created and no other game's file is moved", () => {
    const rom = write("roms", "Old.iso");
    const save = join(tmp, rel);
    const root = dirname(dirname(save));
    // What the legacy search would look for: "<old rom name>." under the root and its subfolders.
    const others = [write(root.slice(tmp.length), "Old."), write(root.slice(tmp.length), "other", "Old.")];
    expect(rename(rom, save)).toMatchObject({ ok: true, newSavePath: save });
    for (const o of others) expect(readFileSync(o, "utf-8")).toBe(o);
    expect(readdirSync(root).sort()).toEqual(["Old.", "other"]);
  });

  // The Browse button in game settings picks a file, so the path can point inside the folder.
  test("a file inside it stays in place", () => {
    const rom = write("roms", "Old.iso");
    const save = write(rel, "save.bin");
    expect(rename(rom, save)).toMatchObject({ ok: true, newSavePath: save });
    expect(readFileSync(save, "utf-8")).toBe(save);
  });
});

test("a title folder outside the known trees stays in place", () => {
  const save = join(tmp, "custom", "profile", "01007EF00011E000");
  const inside = write("custom", "profile", "01007EF00011E000", "save.bin");
  expect(rename(write("roms", "Old.nsp"), save).newSavePath).toBe(save);
  expect(existsSync(inside)).toBe(true);
});

describe("per-game saves", () => {
  test("save file and state files are renamed with the game", () => {
    const rom = write("roms", "Old.gba");
    const save = write("saves", "Old", "Old.srm");
    const state = write("states", "Old", "Old.state1");
    const res = rename(rom, save, dirname(state));
    expect(res).toMatchObject({
      ok: true, newSavePath: join(tmp, "saves", "New Name", "New Name.srm"), newStateFolder: join(tmp, "states", "New Name"),
    });
    expect(readFileSync(res.newSavePath, "utf-8")).toBe(save);
    expect(readFileSync(join(res.newStateFolder, "New Name.state1"), "utf-8")).toBe(state);
    expect(existsSync(save)).toBe(false);
  });

  test.each([["flat", ["Old.srm"]], ["core folder", ["mGBA", "Old.srm"]]])(
    "a missing save is migrated from the legacy %s location", (_n, legacy) => {
      const old = write("saves", ...legacy);
      const res = rename(write("roms", "Old.gba"), join(tmp, "saves", "Old", "Old.srm"));
      expect(res.newSavePath).toBe(join(tmp, "saves", "New Name", "New Name.srm"));
      expect(readFileSync(res.newSavePath, "utf-8")).toBe(old);
    });

  test("a save that does not exist anywhere still gets the new path", () => {
    expect(rename(write("roms", "Old.gba"), join(tmp, "saves", "Old", "Old.srm")).newSavePath)
      .toBe(join(tmp, "saves", "New Name", "New Name.srm"));
  });

  test("an existing save file without an extension is still renamed", () => {
    const save = write("saves", "Old", "Old");
    const res = rename(write("roms", "Old.gba"), save);
    expect(res.newSavePath).toBe(join(tmp, "saves", "New Name", "New Name"));
    expect(readFileSync(res.newSavePath, "utf-8")).toBe(save);
  });
});

describe("existing files are never replaced (#775)", () => {
  const read = (p: string) => readFileSync(p, "utf-8");

  test.each([
    ["ROM", ["roms", "New Name.gba"]],
    ["save", ["saves", "New Name", "New Name.srm"]],
    ["state", ["states", "New Name", "New Name.state1"]],
  ])("a taken %s name stops the whole rename", (_n, taken) => {
    const rom = write("roms", "Old.gba");
    const save = write("saves", "Old", "Old.srm");
    const state = write("states", "Old", "Old.state1");
    const other = write(...taken);
    const res = rename(rom, save, dirname(state));
    expect(res).toMatchObject({ ok: false, newRomPath: rom, newSavePath: save, newStateFolder: dirname(state) });
    expect(res.error).toContain("already exists");
    for (const f of [rom, save, state, other]) expect(read(f)).toBe(f);
  });

  test("a taken second ROM copy stops the whole rename", () => {
    const rom = write("net", "Old.gba"), copy = write("roms", "Old.gba"), other = write("roms", "New Name.gba");
    const res = renameGameFiles({ romPath: rom, savePath: "", stateFolder: "", newBase: "New Name", reorganize: false, secondaryRomPath: copy });
    expect(res.ok).toBe(false);
    for (const f of [rom, copy, other]) expect(read(f)).toBe(f);
  });

  test("a legacy state does not replace the current one", () => {
    const current = write("states", "Old", "Old.state1");
    const legacy = write("states", "mGBA", "Old.state1");
    const res = rename(write("roms", "Old.gba"), "", dirname(current));
    expect(read(join(res.newStateFolder, "New Name.state1"))).toBe(current);
    expect(read(legacy)).toBe(legacy);
  });

  test("a legacy save does not replace a save already at the new name", () => {
    const legacy = write("saves", "Old.srm");
    const existing = write("saves", "New Name", "New Name.srm");
    const res = rename(write("roms", "Old.gba"), join(tmp, "saves", "Old", "Old.srm"));
    expect(res).toMatchObject({ ok: true, newSavePath: existing });
    expect(read(existing)).toBe(existing);
    expect(read(legacy)).toBe(legacy);
  });

  test("the same file under both names is not a conflict", () => {
    const rom = write("roms", "Old.gba");
    linkSync(rom, join(tmp, "roms", "New Name.gba"));   // how a case-only rename looks on a case-insensitive disk
    expect(rename(rom, "").ok).toBe(true);
  });
});

describe("flat saves stay in their folder (#775)", () => {
  test.each([["saves root", ["retroarch", "saves"]], ["custom root", ["retroarch", "battery"]]])("%s", (_n, root) => {
    const save = write(...root, "Old.srm");
    const res = rename(write("roms", "gba", "Old.gba"), save);
    expect(res.newSavePath).toBe(join(tmp, ...root, "New Name.srm"));
    expect(readFileSync(res.newSavePath, "utf-8")).toBe(save);
    expect(readdirSync(join(tmp, "retroarch"))).toEqual([root[1]]);
  });

  test("a save in a core folder still moves to its own folder under the saves root", () => {
    const res = rename(write("roms", "Old.gba"), write("saves", "mGBA", "Old.srm"));
    expect(res.newSavePath).toBe(join(tmp, "saves", "New Name", "New Name.srm"));
  });

  test("a folder named after the ROM's folder is per-game", () => {
    const res = rename(write("roms", "Old Game", "Old.gba"), write("custom", "Old Game", "Old.srm"));
    expect(res.newSavePath).toBe(join(tmp, "custom", "New Name", "New Name.srm"));
  });
});
