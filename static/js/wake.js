// Only on the copy of the front page that Netlify keeps. The server sleeps when
// nobody visits, so this wakes it and adds what only the server knows: who is
// signed in, the key of the contact form and any message about it.

const PATIENCE = 4 * 60 * 1000;
const pause = (time) => new Promise((resolve) => setTimeout(resolve, time));

const askServer = async () => {
  const start = Date.now();
  let address = "/live/";
  while (Date.now() - start < PATIENCE) {
    try {
      const response = await fetch(address, { cache: "no-store" });
      // Netlify can have a new version before the server does.
      if (response.status === 404) address = "/terms/";
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      // A server that is still starting answers with a page of its own.
      if (page.querySelector(".site-actions")) return page;
    } catch { /* No answer yet. */ }
    await pause(2000);
  }
  return null;
};

const form = document.querySelector("#contact form");

const refresh = (page) => {
  document.querySelector(".site-actions").replaceWith(page.querySelector(".site-actions"));
  const dashboard = page.querySelector("#site-nav .phone-only");
  if (dashboard) document.getElementById("site-nav").append(dashboard);
  const key = page.querySelector("#contact [name=csrfmiddlewaretoken]");
  if (key) form.elements.csrfmiddlewaretoken.value = key.value;
  form.querySelector(".sfc-fields").before(...page.querySelectorAll("#contact .notice"));
};

let awake = false;
const server = askServer().then((page) => {
  if (page) refresh(page);
  awake = Boolean(page);
  return awake;
});

const notice = document.getElementById("waking");
const hide = () => notice.close();
notice.querySelector("button").addEventListener("click", () => location.reload());
window.addEventListener("pageshow", hide);

// Wait for the server behind a StockFlow message, then do what was asked.
const whenAwake = async (action) => {
  notice.showModal();
  if (!await server) notice.classList.add("is-late");
  else if (notice.open) action();
};

document.addEventListener("click", (event) => {
  const link = event.target.closest("a[href]");
  const plain = event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey;
  if (awake || !plain || !link || link.target || link.origin !== location.origin || link.pathname === "/") return;
  event.preventDefault();
  whenAwake(() => location.assign(link.href));
});

form.addEventListener("submit", (event) => {
  if (awake) return;
  event.preventDefault();
  whenAwake(() => form.submit());
});
