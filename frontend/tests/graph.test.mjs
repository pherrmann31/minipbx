import assert from 'node:assert/strict';
import test from 'node:test';
import { connections, layout, link } from '../src/graph.mjs';

const config = {
  routes: [
    { id: 'a', kind: 'schedule', open: 'b', closed: 'c' },
    { id: 'b', kind: 'queue', target: 'service' },
    { id: 'c', kind: 'hangup' },
  ],
  queues: [{ id: 'service', fallback: 'c' }], groups: [],
};

test('routes become ordered graph layers', () => {
  const view = layout(config);
  assert.deepEqual(view.columns.map(column => column.map(row => row.id)), [['a'], ['b'], ['c']]);
  assert.equal(view.cycle, false);
});

test('rerouting the queue card updates its shared fallback and identifies a loop', () => {
  const edge = connections(config.routes[1], config)[0];
  const changed = link(config, edge, 'a');
  assert.equal(changed.queues[0].fallback, 'a');
  assert.equal(config.queues[0].fallback, 'c');
  assert.equal(layout(changed).cycle, true);
});
