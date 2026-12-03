const { spawn } = require('node:child_process');
const assert = require('node:assert/strict');
const path = require('node:path');
const { createRequire } = require('node:module');

const root = path.resolve(__dirname, '..');
const fromFrontend = createRequire(path.join(root, 'frontend', 'package.json'));
const { chromium } = fromFrontend(process.env.PBX_PLAYWRIGHT_MODULE || 'playwright-core');

async function run() {
  const local = 'http://127.0.0.1:' + (process.env.PBX_TEST_PORT || '18765');
  const app = spawn(process.env.PBX_PYTHON || 'python3', ['-m', 'tests.browser_fixture'], {
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1', PBX_PUBLIC_URL: local,
      PBX_PROVISION_HTTP: '1', PBX_PROVISION_NETWORKS: '127.0.0.0/8' },
    cwd: root, stdio: ['ignore', 'pipe', 'inherit'],
  });
  let fixtureOutput = '';
  app.stdout.on('data', chunk => { fixtureOutput += chunk.toString(); });
  let browser;
  try {
    for (let retry = 0; retry < 60; retry++) {
      if (app.exitCode !== null) throw new Error('Test-API could not start');
      const health = await fetch(local + '/api/health').catch(() => null);
      if (health?.ok) break;
      if (retry === 59) throw new Error('Test-API is not reachable');
      await new Promise(resolve => setTimeout(resolve, 200));
    }
    browser = await chromium.launch({
      executablePath: process.env.PBX_TEST_CHROME || undefined,
      headless: true, args: ['--disable-background-networking'],
    });
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: 'light' });
    page.setDefaultTimeout(7500);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(local);
    const setupCode = fixtureOutput.match(/TEST_SETUP_CODE=([A-Za-z0-9_-]{32})/)?.[1];
    assert.ok(setupCode);
    const initialPassword = 'Nur-fuer-die-Testumgebung!';
    await page.getByLabel('Einrichtungscode').fill(setupCode);
    await page.getByLabel('Neues Webpasswort', { exact: true }).fill(initialPassword);
    await page.getByLabel('Neues Webpasswort wiederholen').fill(initialPassword);
    await page.getByRole('button', { name: 'Einrichtung abschließen' }).click();
    await page.getByLabel('Admin-Passwort').fill(initialPassword);
    await page.getByRole('button', { name: 'Anmelden', exact: true }).click();
    await page.getByRole('heading', { name: 'Übersicht', exact: true, level: 1 }).waitFor();
    assert.equal(await page.getByRole('table', { name: 'Nebenstellenstatus' }).locator('tbody tr').count(), 10);
    await page.getByRole('button', { name: 'Dunkler Modus' }).click();
    await page.locator('html[data-theme="dark"]').waitFor({ state: 'attached' });
    await page.reload();
    await page.locator('html[data-theme="dark"]').waitFor({ state: 'attached' });

    const nav = page.getByRole('navigation', { name: 'Hauptnavigation' });
    await nav.getByRole('button', { name: 'Nebenstellen', exact: true }).click();
    await page.getByRole('row').filter({ hasText: 'Nebenstelle 202' })
      .getByRole('button', { name: 'Entfernen' }).click();
    const referenceNotice = page.getByRole('alert').filter({ hasText: 'Nebenstelle 202 wird noch verwendet' });
    await referenceNotice.getByRole('button', { name: 'Rufgruppen · Team' }).waitFor();
    await referenceNotice.getByRole('button', { name: 'Warteschlangen · Service' }).waitFor();
    await referenceNotice.getByRole('button', { name: 'Teams · Empfang' }).click();
    await page.getByRole('heading', { name: 'Team bearbeiten', exact: true }).waitFor();
    await page.getByRole('button', { name: 'Abbrechen', exact: true }).click();
    await nav.getByRole('button', { name: 'Nebenstellen', exact: true }).click();
    await page.getByRole('row').filter({ hasText: 'Nebenstelle 202' })
      .getByRole('button', { name: 'Bearbeiten' }).click();
    await page.getByLabel('Nebenstelle', { exact: true }).fill('10');
    await page.getByRole('button', { name: 'In Entwurf übernehmen' }).click();
    await nav.getByRole('button', { name: 'Rufrouting' }).click();
    const canvas = page.locator('canvas');
    await canvas.waitFor();
    assert.ok(await canvas.evaluate(element => element.width > 100 && element.height > 100));
    const fallback = page.getByLabel('Zentrale 201 · Keine Annahme');
    await fallback.selectOption('ende');
    await page.getByRole('button', { name: 'Auflegen', exact: true }).click();
    await page.getByLabel('Kennung').fill('Abbruch');
    await page.getByRole('button', { name: 'In Entwurf übernehmen' }).click();
    assert.equal(await fallback.inputValue(), 'abbruch');
    if (process.env.PBX_TEST_SCREENSHOT) await page.screenshot({ path: process.env.PBX_TEST_SCREENSHOT });
    await page.getByRole('button', { name: 'Rufziel hinzufügen' }).click();
    await page.getByLabel('Kennung').fill('browser-test');
    await page.getByLabel('Name', { exact: true }).fill('Browser-Menü');
    await page.getByLabel('Aktion').selectOption('ivr');
    await page.getByRole('button', { name: 'Taste 2 hinzufügen' }).click();
    await page.getByLabel('Rufziel für Taste 2').selectOption('service');
    await page.getByRole('button', { name: 'In Entwurf übernehmen' }).click();

    await page.getByLabel('Eingang 8101').selectOption('browser-test');
    await nav.getByRole('button', { name: 'Telefonbuch' }).click();
    await page.getByRole('button', { name: 'Kontakt hinzufügen' }).click();
    await page.getByLabel('Kennung').fill('empfang');
    await page.getByLabel('Name', { exact: true }).fill('Empfang');
    await page.getByLabel('Telefonnummer').fill('201');
    await page.getByRole('button', { name: 'In Entwurf übernehmen' }).click();
    await page.getByLabel('Telefonbuch durchsuchen').fill('Empfang');
    await page.getByRole('table', { name: 'Telefonbuch' }).getByText('Empfang').waitFor();
    await page.getByRole('button', { name: 'Änderungen übernehmen' }).click();
    await page.getByText('Konfiguration übernommen.', { exact: true }).waitFor();
    const loaded = await page.request.get(local + '/api/config').then(response => response.json());
    assert.equal(loaded.revision, 2);
    assert.deepEqual(loaded.config.teams[0].members, ['201', '10']);
    assert.equal(loaded.config.phones[1].mailbox_id, '202');
    assert.equal(loaded.config.routes.find(route => route.id === 'zentrale').fallback, 'abbruch');
    assert.equal(loaded.config.routes.at(-1).digits['2'], 'service');
    assert.equal(loaded.config.numbers[0].destination, 'browser-test');
    assert.equal(loaded.config.contacts[0].number, '201');

    await nav.getByRole('button', { name: 'Yealink-Geräte' }).click();
    await page.getByRole('button', { name: 'Gerät hinzufügen' }).click();
    await page.getByLabel('MAC-Adresse').fill('00:15:65:12:34:56');
    await page.getByLabel('Name', { exact: true }).fill('Yealink Testbasis');
    await page.getByLabel('Nebenstelle für Leitung 1').selectOption('10');
    await page.getByRole('button', { name: 'Leitung hinzufügen' }).click();
    await page.getByLabel('Nebenstelle für Leitung 2').selectOption('201');
    await page.getByRole('button', { name: 'Mobilteil zuordnen' }).click();
    await page.getByLabel('Mobilteilnummer').fill('3');
    await page.getByLabel('SIP-Leitung für Mobilteil 3', { exact: true }).selectOption('2');
    await page.getByLabel('Name für Mobilteil 3', { exact: true }).fill('Telefon OG');
    await page.getByRole('button', { name: 'In Entwurf übernehmen' }).click();
    await page.getByText('Klicke oben auf „Änderungen übernehmen“, um die Server-URL freizuschalten.').waitFor();
    assert.equal(await page.getByLabel('Server-URL').count(), 0);
    await page.getByRole('button', { name: 'Änderungen übernehmen' }).click();
    const url = await page.getByLabel('Server-URL').inputValue();
    assert.ok(url.startsWith(local + '/provision/') && url.endsWith('/'));
    assert.equal(await page.getByLabel('Ferntelefonbuch-URL').inputValue(), url + 'phonebook.xml');
    assert.match(await page.request.get(url + 'phonebook.xml').then(response => response.text()), /Empfang/);
    await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { value: undefined }));
    await page.getByRole('button', { name: 'URL kopieren' }).click();
    await page.getByText('URL markiert. Kopiere sie mit Strg+C.').waitFor();
    const cfg = await page.request.get(url + '001565123456.cfg');
    assert.equal(cfg.status(), 200);
    assert.match(await cfg.text(), /account\.1\.user_name = 10\n/);
    assert.match(await cfg.text(), /handset\.3\.incoming_lines = 2\n/);
    const dect = await page.request.get(url + 'y000000000146.cfg');
    assert.equal(dect.status(), 200);
    assert.match(await dect.text(), /handset\.3\.name = Telefon OG\n/);

    await nav.getByRole('button', { name: 'Updates', exact: true }).click();
    await page.getByText('Der lokale Update-Dienst ist noch nicht eingerichtet.', { exact: true }).waitFor();
    await page.route('**/api/updates?check=true', async route => {
      await route.fulfill({ json: { installed: 'v0.1.0', enabled: false, available: 'v0.1.1', status: { phase: 'idle' } } });
    });
    await page.getByRole('button', { name: 'Auf Updates prüfen' }).click();
    await page.getByText('Verfügbare Version').waitFor();
    assert.equal(await page.getByRole('button', { name: 'Update installieren' }).isDisabled(), true);

    await nav.getByRole('button', { name: 'Home Assistant', exact: true }).click();
    await page.getByText('Zugriff deaktiviert.', { exact: true }).waitFor();
    assert.equal(await page.getByRole('button', { name: 'Zugriffsschlüssel erstellen' }).isDisabled(), true);
    await page.getByText('Anrufstart deaktiviert.', { exact: true }).waitFor();
    assert.equal(await page.getByRole('button', { name: 'Anrufschlüssel erstellen' }).isDisabled(), true);

    await nav.getByRole('button', { name: 'Telekom', exact: true }).click();
    await page.getByRole('button', { name: 'Anschluss bearbeiten' }).click();
    const method = page.getByLabel('Anmeldemethode');
    await method.selectOption('login');
    await page.getByLabel('Telekom-Passwort', { exact: true }).waitFor();
    await method.selectOption('anonymous');
    await page.getByLabel('Telekom-Passwort', { exact: true }).waitFor({ state: 'hidden' });
    await page.getByRole('button', { name: 'In Entwurf übernehmen' }).click();
    await page.getByRole('button', { name: 'Änderungen übernehmen' }).click();
    await page.getByText('Konfiguration übernommen.', { exact: true }).waitFor();
    const telekom = await page.request.get(local + '/api/config').then(response => response.json());
    assert.equal(telekom.config.provider.mode, 'anonymous');

    await nav.getByRole('button', { name: 'Datensicherung' }).click();
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('link', { name: 'Aktive Konfiguration herunterladen' }).click(),
    ]);
    assert.equal(download.suggestedFilename(), 'minipbx-backup.json');
    await download.delete();

    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole('button', { name: 'Menü öffnen' }).click();
    await nav.getByRole('button', { name: 'Übersicht', exact: true }).click();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.getByRole('button', { name: 'Menü öffnen' }).click();
    await nav.getByRole('button', { name: 'Admin-Konto' }).click();
    const newPassword = 'Neues Webpasswort nur im Test!';
    await page.getByLabel('Bisheriges Webpasswort').fill(initialPassword);
    await page.getByLabel('Neues Webpasswort', { exact: true }).fill(newPassword);
    await page.getByLabel('Neues Webpasswort wiederholen').fill(newPassword);
    await page.getByRole('button', { name: 'Passwort ändern', exact: true }).click();
    await page.getByLabel('Admin-Passwort').fill(newPassword);
    await page.getByRole('button', { name: 'Anmelden', exact: true }).click();
    await page.getByRole('button', { name: 'Abmelden' }).click();
    await page.getByRole('heading', { name: 'Anmelden', exact: true }).waitFor();
    assert.deepEqual(errors, []);
    console.log('OK: first setup, login, dark mode, graph, contacts, Yealink provisioning, backup, mobile, password change and logout');
  } finally {
    if (browser) await browser.close();
    app.kill();
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
