export const routeKinds = {
  dial: 'Nebenstelle klingeln', group: 'Rufgruppe klingeln', queue: 'Warteschlange',
  schedule: 'Zeitregel', ivr: 'Sprachmenü (IVR)', play: 'Ansage abspielen',
  voicemail: 'Voicemail aufnehmen', hangup: 'Auflegen',
};

const field = (key, label, type = 'text', options = {}) => ({ key, label, type, ...options });
const id = field('id', 'Kennung', 'text', { placeholder: 'z. B. service oder zentrale-1' });
const name = field('name', 'Name');
const fallback = field('fallback', 'Ausweichziel', 'route');
const optionalFallback = { ...fallback, optional: true, emptyLabel: 'Auflegen' };
const reservedNumbers = ['110', '112', '8999'];
const phone = field('phone', 'Nebenstelle', 'phone');
const prompt = field('prompt', 'Ansage', 'prompt');
const seconds = field('seconds', 'Klingeldauer in Sekunden', 'number');
const members = field('members', 'Einzelne Nebenstellen', 'phones');
const teams = field('teams', 'Teams', 'teams');
const base = [id, name];

export const forms = {
  phones: [field('number', 'Nebenstelle', 'text', { placeholder: 'z. B. 10 oder 201' }), name,
    field('password', 'SIP-Passwort', 'secret'),
    field('pin', 'Mailbox-PIN', 'secret')],
  numbers: [field('did', 'Öffentliche Rufnummer', 'text', { placeholder: '+49…' }), name,
    field('test_number', 'Interne Testwahl', 'text', { placeholder: 'z. B. 8101' }),
    field('destination', 'Rufziel', 'route'), field('telekom_register', 'Bei Telekom registrieren', 'check')],
  groups: [...base, members, teams, field('strategy', 'Klingelstrategie', 'choice',
    { choices: { parallel: 'Gleichzeitig', sequential: 'Nacheinander' } }), seconds, fallback],
  queues: [...base, members, teams, field('strategy', 'Verteilung', 'choice', { choices: {
    rrmemory: 'Reihum mit letzter Position', ringall: 'Alle gleichzeitig',
    leastrecent: 'Am längsten ohne Anruf', fewestcalls: 'Wenigste Anrufe',
  } }), field('ring_seconds', 'Klingeldauer je Versuch (s)', 'number'),
  field('wait_seconds', 'Maximale Wartezeit (s)', 'number'),
  field('max_waiting', 'Maximal Wartende (0 = unbegrenzt)', 'number'),
  field('prompt', 'Begrüßung (optional)', 'prompt', { optional: true }),
    field('music', 'Wartemusik (optional)', 'prompt', { optional: true }), fallback],
  prompts: [...base, field('wav', 'Audiodatei', 'wav')],
  teams: [...base, members],
  calendars: [...base, field('dates', 'Feiertage · YYYY-MM-DD oder jährlich MM-DD', 'lines',
    { placeholder: '01-01\n2026-04-03\n12-25' })],
  contacts: [...base, field('number', 'Telefonnummer'), field('company', 'Organisation', 'text', { blank: true })],
  devices: [field('mac', 'MAC-Adresse', 'text', { placeholder: '001565123abc' }), name,
    field('lines', 'SIP-Konten nach Leitung', 'device-lines'),
    field('phonebook', 'Telefonbuch im Gerät bereitstellen', 'check')],
  outbound: [...base, field('prefix', 'Zielpräfix', 'text', { placeholder: 'z. B. 0, +49 oder 030' }),
    field('did', 'Absenderrufnummer', 'did'), field('phones', 'Erlaubte Nebenstellen', 'phones')],
  provider: [field('enabled', 'Telekom-Anbindung aktivieren', 'check'),
    field('mode', 'Anmeldemethode', 'choice', { choices: {
      anonymous: 'Telekom-Standardanmeldung (anonymous@t-online.de, ohne Passwort)',
      login: 'E-Mail und Passwort (Digest)',
      line: 'Anschlussbezogen ohne Digest-Zugangsdaten',
    } }), field('username', 'Telekom-Login (E-Mail)', 'text', { optional: true }),
    field('password', 'Telekom-Passwort', 'secret', { optional: true }),
    field('inbound_ips', 'Optionale Provider-IP-Liste', 'lines',
      { placeholder: 'Eine bestätigte IPv4-Adresse oder CIDR pro Zeile' })],
};

export const routeFields = {
  dial: [phone, seconds, optionalFallback],
  group: [field('target', 'Rufgruppe', 'group')],
  queue: [field('target', 'Warteschlange', 'queue')],
  play: [prompt, field('next', 'Danach weiter zu', 'route')],
  voicemail: [phone],
  schedule: [field('windows', 'Zeitfenster · Europe/Berlin', 'windows'),
    field('open', 'Innerhalb der Zeitfenster', 'route'), field('closed', 'Außerhalb / Feiertag', 'route'),
    field('calendar', 'Feiertagskalender (optional)', 'calendar', { optional: true })],
  ivr: [prompt, field('digits', 'Tasten und Ziele', 'digits'),
    field('seconds', 'Wartezeit auf Eingabe (s)', 'number'),
    field('invalid', 'Bei ungültiger Taste', 'route'), field('timeout', 'Bei keiner Eingabe', 'route')],
  hangup: [],
};

export const routeBase = [...base, field('kind', 'Aktion', 'choice', { choices: routeKinds })];
export const week = { mon: 'Mo', tue: 'Di', wed: 'Mi', thu: 'Do', fri: 'Fr', sat: 'Sa', sun: 'So' };

export const pages = {
  overview: { label: 'Übersicht', icon: '▦' },
  phones: { label: 'Nebenstellen', icon: '☎', singular: 'Nebenstelle',
    intro: 'SIP-Konten für Yealink und andere lokale Telefone. Mit *97 öffnet jede Nebenstelle ihre Mailbox.',
    columns: [['Nebenstelle', 'number'], ['Name', 'name']] },
  numbers: { label: 'Rufnummern', icon: '#', singular: 'Rufnummer',
    intro: 'Öffentliche Rufnummern einem Rufziel zuordnen. Die interne Testwahl nutzt denselben Ablauf.',
    columns: [['Rufnummer', 'did'], ['Name', 'name'], ['Testwahl', 'test_number'],
      ['Rufziel', 'destination'], ['Telekom', 'telekom_register']] },
  routes: { label: 'Rufrouting', icon: '↳', singular: 'Rufziel',
    intro: 'Rufziele verketten, Geschäftszeiten abfragen und Sprachmenüs zusammenstellen.',
    columns: [['Rufziel', 'name'], ['Kennung', 'id'], ['Aktion', 'kind']] },
  groups: { label: 'Rufgruppen', icon: '♧', singular: 'Rufgruppe',
    intro: 'Nebenstellen gleichzeitig oder der Reihe nach klingeln lassen.',
    columns: [['Rufgruppe', 'name'], ['Nebenstellen', 'members'], ['Teams', 'teams'], ['Strategie', 'strategy']] },
  queues: { label: 'Warteschlangen', icon: '≡', singular: 'Warteschlange',
    intro: 'Anrufe verteilen, Wartezeiten begrenzen und ein Ausweichziel festlegen.',
    columns: [['Warteschlange', 'name'], ['Nebenstellen', 'members'], ['Teams', 'teams'], ['Wartedauer (s)', 'wait_seconds'],
      ['Ausweichziel', 'fallback']] },
  prompts: { label: 'Ansagen', icon: '◖', singular: 'Ansage',
    intro: 'WAV-Dateien für Ansagen, Warteschlangen und Sprachmenüs. PCM16, Mono, 8 kHz, bis 120 Sekunden.',
    columns: [['Ansage', 'name'], ['Kennung', 'id']] },
  teams: { label: 'Teams', icon: '◇', singular: 'Team',
    intro: 'Nebenstellen gemeinsam pflegen und in mehreren Gruppen und Warteschlangen verwenden.',
    columns: [['Team', 'name'], ['Mitglieder', 'members']] },
  calendars: { label: 'Feiertage', icon: '▤', singular: 'Kalender',
    intro: 'Datumsregeln anlegen und in Zeitregeln als geschlossene Tage verwenden.',
    columns: [['Feiertagskalender', 'name'], ['Datumsregeln', 'dates']] },
  contacts: { label: 'Telefonbuch', icon: '▣', singular: 'Kontakt',
    intro: 'Gemeinsame Nummern für die Verwaltung und freigeschaltete Yealink-Geräte.',
    columns: [['Kontakt', 'name'], ['Telefonnummer', 'number'], ['Organisation', 'company']] },
  devices: { label: 'Yealink-Geräte', icon: '⊞', singular: 'Gerät',
    intro: 'Je MAC-Adresse SIP-Leitungen und ein optionales Telefonbuch bereitstellen.',
    columns: [['Gerät', 'name'], ['MAC', 'mac'], ['Konten', 'lines']] },
  outbound: { label: 'Ausgehende Regeln', icon: '↗', singular: 'Ausgehende Regel',
    intro: 'Pro Nebenstelle festlegen, welche deutschen Präfixe über welche Absenderrufnummer erreichbar sind.',
    columns: [['Regel', 'name'], ['Präfix', 'prefix'], ['Absender', 'did'], ['Nebenstellen', 'phones']] },
  provider: { label: 'Telekom', icon: '⇄', intro: 'MagentaZuhause · Tel.-Anschluss und SIP-Registrierung.' },
  journal: { label: 'Anrufjournal', icon: '◷', intro: 'Bis zu 200 aktuelle Asterisk-Verbindungsdatensätze.' },
  homeAssistant: { label: 'Home Assistant', icon: '⌂', intro: 'Anlagenstatus im lokalen Netzwerk abfragen.' },
  updates: { label: 'Updates', icon: '↑', intro: 'Veröffentlichte MiniPBX-Versionen von GitHub installieren.' },
  account: { label: 'Admin-Konto', icon: '◇', intro: 'Verwalte das Passwort für die MiniPBX-Weboberfläche.' },
  backup: { label: 'Datensicherung', icon: '↓', intro: 'Konfiguration und Ansagen exportieren oder wiederherstellen.' },
};

export function rowId(page, row) {
  return { phones: row.number, numbers: row.did, devices: row.mac }[page] ?? row.id;
}

export function phoneReferences(config, number) {
  const sources = [
    ['routes', row => ['dial', 'voicemail'].includes(row.kind) && row.phone === number],
    ['teams', row => row.members.includes(number)],
    ['groups', row => row.members.includes(number)],
    ['queues', row => row.members.includes(number)],
    ['outbound', row => row.phones.includes(number)],
    ['devices', row => row.lines.some(line => line.phone === number)],
  ];
  return sources.flatMap(([page, matches]) => config[page].filter(matches)
    .map(row => ({ page, id: rowId(page, row), name: row.name })));
}

export function normalizeIdentifier(value) {
  return typeof value === 'string' ? value.trim().toLowerCase() : value;
}

export function renameRoute(config, index, route) {
  const previous = normalizeIdentifier(config.routes[index].id);
  const replace = value => normalizeIdentifier(value) === previous ? route.id : value;
  const fallback = row => ({ ...row, fallback: replace(row.fallback) });
  return {
    ...config,
    routes: config.routes.map((row, i) => {
      const current = i === index ? route : row;
      switch (current.kind) {
        case 'dial': return fallback(current);
        case 'play': return { ...current, next: replace(current.next) };
        case 'schedule': return { ...current, open: replace(current.open), closed: replace(current.closed) };
        case 'ivr': return { ...current,
          digits: Object.fromEntries(Object.entries(current.digits).map(([digit, target]) => [digit, replace(target)])),
          invalid: replace(current.invalid), timeout: replace(current.timeout),
        };
        default: return current;
      }
    }),
    numbers: config.numbers.map(row => ({ ...row, destination: replace(row.destination) })),
    groups: config.groups.map(fallback),
    queues: config.queues.map(fallback),
  };
}

export function dialNumberError(config, page, index, number) {
  if (!/^[1-9][0-9]{1,5}$/.test(number)) return 'Bitte 2 bis 6 Ziffern ohne führende Null eingeben.';
  if (reservedNumbers.includes(number)) return 'Die Nummer ' + number + ' ist reserviert.';
  if (config.phones.some((row, i) => row.number === number && (page !== 'phones' || i !== index))) {
    return 'Diese Nummer ist bereits als Nebenstelle vergeben.';
  }
  if (config.numbers.some((row, i) => row.test_number === number && (page !== 'numbers' || i !== index))) {
    return 'Diese Nummer ist bereits als interne Testwahl vergeben.';
  }
  return '';
}

export function renumberPhone(config, index, phone) {
  const previous = config.phones[index];
  const replace = value => value === previous.number ? phone.number : value;
  const members = row => ({ ...row, members: row.members.map(replace) });
  return {
    ...config,
    phones: config.phones.map((row, i) => i === index
      ? { ...phone, mailbox_id: previous.mailbox_id ?? previous.number } : row),
    routes: config.routes.map(row => row.phone === previous.number
      ? { ...row, phone: phone.number } : row),
    teams: config.teams.map(members),
    groups: config.groups.map(members),
    queues: config.queues.map(members),
    outbound: config.outbound.map(row => ({ ...row, phones: row.phones.map(replace) })),
    devices: config.devices.map(row => ({ ...row, lines: row.lines.map(line =>
      ({ ...line, phone: replace(line.phone) })) })),
  };
}

function assignedNumbers(config) {
  return [...reservedNumbers, ...config.phones.map(phone => phone.number),
    ...config.numbers.map(number => number.test_number)];
}

function newMailbox(phones) {
  const occupied = new Set(phones.map(phone => phone.mailbox_id ?? phone.number));
  let id;
  do {
    const digits = crypto.getRandomValues(new Uint8Array(15));
    id = '9' + Array.from(digits, value => value % 10).join('');
  } while (occupied.has(id));
  return id;
}

export function nextNumber(values, minimum, maximum = minimum + 999) {
  const claimed = new Set(values);
  for (let n = minimum; n <= maximum; n++) if (!claimed.has(String(n))) return String(n);
  return '';
}

export function newRow(page, config) {
  const end = config.routes.find(route => route.kind === 'hangup')?.id ?? '';
  const phone = config.phones[0]?.number ?? '';
  const id = '';
  const name = '';
  const defaults = {
    phones: () => ({ number: nextExtension(config),
      name, password: randomSecret(), pin: randomPin(), mailbox_id: newMailbox(config.phones) }),
    numbers: () => ({ did: '', name, telekom_register: false, destination: end,
      test_number: nextNumber(assignedNumbers(config), 8101, 8998)
        || nextNumber(assignedNumbers(config), 10, 999999) }),
    routes: () => ({ id, name, kind: 'hangup' }),
    groups: () => ({ id, name, strategy: 'parallel', seconds: 15, members: [], teams: [], fallback: end }),
    queues: () => ({ id, name, strategy: 'rrmemory', ring_seconds: 12, wait_seconds: 45,
      max_waiting: 0, members: [], teams: [], fallback: end, prompt: null, music: null }),
    prompts: () => ({ id, name, wav: '' }),
    teams: () => ({ id, name, members: [] }),
    calendars: () => ({ id, name, dates: [] }),
    contacts: () => ({ id, name, number: '', company: '' }),
    devices: () => ({ mac: '', name, lines: [{ slot: 1, phone }], token: randomSecret(), phonebook: true }),
    outbound: () => ({ id, name, prefix: '', did: '', phones: [] }),
  };
  return defaults[page]();
}

export function changeRouteKind(row, kind, config) {
  const end = config.routes.find(route => route.kind === 'hangup' && route.id !== row.id)?.id ?? '';
  const prompt = config.prompts[0]?.id ?? '';
  const phone = config.phones[0]?.number ?? '';
  const options = {
    dial: { phone, seconds: 20, fallback: null }, voicemail: { phone }, hangup: {},
    group: { target: config.groups[0]?.id ?? '' }, queue: { target: config.queues[0]?.id ?? '' },
    play: { prompt, next: end }, ivr: { prompt, seconds: 5, digits: { '1': end },
      invalid: end, timeout: end },
    schedule: { windows: [{ days: ['mon', 'tue', 'wed', 'thu', 'fri'], start: '08:00', end: '17:00' }],
      open: end, closed: end, calendar: null },
  };
  return { id: row.id, name: row.name, kind, ...options[kind] };
}

function nextExtension(config) {
  const claimed = assignedNumbers(config);
  const preferred = Number(config.phones[0]?.number ?? '10');
  return nextNumber(claimed, preferred, 999999) || nextNumber(claimed, 10, preferred - 1);
}

export function randomSecret() {
  const bytes = crypto.getRandomValues(new Uint8Array(24));
  return btoa(String.fromCharCode(...bytes)).replaceAll('+', '-').replaceAll('/', '_');
}

function randomPin() {
  const ceiling = Math.floor(2 ** 32 / 900000) * 900000;
  let value;
  do value = crypto.getRandomValues(new Uint32Array(1))[0]; while (value >= ceiling);
  return String(100000 + value % 900000);
}
