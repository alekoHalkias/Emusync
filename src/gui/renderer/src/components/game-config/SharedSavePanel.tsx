// "Share save with" (#756): link this game's save/state timeline to another game
// on the same console. Applies immediately on the server, like the favorite star;
// the server resolves every save route to the group, so nothing else changes here.
import React, { useEffect, useState } from "react";
import { Game, getSaveMeta, linkSave, listGames, unlinkSave } from "../../api";
import Modal from "../Modal";

export function SharedSavePanel({ slug, console: gameConsole }: { slug: string; console: string }): React.ReactElement {
  const [games, setGames] = useState<Game[]>([]);
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [askKeep, setAskKeep] = useState(false);

  const reload = () => listGames().then(setGames).catch(e => setError(String(e.message ?? e)));
  useEffect(() => { reload(); }, [slug]);

  const me = games.find(g => g.slug === slug);
  const root = me?.save_owner || slug;
  const group = games.filter(g => g.slug !== slug && (g.slug === root || g.save_owner === root));
  // Linking to a member joins its root (groups are flat), so only list roots.
  const options = games.filter(g =>
    g.slug !== slug && !g.save_owner && (g.console ?? "").toLowerCase() === gameConsole.toLowerCase());
  const nameOf = (s: string) => games.find(g => g.slug === s)?.name ?? s;

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError("");
    try { await fn(); await reload(); setTarget(""); }
    catch (e) { setError(String((e as Error).message ?? e)); }
    finally { setBusy(false); setAskKeep(false); }
  };

  const onLink = async () => {
    const [mine, theirs] = await Promise.all([getSaveMeta(slug), getSaveMeta(target)]);
    if (mine?.hash && theirs?.hash && mine.hash !== theirs.hash) setAskKeep(true);
    else run(() => linkSave(slug, target, "self"));
  };

  return (
    <div className="input-group">
      <label htmlFor="gc-share-save">Share save with</label>
      {group.length > 0 ? (
        <div className="input-row" style={{ alignItems: "center", gap: 10 }}>
          <span style={{ flex: 1 }}>{group.map(g => g.name).join(", ")}</span>
          <button className="btn btn-ghost" disabled={busy} onClick={() => run(() => unlinkSave(slug))}>
            {busy ? <span className="spinner" /> : "Unlink"}
          </button>
        </div>
      ) : (
        <div className="input-row" style={{ alignItems: "center", gap: 10 }}>
          <select id="gc-share-save" value={target} onChange={e => setTarget(e.target.value)} disabled={busy || !options.length} style={{ flex: 1 }}>
            <option value="">{options.length ? "Choose a game..." : "No other games on this console"}</option>
            {options.map(g => <option key={g.slug} value={g.slug}>{g.name}</option>)}
          </select>
          <button className="btn btn-ghost" disabled={busy || !target} onClick={onLink}>
            {busy ? <span className="spinner" /> : "Link"}
          </button>
        </div>
      )}
      <p style={{ fontSize: 12, color: "var(--text-muted)", margin: "4px 0 0" }}>
        Linked games (e.g. a translation or another region) continue the same save. Each keeps its own save file on disk.
      </p>
      {error && <div role="alert" style={{ fontSize: 12, color: "var(--color-danger, #e5484d)" }}>{error}</div>}
      {askKeep && (
        <Modal size="md" busy={busy} onClose={() => setAskKeep(false)}>
          <h3>Both games have a save</h3>
          <p style={{ fontSize: 13 }}>Choose which save continues. The other stays in save history and can be restored.</p>
          <div className="modal-actions">
            <button className="btn btn-ghost" disabled={busy} onClick={() => run(() => linkSave(slug, target, "target"))}>
              Keep {nameOf(target)}
            </button>
            <button className="btn" disabled={busy} onClick={() => run(() => linkSave(slug, target, "self"))}>
              Keep {me?.name ?? "this game"}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
