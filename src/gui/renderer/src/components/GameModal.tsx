// One tabbed modal consolidating all per-game actions (issue #260): Settings
// (the GameConfig editor, with Delete), Devices, Save history, and Run.
import React, { useEffect, useState } from "react";
import ArtworkTab from "./ArtworkTab";
import GameConfig from "./GameConfig";
import GameDeviceModal from "./game-list/GameDeviceModal";
import SaveHistory from "./SaveHistory";
import SwitchModsTab from "./SwitchModsTab";
import { CheckIcon, CloseIcon, PlayIcon, StarFilledIcon, StarIcon } from "./icons";
import { setFavorite } from "../api";
import { usesSharedSaveLayout } from "./console-import/helpers";
import Modal from "./Modal";

export type GameModalTarget = {
  slug: string;
  name: string;
  gameConsole: string;
  consoleKey: string;
  gameIsLocal: boolean;
  savePath?: string;
  statePath?: string;
  canPlay: boolean;
  favorite?: boolean;  // shared by every device (#755)
};

type Tab = "settings" | "artwork" | "devices" | "history" | "mods" | "run";

export default function GameModal({ target, onClose, onChanged, onLaunch, onFavoriteChanged }: {
  target: GameModalTarget;
  onClose: () => void;
  onChanged: () => void;                       // reload the game list after a change
  onFavoriteChanged?: () => void;              // reload without closing (onChanged closes, #755)
  onLaunch: (slug: string, name: string) => void;
}): React.ReactElement {
  const { slug, name, gameConsole, consoleKey, gameIsLocal, savePath, statePath, canPlay } = target;
  const isSwitch = consoleKey === "switch";
  const [tab, setTab] = useState<Tab>(canPlay ? "run" : "settings");
  const [fav, setFav] = useState(!!target.favorite);
  const [favError, setFavError] = useState("");

  async function toggleFav(): Promise<void> {
    const next = !fav;
    setFav(next);
    setFavError("");
    try {
      await setFavorite(slug, next);
      onFavoriteChanged?.();
    } catch (e) {
      setFav(!next);
      setFavError(`Couldn't update favorite: ${e instanceof Error ? e.message : String(e)}`);
    }
  }


  const tabs: { key: Tab; label: string; disabled?: boolean }[] = [
    { key: "settings", label: "Settings" },
    { key: "artwork", label: "Artwork" },
    { key: "devices", label: "Devices" },
    { key: "history", label: "Save history" },
    ...(isSwitch ? [{ key: "mods" as Tab, label: "Mods" }] : []),
    { key: "run", label: "Run", disabled: !canPlay },
  ];

  // LB/RB from useGamepadNav step through the enabled tabs.
  useEffect(() => {
    function onTab(e: Event): void {
      const enabled = tabs.filter((t) => !t.disabled);
      const i = enabled.findIndex((t) => t.key === tab);
      const step = (e as CustomEvent<number>).detail;
      setTab(enabled[(i + step + enabled.length) % enabled.length].key);
    }
    window.addEventListener("modal-tab", onTab);
    return () => window.removeEventListener("modal-tab", onTab);
  });

  return (
    <Modal size="xl" onClose={onClose}>
        <div className="modal-header">
          <h3 style={{ margin: 0 }}>{name}</h3>
          <div style={{ display: "flex", gap: 4 }}>
            <button
              className="btn btn-ghost"
              aria-pressed={fav}
              aria-label={fav ? "Remove from favorites" : "Add to favorites"}
              title={fav ? "Remove from favorites" : "Add to favorites"}
              onClick={toggleFav}
              style={fav ? { color: "var(--accent, #7c8cf8)" } : undefined}
            >
              {fav ? <StarFilledIcon /> : <StarIcon />}
            </button>
            <button className="btn btn-ghost" aria-label="Close" onClick={onClose}><CloseIcon /></button>
          </div>
        </div>
        {favError && <div role="alert" style={{ fontSize: 12, color: "var(--color-danger, #e5484d)", marginBottom: 8 }}>{favError}</div>}

        <div style={{ display: "flex", gap: 4, borderBottom: "2px solid var(--border)", marginBottom: 16 }}>
          {tabs.map((t) => (
            <button
              key={t.key}
              className="btn btn-ghost"
              disabled={t.disabled}
              onClick={() => setTab(t.key)}
              style={{
                borderRadius: 0,
                borderBottom: tab === t.key ? "2px solid var(--accent, #7c8cf8)" : "2px solid transparent",
                opacity: t.disabled ? 0.4 : 1,
                fontWeight: tab === t.key ? 600 : 400,
              }}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div>
          {tab === "settings" && (
            <GameConfig
              embedded
              slug={slug}
              name={name}
              onBack={onClose}
              onSaved={onChanged}
              onRemoved={() => { onChanged(); onClose(); }}
            />
          )}
          {tab === "artwork" && (
            <ArtworkTab slug={slug} name={name} consoleKey={consoleKey} />
          )}
          {tab === "devices" && (
            <GameDeviceModal embedded slug={slug} name={name} gameConsole={gameConsole} gameIsLocal={gameIsLocal} onClose={onClose} />
          )}
          {tab === "history" && (
            <SaveHistory
              embedded slug={slug} name={name} savePath={savePath} statePath={statePath}
              onClose={onClose} onRestored={onChanged} hideStates={isSwitch}
              consoleKey={usesSharedSaveLayout(consoleKey) ? gameConsole : undefined}
            />
          )}
          {tab === "mods" && isSwitch && (
            <SwitchModsTab slug={slug} />
          )}
          {tab === "run" && (
            <RunTab slug={slug} name={name} canPlay={canPlay} onLaunch={onLaunch} onClose={onClose} />
          )}
        </div>
      </Modal>
  );
}

function RunTab({ slug, name, canPlay, onLaunch, onClose }: {
  slug: string;
  name: string;
  canPlay: boolean;
  onLaunch: (slug: string, name: string) => void;
  onClose: () => void;
}): React.ReactElement {
  const [launcherPath, setLauncherPath] = useState("emusync");
  const [copied, setCopied] = useState(false);
  useEffect(() => { window.emusync.launcher.path().then(setLauncherPath); }, []);

  // The %command% form makes `emusync run` wrap the real emulator so the lock is
  // acquired and the save synced (see the old PlayModal for the full rationale).
  const steamCommand = `"${launcherPath}" run ${slug} -- %command%`;

  function launch(): void {
    onLaunch(slug, name);
    onClose();
  }

  return (
    <div>
      <button
        className="btn btn-primary"
        style={{ width: "100%", marginBottom: 20 }}
        disabled={!canPlay}
        onClick={launch}
      >
        <PlayIcon /> Launch now
      </button>

      <p style={{ marginBottom: 6, fontWeight: 500 }}>Steam launch option</p>
      <p style={{ fontSize: 13, color: "var(--text-muted)", marginBottom: 8 }}>
        Paste this into Steam → game properties → launch options. Keep the
        <code> %command%</code> — Steam replaces it with the emulator command so EmuSync can wrap it.
      </p>
      <div style={{ display: "flex", gap: 8 }}>
        <input
          readOnly
          value={steamCommand}
          onFocus={(e) => e.currentTarget.select()}
          style={{ flex: 1, fontFamily: "monospace", fontSize: 12 }}
        />
        <button
          className="btn btn-ghost"
          onClick={() => { navigator.clipboard.writeText(steamCommand); setCopied(true); setTimeout(() => setCopied(false), 1500); }}
        >
          {copied ? <><CheckIcon /> Copied</> : "Copy"}
        </button>
      </div>
    </div>
  );
}
