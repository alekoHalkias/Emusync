// No imports besides types, so a test can run this file through Node directly.
import type { DetectedEmulatorOption } from "./types";

/** The launch command stored for a game under `option`; `%ROM%` is resolved at
 *  launch by cli/run.py. A Flatpak's execPath is `flatpak run <id>`: three
 *  arguments, so it must not be quoted as one program (#766). Mirrors
 *  cli/common.py:quote_exec. */
export function buildLaunchCommand(option: Pick<DetectedEmulatorOption, "execPath" | "corePath" | "launchArgs">): string {
  const exec = option.execPath.startsWith("flatpak run ") ? option.execPath : `"${option.execPath}"`;
  const args = option.corePath ? ["-L", `"${option.corePath}"`] : option.launchArgs ?? [];
  return [exec, ...args, '"%ROM%"'].join(" ");
}
