import { styles } from "./styles.js";

function openSound(root, card, ids) {
  const existingHost = root.__merossDialogHost;
  if (existingHost?.isConnected) {
    if (existingHost.shadowRoot?.querySelector("dialog")?.open) return;
    existingHost.remove();
  }
  const host = document.createElement("div");
  host.dataset.merossDialog = "sound";
  host.attachShadow({ mode: "open" }).innerHTML = `<style>${styles}</style><dialog></dialog>`;
  const dialog = host.shadowRoot.querySelector("dialog");
  root.__merossDialogHost = host;
  dialog.className = "sound";
  dialog.setAttribute("aria-labelledby", "sound-title");
  dialog.innerHTML = `<h2 id="sound-title">Sound setting
      <button type="button" aria-label="Close">×</button></h2>
    <main>
      <select aria-label="Alarm sound"></select>
      <p>Test plays the sound once without saving it.</p>
    </main>
    <div role="status"></div>
    <footer><button type="button" class="test">Test</button>
      <button type="button" class="save">Save</button></footer>`;
  const select = dialog.querySelector("select");
  const status = dialog.querySelector("[role=status]");
  const [close, test, save] = dialog.querySelectorAll("button");
  const expiry = setTimeout(() => {
    if (dialog.open) dialog.close();
  }, 120000);
  const state = card.hass.states[ids.select];
  const options = state?.attributes.options ?? [];
  if (!options.includes(state?.state)) select.add(new Option("Choose a sound", ""));
  for (const option of options) {
    select.add(new Option(card.hass.formatEntityState(state, option), option));
  }
  select.value = options.includes(state?.state) ? state.state : "";

  function update(busy = false) {
    select.disabled = close.disabled = busy;
    test.disabled = busy || !select.value || select.value === "no_sound";
    save.disabled = busy || !select.value;
  }
  async function perform(action) {
    const option = select.value;
    const preview = action === "test";
    if (!option) {
      status.className = "error";
      status.textContent = "Choose a sound first.";
      update();
      return;
    }
    update(true);
    status.className = "";
    status.textContent = preview ? "Testing…" : "Saving…";
    try {
      const { hass } = card;
      if ([ids.select, ids[action]].some((id) => !hass.states[id] || hass.states[id].state === "unavailable")) {
        throw new Error("Device unavailable");
      }
      // The selector stages the choice in HA. Only the Save button persists it.
      await hass.callService("select", "select_option", { entity_id: ids.select, option });
      await hass.callService("button", "press", { entity_id: ids[action] });
      status.textContent = preview ? "Test complete. Device setting unchanged." : "Sound saved.";
    } catch (err) {
      console.warn("Meross sound setting", err);
      status.className = "error";
      status.textContent = preview ? "Could not test the sound. Wake the device and try again." :
        "Could not confirm the saved sound. Wake the device and try again.";
    } finally {
      update();
    }
  }
  close.onclick = () => dialog.close();
  dialog.oncancel = (event) => { if (close.disabled) event.preventDefault(); };
  dialog.onclose = () => {
    clearTimeout(expiry);
    if (root.__merossDialogHost === host) root.__merossDialogHost = undefined;
    host.remove();
  };
  select.onchange = () => {
    status.className = "";
    status.textContent = select.value === "no_sound" ? "Save to mute alarm sounds." : "";
    update();
  };
  test.onclick = () => perform("test");
  save.onclick = () => perform("save");
  update();
  document.body.append(host);
  dialog.showModal();
}

export function groupSoundControls(root, card, entry) {
  const button = document.createElement("button");
  button.className = "entry";
  button.type = "button";
  button.hidden = true;
  button.setAttribute("aria-haspopup", "dialog");
  button.innerHTML = `<ha-icon icon="mdi:volume-high"></ha-icon>Sound setting<span aria-hidden="true">›</span>`;
  root.append(button);
  let hidden = [];
  function restore() {
    for (const row of hidden) row.hidden = false;
    hidden = [];
  }
  function sync() {
    const entries = card.entities.filter((e) => e.config_entry_id === entry.config_entry_id &&
      e.device_id === entry.device_id && e.platform === "meross_rpc" && !e.disabled_by);
    const find = (key) => entries.find((e) => e.translation_key === key)?.entity_id;
    const ids = { select: find("buzzer_sound"), test: find("test_buzzer"), save: find("save_buzzer") };
    // Match HA's rendered entity rows by ID, independent of labels and list order.
    const rows = new Map();
    for (const row of card.shadowRoot.querySelectorAll('#entities [role="listitem"]')) {
      const entity = row.firstElementChild;
      const id = entity?._config?.entity ?? entity?.config?.entity;
      if (id) rows.set(id, row);
    }
    restore();
    if (!Object.values(ids).every((id) => id && rows.has(id) && card.hass.states[id])
        || !card.hass.states[ids.select].attributes.options?.length) {
      button.hidden = true;
      return;
    }
    button.onclick = () => openSound(root, card, ids);
    button.hidden = false;
    hidden = Object.values(ids).map((id) => rows.get(id)).filter((row) => !row.hidden);
    for (const row of hidden) row.hidden = true;
  }
  const observer = new MutationObserver(sync);
  observer.observe(card.shadowRoot, { childList: true, subtree: true });
  sync();
  let active = true;
  if (button.hidden && card.shadowRoot.querySelector("hui-select-entity-row")) {
    Promise.all(["hui-select-entity-row", "hui-button-entity-row"].map(
      (tag) => customElements.whenDefined(tag)
    )).then(() => { if (active) sync(); });
  }
  return () => { active = false; observer.disconnect(); restore(); };
}
