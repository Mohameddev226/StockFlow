// The dashboard: a new period without reloading the page, and arrow keys in the chart.

document.addEventListener("change", async (event) => {
  const form = event.target.closest("[data-period]");
  if (!form) return;
  const url = `?${new URLSearchParams(new FormData(form))}`;
  const parts = [...document.querySelectorAll("[data-refresh]")];
  parts.forEach((part) => part.classList.add("is-loading"));
  try {
    const response = await fetch(url);
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    const fresh = [...page.querySelectorAll("[data-refresh]")];
    // Another page, or the store has just made its first sale.
    if (fresh.map((part) => part.id).join() !== parts.map((part) => part.id).join()) {
      throw new Error("Not the same dashboard");
    }
    parts.forEach((part, i) => part.replaceWith(fresh[i]));
    history.replaceState(null, "", url);
    document.querySelector("[data-period] select").focus();
  } catch {
    // Offline or signed out: a normal page load shows the right message.
    location.assign(url);
  }
});

document.addEventListener("keydown", (event) => {
  const column = event.target.closest(".sfd-col");
  const move = { ArrowLeft: "previousElementSibling", ArrowRight: "nextElementSibling" }[event.key];
  if (!column || !move) return;
  event.preventDefault();
  column[move]?.focus();
});
