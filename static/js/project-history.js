/* Loyiha tarixi yon paneli: «Tarix» tugmasi ochadi/yopadi, Esc ham yopadi.
   JS ishlamasa, tugma oddiy havola bo'lib tarix sahifasini ochadi. */
(function () {
  "use strict";
  var panel = document.getElementById("pd-history");
  var toggle = document.querySelector("[data-history-toggle]");
  if (!panel || !toggle) return;
  var body = panel.querySelector("[data-history-body]");

  function load() {
    body.textContent = "…";
    fetch(panel.dataset.url, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) { body.innerHTML = html; })
      .catch(function () { body.textContent = panel.dataset.error; });
  }
  function isOpen() { return panel.classList.contains("is-open"); }
  function setOpen(open) {
    if (open) {
      panel.hidden = false;
      void panel.offsetWidth; // joylashuv hisoblansin — aks holda animatsiya o'ynamaydi
      load();
    }
    panel.classList.toggle("is-open", open);
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (!open) setTimeout(function () { if (!isOpen()) panel.hidden = true; }, 220);
  }

  toggle.addEventListener("click", function (event) {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    setOpen(!isOpen());
  });
  panel.querySelector("[data-history-close]").addEventListener("click", function () { setOpen(false); });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && isOpen()) setOpen(false);
  });
})();
