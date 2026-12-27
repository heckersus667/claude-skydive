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

// The pages reach under the floating bars, so they have to know how tall the bars are right now.
export function measureBars(app) {
  const root = document.documentElement;
  const outer = (selector) => {
    const node = app.querySelector(`:scope > ${selector}`);
    if (!node?.offsetHeight) return 0;
    const style = getComputedStyle(node);
    return node.offsetHeight + parseFloat(style.marginTop) + parseFloat(style.marginBottom);
  };
  const measure = () => {
    root.style.setProperty("--top-h", `${Math.ceil(outer(".top") + outer(".banner"))}px`);
    root.style.setProperty("--bottom-h", `${Math.ceil(outer(".waiting") + outer(".tabs"))}px`);
  };
  const watch = new ResizeObserver(measure);
  for (const node of app.querySelectorAll(":scope > .top, :scope > .banner, :scope > .waiting, :scope > .tabs")) watch.observe(node);
  measure();
}
