// Context menus: a popup of command ids at the pointer, opened from a contextmenu event.
// One at a time; it closes like a menu-bar menu (Esc, outside click, Tab) and runs the chosen command.
import { popup } from "./menus.js";

let current = null;

export function openContextMenu(doc, registry, ids, e, { onClose } = {}) {
  e.preventDefault();
  current?.close(false);
  const items = ids.map(id => (id ? registry.get(id) : null)).filter(c => c !== undefined);
  const menu = popup(doc, registry, items, { x: e.clientX, y: e.clientY }, {
    context: true,
    onClose: refocus => { current = null; onClose?.(refocus); },
  });
  current = menu;
  menu.focusFirst();
  return menu;
}
