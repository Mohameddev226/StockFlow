// The sidebar: the shelf under the open page, the groups, the small menu, and
// the menu that slides in on phones and tablets.
(() => {
  const side = document.getElementById("sfn");
  const nav = side.querySelector(".sfn-nav");
  const shelf = side.querySelector(".sfn-shelf");
  const toggle = side.querySelector(".sfn-toggle");
  const menu = document.querySelector(".sfn-menu");
  const shade = document.querySelector(".sfn-shade");
  const groups = [...side.querySelectorAll(".sfn-group")];
  const current = nav.querySelector('.sfn-link[aria-current="page"]');
  const phone = window.matchMedia("(max-width: 900px)");

  // What this person chose, kept in the browser: {small: true, closed: {stock: true}}
  const KEY = "stockflow-menu";
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY)) || {}; } catch { /* Not available. */ }
  const save = () => {
    try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch { /* Not available. */ }
  };

  const place = () => {
    if (!current) {
      shelf.style.display = "none";
      return;
    }
    const group = current.closest(".sfn-group");
    const onGroup = Boolean(group) && !group.open;
    const target = onGroup ? group.querySelector("summary") : current;
    const top = target.getBoundingClientRect().top - nav.getBoundingClientRect().top;
    shelf.classList.toggle("on-group", onGroup);
    shelf.style.transform = `translateY(${top + nav.scrollTop + (onGroup ? 6 : 0)}px)`;
  };

  const closedAtFirst = new Map(groups.map((group) => [group, !group.open]));
  const isClosed = (group) => saved.closed?.[group.dataset.group] ?? closedAtFirst.get(group);
  groups.forEach((group) => {
    const here = group.contains(current);
    group.classList.toggle("has-current", here);
    group.open = here || !isClosed(group);
    group.addEventListener("toggle", place);
    group.querySelector("summary").addEventListener("click", () => {
      // The click is handled before the group opens or closes.
      saved.closed = { ...saved.closed, [group.dataset.group]: group.open };
      save();
    });
  });

  const setSmall = (small) => {
    groups.forEach((group) => {
      group.open = small || group.contains(current) || !isClosed(group);
    });
    side.classList.toggle("is-small", small);
    toggle.setAttribute("aria-label", small ? "Make the menu wide" : "Make the menu small");
    place();
    if (current?.getClientRects().length) current.scrollIntoView({ block: "nearest" });
  };

  const setOpen = (open) => {
    side.classList.toggle("is-open", open);
    menu.setAttribute("aria-expanded", open);
    if (open) {
      place();
      toggle.setAttribute("aria-label", "Close the menu");
      toggle.focus();
    } else {
      menu.focus();
    }
  };

  toggle.addEventListener("click", () => {
    if (phone.matches) {
      setOpen(false);
      return;
    }
    saved.small = !side.classList.contains("is-small");
    save();
    setSmall(saved.small);
  });
  menu.addEventListener("click", () => setOpen(true));
  shade.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && side.classList.contains("is-open")) setOpen(false);
  });
  // The menu only slides when someone uses it, not when a page opens.
  const keepStill = () => {
    side.classList.add("is-still");
    requestAnimationFrame(() => requestAnimationFrame(() => side.classList.remove("is-still")));
  };
  // For example a tablet that is turned on its side.
  phone.addEventListener("change", () => {
    keepStill();
    side.classList.remove("is-open");
    menu.setAttribute("aria-expanded", false);
    setSmall(Boolean(saved.small) && !phone.matches);
  });
  window.addEventListener("resize", place);
  document.fonts?.ready.then(place);

  keepStill();
  if (saved.small && !phone.matches) setSmall(true);
  nav.classList.add("is-live");
  place();
  current?.scrollIntoView({ block: "nearest" });
})();
