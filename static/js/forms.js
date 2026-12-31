// Prevent double submission, and restore the button if the visitor comes back.
for (const form of document.querySelectorAll("[data-submit-once]")) {
  const button = form.querySelector("button[type=submit]");
  form.addEventListener("submit", () => { button.disabled = true; });
  window.addEventListener("pageshow", () => { button.disabled = false; });
}
