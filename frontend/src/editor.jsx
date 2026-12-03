import { useId, useState } from 'react';
import { changeRouteKind, forms, routeBase, routeFields, week } from './config.mjs';

function choicesFor(type, config, omit) {
  const sources = {
    phone: [config.phones, 'number'], phones: [config.phones, 'number'],
    route: [config.routes, 'id'], group: [config.groups, 'id'],
    queue: [config.queues, 'id'], prompt: [config.prompts, 'id'],
    did: [config.numbers.filter(row => row.telekom_register), 'did'],
    teams: [config.teams, 'id'], calendar: [config.calendars, 'id'],
  };
  if (!sources[type]) return [];
  const [rows, key] = sources[type];
  return rows.filter(row => row[key] !== omit).map(row => [row[key], row.name + ' · ' + row[key]]);
}

function Select({ choices, optional, inputId, value, onChange, label, emptyLabel }) {
  return <select id={inputId} aria-label={label} value={value ?? ''} required={!optional}
    onChange={event => onChange(event.target.value || (optional ? null : ''))}>
    <option value="">{emptyLabel ?? (optional ? 'Ohne Auswahl' : 'Bitte wählen')}</option>
    {choices.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
  </select>;
}

function Digits({ choices, value, onChange, inputId }) {
  const digits = Object.entries(value);
  function put(digit, target) { onChange({ ...value, [digit]: target }); }
  function remove(digit) { onChange(Object.fromEntries(digits.filter(([key]) => key !== digit))); }
  const available = '1234567890'.split('').find(digit => !(digit in value));
  return <div id={inputId} className="subfields">
    {digits.map(([digit, target]) => <div className="digit-row" key={digit}>
      <strong className="digit">{digit}</strong>
      <Select label={'Rufziel für Taste ' + digit} choices={choices} value={target}
        onChange={next => put(digit, next)} />
      <button type="button" className="icon-btn" aria-label={'Taste ' + digit + ' entfernen'}
        onClick={() => remove(digit)}>×</button>
    </div>)}
    <button type="button" className="button secondary" disabled={!available}
      onClick={() => put(available, '')}>Taste {available ?? ''} hinzufügen</button>
  </div>;
}

function Windows({ value, onChange, inputId }) {
  function update(index, item) { onChange(value.map((row, i) => i === index ? item : row)); }
  return <div id={inputId} className="subfields">
    {value.map((window, index) => <div key={index} className="time-window">
      <div className="week">
        {Object.entries(week).map(([key, name]) => <label key={key}>
          <input type="checkbox" checked={window.days.includes(key)} onChange={event => {
            const days = event.target.checked ? [...window.days, key] : window.days.filter(day => day !== key);
            update(index, { ...window, days });
          }} /><span>{name}</span>
        </label>)}
      </div>
      <div className="time-row">
        <label>Beginn<input type="time" required value={window.start}
          onChange={event => update(index, { ...window, start: event.target.value })} /></label>
        <label>Ende<input type="text" inputMode="numeric" placeholder="17:00"
          pattern="([01][0-9]|2[0-3]):[0-5][0-9]|24:00" required value={window.end}
          onChange={event => update(index, { ...window, end: event.target.value })} /></label>
        <button type="button" className="icon-btn" aria-label="Zeitfenster entfernen"
          onClick={() => onChange(value.filter((_, i) => i !== index))}>×</button>
      </div>
    </div>)}
    <button type="button" className="button secondary" disabled={value.length >= 28}
      onClick={() => onChange([...value, { days: ['mon'], start: '08:00', end: '17:00' }])}>
      Zeitfenster hinzufügen
    </button>
  </div>;
}

function DeviceLines({ inputId, value, onChange, config }) {
  const choices = choicesFor('phone', config);
  function update(index, row) { onChange(value.map((item, i) => i === index ? row : item)); }
  const next = Array.from({ length: 32 }, (_, i) => i + 1).find(n => !value.some(row => row.slot === n));
  return <div id={inputId} className="subfields">
    {value.map((row, i) => <div key={i} className="digit-row">
      <input type="number" min="1" max="32" required aria-label={'Leitungsnummer ' + (i + 1)}
        value={row.slot} onChange={event => update(i, { ...row, slot: event.target.valueAsNumber || '' })} />
      <Select label={'Nebenstelle für Leitung ' + (i + 1)} choices={choices} value={row.phone}
        onChange={phone => update(i, { ...row, phone })} />
      <button type="button" className="icon-btn" aria-label={'Leitung ' + (i + 1) + ' entfernen'}
        onClick={() => onChange(value.filter((_, n) => n !== i))}>×</button>
    </div>)}
    <button className="button secondary" type="button" disabled={!next}
      onClick={() => onChange([...value, { slot: next, phone: '' }])}>Leitung hinzufügen</button>
  </div>;
}

function DectHandsets({ lines, handsets, onChange, config }) {
  const choices = lines.filter(line => Number.isInteger(line.slot) && line.slot <= 10 && line.phone)
    .map(line => [line.slot, 'Leitung ' + line.slot + ' · ' +
      (config.phones.find(phone => phone.number === line.phone)?.name ?? line.phone) + ' (' + line.phone + ')']);
  const next = Array.from({ length: 10 }, (_, i) => i + 1).find(n => !handsets.some(row => row.number === n));
  function update(index, row) {
    onChange(handsets.map((item, i) => i === index ? row : item));
  }
  return <fieldset className="subfields field-wide">
    <legend>DECT-Mobilteile</legend>
    <p className="hint">Für W70B. Verwende die Mobilteilnummer aus dem Status der Basis.
      Die gewählte Leitung gilt für eingehende und ausgehende Anrufe.</p>
    {handsets.map((row, i) => <div key={i} className="dect-handset-row">
      <label>Mobilteilnummer<input type="number" min="1" max="10" required value={row.number}
        onChange={event => update(i, { ...row, number: event.target.valueAsNumber || '' })} /></label>
      <label>SIP-Leitung<Select label={'SIP-Leitung für Mobilteil ' + row.number}
        choices={choices} value={choices.some(([slot]) => slot === row.slot) ? row.slot : ''}
        onChange={slot => update(i, { ...row, slot: Number(slot) })} /></label>
      <label>Mobilteilname<input type="text" maxLength={24} placeholder="Optional"
        aria-label={'Name für Mobilteil ' + row.number} value={row.name ?? ''}
        onChange={event => update(i, { ...row, name: event.target.value })} /></label>
      <button type="button" className="icon-btn" aria-label={'Mobilteil ' + row.number + ' entfernen'}
        onClick={() => onChange(handsets.filter((_, n) => n !== i))}>×</button>
    </div>)}
    <button className="button secondary" type="button" disabled={!next || !choices.length}
      onClick={() => onChange([...handsets, { number: next, slot: '' }])}>Mobilteil zuordnen</button>
  </fieldset>;
}

function AudioInput({ value, onChange, inputId }) {
  const [error, setError] = useState('');
  async function load(event) {
    const file = event.target.files[0];
    setError('');
    if (!file) return;
    if (file.size > 1_920_044) {
      setError('Die Ansage ist zu groß.');
      return;
    }
    try {
      const reader = new FileReader();
      const encoded = await new Promise((resolve, reject) => {
        reader.onload = () => resolve(String(reader.result).split(',')[1]);
        reader.onerror = reject;
        reader.readAsDataURL(file);
      });
      onChange(encoded);
    } catch {
      setError('Die Audiodatei konnte nicht gelesen werden.');
    }
  }
  return <div className="subfields">
    <input id={inputId} type="file" accept=".wav,audio/wav" required={!value} onChange={load} />
    {value && <audio controls preload="none" src={'data:audio/wav;base64,' + value} />}
    {error && <span className="field-error" role="alert">{error}</span>}
  </div>;
}

function Field({ spec, value, onChange, config, routeId }) {
  const inputId = useId();
  const [visible, setVisible] = useState(false);
  const { type, label, optional, placeholder, blank } = spec;
  const options = choicesFor(type, config, type === 'route' ? routeId : undefined);
  const complex = ['windows', 'digits', 'phones', 'teams', 'device-lines', 'lines', 'wav'].includes(type);
  let input;
  if (type === 'check') {
    return <label className="flag"><input type="checkbox" checked={!!value}
      onChange={event => onChange(event.target.checked)} />{label}</label>;
  }
  if (type === 'choice' || ['phone', 'route', 'prompt', 'queue', 'group', 'did', 'calendar'].includes(type)) {
    input = <Select inputId={inputId} choices={type === 'choice' ? Object.entries(spec.choices) : options}
      value={value} onChange={onChange} optional={optional} emptyLabel={spec.emptyLabel} />;
  } else if (type === 'phones' || type === 'teams') {
    input = <div id={inputId} className="choice-grid">
      {options.map(([number, name]) => <label key={number}><input type="checkbox"
        checked={value.includes(number)} onChange={event => {
          onChange(event.target.checked ? [...value, number] : value.filter(n => n !== number));
        }} />{name}</label>)}
      {!options.length && <span>{type === 'teams' ? 'Noch keine Teams vorhanden.' : 'Lege zuerst eine Nebenstelle an.'}</span>}
      {value.length > 0 && <span className="hint">Reihenfolge: {value.join(' → ')}</span>}
    </div>;
  } else if (type === 'digits') {
    input = <Digits inputId={inputId} value={value} onChange={onChange}
      choices={choicesFor('route', config, routeId)} />;
  } else if (type === 'windows') {
    input = <Windows inputId={inputId} value={value} onChange={onChange} />;
  } else if (type === 'device-lines') {
    input = <DeviceLines inputId={inputId} value={value} onChange={onChange} config={config} />;
  } else if (type === 'wav') {
    input = <AudioInput inputId={inputId} value={value} onChange={onChange} />;
  } else if (type === 'lines') {
    input = <textarea id={inputId} rows="3" placeholder={placeholder}
      defaultValue={value.join('\n')} onChange={event => onChange(event.target.value.split('\n')
        .map(row => row.trim()).filter(Boolean))} />;
  } else if (type === 'secret') {
    input = <div className="secret">
      <input id={inputId} type={visible ? 'text' : 'password'} required={!optional}
        spellCheck="false" autoComplete="new-password" value={value ?? ''}
        onChange={event => onChange(event.target.value || (optional ? null : ''))} />
      <button type="button" className="button secondary" aria-pressed={visible}
        aria-label={label + (visible ? ' verbergen' : ' anzeigen')}
        onClick={() => setVisible(!visible)}>{visible ? 'Verbergen' : 'Anzeigen'}</button>
    </div>;
  } else {
    input = <input id={inputId} type={type} required={!optional && !blank} placeholder={placeholder}
      value={value ?? ''} autoComplete="off" onChange={event => onChange(type === 'number'
        ? (Number.isNaN(event.target.valueAsNumber) ? '' : event.target.valueAsNumber) : event.target.value || (optional ? null : ''))} />;
  }
  return <div className={'field' + (complex ? ' field-wide' : '')}>
    <label htmlFor={inputId}>{label}</label>{input}
  </div>;
}

export default function Editor({ page, original, config, onClose, onAccept }) {
  const [row, setRow] = useState(original);
  const specs = page === 'routes' ? [...routeBase, ...routeFields[row.kind]] : forms[page];
  const visible = specs.filter(spec => page !== 'provider' || row.mode === 'login'
    || !['username', 'password'].includes(spec.key));
  function update(key, value) {
    setRow(previous => key === 'kind' ? changeRouteKind(previous, value, config)
      : { ...previous, [key]: value });
  }
  return <form className="editor" onSubmit={event => { event.preventDefault(); onAccept(page === 'devices' ? { ...row, mac: row.mac.toLowerCase().replace(/[:.\-\s]/g, '') } : row); }}>
    <div className="fields">
      {visible.map(spec => <Field key={spec.key} spec={spec} value={row[spec.key]} config={config}
        routeId={page === 'routes' ? row.id : undefined} onChange={next => update(spec.key, next)} />)}
      {page === 'devices' && <DectHandsets lines={row.lines} handsets={row.handsets ?? []}
        onChange={next => update('handsets', next)} config={config} />}
    </div>
    <div className="editor-actions">
      <button className="button primary" type="submit">In Entwurf übernehmen</button>
      <button className="button secondary" type="button" onClick={onClose}>Abbrechen</button>
    </div>
  </form>;
}
