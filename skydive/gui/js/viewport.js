// On iPhone the keyboard covers the page instead of making it smaller.
// The app follows the part that is really visible, so Stop and the text box stay in view.
export function followViewport() {
  const view = window.visualViewport;
  const root = document.documentElement;
  if (!view) return;
  let tallest = 0;
  const apply = () => {
    tallest = Math.max(tallest, view.height);
    root.style.setProperty("--app-h", `${Math.round(view.height)}px`);
    root.style.setProperty("--app-top", `${Math.round(view.offsetTop)}px`);
    const typing = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName ?? "");
    root.classList.toggle("keyboard", typing && tallest - view.height > 120 && view.scale < 1.05);
  };
  view.addEventListener("resize", apply);
  view.addEventListener("scroll", apply);
  screen.orientation?.addEventListener?.("change", () => { tallest = 0; apply(); });
  document.addEventListener("focusout", () => setTimeout(() => { scrollTo(0, 0); apply(); }, 60));
  apply();
}
