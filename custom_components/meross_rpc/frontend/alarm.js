import { styles } from "./styles.js";

const endpoint = "config/config_entries/options/flow";

function renderBasicAlarms(fields, text) {
  const section = document.createElement("section");
  section.className = "basic-alarms";
  for (const field of fields) {
    const label = document.createElement("label");
    const select = document.createElement("select");
    select.name = field.name;
    select.required = true;
    for (const [value, name] of field.options) {
      select.add(new Option(name, value, value === field.default, value === field.default));
    }
    label.append(text(`step.basic_alarms.data.${field.name}`) || field.name.replaceAll("_", " "), select);
    section.append(label);
  }
  return section;
}

function renderCustomAlarms(fields, text) {
  const section = document.createElement("section");
  section.className = "custom-alarms";
  for (let index = 1; index <= 3; index++) {
    const group = document.createElement("section");
    const heading = document.createElement("h3");
    heading.textContent = `Alert ${index}`;
    group.append(heading);
    for (const field of fields.filter((item) => item.name.startsWith(`custom_${index}_`))) {
      const label = document.createElement("label");
      const input = field.type === "select" ? document.createElement("select") : document.createElement("input");
      input.name = field.name;
      input.required = field.name.endsWith("_name");
      if (field.type === "select") {
        for (const [value, name] of field.options) input.add(new Option(name, value, value === field.default, value === field.default));
      } else if (field.type === "boolean") {
        input.type = "checkbox";
        input.checked = field.default;
      } else {
        input.type = "text";
        input.value = field.default ?? "";
      }
      label.append(text(`step.custom_alarms.data.${field.name}`) || field.name.replaceAll("_", " "), input);
      group.append(label);
    }
    section.append(group);
  }
  return section;
}

// Build controls from the same serialized Options Flow schema as the integration settings.
function renderSection(section, text) {
  const group = document.createElement("section");
  group.id = section.name;
  const fields = new Map();
  const labelKey = `step.alarms.sections.${section.name}`;
  for (const field of section.schema) {
    const label = document.createElement("label");
    const number = field.selector?.number;
    const input = document.createElement(field.type === "select" ? "select" : "input");
    input.name = field.name;
    const title = field.name === "enabled" ? text(`${labelKey}.name`) : text(`${labelKey}.data.${field.name}`);
    label.append(title || (field.name === "enabled" ? section.name : field.name).replaceAll("_", " "));
    if (number) {
      label.append(` (${number.unit_of_measurement})`);
      Object.assign(input, { type: "number", min: number.min, max: number.max, step: number.step });
      input.placeholder = `${number.min} – ${number.max}`;
      input.value = field.default ?? "";
    } else if (field.type === "select") {
      for (const [value, name] of field.options) input.add(new Option(name, value));
      input.value = field.default;
    } else {
      input.type = "checkbox";
      input.setAttribute("role", "switch");
      input.checked = field.default;
    }
    fields.set(field.name, input);
    label.append(input);
    group.append(label);
  }
  function refresh() {
    const enabled = fields.get("enabled").checked;
    const metric = fields.get("monitored_item")?.value;
    for (const [name, input] of fields) {
      const visible = name === "enabled" || (enabled &&
        (!name.startsWith("threshold_") || name === `threshold_${metric}`));
      input.parentElement.hidden = input.disabled = !visible;
      input.required = visible && name !== "enabled";
    }
  }
  group.addEventListener("change", refresh);
  refresh();
  return group;
}

function readSettings(main) {
  const data = {};
  for (const section of main.querySelectorAll("section")) {
    const values = {};
    for (const field of section.querySelectorAll("input:enabled, select:enabled")) {
      values[field.name] = field.type === "checkbox" ? field.checked :
        field.type === "number" ? field.valueAsNumber : field.value;
    }
    data[section.id] = values;
  }
  return data;
}

export async function openAlarms(root, card, entryId, requestedStep) {
  const existingHost = root.__merossDialogHost;
  if (existingHost?.isConnected) {
    if (existingHost.shadowRoot?.querySelector("dialog")?.open) return;
    existingHost.remove();
  }
  const hass = card.hass;
  const host = document.createElement("div");
  host.dataset.merossDialog = "alarm";
  host.attachShadow({ mode: "open" }).innerHTML = `<style>${styles}</style><dialog></dialog>`;
  const dialog = host.shadowRoot.querySelector("dialog");
  root.__merossDialogHost = host;
  dialog.setAttribute("aria-labelledby", "title");
  dialog.innerHTML = `<form>
    <h2 id="title">Alarm conditions</h2><main></main>
    <div role="status">Reading settings…</div>
    <footer><button type="button">Cancel</button><button type="submit" hidden>Save</button></footer>
  </form>`;
  const form = dialog.querySelector("form");
  const main = dialog.querySelector("main");
  const status = dialog.querySelector("[role=status]");
  const [cancel, save] = dialog.querySelectorAll("button");
  const text = (key) => card.hass.localize(`component.meross_rpc.options.${key}`);
  let url;
  let step;
  let busy = true;
  const expiry = setTimeout(() => {
    busy = false;
    if (dialog.open) dialog.close();
  }, 120000);
  const cleanup = () => {
    if (url && !busy) {
      hass.callApi("DELETE", url).catch(() => {});
      url = undefined;
    }
  };
  cancel.onclick = () => {
    cleanup();
    dialog.close();
  };
  dialog.oncancel = (event) => { if (cancel.disabled) event.preventDefault(); };
  dialog.onclose = () => {
    clearTimeout(expiry);
    cleanup();
    if (root.__merossDialogHost === host) root.__merossDialogHost = undefined;
    host.remove();
  };
  document.body.append(host);
  dialog.showModal();

  function finish(message, error) {
    status.textContent = message;
    status.classList.toggle("error", error);
    main.replaceChildren();
    save.hidden = true;
    cancel.textContent = "Close";
  }

  function updateSave() {
    save.disabled = busy || (step === "basic_alarms" && !main.querySelector("option:checked:not([selected])"));
  }
  form.onchange = updateSave;

  async function request(settings) {
    busy = true;
    try {
      if (!settings) {
        await hass.loadBackendTranslation("options", "meross_rpc");
        if (!dialog.open) return;
        const menu = await hass.callApi("POST", endpoint, { handler: entryId });
        if (menu.type === "abort") return finish(text(`abort.${menu.reason}`) || menu.reason, true);
        if (!menu.flow_id) throw new Error("Missing options flow ID");
        url = `${endpoint}/${menu.flow_id}`;
        if (!dialog.open) return;
        step = requestedStep && menu.menu_options?.includes(requestedStep) ? requestedStep :
          menu.menu_options?.find((id) => id === "alarms" || id === "basic_alarms");
        if (!step) throw new Error("Missing alarms menu");
      }
      const result = await hass.callApi("POST", url, settings ?? { next_step_id: step });
      if (result.type === "abort" || result.type === "create_entry") {
        url = undefined;
        if (result.type === "abort") return finish(text(`abort.${result.reason}`) || result.reason, true);
        return finish("Alarm settings saved.", false);
      }
      if (!dialog.open) return;
      if (result.step_id !== step) throw new Error("Unexpected alarm configuration step");
      if (settings) {
        status.className = "error";
        status.textContent = text(`error.${result.errors?.base}`) || "Check the limits and try again.";
        return;
      }
      const hint = document.createElement("p");
      if (step === "basic_alarms") {
        hint.textContent = text("step.basic_alarms.description") ||
          "Choose when each sensor should trigger an alarm. Press the MS420 button before saving.";
        main.append(hint, renderBasicAlarms(result.data_schema, text));
      } else if (step === "custom_alarms") {
        hint.textContent = text("step.custom_alarms.description") ||
          "Enable an alert and choose at least one condition. Press the MS420 button before saving.";
        main.append(hint, renderCustomAlarms(result.data_schema, text));
      } else {
        hint.textContent = "A range alarm triggers inside the limits after the delay.";
        main.append(hint, ...result.data_schema.map((s) => renderSection(s, text)));
      }
      status.textContent = "";
      save.hidden = false;
    } catch (err) {
      console.warn("Meross alarm conditions", err);
      finish(settings ? "Could not confirm the changes. Reopen to check the device settings." :
        "Could not read alarm settings. Wake the device and retry, or use Meross integration settings.", true);
    } finally {
      busy = false;
      main.inert = cancel.disabled = false;
      updateSave();
      if (!dialog.open) cleanup();
    }
  }
  form.onsubmit = (event) => {
    event.preventDefault();
    if (busy || save.disabled || save.hidden) return;
    const data = step === "basic_alarms" || step === "custom_alarms" ?
      Object.fromEntries(new FormData(form)) : readSettings(main);
    if (step === "custom_alarms") {
      for (const input of form.querySelectorAll("input[type=checkbox]")) {
        data[input.name] = input.checked;
      }
    }
    main.inert = cancel.disabled = save.disabled = true;
    status.className = "";
    status.textContent = "Saving and checking the device…";
    request(data);
  };
  await request();
}
