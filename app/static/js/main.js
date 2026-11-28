import { getJson, postJson } from "./api.js";

const userEl = document.getElementById("user");
const errorEl = document.getElementById("error");

function showError(err) {
  errorEl.textContent = String(err.message || err);
  errorEl.hidden = false;
}

async function renderUser() {
  const me = await getJson("/api/me");
  const roles = me.roles.length ? me.roles.join(", ") : "no role assigned";
  userEl.textContent = `${me.name} (${roles})`;
  document.getElementById("live-link").hidden = !me.roles.some((r) => r === "IR" || r === "Admin");
}

async function setupMockRole() {
  let info;
  try {
    info = await getJson("/api/mock/role");
  } catch {
    return; // not in mock mode
  }
  const select = document.getElementById("role");
  for (const role of info.available) {
    const opt = document.createElement("option");
    opt.value = opt.textContent = role;
    opt.selected = role === info.role;
    select.append(opt);
  }
  select.addEventListener("change", async () => {
    try {
      await postJson("/api/mock/role", { role: select.value });
      await renderUser();
    } catch (err) {
      showError(err);
    }
  });
  document.getElementById("mock").hidden = false;
}

renderUser().then(setupMockRole).catch(showError);
