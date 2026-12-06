// Entry point for the import modal (#462): offers "Add console" (the
// existing single-console wizard, unchanged) or "Import library" (bulk
// folder-per-console import) before handing off to either one.
import { useState } from "react";
import type { ReactElement } from "react";
import ConsoleImport from "./ConsoleImport";
import LibraryImport from "./LibraryImport";
import PcGameModal from "./PcGameModal";
import { CloseIcon } from "./icons";
import Modal from "./Modal";

type Mode = "choice" | "console" | "library" | "pc";
type Props = { onClose: () => void; onImported: () => void };

export default function ImportWizard({ onClose, onImported }: Props): ReactElement {
  const [mode, setMode] = useState<Mode>("choice");

  if (mode === "console") return <ConsoleImport onClose={onClose} onImported={onImported} />;
  if (mode === "library") return <LibraryImport onClose={onClose} onImported={onImported} />;
  if (mode === "pc") return <PcGameModal onClose={onClose} onImported={onImported} />;

  return (
    <Modal size="md" onClose={onClose}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 16 }}>
          <h3 style={{ margin: 0 }}>Add games</h3>
          <button className="btn btn-ghost" aria-label="Close" onClick={onClose}><CloseIcon /></button>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <button
            className="btn btn-ghost"
            style={{ textAlign: "left", padding: "14px 16px" }}
            onClick={() => setMode("console")}
          >
            <div style={{ fontWeight: 600, marginBottom: 4 }}>Add console</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Pick one console, then an emulator, then the ROMs to import.
            </div>
          </button>
          <button
            className="btn btn-ghost"
            style={{ textAlign: "left", padding: "14px 16px" }}
            onClick={() => setMode("library")}
          >
            <div style={{ fontWeight: 600, marginBottom: 4 }}>Import library</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Point at a folder with one subfolder per console — scans, matches each
              folder to a console, and imports them one by one.
            </div>
          </button>
          <button
            className="btn btn-ghost"
            style={{ textAlign: "left", padding: "14px 16px" }}
            onClick={() => setMode("pc")}
          >
            <div style={{ fontWeight: 600, marginBottom: 4 }}>Add PC game</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              A standalone PC game or port: pick its executable and where it saves.
            </div>
          </button>
        </div>

        <div className="modal-actions">
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
        </div>
      </Modal>
  );
}
