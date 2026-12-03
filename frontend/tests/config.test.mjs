import assert from 'node:assert/strict';
import test from 'node:test';
import { changeRouteKind, dialNumberError, newRow, nextNumber, normalizeIdentifier, phoneReferences, renameRoute, renumberPhone, rowId } from '../src/config.mjs';

const config = {
  phones: [{ number: '201' }, { number: '202' }], numbers: [{ test_number: '8101' }],
  routes: [{ id: 'ende', kind: 'hangup' }], prompts: [{ id: 'testton' }],
  groups: [], queues: [],
};

test('picks unused local numbers and generates credentials', () => {
  const phone = newRow('phones', config);
  assert.equal(phone.number, '203');
  assert.match(phone.password, /^[A-Za-z0-9_-]{32}$/);
  assert.match(phone.pin, /^[0-9]{6}$/);
  const number = newRow('numbers', config);
  assert.equal(number.test_number, '8102');
  assert.equal(number.telekom_register, false);
  assert.equal(rowId('phones', phone), '203');
  assert.equal(nextNumber(['8998'], 8998, 8998), '');
});

test('lists all direct references to a phone and skips unrelated entries', () => {
  const fixture = {
    ...config,
    routes: [{ id: 'target', kind: 'dial', phone: '202', name: 'Zentrale' },
      { id: 'vm', kind: 'voicemail', phone: '202', name: 'Mailbox' }],
    teams: [{ id: 'empfang', members: ['202'], name: 'Empfang' }],
    groups: [{ id: 'team', members: ['201', '202'], name: 'Team' }],
    queues: [{ id: 'service', members: ['202'], name: 'Service' }],
    outbound: [{ id: 'extern', phones: ['202'], name: 'Extern' }],
    devices: [{ mac: '001565123abc', lines: [{ slot: 1, phone: '202' }], name: 'Basis' }],
  };
  assert.deepEqual(phoneReferences(fixture, '202').map(ref => [ref.page, ref.id]), [
    ['routes', 'target'], ['routes', 'vm'], ['teams', 'empfang'], ['groups', 'team'],
    ['queues', 'service'], ['outbound', 'extern'], ['devices', '001565123abc'],
  ]);
  assert.deepEqual(phoneReferences(fixture, '203'), []);
  assert.equal(dialNumberError(fixture, 'phones', 1, '10'), '');
  assert.match(dialNumberError(fixture, 'phones', 1, '8101'), /Testwahl/);
  assert.match(dialNumberError(fixture, 'numbers', 0, '201'), /Nebenstelle/);
  assert.match(dialNumberError(fixture, 'phones', 1, '112'), /reserviert/);
  const updated = renumberPhone(fixture, 1, { ...fixture.phones[1], number: '10' });
  assert.equal(updated.phones[1].mailbox_id, '202');
  assert.equal(phoneReferences(updated, '10').length, 7);
  assert.deepEqual(phoneReferences(updated, '202'), []);
});

test('normalizes and renames a route in every linked rule', () => {
  const fixture = {
    ...config,
    routes: [{ id: 'Alt', kind: 'hangup' }, { id: 'ring', kind: 'dial', fallback: 'Alt' },
      { id: 'play', kind: 'play', next: 'alt' },
      { id: 'ivr', kind: 'ivr', invalid: 'Alt', timeout: 'other', digits: { '1': 'Alt', '2': 'other' } },
      { id: 'time', kind: 'schedule', open: 'Alt', closed: 'other' }],
    numbers: [{ destination: 'ALT' }],
    groups: [{ fallback: 'Alt' }],
    queues: [{ fallback: 'alt' }],
  };
  const id = normalizeIdentifier(' Neue-Kennung ');
  const updated = renameRoute(fixture, 0, { ...fixture.routes[0], id });
  assert.equal(id, 'neue-kennung');
  assert.equal(updated.routes[0].id, id);
  assert.equal(updated.numbers[0].destination, id);
  assert.equal(updated.groups[0].fallback, id);
  assert.equal(updated.queues[0].fallback, id);
  assert.equal(updated.routes[1].fallback, id);
  assert.equal(updated.routes[2].next, id);
  assert.equal(updated.routes[3].invalid, id);
  assert.equal(updated.routes[3].timeout, 'other');
  assert.deepEqual(updated.routes[3].digits, { '1': id, '2': 'other' });
  assert.equal(updated.routes[4].open, id);
  assert.equal(fixture.numbers[0].destination, 'ALT');
});

test('route action replacement removes incompatible fields', () => {
  const row = { id: 'zentrale', name: 'Zentrale', kind: 'dial', phone: '201' };
  const menu = changeRouteKind(row, 'ivr', config);
  assert.deepEqual(menu.digits, { '1': 'ende' });
  assert.equal(menu.prompt, 'testton');
  assert.equal(menu.phone, undefined);
  const ended = changeRouteKind(menu, 'hangup', config);
  assert.deepEqual(ended, { id: 'zentrale', name: 'Zentrale', kind: 'hangup' });
});
