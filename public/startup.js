const main = document.querySelector("#main");
function unavailable(message, reload) {
  main.replaceChildren(document.querySelector("#workspace-error").content.cloneNode(true));
  main.querySelector('[role="alert"]').textContent = message;
  const button = main.querySelector("button");
  if (reload) button.addEventListener("click", () => location.reload());
  else {
    button.textContent = "Try again";
    button.addEventListener("click", () => {
      main.focus();
      void openWorkspace();
    });
  }
}

async function openWorkspace() {
  main.replaceChildren(document.querySelector("#workspace-loading").content.cloneNode(true));
  const reload = main.querySelector("button");
  reload.addEventListener("click", () => location.reload());
  const slow = setTimeout(() => { reload.hidden = false; }, 8000);
  try {
    const app = await import("./app.js").catch(() => null);
    if (!app) return unavailable("Some workspace files did not load.", true);
    await app.initialize();
  } catch (error) {
    unavailable(error.message, false);
  } finally {
    clearTimeout(slow);
  }
}

void openWorkspace();
