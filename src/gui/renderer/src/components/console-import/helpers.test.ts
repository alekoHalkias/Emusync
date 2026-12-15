import { expect, test } from "vitest";
import { sanitizeFilename, setConsoleDefsForLayout, usesSharedSaveLayout } from "@/components/console-import/helpers";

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
