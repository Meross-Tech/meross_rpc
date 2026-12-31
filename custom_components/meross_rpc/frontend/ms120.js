import { openAlarms } from "./alarm.js";
import { watchMuteButton } from "./button-action.js";
import { groupSoundControls } from "./sound.js";
import { styles, wakeHintStyles } from "./styles.js";

// The HA device page has no public extension slot.
const shortcut = "meross-ms120-alarms";

function devicePage() {
  let el = document;
  for (const tag of ["home-assistant", "home-assistant-main", "partial-panel-resolver",
    "ha-panel-config", "ha-config-devices", "ha-config-device-page"]) {
    el = el.shadowRoot?.querySelector(tag) ?? el.querySelector(tag);
    if (!el) return;
  }
  return el;
}

let timer;
let mounted;
const layout = new MutationObserver(() => {
  if (!mounted?.isConnected) onRoute();
});

function onRoute() {
  clearTimeout(timer);
  const id = location.pathname.match(/^\/config\/devices\/device\/([^/]+)\/?$/)?.[1];
  if (mounted && (mounted.deviceId !== id || !mounted.isConnected)) {
    layout.disconnect();
    mounted.restoreSound?.();
    mounted.restoreMute?.();
    mounted.wakeHint.remove();
    mounted.shadowRoot.__merossDialogHost?.shadowRoot.querySelector("dialog")?.close();
    mounted.remove();
    mounted = undefined;
  }
  if (!id || mounted) return;
  const page = devicePage();
  const hass = page?.hass;
  const device = hass?.devices?.[id];
  const isMs120 = /^(Meross )?MS120$/i.test(device?.model ?? "");
  const isMs420 = /^(Meross )?MS420$/i.test(device?.model ?? "");
  if (device && hass.user && (!hass.user.is_admin || (!isMs120 && !isMs420))) return;
  // The router and device cards are lazy-loaded.
  if (!device || !hass.user || page.deviceId !== id) {
    timer = setTimeout(onRoute, 500);
    return;
  }
  for (const card of page.shadowRoot?.querySelectorAll("ha-device-entities-card") ?? []) {
    const entry = card.entities?.find((e) => e.device_id === id && e.entity_category === "config"
      && e.platform === "meross_rpc" && device.config_entries.includes(e.config_entry_id));
    const container = card.shadowRoot?.querySelector("ha-card");
    if (!entry || !container || container.querySelector(shortcut)) continue;
    mounted = document.createElement(shortcut);
    mounted.deviceId = id;
    const root = mounted.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${styles}</style>
      <button class="entry" type="button" aria-haspopup="dialog">
        <ha-icon icon="mdi:bell-outline"></ha-icon>Alarm conditions<span aria-hidden="true">›</span>
      </button>
      ${isMs420 ? `<button class="entry" type="button" aria-haspopup="dialog">
        <ha-icon icon="mdi:bell-plus-outline"></ha-icon>Custom alarms<span aria-hidden="true">›</span>
      </button>` : ""}`;
    const [alarmButton, customAlarmButton] = root.querySelectorAll("button");
    alarmButton.onclick = () => openAlarms(root, card, entry.config_entry_id);
    customAlarmButton?.addEventListener("click", () =>
      openAlarms(root, card, entry.config_entry_id, "custom_alarms"));
    // The card renders its header above the default slot.
    const hint = document.createElement("meross-ms120-wake-hint");
    hint.setAttribute("role", "note");
    hint.attachShadow({ mode: "open" }).innerHTML = `<style>${wakeHintStyles}</style>
      <ha-icon icon="mdi:information-outline" aria-hidden="true"></ha-icon>
      <span>Before changing settings, press the button on your ${isMs120 ? "MS120" : "MS420"} to wake it up.</span>`;
    container.prepend(hint);
    mounted.wakeHint = hint;
    container.append(mounted);
    if (isMs120 || isMs420) mounted.restoreMute = watchMuteButton(card, entry);
    mounted.restoreSound = groupSoundControls(root, card, entry);
    layout.observe(page.shadowRoot, { childList: true, subtree: true });
    return;
  }
  timer = setTimeout(onRoute, 1000);
}

window.addEventListener("location-changed", onRoute);
window.addEventListener("popstate", onRoute);
onRoute();
