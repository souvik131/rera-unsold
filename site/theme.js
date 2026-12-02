(function () {
  var KEY = "parramato-theme";
  function choice() {
    return localStorage.getItem(KEY) || "system";
  }
  function apply(c) {
    var dark = c === "dark" || (c === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.documentElement.dataset.themeChoice = c;
    document.querySelectorAll("[data-theme-choice]").forEach(function (btn) {
      btn.setAttribute("aria-pressed", btn.getAttribute("data-theme-choice") === c ? "true" : "false");
    });
    document.dispatchEvent(new Event("parramato-theme"));
  }
  apply(choice());
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-theme-choice]");
    if (!btn) return;
    var c = btn.getAttribute("data-theme-choice");
    localStorage.setItem(KEY, c);
    apply(c);
  });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", function () {
    if (choice() === "system") apply("system");
  });
})();
