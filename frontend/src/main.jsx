import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { dialNumberError, newRow, normalizeIdentifier, pages, phoneReferences, randomSecret,
  renameRoute, renumberPhone, routeKinds, rowId } from './config.mjs';
import RouteGraph from './graph.jsx';
import Editor from './editor.jsx';
import './style.css';

const nav = [
  ['Telefonie', ['phones', 'numbers', 'routes', 'teams', 'groups', 'queues', 'calendars', 'prompts', 'outbound']],
  ['Geräte', ['contacts', 'devices']],
  ['Anlage', ['provider', 'journal', 'homeAssistant', 'backup', 'updates', 'account']],
];

async function api(url, method = 'GET', body) {
  const response = await fetch('/api/' + url, {
    method,
    headers: method === 'GET' ? {} : { 'Content-Type': 'application/json', 'X-MiniPBX': '1' },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store',
  });
  const result = await response.json();
  if (response.status === 401 && url !== 'login') window.dispatchEvent(new Event('session-end'));
  if (!response.ok) throw new Error(result.detail ?? 'Die Anfrage ist fehlgeschlagen.');
  return result;
}

function Brand() {
  return <div className="brand"><div className="brand-mark" aria-hidden="true">
    <i></i><i></i><i></i></div><div><strong>MiniPBX</strong><small>Telefonanlage</small></div></div>;
}

function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem('minipbx-theme')
    ?? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('minipbx-theme', theme);
  }, [theme]);
  return { theme, toggle: () => setTheme(current => current === 'dark' ? 'light' : 'dark') };
}

function ThemeControl({ theme }) {
  const target = theme.theme === 'dark' ? 'Heller Modus' : 'Dunkler Modus';
  return <button className="icon-btn theme-control" type="button" onClick={theme.toggle}
    aria-label={target} title={target}>{theme.theme === 'dark' ? '☀' : '☾'}</button>;
}

function Login({ onLogin, theme, status }) {
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      await api('login', 'POST', { password });
      setPassword('');
      await onLogin();
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  return <main className="login">
    <div className="login-card">
      <div className="login-head"><Brand /><ThemeControl theme={theme} /></div>
      <h1>Anmelden</h1>
      {status ? <p className="notice success" role="status">{status}</p> : <p>Verwalte deine lokale Telefonanlage.</p>}
      <form onSubmit={submit}>
        <label htmlFor="admin-password">Admin-Passwort</label>
        <input id="admin-password" type="password" autoComplete="current-password" required
          value={password} onChange={event => setPassword(event.target.value)} />
        {error && <p className="notice error" role="alert">{error}</p>}
        <button className="button primary" disabled={busy}>{busy ? 'Anmeldung läuft …' : 'Anmelden'}</button>
      </form>
    </div>
  </main>;
}

function PasswordForm({ setup, dirty, onComplete }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const first = values.get('first');
    const password = values.get('new');
    if (password !== values.get('confirm')) {
      setError('Die neuen Passwörter stimmen nicht überein.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      await api(setup ? 'setup' : 'password', 'POST', setup
        ? { code: first.trim(), password } : { password: first, new_password: password });
      form.reset();
      onComplete();
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }

  return <form className={setup ? undefined : 'body'} onSubmit={submit}>
    {setup && <p>Den einmaligen Einrichtungscode findest du im Debian-Terminal unter <code>/root/minipbx-setup-code.txt</code>.</p>}
    {dirty && <p>Übernimm oder verwirf zuerst deinen offenen Entwurf.</p>}
    <label htmlFor="password-first">{setup ? 'Einrichtungscode' : 'Bisheriges Webpasswort'}</label>
    <input id="password-first" name="first" type="password"
      autoComplete={setup ? 'off' : 'current-password'} required />
    <label htmlFor="password-new">Neues Webpasswort</label>
    <input id="password-new" name="new" type="password" autoComplete="new-password"
      minLength={14} maxLength={128} required />
    <label htmlFor="password-confirm">Neues Webpasswort wiederholen</label>
    <input id="password-confirm" name="confirm" type="password" autoComplete="new-password"
      minLength={14} maxLength={128} required />
    <p className="hint">Mindestens 14 Zeichen.</p>
    {error && <p className="notice error" role="alert">{error}</p>}
    <button className="button primary" disabled={busy || dirty}>
      {setup ? 'Einrichtung abschließen' : 'Passwort ändern'}
    </button>
  </form>;
}

function Navigation({ page, jump, open, onClose }) {
  const navButton = key => <button key={key} type="button" className={'nav-link' + (page === key ? ' active' : '')}
    aria-current={page === key ? 'page' : undefined} onClick={() => { if (jump(key)) onClose(); }}>
    <span className="nav-icon" aria-hidden="true">{pages[key].icon}</span>{pages[key].label}
  </button>;
  return <aside className={'sidebar' + (open ? ' open' : '')}>
    <Brand />
    <nav aria-label="Hauptnavigation">
      {navButton('overview')}
      {nav.map(([title, keys]) => <section key={title}><h2>{title}</h2>{keys.map(navButton)}</section>)}
    </nav>
    <div className="sidebar-foot"><span className="dot"></span> Lokal verwaltet</div>
  </aside>;
}

function useData(endpoint, interval = 0) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let running = true;
    async function read() {
      try {
        const value = await api(endpoint);
        if (running) { setData(value); setError(''); }
      } catch (failure) { if (running) setError(failure.message); }
    }
    read();
    const timer = interval ? setInterval(read, interval) : null;
    return () => { running = false; if (timer) clearInterval(timer); };
  }, [endpoint, interval, refresh]);
  return { data, error, reload: () => setRefresh(number => number + 1) };
}

function contactsIn(text) {
  const contacts = new Map();
  for (const match of (text ?? '').matchAll(/^\s*Contact:\s+([1-9][0-9]{1,5})\/\S+\s+\S+\s+(\S+)/gm)) {
    contacts.set(match[1], match[2]);
  }
  return contacts;
}

function Chip({ mode = '', children }) {
  return <span className={'chip ' + mode}><span className="dot" aria-hidden="true"></span>{children}</span>;
}

function Table({ headers, rows, empty, label }) {
  if (!rows.length) return <p className="empty">{empty}</p>;
  return <div className="table-scroll"><table aria-label={label}>
    <thead><tr>{headers.map((header, index) => <th scope="col" key={index}>{header}</th>)}</tr></thead>
    <tbody>{rows.map(([key, cells]) => <tr key={key}>
      {cells.map((cell, index) => <td key={index}>{cell}</td>)}
    </tr>)}</tbody>
  </table></div>;
}

function Panel({ title, action, children }) {
  return <section className="panel"><div className="panel-head"><h2>{title}</h2>{action}</div>{children}</section>;
}

function Dashboard({ config, jump, status }) {
  const map = contactsIn(status.data?.contacts);
  const count = status.data?.calls.match(/(\d+) active call/i)?.[1] ?? '–';
  const registered = [...map.values()].filter(state => state === 'Avail' || state === 'NonQual').length;
  return <>
    <div className="summary">
      {[
        ['Nebenstellen', config.phones.length, 'phones'],
        ['Rufnummern', config.numbers.length, 'numbers'],
        ['Warteschlangen', config.queues.length, 'queues'],
        ['Laufende Anrufe', count, null],
      ].map(([label, total, target]) => <div className="metric" key={label}>
        <div className="metric-label">{label}</div><strong>{total}</strong>
        {target && <button className="text-button" onClick={() => jump(target)}>Verwalten <span aria-hidden="true">→</span></button>}
      </div>)}
    </div>
    {status.error && <p className="notice error" role="alert">{status.error}</p>}
    <div className="dashboard">
      <Panel title="Nebenstellenstatus" action={<span className="hint">{status.data && !status.error
        ? registered + ' erreichbar' : 'Status offen'}</span>}>
        <Table label="Nebenstellenstatus" headers={['Nummer', 'Name', 'SIP-Status']}
          empty="Noch keine Nebenstellen vorhanden."
          rows={config.phones.map(row => {
            const state = status.error ? '' : map.get(row.number);
            const available = state === 'Avail' || state === 'NonQual';
            return [row.number, [<code>{row.number}</code>, row.name,
              <Chip mode={available ? 'good' : ''}>{available ? 'Erreichbar' : state ? 'Nicht erreichbar'
                : status.data && !status.error ? 'Ohne Kontakt' : 'Unbekannt'}</Chip>]];
          })} />
      </Panel>
      <div className="dashboard-side">
        <Panel title="Systemstatus" action={<button className="text-button" onClick={status.reload}>Aktualisieren</button>}>
          <div className="system-lines">
            <div><span>Asterisk</span><Chip mode={status.data?.consistent && !status.error ? 'good' : ''}>
              {status.error ? 'Nicht erreichbar' : status.data?.consistent ? 'Bereit' : status.data ? 'Prüfung nötig' : 'Wird geprüft'}
            </Chip></div>
            <div><span>Telekom</span><Chip>{config.provider.enabled ? 'Aktiviert' : 'Deaktiviert'}</Chip></div>
            {status.data?.version && <p className="hint">{status.data.version.split(' built by ')[0]}</p>}
          </div>
        </Panel>
        <Panel title="Interne Testwahlen">
          <div className="system-lines">
            {config.numbers.slice(0, 5).map(row => <div key={row.did}>
              <span>{row.name}</span><code>{row.test_number}</code>
            </div>)}
            <div><span>Echo-Test</span><code>8999</code></div>
          </div>
        </Panel>
      </div>
    </div>
  </>;
}

function renderCell(row, field, config) {
  const value = row[field];
  if (field === 'kind') return routeKinds[value];
  if (field === 'telekom_register') return <Chip mode={value ? 'good' : ''}>{value ? 'Vorgemerkt' : 'Aus'}</Chip>;
  if (field === 'strategy') return { parallel: 'Gleichzeitig', sequential: 'Nacheinander' }[value] ?? value;
  if (field === 'destination' || field === 'fallback') {
    return config.routes.find(route => route.id === value)?.name ?? value;
  }
  if (field === 'teams') return value.map(id => config.teams.find(team => team.id === id)?.name ?? id).join(', ');
  if (field === 'lines') return value.map(item => item.slot + ' · ' + item.phone).join(', ');
  if (Array.isArray(value)) return value.join(', ');
  return ['number', 'did', 'test_number', 'id', 'prefix'].includes(field) ? <code>{value}</code> : value;
}

function Collection({ page, config, saved, editor, setEditor, change, openReference }) {
  const meta = pages[page];
  const [query, setQuery] = useState('');
  const [display, setDisplay] = useState('graph');
  const [device, setDevice] = useState(null);
  const [removal, setRemoval] = useState(null);
  const editPanel = useRef(null);
  useEffect(() => {
    if (editor) editPanel.current?.scrollIntoView({ block: 'nearest' });
  }, [editor?.index]);
  function accept(entry) {
    const row = typeof entry.id === 'string' ? { ...entry, id: normalizeIdentifier(entry.id) } : entry;
    if (typeof row.id === 'string' && !/^[a-z][a-z0-9-]{0,31}$/.test(row.id)) {
      setEditor({ ...editor, error: 'Die Kennung muss mit einem Buchstaben beginnen. Verwende höchstens 32 Zeichen aus a–z, 0–9 und Bindestrichen.' });
      return;
    }
    if (page === 'phones' || page === 'numbers') {
      const problem = dialNumberError(config, page, editor.index,
        page === 'phones' ? row.number : row.test_number);
      if (problem) {
        setEditor({ ...editor, error: problem });
        return;
      }
    }
    const key = rowId(page, row);
    if (config[page].some((item, index) => index !== editor.index
      && (typeof row.id === 'string' ? normalizeIdentifier(rowId(page, item)) : rowId(page, item)) === key)) {
      setEditor({ ...editor, error: 'Diese Kennung oder Rufnummer ist bereits vorhanden.' });
      return;
    }
    if (page === 'routes' && editor.index >= 0 && config.routes[editor.index].id !== row.id) {
      change(renameRoute(config, editor.index, row));
      setEditor(null);
      return;
    }
    if (page === 'phones' && editor.index >= 0 && config.phones[editor.index].number !== row.number) {
      change(renumberPhone(config, editor.index, row));
      setEditor(null);
      return;
    }
    const items = [...config[page]];
    if (editor.index < 0) items.push(row);
    else items[editor.index] = row;
    change({ ...config, [page]: items });
    if (page === 'devices') setDevice(row.mac);
    setEditor(null);
  }
  function remove(index) {
    const row = config[page][index];
    if (page === 'phones') {
      const references = phoneReferences(config, row.number);
      if (references.length) {
        setRemoval({ number: row.number, references });
        return;
      }
    }
    setRemoval(null);
    if (window.confirm('„' + row.name + '“ aus dem Entwurf entfernen?')) {
      change({ ...config, [page]: config[page].filter((_, row) => row !== index) });
    }
  }
  const rows = config[page].map((row, index) => ({ row, index })).filter(({ row }) =>
    !query || [row.name, row.number, row.company].filter(Boolean).join(' ').toLowerCase().includes(query.toLowerCase()));
  function rotate(index) {
    if (!window.confirm('Den Bereitstellungslink ersetzen? Der bisherige Link ist danach ungültig.')) return;
    change({ ...config, devices: config.devices.map((item, i) => i === index ? { ...item, token: randomSecret() } : item) });
  }
  return <>
    {page === 'routes' && <div className="view-switch" aria-label="Ansicht des Rufroutings">
      <button className="button secondary" aria-pressed={display === 'graph'} onClick={() => setDisplay('graph')}>Grafik</button>
      <button className="button secondary" aria-pressed={display === 'list'} onClick={() => setDisplay('list')}>Liste</button>
    </div>}
    <Panel title={meta.label} action={<button className="button secondary" disabled={!!editor}
      onClick={() => setEditor({ index: -1, row: newRow(page, config) })}>+ {meta.singular} hinzufügen</button>}>
      {removal && <div className="notice error" role="alert">
        <p><strong>Nebenstelle {removal.number} wird noch verwendet.</strong></p>
        <p>Entferne oder ersetze die Nebenstelle in diesen Einträgen. Danach kannst du sie löschen.</p>
        <ul className="reference-list">{removal.references.map(reference =>
          <li key={reference.page + ':' + reference.id}>
            <button type="button" className="text-button" disabled={!!editor}
              onClick={() => openReference(reference)}>{pages[reference.page].label} · {reference.name}</button>
          </li>)}
        </ul>
        <button type="button" className="text-button" onClick={() => setRemoval(null)}>Schließen</button>
      </div>}
      {page === 'contacts' && <div className="body"><label htmlFor="contact-query">Telefonbuch durchsuchen</label>
        <input id="contact-query" type="search" value={query} onChange={event => setQuery(event.target.value)} />
      </div>}
      {page === 'routes' && display === 'graph' ?
        <RouteGraph config={config} change={change} disabled={!!editor}
          onEdit={index => setEditor({ index, row: config[page][index] })} /> :
      <Table label={meta.label} empty={query ? 'Keine passenden Einträge.' : 'Noch keine Einträge unter „' + meta.label + '“.'}
        headers={[...meta.columns.map(([label]) => label), 'Aktionen']}
        rows={rows.map(({ row, index }) => [rowId(page, row), [
          ...meta.columns.map(([, field]) => renderCell(row, field, config)),
          <div className="row-actions">
            <button type="button" className="text-button" disabled={!!editor}
              onClick={() => setEditor({ index, row })}>Bearbeiten</button>
            {page === 'devices' && <button className="text-button" type="button"
              onClick={() => setDevice(device === row.mac ? null : row.mac)}>Bereitstellungslink</button>}
            <button type="button" className="text-button danger" disabled={!!editor}
              onClick={() => remove(index)}>Entfernen</button>
          </div>,
        ]])} />}
    </Panel>
    {page === 'devices' && config.devices.some(item => item.mac === device) &&
      <ProvisionCard device={config.devices.find(item => item.mac === device)}
        activeDevice={saved.devices.find(item => item.mac === device)}
        rotate={() => rotate(config.devices.findIndex(item => item.mac === device))} />}
    {editor && <div ref={editPanel}><Panel title={editor.index < 0 ? meta.singular + ' hinzufügen' : meta.singular + ' bearbeiten'}>
      {editor.error && <p className="notice error" role="alert">{editor.error}</p>}
      <Editor page={page} original={editor.row} config={config} onAccept={accept}
        onClose={() => setEditor(null)} />
    </Panel></div>}
  </>;
}

function ProvisionCard({ device, activeDevice, rotate }) {
  const settings = useData('provisioning');
  const field = useRef(null);
  const [copy, setCopy] = useState(null);
  const active = activeDevice?.token === device.token;
  const available = settings.data?.https || settings.data?.allow_http;
  const url = active && available ? settings.data.base + '/provision/' + device.token + '/' : '';

  async function copyUrl() {
    try {
      await navigator.clipboard.writeText(url);
      setCopy({ url, message: 'URL kopiert.' });
    } catch {
      field.current?.focus();
      field.current?.select();
      setCopy({ url, message: 'URL markiert. Kopiere sie mit Strg+C.' });
    }
  }

  return <Panel title={'Bereitstellung · ' + device.name}><div className="body">
    {settings.error && <p className="notice error" role="alert">{settings.error}</p>}
    {!active && <p className="notice">Klicke oben auf „Änderungen übernehmen“, um die Server-URL freizuschalten.</p>}
    {settings.data && !available &&
      <p className="notice">Die automatische Bereitstellung wird nach der HTTPS-Einrichtung freigeschaltet.</p>}
    {url && <>
      <label className="provision-url">Server-URL<input ref={field} readOnly value={url}
        onFocus={event => event.target.select()} /></label>
      <button className="button secondary" onClick={copyUrl}>URL kopieren</button>
      {copy?.url === url && <p className="hint" role="status">{copy.message}</p>}
      <p>Trage die URL unter „Auto Provision“ als Server-URL ein und starte „Auto Provision Now“. Bewahre den Link wie ein Passwort auf.</p>
      {device.phonebook && activeDevice.phonebook && <label className="provision-url">Ferntelefonbuch-URL
        <input readOnly value={url + 'phonebook.xml'} onFocus={event => event.target.select()} />
      </label>}
    </>}
    <button className="button secondary" onClick={rotate}>Geräteschlüssel erneuern</button>
  </div></Panel>;
}

function Updates() {
  const local = useData('updates', 4000);
  const [available, setAvailable] = useState(undefined);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [submitted, setSubmitted] = useState(null);
  const { phase, version } = local.data?.status ?? {};
  const running = phase === 'running' || (submitted && version !== submitted);

  async function check() {
    setBusy(true);
    setError('');
    setAvailable(undefined);
    try { setAvailable((await api('updates?check=true')).available); }
    catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }

  async function install() {
    if (!window.confirm('MiniPBX erstellt eine Sicherung und startet für das Update neu. Jetzt installieren?')) return;
    setBusy(true);
    setError('');
    try {
      await api('updates', 'POST', { version: available });
      setSubmitted(available);
      setAvailable(undefined);
      local.reload();
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }

  return <Panel title="Software-Updates"><div className="body">
    {local.data && <p>Installierte Version <strong>{local.data.installed}</strong></p>}
    {!running && (error || local.error) && <p className="notice error" role="alert">{error || local.error}</p>}
    {local.data && !local.data.enabled && <p className="notice">Der lokale Update-Dienst ist noch nicht eingerichtet.</p>}
    {running && <p className="notice" role="status">Das Update läuft. Die Anlage kann vorübergehend neu starten.</p>}
    {phase === 'done' && !running && <p role="status">Version {version} wurde installiert.</p>}
    {phase === 'failed' && !running && <p className="notice error" role="alert">
      {local.data.status.message || 'Das Update wurde unterbrochen.'}</p>}
    {available === null && <p>Keine neuere veröffentlichte Version gefunden.</p>}
    {available && <p>Verfügbare Version <strong>{available}</strong></p>}
    <div className="actions">
      <button className="button secondary" onClick={check} disabled={busy || !!running}>Auf Updates prüfen</button>
      {available && <button className="button primary" onClick={install}
        disabled={busy || !!running || !local.data?.enabled}>Update installieren</button>}
      {phase === 'done' && !running && <button className="button secondary"
        onClick={() => window.location.reload()}>Oberfläche neu laden</button>}
    </div>
  </div></Panel>;
}

function HomeAssistantAccess({ calls = false, phones = [] }) {
  const endpoint = 'integrations/home-assistant/' + (calls ? 'call-settings' : 'settings');
  const settings = useData(endpoint);
  const [ip, setIp] = useState(null);
  const [source, setSource] = useState(null);
  const [token, setToken] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const currentIp = calls ? settings.data?.access?.client_ip : settings.data?.client_ip;
  const selectedSource = source ?? settings.data?.access?.source ?? '';
  const select = event => event.target.select();

  async function change(method) {
    setBusy(true);
    setError('');
    try {
      const payload = { client_ip: (ip ?? currentIp ?? '').trim() };
      if (calls) payload.source = selectedSource;
      const saved = await api(endpoint, method, method === 'POST' ? payload : undefined);
      setToken(saved.token ?? '');
      if (method === 'DELETE') { setIp(null); setSource(null); }
      settings.reload();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <Panel title={calls ? 'Interne Anrufe starten' : 'Lesezugriff'}><div className="body">
    {(error || settings.error) && <p className="notice error" role="alert">{error || settings.error}</p>}
    {settings.data && <>
      <p>{currentIp ? 'Freigegeben für ' + currentIp : calls ? 'Anrufstart deaktiviert.' : 'Zugriff deaktiviert.'}</p>
      {calls && <p>Die gewählte Nebenstelle klingelt zuerst. Nach dem Abheben wählt MiniPBX das interne Ziel.</p>}
      {!settings.data.https && <p className="notice">Öffne MiniPBX über HTTPS, um einen Schlüssel zu erstellen.</p>}
      <form className="form-grid" onSubmit={event => {
        event.preventDefault();
        if (!currentIp || window.confirm('Der bisherige Schlüssel wird ungültig. Neuen Schlüssel erstellen?')) change('POST');
      }}>
        <label>{calls ? 'IPv4-Adresse für Anrufstarts' : 'IPv4-Adresse von Home Assistant'}<input value={ip ?? currentIp ?? ''} required
          placeholder="192.168.50.42" onChange={event => setIp(event.target.value)} /></label>
        {calls && <label>Startnebenstelle<select value={selectedSource} required onChange={event => setSource(event.target.value)}>
          <option value="">Bitte wählen</option>
          {phones.map(phone => <option key={phone.number} value={phone.number}>{phone.number} · {phone.name}</option>)}
        </select></label>}
        <div className="actions">
          <button className="button primary" disabled={busy || !settings.data.https}>
            {(calls ? 'Anrufschlüssel' : 'Zugriffsschlüssel') + (currentIp ? ' erneuern' : ' erstellen')}
          </button>
          {currentIp && <button className="button secondary" type="button" disabled={busy}
            onClick={() => change('DELETE')}>Zugriff widerrufen</button>}
        </div>
      </form>
      {settings.data.https && <label className="provision-url">{calls ? 'Anruf-URL' : 'Status-URL'}
        <input readOnly value={window.location.origin + '/api/integrations/home-assistant' + (calls ? '/calls' : '')} onFocus={select} />
      </label>}
      {token && <label className="provision-url">{calls ? 'Anrufschlüssel jetzt kopieren' : 'Zugriffsschlüssel jetzt kopieren'}
        <input readOnly value={token} onFocus={select} />
      </label>}
    </>}
  </div></Panel>;
}

function HomeAssistant({ phones }) {
  return <><HomeAssistantAccess /><HomeAssistantAccess calls phones={phones} /></>;
}

function LiveStatus({ status }) {
  return <div className="live-panel">
    {status.error && <p className="notice error" role="alert">{status.error}</p>}
    <h3>Aktive Verbindungen</h3>
    <Table label="Aktive Verbindungen" headers={['Kanal', 'Ziel', 'Status', 'Aktion']}
      empty="Derzeit keine Kanäle." rows={(status.data?.channels ?? '').split('\n')
        .map(row => row.split('!')).filter(row => row.length >= 7)
        .map(row => [row[0], [row[0], row[2], row[4], row[5]]])} />
    <h3>SIP-Registrierungen</h3>
    <pre>{status.data?.registrations || 'Keine Asterisk-Daten.'}</pre>
    <h3>Warteschlangen</h3>
    <pre>{status.data?.queues || 'Keine Asterisk-Daten.'}</pre>
  </div>;
}

function Journal() {
  const journal = useData('journal');
  const translations = { ANSWERED: 'Angenommen', 'NO ANSWER': 'Keine Antwort', BUSY: 'Besetzt',
    FAILED: 'Fehlgeschlagen', CONGESTION: 'Überlastet' };
  return <Panel title="Letzte Verbindungen" action={<button className="text-button" onClick={journal.reload}>Aktualisieren</button>}>
    {journal.error && <p className="notice error" role="alert">{journal.error}</p>}
    <Table label="Letzte Verbindungen" headers={['Beginn (UTC)', 'Von', 'Ziel', 'Ergebnis', 'Gespräch (s)', 'Route']}
      empty={journal.data ? 'Noch keine Anrufe im Journal.' : 'Journal wird geladen …'}
      rows={(journal.data?.records ?? []).map((row, index) => [row.linked_id + '-' + index, [
        row.start, row.source, row.destination, translations[row.result] ?? row.result,
        row.seconds, row.route || '–',
      ]])} />
  </Panel>;
}

function Backup({ revision, onRestore, dirty }) {
  const [file, setFile] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function restore(event) {
    event.preventDefault();
    setError('');
    setBusy(true);
    try {
      if (!file || file.size > 64 * 1024 ** 2) throw new Error('Die Sicherung fehlt oder ist zu groß.');
      const contents = JSON.parse(await file.text());
      if (contents?.format !== 'minipbx-config-v1' || !contents.config?.provider) {
        throw new Error('Die Datei hat kein unterstütztes MiniPBX-Sicherungsformat.');
      }
      if (!window.confirm('Die aktive Telefonie-Konfiguration durch diese Sicherung ersetzen?')) return;
      contents.config.provider.enabled = false;
      const result = await api('restore', 'POST', { ...contents, revision });
      setFile(null);
      event.target.reset();
      onRestore(result, 'Sicherung eingespielt. Die Telekom-Anbindung ist deaktiviert.');
    } catch (failure) {
      setError(failure instanceof SyntaxError ? 'Die Datei enthält ungültiges JSON.' : failure.message);
    } finally { setBusy(false); }
  }
  return <div className="backup-grid">
    <Panel title="Konfiguration exportieren"><div className="body">
      <p>Der Download enthält Rufregeln, Ansagen, SIP-Passwörter, Mailbox-PINs und Geräteschlüssel. Bewahre ihn verschlüsselt auf.</p>
      <a className="button primary" href="/api/backup" download>Aktive Konfiguration herunterladen</a>
    </div></Panel>
    <Panel title="Konfiguration wiederherstellen"><form className="body" onSubmit={restore}>
      <p>Der Import ersetzt die aktive Konfiguration und deaktiviert die Telekom-Anbindung.</p>
      {dirty && <p className="hint">Übernimm oder verwirf zuerst die offenen Entwurfsänderungen.</p>}
      <label htmlFor="backup-file">MiniPBX-Sicherung (JSON)</label>
      <input id="backup-file" type="file" accept=".json,application/json" required
        onChange={event => setFile(event.target.files[0] ?? null)} />
      {error && <p className="notice error" role="alert">{error}</p>}
      <button className="button secondary" disabled={!file || dirty || busy}>Sicherung einspielen</button>
    </form></Panel>
  </div>;
}

function Workspace({ initial, onLogout, theme }) {
  const [revision, setRevision] = useState(initial.revision);
  const [saved, setSaved] = useState(initial.config);
  const [draft, setDraft] = useState(initial.config);
  const [page, setPage] = useState('overview');
  const [editor, setEditor] = useState(null);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const status = useData('status', 5000);
  const dirty = draft !== saved;

  useEffect(() => {
    if (!dirty && !editor) return;
    const before = event => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', before);
    return () => window.removeEventListener('beforeunload', before);
  }, [dirty, editor]);

  function jump(key) {
    if (key === page) return true;
    if (editor && !window.confirm('Den offenen Eintrag ohne Übernahme schließen?')) return false;
    setEditor(null);
    setPage(key);
    return true;
  }

  function openReference(reference) {
    const rows = draft[reference.page];
    const index = rows.findIndex(row => rowId(reference.page, row) === reference.id);
    if (index >= 0 && jump(reference.page)) {
      setEditor({ index, row: rows[index] });
    }
  }

  function accept(result, note) {
    setSaved(result.config);
    setDraft(result.config);
    setRevision(result.revision);
    setMessage(note);
    setError('');
    status.reload();
  }

  async function save() {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      accept(await api('config', 'PUT', { revision, config: draft }), 'Konfiguration übernommen.');
    } catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }

  async function logout() {
    if ((dirty || editor) && !window.confirm('Entwurf und offenen Eintrag verwerfen und abmelden?')) return;
    try { await api('logout', 'POST'); onLogout(); }
    catch (failure) { setError(failure.message); }
  }

  const meta = pages[page];
  return <div className="shell">
    <Navigation page={page} jump={jump} open={open} onClose={() => setOpen(false)} />
    {open && <button className="overlay" aria-label="Menü schließen" onClick={() => setOpen(false)}></button>}
    <div className="workspace">
      <header className="topbar">
        <button className="icon-btn menu-toggle" aria-label="Menü öffnen" aria-expanded={open}
          onClick={() => setOpen(!open)}>☰</button>
        <span className="crumb">MiniPBX <span aria-hidden="true">/</span> {meta.label}</span>
        <div className="header-actions">
          <ThemeControl theme={theme} />
          <span className="admin"><span aria-hidden="true">A</span> Admin</span>
          <button className="text-button" onClick={logout}>Abmelden</button>
        </div>
      </header>
      <main className="main">
        <div className="page-head">
          <div><h1>{meta.label}</h1>{meta.intro && <p>{meta.intro}</p>}</div>
          <div className="page-actions">
            {dirty && <button className="button secondary" disabled={busy || !!editor} onClick={() => {
              if (window.confirm('Alle offenen Entwurfsänderungen verwerfen?')) {
                setDraft(saved); setError(''); setMessage('Entwurf verworfen.');
              }
            }}>Verwerfen</button>}
            <button className="button primary" disabled={!dirty || busy || !!editor}
              onClick={save}>{busy ? 'Übernahme läuft …' : 'Änderungen übernehmen'}</button>
          </div>
        </div>
        {dirty && <p className="draft-note" role="status">Entwurf · Die aktive Anlage verwendet Version {revision}.</p>}
        {message && <p className="notice success" role="status">{message}</p>}
        {error && <p className="notice error" role="alert">{error}</p>}
        <div inert={busy}>
        {page === 'overview' ? <>
          <Dashboard config={saved} jump={jump} status={status} />
          <Panel title="Asterisk-Status" action={<button className="text-button" onClick={status.reload}>Aktualisieren</button>}>
            <LiveStatus status={status} />
          </Panel>
        </> : page === 'journal' ? <Journal />
          : page === 'homeAssistant' ? <HomeAssistant phones={saved.phones} />
          : page === 'updates' ? <Updates />
          : page === 'backup' ? <Backup revision={revision} onRestore={accept} dirty={dirty} />
          : page === 'account' ? <Panel title="Webpasswort ändern">
            <PasswordForm dirty={dirty} onComplete={() => onLogout('Passwort geändert. Melde dich mit dem neuen Passwort an.')} />
          </Panel>
          : page === 'provider' ? <>
            <Panel title="Anschlussprofil">
              {editor ? <Editor page="provider" original={draft.provider} config={draft}
                onClose={() => setEditor(null)} onAccept={provider => {
                  setDraft({ ...draft, provider }); setEditor(null);
                }} /> : <div className="body">
                <p><Chip mode={saved.provider.enabled ? 'good' : ''}>
                  {saved.provider.enabled ? 'Aktiviert' : 'Deaktiviert'}</Chip> · tel.t-online.de</p>
                <p>Aktiviere den Anschluss erst nach dem lokalen Test. Markiere dafür die gewünschten Rufnummern einzeln.</p>
                <button className="button secondary" onClick={() => setEditor({})}>Anschluss bearbeiten</button>
              </div>}
            </Panel>
            <Panel title="Asterisk-Status"><LiveStatus status={status} /></Panel>
          </> : <Collection page={page} config={draft} saved={saved} editor={editor} key={page}
            setEditor={setEditor} openReference={openReference}
            change={next => { setDraft(next); setMessage(''); }} />}
        </div>
      </main>
    </div>
  </div>;
}

function App() {
  const theme = useTheme();
  const [session, setSession] = useState(undefined);
  const [setupRequired, setSetupRequired] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  async function establish() { setSession(await api('config')); }
  useEffect(() => {
    const end = () => setSession(null);
    window.addEventListener('session-end', end);
    async function initialize() {
      const setup = await api('setup');
      setSetupRequired(setup.required);
      if (setup.required) end();
      else await establish();
    }
    initialize().catch(failure => {
      if (failure.message !== 'Bitte anmelden.') setError(failure.message);
      end();
    });
    return () => window.removeEventListener('session-end', end);
  }, []);
  if (session === undefined) return <main className="login"><p>MiniPBX wird geladen …</p></main>;
  if (setupRequired) return <main className="login">
    <div className="login-card">
      <div className="login-head"><Brand /><ThemeControl theme={theme} /></div>
      <h1>MiniPBX einrichten</h1>
      <PasswordForm setup onComplete={() => {
        setSetupRequired(false);
        setStatus('Dein Webpasswort wurde gespeichert. Du kannst dich jetzt anmelden.');
      }} />
    </div>
  </main>;
  if (session === null) return <>{error && <p className="startup-error" role="alert">{error}</p>}
    <Login theme={theme} status={status} onLogin={async () => {
      await establish(); setError(''); setStatus('');
    }} /></>;
  return <Workspace theme={theme} initial={session} onLogout={message => {
    setStatus(message ?? ''); setSession(null);
  }} />;
}

createRoot(document.getElementById('root')).render(<App />);
