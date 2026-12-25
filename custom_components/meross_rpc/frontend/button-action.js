// Keep the native HA button and its entity ID. Only its device-page row is conditional.
export function watchMuteButton(card, entry) {
  let entityId;
  let subscription;
  let hiddenRow;
  let alarm = false;
  let online = false;

  function restore() {
    if (hiddenRow) hiddenRow.hidden = false;
    hiddenRow = undefined;
  }

  function render() {
    restore();
    if (!entityId || (alarm && online)) return;
    for (const row of card.shadowRoot.querySelectorAll('#entities [role="listitem"]')) {
      const entity = row.firstElementChild;
      if ((entity?._config?.entity ?? entity?.config?.entity) === entityId && !row.hidden) {
        hiddenRow = row;
        row.hidden = true;
        break;
      }
    }
  }

  function sync() {
    const id = card.entities.find((e) => e.device_id === entry.device_id &&
      e.config_entry_id === entry.config_entry_id && e.platform === "meross_rpc" &&
      e.translation_key === "mute_alarm" && !e.disabled_by)?.entity_id;
    if (entityId !== id) {
      subscription?.then((stop) => stop?.());
      subscription = undefined;
      entityId = id;
      const state = card.hass.states[id];
      alarm = state?.attributes.alarm_active === true;
      online = Boolean(state && state.state !== "unavailable");
      if (id) {
        subscription = card.hass.connection.subscribeMessage((event) => {
          if (entityId !== id) return;
          const initial = event.a?.[id];
          const diff = event.c?.[id];
          const update = initial ?? diff?.["+"];
          if (initial || event.r?.includes(id)) alarm = online = false;
          if (update?.s !== undefined) online = update.s !== "unavailable";
          if (update?.a?.alarm_active !== undefined) alarm = update.a.alarm_active === true;
          if (diff?.["-"]?.a?.includes("alarm_active")) alarm = false;
          render();
        }, { type: "subscribe_entities", entity_ids: [id] }).catch((err) => {
          console.warn("Meross MS120 mute button subscription", err);
        });
      }
    }
    render();
  }

  const observer = new MutationObserver(sync);
  observer.observe(card.shadowRoot, { childList: true, subtree: true });
  sync();
  if (card.shadowRoot.querySelector("hui-button-entity-row")) {
    customElements.whenDefined("hui-button-entity-row").then(render);
  }
  return () => {
    observer.disconnect();
    entityId = undefined;
    subscription?.then((stop) => stop?.());
    restore();
  };
}
