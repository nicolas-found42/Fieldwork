document.documentElement.classList.add("has-js");
const toggle = document.querySelector(".mobile-toggle");
const input = document.querySelector("#doc-search");
const results = document.querySelector("#results");
const root = new URL(document.body.dataset.docsRoot, location.href);
let index;
toggle.addEventListener("click", () => {
  toggle.setAttribute(
    "aria-expanded",
    toggle.getAttribute("aria-expanded") !== "true",
  );
});
async function search() {
  const query = input.value.trim().toLowerCase();
  results.hidden = !query;
  results.replaceChildren();
  if (!query) return;
  try {
    index ??= fetch(new URL("assets/search.json", root)).then((response) => {
      if (!response.ok) throw Error("unavailable");
      return response.json();
    });
    const entries = await index;
    if (input.value.trim().toLowerCase() !== query) return;
    const words = query.split(/\s+/);
    const matches = entries
      .filter((row) =>
        words.every((word) =>
          (row.title + " " + row.section).toLowerCase().includes(word),
        ),
      )
      .slice(0, 16);
    for (const row of matches) {
      const link = document.createElement("a");
      link.href = new URL(row.url, root);
      link.textContent = row.section
        ? row.section + " · " + row.title
        : row.title;
      results.append(link);
    }
    if (!matches.length) results.textContent = "No matching pages or headings.";
  } catch {
    index = undefined;
    results.textContent = "Search is unavailable. Browse the pages below.";
  }
}
input.addEventListener("input", search);
input.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    input.value = "";
    search();
    input.focus();
  }
  if (event.key === "ArrowDown") {
    event.preventDefault();
    results.querySelector("a")?.focus();
  }
});
document.addEventListener("keydown", (event) => {
  if (
    event.key !== "/" ||
    event.altKey ||
    event.ctrlKey ||
    event.metaKey ||
    event.target.closest("input,textarea,[contenteditable=true]")
  )
    return;
  event.preventDefault();
  if (toggle.offsetWidth) toggle.setAttribute("aria-expanded", "true");
  input.focus();
});
