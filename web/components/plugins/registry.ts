/**
 * Plugin views by plugin name (as the API reports it). Unknown plugins get the generic views,
 * so a new plugin renders with no frontend change; a plugin only overrides what it improves.
 */
import { chat } from "./chat";
import { generic } from "./generic";
import { ml } from "./ml";
import { rag } from "./rag";
import type { PluginViews } from "./types";

const REGISTRY: Record<string, PluginViews> = {
  rag,
  ml,
  chat,
  assistant: chat, // the assistant plugin's output is a chat transcript plus per-turn traces
};

export function viewsFor(plugin: string): Required<PluginViews> {
  return { ...generic, ...REGISTRY[plugin] };
}

export function hasCustomViews(plugin: string): boolean {
  return plugin in REGISTRY;
}
