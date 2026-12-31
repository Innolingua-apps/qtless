// Model ids and labels shared by the AI pane's picker and AI -> Settings. ES module.
// The ids are only the Anthropic defaults (chat aliases, the Add provider presets); the picker
// itself starts empty and is filled from GET /api/ai/providers.
export const ALIASES = { sonnet: "claude-sonnet-5-5", opus: "claude-opus-5-5", haiku: "claude-haiku-5-5" };

// "claude-sonnet-5-5" -> "Sonnet 5.5"; other ids as they are; "name . provider" when a provider is given
export function modelLabel(id, provider) {
  const m = /^claude-([a-z]+)-(\d+)-(\d+)$/.exec(id);
  const name = m ? `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}.${m[3]}` : id;
  return provider ? `${name} \u00b7 ${provider}` : name;
}
