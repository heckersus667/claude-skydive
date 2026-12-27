import { api } from "./api.js";
import { h, fill } from "./dom.js";
import { t } from "./i18n.js";
import { icon } from "./icons.js";

export function showLogin(onDone) {
  const box = document.getElementById("login");
  document.getElementById("app").hidden = true;
  const problem = h("p", { class: "problem", role: "alert" });
  const field = h("input", {
    type: "password", id: "password", name: "password", required: true, autocomplete: "current-password", enterkeyhint: "go",
  });
  const go = h("button", { type: "submit", class: "btn primary big" }, h("span", {}, t("login.go")));
  const form = h("form", {
    class: "login-card",
    onsubmit: async (event) => {
      event.preventDefault();
      problem.textContent = "";
      go.disabled = true;
      try {
        await api.login(field.value);
        field.value = "";
        box.hidden = true;
        onDone();
      } catch (error) {
        problem.textContent = error.status === 0 ? t("error.offline")
          : error.status === 429 ? t("login.slow") : t("login.wrong");
        field.select();
      } finally {
        go.disabled = false;
      }
    },
  },
    h("img", { src: "/icons/icon.svg", alt: "", width: "88", height: "88" }),
    h("h1", {}, "Claude Skydive"),
    h("p", { class: "login-host" }, icon("hub"), location.host),
    // Helps password managers to store the entry.
    h("input", { type: "text", name: "username", value: "owner", autocomplete: "username", hidden: true, tabindex: "-1" }),
    h("label", { for: "password" }, t("login.password")), field, problem, go,
    h("p", { class: "note" }, t("login.help")));
  fill(box, form);
  box.hidden = false;
}
