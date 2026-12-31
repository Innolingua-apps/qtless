// A picture in a rendered markdown cell (img.md-img, e.g. a tutorial's diagram) opens full size over the
// page on a click: as wide as the window allows, scrolling when taller. Esc or a click closes it.
export function installZoom(doc = document) {
  let open = null;
  const close = () => { open?.remove(); open = null; };
  doc.addEventListener("click", e => {
    const img = e.target.closest?.(".md-render img.md-img");
    if (!img || open) return;
    e.preventDefault();
    e.stopPropagation();
    open = doc.createElement("div");
    open.className = "img-zoom";
    open.setAttribute("role", "dialog");
    open.setAttribute("aria-label", img.alt || "Picture");
    const big = doc.createElement("img");
    big.src = img.getAttribute("src");
    big.alt = img.alt;
    open.append(big);
    open.addEventListener("click", close);
    doc.body.append(open);
  }, true);  // before the cell's own click selects or edits it
  doc.addEventListener("keydown", e => {
    if (open && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
  }, true);
}
