// "Add PC game" (#759): a standalone PC game or port has no ROM and no emulator.
// Its executable is stored as rom_path (so Play gating, the missing-file badge and
// Add to Steam work unchanged), the launch command defaults to `%ROM%`, and the
// save is a hand-picked file or folder synced like any other save.
import { useState } from "react";
import type { ReactElement } from "react";
import { addGame, setGameDevice } from "../api";
import { CloseIcon, FolderIcon } from "./icons";
import Modal from "./Modal";

const emusync = window.emusync;
const PROTON_CMD = "umu-run %ROM%";
const baseName = (p: string): string => p.split(/[\\/]/).filter(Boolean).pop() ?? "";
const parentName = (p: string): string => baseName(p.replace(/[\\/][^\\/]*$/, ""));
// Proton only matters off Windows, for a Windows .exe.
const canUseProton = (exe: string): boolean =>
  exe.toLowerCase().endsWith(".exe") && !navigator.userAgent.includes("Windows");

type Props = { onClose: () => void; onImported: () => void };

export default function PcGameModal({ onClose, onImported }: Props): ReactElement {
  const [name, setName] = useState("");
  const [exe, setExe] = useState("");
  const [command, setCommand] = useState("%ROM%");
  const [savePath, setSavePath] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function pickExe(): Promise<void> {
    const p = await emusync.dialog.openFile({ title: "Select executable" });
    if (!p) return;
    setExe(p);
    if (!name.trim()) setName(parentName(p) || baseName(p));
    if (!canUseProton(p) && command === PROTON_CMD) setCommand("%ROM%");
  }

  async function pickSave(folder: boolean): Promise<void> {
    const p = folder ? await emusync.dialog.openFolder() : await emusync.dialog.openFile({ title: "Select save file" });
    if (p) setSavePath(p);
  }

  async function add(): Promise<void> {
    if (!name.trim() || !exe.trim() || !savePath.trim() || !command.trim()) {
      setError("Name, executable, launch command and save location are required.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const size = await emusync.files.size(exe).catch(() => 0);
      // No ROM identity (#731): generic executable names (AppRun, start.sh) of equal
      // size would otherwise merge two different games and their saves.
      const game = await addGame(name.trim(), "PC");
      await setGameDevice(game.slug, {
        rom_path: exe.trim(), launch_command: command.trim(), save_path: savePath.trim(),
        ...(size > 0 ? { rom_size: size } : {}),
      });
      onImported();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <Modal size="md" busy={busy} onClose={onClose}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 16 }}>
        <h3 style={{ margin: 0 }}>Add PC game</h3>
        <button className="btn btn-ghost" aria-label="Close" onClick={onClose} disabled={busy}><CloseIcon /></button>
      </div>

      <div className="input-group">
        <label htmlFor="pc-exe">Executable</label>
        <div className="input-row">
          <input id="pc-exe" type="text" value={exe} onChange={(e) => setExe(e.target.value)} placeholder="/path/to/game" />
          <button className="btn btn-icon" title="Browse" onClick={pickExe}><FolderIcon /></button>
        </div>
      </div>

      <div className="input-group">
        <label htmlFor="pc-name">Game name</label>
        <input id="pc-name" type="text" value={name} onChange={(e) => setName(e.target.value)} />
      </div>

      <div className="input-group">
        <label htmlFor="pc-cmd">Launch command</label>
        <input id="pc-cmd" type="text" value={command} onChange={(e) => setCommand(e.target.value)} placeholder="%ROM% --arg" />
        {canUseProton(exe) && (
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 400, marginTop: 6 }}>
            <input type="checkbox" checked={command.startsWith("umu-run ")}
              onChange={(e) => setCommand(e.target.checked ? `umu-run ${command}` : command.replace(/^umu-run /, ""))} />
            Run with Proton (needs umu-run installed)
          </label>
        )}
        <span style={{ fontSize: 12, color: "var(--text-muted)" }}>%ROM% is replaced by the executable. The game runs from its own folder.</span>
      </div>

      <div className="input-group">
        <label htmlFor="pc-save">Save location</label>
        <div className="input-row">
          <input id="pc-save" type="text" value={savePath} onChange={(e) => setSavePath(e.target.value)} placeholder="Save file or folder" />
          <button className="btn btn-icon" title="Browse for a save file" onClick={() => pickSave(false)}><FolderIcon /></button>
          <button className="btn btn-ghost" title="Browse for a save folder" onClick={() => pickSave(true)}>Folder</button>
        </div>
      </div>

      {error && <span role="alert" className="error-msg">{error}</span>}

      <div className="modal-actions">
        <button className="btn btn-ghost" onClick={onClose} disabled={busy}>Cancel</button>
        <button className="btn btn-primary" onClick={add} disabled={busy}>{busy ? "Adding..." : "Add game"}</button>
      </div>
    </Modal>
  );
}
