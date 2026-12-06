import React, { useEffect, useRef, useState } from "react";
import { addGame, getGame, getGameDevice, setGameDevice, updateGame, type GameDeviceConfig } from "../api";
import { deleteGame } from "../gameDelete";
import { isPcConsole, sanitizeFilename, usesSharedSaveLayout, usesSharedStateLayout } from "./console-import/helpers";
import { NetworkRomPanel } from "./game-config/NetworkRomPanel";
import { MoveLocalRomPanel } from "./game-config/MoveLocalRomPanel";
import { SyncLine } from "./game-config/SyncLine";
import { CUSTOM, EmulatorPicker } from "./game-config/EmulatorPicker";
import { SharedSavePanel } from "./game-config/SharedSavePanel";
import EmulatorSwitchModal from "./game-config/EmulatorSwitchModal";
import { useGameEmulator } from "./game-config/useGameEmulator";
import { useGameSync } from "./game-config/useGameSync";
import SteamRestartModal from "./SteamRestartModal";
import SyncConflictModal from "./SyncConflictModal";
import { CheckIcon, FolderIcon, GamepadIcon, PlayIcon, PlusIcon, TrashIcon, WarningIcon } from "./icons";

/**
 * Swap the basename of a portable ROM rel-path to a new base, keeping the
 * directory and extension (issue #289). A rename-in-place leaves the master in
 * the same share folder, so only the filename segment of `rom_rel_path` changes.
 */
function swapRelBasename(rel: string, newBase: string): string {
  const parts = rel.split(/[\\/]/);
  const last = parts.pop() ?? "";
  const dot = last.lastIndexOf(".");
  const ext = dot > 0 ? last.slice(dot) : "";
  parts.push(newBase + ext);
  return parts.join("/");
}

type Props = {
  slug: string | null;
  name?: string;
  onBack: () => void;
  onSaved: () => void;
  onPlay?: (slug: string) => void;
  embedded?: boolean;            // rendered inside the tabbed game modal (#260)
  onRemoved?: () => void;        // game deleted from the Settings tab
};

const ROM_TOKEN = "%ROM%";

/** Legacy launch commands embed the literal ROM path; show/save them with the
 * `%ROM%` token instead (resolved at launch by cli/run.py) so the command
 * always follows the ROM — rename, move, or offline copy (#518). */
function withRomToken(cmd: string, ...paths: (string | undefined)[]): string {
  return paths.reduce<string>((c, p) => (p ? c.split(p).join(ROM_TOKEN) : c), cmd);
}

export default function GameConfig({ slug, name: initialName, onBack, onSaved, onPlay, embedded, onRemoved }: Props): React.ReactElement {
  const isNew = slug === null;
  const [deleteConfirm, setDeleteConfirm] = useState(false);
  const [deleting, setDeleting] = useState(false);
  // Tier 2/3 delete options (issue #343) — tier 1 (unlink this device) always
  // happens; these two layer additional destructive steps on top of it.
  const [deleteLocalRom, setDeleteLocalRom] = useState(false);
  const [removeEverywhere, setRemoveEverywhere] = useState(false);
  // Deleting the network master is independent of removeEverywhere (#376) and
  // needs its own strong confirmation before it actually runs.
  const [deleteNetworkRom, setDeleteNetworkRom] = useState(false);
  const [confirmNetworkDelete, setConfirmNetworkDelete] = useState(false);
  // "Add to Steam" (issue #385) — best-effort, so a warning is a normal outcome.
  const [steamBusy, setSteamBusy] = useState(false);
  const [steamAdded, setSteamAdded] = useState(false);
  const [steamMessage, setSteamMessage] = useState<{ text: string; isError: boolean } | null>(null);
  // Steam-is-open confirm (issue #393): offer to close Steam, add, relaunch.
  const [showSteamRestart, setShowSteamRestart] = useState(false);
  const [name, setName] = useState(initialName ?? "");
  const [romPath, setRomPath] = useState("");
  const [savePath, setSavePath] = useState("");
  const [statePath, setStatePath] = useState("");
  const [launchCommand, setLaunchCommand] = useState("");
  // ROM path as last loaded/saved, so a manual edit can be carried into the launch command (#518).
  const loadedRomRef = useRef("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const [loadError, setLoadError] = useState("");
  // True when the form was populated from this device's local offline cache
  // (<data dir>/game_cache/) instead of a live server fetch (#464).
  const [offlineData, setOfflineData] = useState(false);
  // Switch games sync their whole containing folder, not a states folder —
  // Eden has no save-state feature at all (#441). Derived from romPath, not
  // separately stored — there's no per-game "folder" field, just dirname(rom_path).
  const [gameFolderError, setGameFolderError] = useState("");
  const gameFolder = romPath ? romPath.replace(/[\\/][^\\/]*$/, "") : "";

  // Network-ROM source (issue #255): source + the on-demand local copy. The
  // path itself is lifted here since handleSave's rename logic needs it;
  // everything else about the localize/delocalize flow lives in NetworkRomPanel.
  const [romSource, setRomSource] = useState("local");
  const [localRomPath, setLocalRomPath] = useState("");
  // Fields we preserve verbatim across a save (not editable in this form).
  const netExtraRef = useRef<{ rom_rel_path?: string; rom_sha256?: string; rom_folder_path?: string }>({});
  // The name as last persisted, so we only rename on-disk files when it changes.
  const originalNameRef = useRef(initialName ?? "");
  // This game's console abbr. For a PS2-style console the save (memory card) and
  // states are shared across all games, so they must not be renamed per-game and
  // have no meaningful per-game manual push/pull (#294/#295).
  const [gameConsole, setGameConsole] = useState("");
  // True once getGame (or the offline cache) has answered, so a blank console is real (#753).
  const [consoleReady, setConsoleReady] = useState(isNew);
  const sharedLayout = usesSharedSaveLayout(gameConsole);
  // PC games (#759): rom_path is the executable; no emulator, network or states UI.
  const isPc = isPcConsole(gameConsole);
  // PS2 only: states are shared too, so their per-game controls hide as well;
  // dc/gamecube/psp keep normal per-game state rename/push/pull (#402).
  const sharedStateLayout = usesSharedStateLayout(gameConsole);

  const sync = useGameSync(slug, savePath, statePath, gameConsole, sharedLayout);
  // Emulator picker (#753): builds the launch command and save/state paths.
  const emulator = useGameEmulator({
    gameConsole, ready: consoleReady, launchCommand,
    romPath: romSource === "network" && localRomPath ? localRomPath : romPath,
    scanRoot: netExtraRef.current.rom_folder_path, savePath, statePath, sharedLayout, sharedStateLayout,
    apply: (plan) => { setLaunchCommand(plan.launchCommand); setSavePath(plan.savePath); setStatePath(plan.statePath); },
  });
  // Raw launch input only once we know the game has no console; picker (loading) until then.
  const showPicker = emulator.resolving || !!emulator.consoleKey;
  const { conflictModal, handleConflictChoice } = sync;

  useEffect(() => {
    if (!slug) return;
    window.emusync.steam.isAdded(slug).then(setSteamAdded).catch(() => {});
    getGame(slug).then(g => setGameConsole(g.console ?? "")).catch(() => {}).finally(() => setConsoleReady(true));
    getGameDevice(slug)
      .then((cfg) => {
        setRomPath(cfg.rom_path);
        loadedRomRef.current = cfg.rom_path;
        setSavePath(cfg.save_path);
        setStatePath(cfg.state_path ?? "");
        setLaunchCommand(withRomToken(cfg.launch_command, cfg.rom_path, cfg.local_rom_path));
        setRomSource(cfg.rom_source ?? "local");
        setLocalRomPath(cfg.local_rom_path ?? "");
        netExtraRef.current = {
          rom_rel_path: cfg.rom_rel_path ?? "",
          rom_sha256: cfg.rom_sha256 ?? "",
          rom_folder_path: cfg.rom_folder_path ?? "",
        };
      })
      .catch(async () => {
        // Server unreachable — fall back to this device's local offline cache
        // (same data cli/run.py already caches for offline launches, #464)
        // instead of leaving the whole form blank.
        const cached = await window.emusync.game.offlineDeviceConfig(slug).catch(() => null);
        if (!cached) {
          setLoadError("Could not load device config — the server may be unreachable.");
          return;
        }
        const cfg = cached.config;
        setGameConsole(cached.console);
        setRomPath(cfg.rom_path);
        loadedRomRef.current = cfg.rom_path;
        setSavePath(cfg.save_path);
        setStatePath(cfg.state_path ?? "");
        setLaunchCommand(withRomToken(cfg.launch_command, cfg.rom_path, cfg.local_rom_path));
        setRomSource(cfg.rom_source ?? "local");
        setLocalRomPath(cfg.local_rom_path ?? "");
        netExtraRef.current = {
          rom_rel_path: cfg.rom_rel_path ?? "",
          rom_sha256: cfg.rom_sha256 ?? "",
          rom_folder_path: cfg.rom_folder_path ?? "",
        };
        setOfflineData(true);
      });
  }, [slug]);

  async function pickFile(setter: (p: string) => void, title: string): Promise<void> {
    const path = await window.emusync.dialog.openFile({ title });
    if (path) setter(path);
  }

  async function handleDelete(): Promise<void> {
    if (!slug) return;
    if (deleteNetworkRom && !confirmNetworkDelete) {
      setConfirmNetworkDelete(true);
      return;
    }
    setDeleting(true);
    try {
      await deleteGame(slug, { deleteLocalRom, removeEverywhere, deleteNetworkRom });
      onRemoved?.();
    } catch (e: unknown) {
      setErrors({ _global: e instanceof Error ? e.message : "Failed to delete game." });
      setDeleting(false);
      setDeleteConfirm(false);
      setConfirmNetworkDelete(false);
    }
  }

  async function handleAddToSteam(): Promise<void> {
    if (!slug) return;
    // Steam running → offer to restart it around the add (#393) instead of
    // failing with "close Steam first".
    if (await window.emusync.steam.isRunning().catch(() => false)) {
      setShowSteamRestart(true);
      return;
    }
    await doAddToSteam(false);
  }

  async function doAddToSteam(relaunching: boolean): Promise<void> {
    if (!slug) return;
    setSteamBusy(true);
    setSteamMessage(null);
    try {
      // Collection is named with the console's full label ("Game Boy Advance"),
      // not the stored abbr ("GBA") — fall back to the abbr if defs are
      // unavailable (e.g. server unreachable).
      const consoles = (await window.emusync.emulator.consoles().catch(() => [])) ?? [];
      const def = consoles.find((c: { key: string; label: string; abbr: string }) => c.abbr === gameConsole);
      const res = await window.emusync.steam.addGame(slug, name.trim(), def?.label ?? gameConsole, def?.key ?? gameConsole.toLowerCase());
      const seeIt = relaunching ? "Steam is restarting." : "Restart Steam to see it.";
      if (!res.ok) setSteamMessage({ text: res.error ?? "Failed to add to Steam.", isError: true });
      else if (res.updated) setSteamMessage({ text: "Already in Steam — refreshed the shortcut and artwork.", isError: false });
      else if (res.warning) setSteamMessage({ text: `Added — ${res.warning}`, isError: false });
      else setSteamMessage({ text: `Added to Steam. ${seeIt}`, isError: false });
      if (res.ok) setSteamAdded(true);
    } catch (e: unknown) {
      setSteamMessage({ text: e instanceof Error ? e.message : "Failed to add to Steam.", isError: true });
    } finally {
      setSteamBusy(false);
    }
  }

  async function restartSteamAndAdd(): Promise<void> {
    setSteamBusy(true);
    const down = await window.emusync.steam.shutdown().catch(() => ({ ok: false, error: "Couldn't close Steam." }));
    if (!down.ok) {
      setSteamMessage({ text: down.error ?? "Couldn't close Steam.", isError: true });
      setSteamBusy(false);
      setShowSteamRestart(false);
      return;
    }
    await doAddToSteam(true);
    const up = await window.emusync.steam.launch().catch(() => ({ ok: false, error: "Couldn't relaunch Steam." }));
    if (!up.ok) setSteamMessage({ text: `Added, but Steam didn't relaunch: ${up.error ?? "unknown error"}`, isError: false });
    setShowSteamRestart(false);
  }

  function validate(): boolean {
    const e: Record<string, string> = {};
    if (!name.trim()) e.name = "Game name is required.";
    // Switch's real save path is unknowable until learned after first play
    // (cli/run_switch.py, #441) — never require it up front like every other
    // console's save path.
    if (!romPath.trim()) e.romPath = isPc ? "Executable is required." : "ROM file is required.";
    if (!launchCommand.trim()) e.launchCommand = "Launch command is required.";
    if (!savePath.trim() && gameConsole !== "Switch") e.savePath = "Save file path is required.";
    setErrors(e);
    return Object.keys(e).length === 0;
  }

  // With an offline copy the ROM line shows (and edits) the copy in use; the
  // network master stays in romPath untouched (#520).
  const shownRomPath = romSource === "network" && localRomPath ? localRomPath : romPath;
  const setShownRomPath = romSource === "network" && localRomPath ? setLocalRomPath : setRomPath;

  async function handleSave(): Promise<void> {
    if (!validate()) return;
    setSaving(true);
    try {
      let finalSlug = slug;

      // Saves queued by an emulator switch move before the new paths are stored (#753).
      const move = emulator.takeMove();
      if (move) {
        const res = await window.emusync.emulator.moveSaves(move);
        if (!res.ok) { emulator.restoreMove(move); throw new Error(`Moving saves failed: ${res.error ?? "unknown error"}`); }
      }

      // Paths that may be rewritten by an on-disk rename below.
      let finalRom = romPath.trim();
      let finalSave = savePath.trim();
      let finalState = statePath.trim();
      let finalLaunch = launchCommand.trim();
      let finalLocalRom = localRomPath;
      let finalRel = netExtraRef.current.rom_rel_path;

      // ROM path edited by hand (e.g. network drive -> local): carry it into the
      // launch command, which embeds the ROM path (#518).
      const loadedRom = loadedRomRef.current;
      if (loadedRom && finalRom && finalRom !== loadedRom && finalLaunch.includes(loadedRom)) {
        finalLaunch = finalLaunch.split(loadedRom).join(finalRom);
        setLaunchCommand(finalLaunch);
      }
      loadedRomRef.current = finalRom;

      if (isNew) {
        const game = await addGame(name.trim());
        finalSlug = game.slug;
      } else {
        const newName = name.trim();
        const nameChanged = newName !== originalNameRef.current.trim();
        await updateGame(slug!, newName);

        // Parity with import (issue #289): renaming the game renames its on-disk
        // ROM/save/state files to the cleaned title. Only when the name actually
        // changed and the game has a ROM on this device (the rename is keyed off
        // the ROM's base name); reorganize:false renames in place — settings
        // never re-nests a ROM into a new per-game subfolder.
        // Never for PC games (#759): the "ROM" is the executable and its save
        // belongs to the port, so renaming them would break the game.
        if (nameChanged && finalRom && !isPc) {
          const newBase = sanitizeFilename(newName);
          // PS2-style consoles share one memory card + sstates folder across all
          // games, so those must never be renamed per-game (#294/#295) — rename
          // only the ROM and keep the shared save/state paths.
          const renamed = await window.emusync.files.renameGameFiles({
            romPath: finalRom,
            savePath: sharedLayout ? "" : finalSave,
            stateFolder: sharedStateLayout ? "" : finalState,
            newBase,
            reorganize: false,
            // A network ROM's localized copy is renamed alongside the master.
            secondaryRomPath: romSource === "network" && finalLocalRom ? finalLocalRom : undefined,
          });
          if (!renamed.ok) throw new Error(`File rename failed: ${renamed.error ?? "unknown error"}`);

          if (finalLaunch) {
            finalLaunch = finalLaunch.split(finalRom).join(renamed.newRomPath);
            if (finalLocalRom && renamed.newSecondaryRomPath) {
              finalLaunch = finalLaunch.split(finalLocalRom).join(renamed.newSecondaryRomPath);
            }
          }
          finalRom = renamed.newRomPath;
          if (!sharedLayout) finalSave = renamed.newSavePath;
          if (!sharedStateLayout) finalState = renamed.newStateFolder;
          if (renamed.newSecondaryRomPath) finalLocalRom = renamed.newSecondaryRomPath;
          // Rename keeps the master in the same share folder, so only the
          // rel-path's basename changes; rom_sha256 is unchanged (same bytes).
          if (romSource === "network" && finalRel) finalRel = swapRelBasename(finalRel, newBase);

          // Reflect the new paths in the form and remember the persisted name.
          setRomPath(finalRom);
          setSavePath(finalSave);
          setStatePath(finalState);
          setLaunchCommand(finalLaunch);
          setLocalRomPath(finalLocalRom);
          netExtraRef.current.rom_rel_path = finalRel;
          originalNameRef.current = newName;
        }
      }

      const cfg: GameDeviceConfig = {
        rom_path: finalRom,
        save_path: finalSave,
        launch_command: finalLaunch,
        state_path: finalState,
        // Preserve the network-ROM source fields the form doesn't edit (#255).
        rom_source: romSource,
        rom_rel_path: finalRel,
        local_rom_path: finalLocalRom,
        rom_sha256: netExtraRef.current.rom_sha256,
        rom_folder_path: netExtraRef.current.rom_folder_path,
      };
      await setGameDevice(finalSlug!, cfg);
      setJustSaved(true);
      setTimeout(() => setJustSaved(false), 2000);
      onSaved();
    } catch (e: unknown) {
      setErrors({ _global: e instanceof Error ? e.message : "Failed to save. Check server connection." });
    } finally {
      setSaving(false);
    }
  }

  // A shared-layout console (PS2) has no per-game save/state to push or pull —
  // its card + states sync automatically as shared artifacts via `emusync run`,
  // and a per-game pull here would be wrong (and, for states, destructive to
  // other games' slots). Hide the manual sync rows for those consoles (#294/#295).
  // Switch is the one console where the panel is still useful with no savePath
  // yet: a device that's never played this game (e.g. a Steam Deck being
  // handed a save from another device) has nothing to push, but can still
  // pull — the destination Eden profile folder is discovered server-side
  // rather than needing a savePath up front (#456 follow-up).
  const showSyncPanel = !isNew && !sharedLayout && (!!savePath || gameConsole === "Switch");

  return (
    <div>
      {!embedded && (
        <div className="config-header">
          <button className="btn btn-ghost" onClick={onBack}>← Back</button>
          <h2>{isNew ? "Add game" : "Game settings"}</h2>
          {!isNew && onPlay && (
            <button className="btn btn-primary" onClick={() => onPlay(slug!)}><PlayIcon /> Play</button>
          )}
        </div>
      )}

      {offlineData && (
        <p style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 16 }}>
          <WarningIcon /> Showing cached data from this device's last sync — server unreachable.
        </p>
      )}
      {loadError && <p role="alert" className="error-msg" style={{ marginBottom: 16 }}>{loadError}</p>}
      {errors._global && <p role="alert" className="error-msg" style={{ marginBottom: 16 }}>{errors._global}</p>}

      <div className="card config-form">
        <div className="config-row">
        <div className="input-group">
          <label htmlFor="gc-name">Game name</label>
          <input id="gc-name"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className={errors.name ? "error" : ""}
            placeholder="The Legend of Zelda: BOTW"
          />
          {errors.name && <span role="alert" className="error-msg">{errors.name}</span>}
        </div>

        <div className="input-group">
          <label htmlFor={showPicker ? "gc-emulator" : "gc-launch"}>{showPicker ? "Emulator" : "Launch command"}</label>
          {showPicker && (
            <EmulatorPicker id="gc-emulator" emu={emulator.emu} value={emulator.value} onChange={emulator.pick} disabled={emulator.resolving} />
          )}
          {(!showPicker || emulator.value === CUSTOM) && (
            <input id="gc-launch"
              type="text"
              value={launchCommand}
              onChange={(e) => setLaunchCommand(e.target.value)}
              placeholder={isPc ? "%ROM%" : "retroarch -L snes.so %ROM%"}
              className={errors.launchCommand ? "error" : ""}
              style={showPicker ? { marginTop: 6 } : undefined}
            />
          )}
          {emulator.error && <span role="alert" className="error-msg">{emulator.error}</span>}
          {errors.launchCommand && <span role="alert" className="error-msg">{errors.launchCommand}</span>}
        </div>

        </div>

        <div className="input-group">
          <label htmlFor="gc-rom">{isPc ? "Executable" : "ROM file"}</label>
          <div className="input-row">
            <input id="gc-rom"
              type="text"
              value={shownRomPath}
              onChange={(e) => setShownRomPath(e.target.value)}
              className={errors.romPath ? "error" : ""}
              placeholder={isPc ? "/path/to/game" : "/path/to/game.rom"}
            />
            <button className="btn btn-icon" title="Browse" onClick={() => pickFile(setShownRomPath, isPc ? "Select executable" : "Select ROM file")}>
              <FolderIcon />
            </button>
          </div>
          {errors.romPath && <span role="alert" className="error-msg">{errors.romPath}</span>}
          {!isPc && <>
          <MoveLocalRomPanel
            slug={slug}
            romSource={romSource}
            romPath={romPath}
            onMoved={(p, cmd) => {
              setRomPath(p);
              if (cmd !== undefined) setLaunchCommand(cmd);
            }}
            onUploaded={(master, local, cmd, rel, sha) => {
              netExtraRef.current = { ...netExtraRef.current, rom_rel_path: rel, rom_sha256: sha };
              setRomSource("network");
              setRomPath(master);
              setLocalRomPath(local);
              setLaunchCommand(cmd);
            }}
          />
          <NetworkRomPanel
            slug={slug}
            gameName={name}
            romSource={romSource}
            localRomPath={localRomPath}
            onLocalRomPathChange={(p, cmd) => {
              setLocalRomPath(p);
              if (cmd !== undefined) setLaunchCommand(cmd);
            }}
          />
          </>}
        </div>

        <div className="config-row">
        <div className="input-group">
          <label htmlFor="gc-save">{isPc ? "Save location" : "Save file location"}</label>
          <div className="input-row">
            <input id="gc-save"
              type="text"
              value={savePath}
              onChange={(e) => setSavePath(e.target.value)}
              className={errors.savePath ? "error" : ""}
              placeholder="/path/to/save.sav"
            />
            <button className="btn btn-icon" title="Browse" onClick={() => pickFile(setSavePath, "Select save file")}>
              <FolderIcon />
            </button>
            {isPc && (
              <button className="btn btn-ghost" title="Browse for a save folder" onClick={async () => {
                const folder = await window.emusync.dialog.openFolder();
                if (folder) setSavePath(folder);
              }}>Folder</button>
            )}
          </div>
          {errors.savePath && <span role="alert" className="error-msg">{errors.savePath}</span>}
          {showSyncPanel && (
            <SyncLine
              localTime={sync.localSaveTime}
              serverTime={sync.serverSaveMeta?.pushed_at ?? null}
              op={sync.saveOp}
              onPush={sync.handlePushSave}
              onPull={async () => {
                if (savePath) { await sync.handlePullSave(); return; }
                const path = await sync.handleSeedSwitchSave();
                if (path) setSavePath(path);
              }}
              pushDisabled={!sync.localSaveTime}
              pullDisabled={!sync.serverSaveMeta}
            />
          )}
          {!isNew && sharedLayout && (
            <>
              <details className="help-details"><summary>How this works</summary>
              <p style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6 }}>
                This is a shared {gameConsole} memory card — it syncs automatically for
                the whole console when you play. Use these if you need to sync it
                on demand, e.g. after editing the card outside EmuSync.
              </p>
              </details>
              <SyncLine
                localTime={sync.localSaveTime}
                serverTime={sync.serverMemcardMeta?.pushed_at ?? null}
                op={sync.memcardOp}
                onPush={sync.handlePushMemcard}
                onPull={sync.handlePullMemcard}
                pushDisabled={!sync.localSaveTime}
                pullDisabled={!sync.serverMemcardMeta}
              />
            </>
          )}
        </div>

        {gameConsole === "Switch" ? (
          <div className="input-group">
            <label htmlFor="gc-folder">Game folder</label>
            <div className="input-row">
              <input id="gc-folder" type="text" value={gameFolder} readOnly placeholder="Set a ROM file above first" />
              <button className="btn btn-icon" title="Open folder" disabled={!gameFolder || isNew}
                onClick={async () => {
                  const result = await window.emusync.gameFolder.reveal(slug!);
                  if (!result.ok) setGameFolderError(result.error || "Failed to open folder");
                }}>
                <FolderIcon />
              </button>
              <button className="btn btn-icon" title="Add file to folder (e.g. an update or DLC)" disabled={!gameFolder || isNew}
                onClick={async () => {
                  setGameFolderError("");
                  const picked = await window.emusync.dialog.openFile({
                    title: "Select a file to add to this game's folder",
                    filters: [{ name: "Switch update/DLC", extensions: ["nsp", "xci"] }],
                  });
                  if (!picked) return;
                  const result = await window.emusync.gameFolder.addFile(slug!, picked);
                  if (!result.ok) setGameFolderError(result.error || "Failed to add file");
                }}>
                <PlusIcon />
              </button>
            </div>
            {gameFolderError && <span role="alert" className="error-msg">{gameFolderError}</span>}
            <details className="help-details"><summary>How this works</summary>
            <p style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6 }}>
              This whole folder syncs together when you push/pull this game — any
              update or DLC file placed here rides along automatically. Eden has no
              automatic install for them, so install via Eden's own
              <strong> File &gt; Install Files to NAND...</strong> after they arrive.
            </p>
            </details>
          </div>
        ) : isPc ? null : (
          <div className="input-group">
            <label htmlFor="gc-states">States folder <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>(optional)</span></label>
            <div className="input-row">
              <input id="gc-states"
                type="text"
                value={statePath}
                onChange={(e) => setStatePath(e.target.value)}
                placeholder="/home/user/.config/retroarch/states/GameName"
              />
              <button className="btn btn-icon" title="Browse folder" onClick={async () => {
                const folder = await window.emusync.dialog.openFolder();
                if (folder) setStatePath(folder);
              }}>
                <FolderIcon />
              </button>
            </div>
            {!isNew && statePath && !sharedStateLayout && (
              <SyncLine
                localTime={sync.latestStateFile?.time ?? null}
                serverTime={sync.serverStateMeta?.pushed_at ?? null}
                op={sync.stateOp}
                onPush={sync.handlePushState}
                onPull={sync.handlePullState}
                pushDisabled={!sync.latestStateFile}
                pullDisabled={!sync.serverStateMeta}
              />
            )}
          </div>
        )}

        </div>

        {!isNew && (
          <details className="settings-collapse help-details">
            <summary>Advanced</summary>
            <div className="config-form" style={{ marginTop: 12 }}>
          {!sharedLayout && gameConsole && <SharedSavePanel slug={slug!} console={gameConsole} />}
          <div className="input-group">
            <label>Steam</label>
            <div className="input-row" style={{ alignItems: "center", gap: 10 }}>
              <button
                className="btn btn-ghost"
                onClick={handleAddToSteam}
                disabled={steamBusy || steamAdded}
                title={steamAdded ? "This game already has a Steam shortcut" : undefined}
              >
                {steamBusy ? <><span className="spinner" /> Adding…</> : steamAdded ? <><CheckIcon /> In Steam</> : <><GamepadIcon /> Add to Steam</>}
              </button>
              {steamMessage && (
                <span style={{ fontSize: 12, color: steamMessage.isError ? "var(--color-danger, #e5484d)" : "var(--text-muted)" }}>
                  {steamMessage.text}
                </span>
              )}
            </div>
          </div>
              {(netExtraRef.current.rom_sha256 || netExtraRef.current.rom_rel_path) && (
                <div style={{ fontSize: 12, color: "var(--text-muted)", display: "grid", gridTemplateColumns: "auto 1fr", gap: "4px 12px" }}>
                  {netExtraRef.current.rom_rel_path && <><span>ROM path (relative)</span><span style={{ fontFamily: "monospace", wordBreak: "break-all" }}>{netExtraRef.current.rom_rel_path}</span></>}
                  {netExtraRef.current.rom_sha256 && <><span>ROM SHA-256</span><span style={{ fontFamily: "monospace", wordBreak: "break-all" }}>{netExtraRef.current.rom_sha256}</span></>}
                </div>
              )}
            </div>
          </details>
        )}

        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
          <div>
            {!isNew && (deleteConfirm ? (
              confirmNetworkDelete ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 13, alignItems: "flex-start", maxWidth: 320 }}>
                  <span style={{ color: "var(--color-danger, #e5484d)", fontWeight: 600 }}>
                    <WarningIcon /> This will permanently delete "{romPath.split(/[\\/]/).pop()}" from the network drive. This cannot be undone.
                  </span>
                  <span style={{ display: "flex", gap: 8 }}>
                    <button className="btn btn-danger" onClick={handleDelete} disabled={deleting}>
                      {deleting ? <><span className="spinner" /> Deleting…</> : "Yes, delete the network ROM"}
                    </button>
                    <button
                      className="btn btn-ghost"
                      onClick={() => { setConfirmNetworkDelete(false); setDeleteNetworkRom(false); }}
                      disabled={deleting}
                    >
                      Cancel
                    </button>
                  </span>
                </div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 13, alignItems: "flex-start" }}>
                  <span>Remove this game from this device?</span>
                  <label style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 400 }}>
                    <input type="checkbox" checked={deleteLocalRom} onChange={(e) => setDeleteLocalRom(e.target.checked)} disabled={deleting} />
                    Also delete the ROM from local folders
                  </label>
                  <label style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 400 }}>
                    <input type="checkbox" checked={removeEverywhere} onChange={(e) => setRemoveEverywhere(e.target.checked)} disabled={deleting} />
                    Also remove from all devices
                  </label>
                  {removeEverywhere && romSource === "network" && (
                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 400, marginLeft: 20 }}>
                      <input type="checkbox" checked={deleteNetworkRom} onChange={(e) => setDeleteNetworkRom(e.target.checked)} disabled={deleting} />
                      Also delete the ROM from the network drive
                    </label>
                  )}
                  <span style={{ display: "flex", gap: 8 }}>
                    <button className="btn btn-danger" onClick={handleDelete} disabled={deleting}>
                      {deleting ? <><span className="spinner" /> Deleting…</> : "Yes, delete"}
                    </button>
                    <button
                      className="btn btn-ghost"
                      onClick={() => {
                        setDeleteConfirm(false);
                        setDeleteLocalRom(false);
                        setRemoveEverywhere(false);
                        setDeleteNetworkRom(false);
                        setConfirmNetworkDelete(false);
                      }}
                      disabled={deleting}
                    >
                      Cancel
                    </button>
                  </span>
                </div>
              )
            ) : (
              <button className="btn btn-danger" onClick={() => setDeleteConfirm(true)}><TrashIcon /> Delete</button>
            ))}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            {justSaved && <span style={{ fontSize: 12, color: "var(--green)" }}><CheckIcon /> Saved</span>}
            <button className="btn btn-primary" onClick={handleSave} disabled={saving}>
              {saving ? <><span className="spinner" /> Saving…</> : <><CheckIcon /> Save</>}
            </button>
          </div>
        </div>
      </div>

      {showSteamRestart && (
        <SteamRestartModal
          count={1}
          busy={steamBusy}
          onYes={restartSteamAndAdd}
          onNo={() => setShowSteamRestart(false)}
        />
      )}

      {emulator.modal && <EmulatorSwitchModal {...emulator.modal} />}

      {conflictModal && (
        <SyncConflictModal
          gameName={name}
          kind={conflictModal.kind}
          localHash={conflictModal.localHash}
          serverHash={conflictModal.serverHash}
          serverPushedAt={conflictModal.serverPushedAt}
          onChoose={handleConflictChoice}
          onClose={() => {}}
        />
      )}

    </div>
  );
}
