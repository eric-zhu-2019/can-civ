// Drag handle on the left edge of the city / state panel (#city-panel) that sets its width on desktop.
// The width lives in the --panel-w custom property on <body> (css #city-panel, #panel-resizer and the lens area read
// it), is kept between MIN_W and a maximum that always leaves the map MAP_KEEP px, and is remembered in localStorage.
// Double-click the handle (or press Home) to go back to the default; arrow keys nudge it by 20 px.
// The handle is a sibling of the panel, because the panel's content is replaced each time it opens.
export const DEFAULT_W = 370;
export const MIN_W = 320;
const MAX_W = 820;
const MAP_KEEP = 420; // css px of map that must stay visible beside the panel
const KEY = "bcciv.panelWidth";

const maxW = () => Math.max(MIN_W, Math.min(MAX_W, window.innerWidth - MAP_KEEP));
const clampW = (w) => Math.round(Math.min(maxW(), Math.max(MIN_W, w)));

/** Current panel width in css px (without the 12px margins). */
export function panelWidth() {
  const v = parseFloat(getComputedStyle(document.body).getPropertyValue("--panel-w"));
  return Number.isFinite(v) ? v : DEFAULT_W;
}

/** Install the handle. onChange(width) runs after each change (e.g. to refit the map's visible area). */
export function initPanelResize({ onChange } = {}) {
  const panel = document.getElementById("city-panel");
  if (!panel) return;
  const handle = document.createElement("div");
  handle.id = "panel-resizer";
  handle.setAttribute("role", "separator");
  handle.setAttribute("aria-orientation", "vertical");
  handle.setAttribute("aria-label", "Resize the details panel");
  handle.setAttribute("aria-controls", "city-panel");
  handle.title = "Drag to resize · double-click to reset";
  handle.tabIndex = 0;
  panel.after(handle);

  let width = DEFAULT_W;
  const set = (w, save = true) => {
    width = clampW(w);
    document.body.style.setProperty("--panel-w", `${width}px`);
    handle.setAttribute("aria-valuenow", String(width));
    handle.setAttribute("aria-valuemin", String(MIN_W));
    handle.setAttribute("aria-valuemax", String(maxW()));
    if (save) {
      try { localStorage.setItem(KEY, String(width)); } catch {}
    }
    onChange?.(width);
  };
  let saved = NaN;
  try { saved = parseFloat(localStorage.getItem(KEY)); } catch {}
  set(Number.isFinite(saved) ? saved : DEFAULT_W, false);

  let drag = null;
  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    handle.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, w: width };
    document.body.classList.add("panel-resizing");
  });
  handle.addEventListener("pointermove", (e) => {
    if (!drag) return;
    set(drag.w + (drag.x - e.clientX), false); // the panel grows leftwards
  });
  const end = () => {
    if (!drag) return;
    drag = null;
    document.body.classList.remove("panel-resizing");
    set(width);
  };
  handle.addEventListener("pointerup", end);
  handle.addEventListener("pointercancel", end);
  handle.addEventListener("dblclick", () => set(DEFAULT_W));
  handle.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 60 : 20;
    if (e.key === "ArrowLeft") set(width + step);
    else if (e.key === "ArrowRight") set(width - step);
    else if (e.key === "Home") set(DEFAULT_W);
    else return;
    e.preventDefault();
  });
  // A smaller window may no longer fit the chosen width: shrink it (without forgetting the saved choice).
  window.addEventListener("resize", () => {
    let want = width;
    try { want = parseFloat(localStorage.getItem(KEY)) || width; } catch {}
    if (clampW(want) !== width) set(want, false);
  });
}
