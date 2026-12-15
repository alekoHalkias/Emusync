import { expect, test } from "vitest";
import { dedupeAndLink, sanitizeFilename, setConsoleDefsForLayout, usesSharedSaveLayout } from "@/components/console-import/helpers";
import type { RomEntry } from "@/components/console-import/types";

test("sanitizeFilename drops illegal characters and trailing dots", () => {
  expect(sanitizeFilename('Ratchet & Clank: Up  Your "Arsenal"...')).toBe("Ratchet & Clank Up Your Arsenal");
  expect(sanitizeFilename("a/b\\c")).toBe("abc");
  // Nothing left after cleaning: keep the title, never a blank filename.
  expect(sanitizeFilename("???")).toBe("???");
});

test("usesSharedSaveLayout uses the fallback list until console defs load", () => {
  expect(usesSharedSaveLayout("PS2")).toBe(true);
  expect(usesSharedSaveLayout("Switch")).toBe(false);
  setConsoleDefsForLayout([{ key: "ps2", label: "PlayStation 2", abbr: "PS2", sharedMemcard: false }]);
  expect(usesSharedSaveLayout("PS2")).toBe(false);
});

test("dedupeAndLink only matches games of the console being imported (#763)", () => {
  const rom = { name: "Tetris", romPath: "/roms/nes/Tetris.nes", romFileName: "tetris" } as RomEntry;
  const game = (console: string, rom_path = "") => ({ slug: "tetris", name: "Tetris", console, rom_path });

  // On another console, configured here or not: a new game.
  for (const gb of [game("GB", "/roms/gb/Tetris.gb"), game("GB")])
    expect(dedupeAndLink([rom], [gb], "NES")).toEqual({ roms: [rom], skipCount: 0 });
  // On this console: linked, or skipped once it is set up here.
  expect(dedupeAndLink([rom], [game("nes")], "NES").roms[0].linkedSlug).toBe("tetris");
  expect(dedupeAndLink([rom], [game("NES", "/other/Tetris.nes")], "NES").skipCount).toBe(1);
  // The very same file is already imported, whatever console it is under.
  expect(dedupeAndLink([rom], [game("", rom.romPath)], "NES").skipCount).toBe(1);
});
