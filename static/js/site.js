const links = document.getElementById("site-nav");

// Close the mobile menu after choosing a section.
links.addEventListener("click", (event) => {
  if (event.target.closest("a") && links.classList.contains("show")) {
    bootstrap.Collapse.getOrCreateInstance(links).hide();
  }
});

// Underline the section that is being read.
const sections = new Map();
for (const link of links.querySelectorAll("a")) {
  const section = document.getElementById(link.hash.slice(1));
  if (section) sections.set(section, link);
}
const visible = new Set();
const reading = new IntersectionObserver((entries) => {
  for (const { target, isIntersecting } of entries) visible[isIntersecting ? "add" : "delete"](target);
  if (!visible.size) return;
  const [section] = visible;
  links.querySelector("[aria-current]")?.removeAttribute("aria-current");
  sections.get(section).setAttribute("aria-current", "true");
}, { rootMargin: "-40% 0px -59%" });
sections.forEach((link, section) => reading.observe(section));
