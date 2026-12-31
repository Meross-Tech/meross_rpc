export const wakeHintStyles = `
  :host {
    display: flex;
    gap: 8px;
    margin-top: -12px;
    padding: 0 var(--ha-space-4, 16px) 16px;
    color: var(--secondary-text-color);
    font-size: var(--ha-font-size-s, 14px);
    line-height: 1.5;
  }
  ha-icon { flex: none; --mdc-icon-size: 18px; color: var(--primary-color); }
`;

export const styles = `
  :host { display: block; color: var(--primary-text-color); font-size: 14px; }
  button, input, select { font: inherit; color: inherit; }
  button { border: 0; background: none; cursor: pointer; padding: 10px 16px; border-radius: 20px; }
  button:disabled { opacity: .5; cursor: wait; }
  button:hover { background: var(--secondary-background-color); }
  .entry { display: flex; align-items: center; gap: 16px; width: 100%; padding: 12px 20px;
           border-top: 1px solid var(--divider-color); border-radius: 0; text-align: start; }
  .entry ha-icon, .entry span, footer { color: var(--primary-color); }
  .entry span { margin-inline-start: auto; font-size: 22px; }
  .entry[hidden] { display: none; }
  dialog { border: 0; border-radius: 20px; padding: 0; width: min(500px, 94vw);
           color: inherit; background: var(--ha-card-background, var(--card-background-color));
           box-shadow: 0 12px 50px #0003; }
  dialog::backdrop { background: #0006; }
  form { display: flex; flex-direction: column; max-height: 88dvh; }
  h2 { font-size: 21px; font-weight: 500; margin: 20px 24px 8px; }
  main { overflow: auto; padding: 0 24px; }
  main[inert] { opacity: .6; }
  p { margin: 8px 0 14px; line-height: 1.45; color: var(--secondary-text-color); }
  section { border-top: 1px solid var(--divider-color); padding: 12px 0; }
  label { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  label[hidden] { display: none; }
  section:not(.basic-alarms) label:first-child { cursor: pointer; font-size: 16px; font-weight: 500; min-height: 32px; }
  label + label { margin-top: 10px; }
  input, select { width: 45%; box-sizing: border-box; padding: 9px;
    background: var(--secondary-background-color); border: 1px solid var(--divider-color);
    border-radius: 8px; font-size: 16px; }
  input[type=checkbox] { appearance: none; flex: none; cursor: pointer; width: 38px; height: 22px;
    padding: 3px; border-radius: 12px; border: 0; background: var(--secondary-text-color); }
  input:checked { background: var(--primary-color); }
  input[type=checkbox]::before { content: ""; display: block; width: 16px; height: 16px;
    border-radius: 50%; background: white; }
  input:checked::before { margin-inline-start: auto; }
  footer { display: flex; justify-content: flex-end; gap: 8px; padding: 14px 20px;
           border-top: 1px solid var(--divider-color); }
  button[type=submit] { color: var(--text-primary-color, white); background: var(--primary-color); }
  [role=status] { padding: 8px 24px 14px; line-height: 1.45; }
  [role=status]:empty { display: none; }
  .error { color: var(--error-color); }
  .basic-alarms select { width: auto; min-width: 45%; }
  .sound { width: min(400px, 94vw); }
  .sound h2 { display: flex; justify-content: space-between; align-items: center; margin: 12px 12px 8px 24px; }
  .sound h2 button { padding: 6px 12px; color: var(--secondary-text-color); font-size: 24px; }
  .sound select { width: 100%; padding: 12px; }
  .sound footer button { flex: 1; font-weight: 500; min-height: 42px; }
  .sound .test { border: 1px solid var(--primary-color); }
  .sound .save { color: var(--text-primary-color, white); background: var(--primary-color); }
`;
