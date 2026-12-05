document.documentElement.classList.add("has-js");

const toggle = document.querySelector(".mobile-toggle");
const search = document.querySelector(".manual-search");
const input = document.querySelector("#doc-search");
const results = document.querySelector("#results");
const status = search.querySelector(".search-status");
const root = new URL(document.body.dataset.docsRoot, location.href);
const limit = 16;
let index;
let searchVersion = 0;

toggle.addEventListener("click", () => {
  toggle.setAttribute(
    "aria-expanded",
    toggle.getAttribute("aria-expanded") !== "true",
  );
});

function normalize(text) {
  return text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().trim();
}

function loadIndex() {
  index ??= fetch(new URL("assets/search.json", root))
    .then((response) => {
      if (!response.ok) throw Error("Search index unavailable");
      return response.json();
    })
    .catch((error) => {
      index = undefined;
      throw error;
    });
  return index;
}

function matchRank(row, query, words) {
  const names = (
    row.section ? [row.section] : [row.title, row.label ?? ""]
  ).map(normalize);
  if (names.includes(query)) return 0;
  if (names.some((name) => name.startsWith(query))) return 1;
  if (names.some((name) => words.every((word) => name.includes(word)))) return 2;

  if (row.section) {
    const title = normalize(row.title);
    const heading = names[0];
    if (
      words.some((word) => heading.includes(word)) &&
      words.every((word) => heading.includes(word) || title.includes(word))
    ) {
      return 3;
    }
  }
  return Infinity;
}

async function updateResults() {
  const version = ++searchVersion;
  const query = normalize(input.value).replace(/\s+/g, " ");
  results.hidden = true;
  results.replaceChildren();
  status.textContent = "";
  if (!query) return;

  const loading = setTimeout(() => {
    if (version === searchVersion) status.textContent = "Searching the manual…";
  }, 200);
  try {
    const entries = await loadIndex();
    if (version !== searchVersion) return;
    const words = query.split(" ");
    const matches = entries
      .map((row) => ({ row, rank: matchRank(row, query, words) }))
      .filter(({ rank }) => Number.isFinite(rank))
      .sort(
        (a, b) =>
          a.rank - b.rank ||
          Number(Boolean(a.row.section)) - Number(Boolean(b.row.section)),
      );
    const items = matches.slice(0, limit).map(({ row }) => {
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = new URL(row.url, root);
      link.textContent = row.section
        ? row.section + " · " + row.title
        : row.title;
      item.append(link);
      return item;
    });
    results.replaceChildren(...items);
    results.hidden = !items.length;
    if (!items.length) {
      status.textContent = "No matching titles or headings. Try a shorter term.";
    } else if (matches.length > limit) {
      status.textContent = `Showing ${limit} of ${matches.length} matches. Refine your search.`;
    } else {
      status.textContent = matches.length === 1 ? "1 match" : `${matches.length} matches`;
    }
  } catch {
    if (version === searchVersion) {
      status.textContent = "Search couldn’t load. Try again or browse the documentation.";
    }
  } finally {
    clearTimeout(loading);
  }
}

input.addEventListener("input", updateResults);
search.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && input.value) {
    event.preventDefault();
    input.value = "";
    updateResults();
    input.focus();
    return;
  }
  if (event.key === "Enter" && event.target === input) {
    results.querySelector("a")?.focus();
    if (results.hidden && input.value) updateResults();
    return;
  }
  if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
  const links = Array.from(results.querySelectorAll("a"));
  if (!links.length) return;
  const current = links.indexOf(event.target);
  const next = event.key === "ArrowDown" ? links[current + 1] : links[current - 1];
  if (next || (current === 0 && event.key === "ArrowUp")) {
    event.preventDefault();
    (next ?? input).focus();
  }
});

const scrollers = document.querySelectorAll("article pre, .table-scroll");
if (scrollers.length) {
  const updateScroller = (element) => {
    if (element.scrollWidth > element.clientWidth) {
      element.tabIndex = 0;
    } else {
      element.removeAttribute("tabindex");
    }
  };
  const observer = new ResizeObserver((entries) => {
    for (const { target } of entries) updateScroller(target);
  });
  for (const element of scrollers) {
    updateScroller(element);
    observer.observe(element);
  }
}
