export function connections(route, config) {
  function edge(key, title, source = route, collection = 'routes') {
    return { key, title, target: source[key], id: source.id, collection };
  }
  switch (route.kind) {
    case 'schedule': return [edge('open', 'Geöffnet'), edge('closed', 'Geschlossen / Feiertag')];
    case 'ivr': return [
      ...Object.entries(route.digits).map(([key, target]) => ({
        key, title: 'Taste ' + key, target, id: route.id, collection: 'digits',
      })),
      edge('invalid', 'Ungültige Taste'), edge('timeout', 'Zeitüberschreitung'),
    ];
    case 'dial': return [{ ...edge('fallback', 'Keine Annahme'), optional: true }];
    case 'play': return [edge('next', 'Danach')];
    case 'group':
    case 'queue': {
      const collection = route.kind === 'group' ? 'groups' : 'queues';
      const source = config[collection].find(item => item.id === route.target);
      return source ? [edge('fallback', 'Ausweichziel · gemeinsam', source, collection)] : [];
    }
    default: return [];
  }
}

export function link(config, edge, target) {
  const collection = edge.collection === 'digits' ? 'routes' : edge.collection;
  return { ...config, [collection]: config[collection].map(item => {
    if (item.id !== edge.id) return item;
    if (edge.collection === 'digits') return { ...item, digits: { ...item.digits, [edge.key]: target } };
    return { ...item, [edge.key]: edge.optional && !target ? null : target };
  }) };
}

export function layout(config) {
  const routes = new Map(config.routes.map(item => [item.id, item]));
  const indegree = new Map(config.routes.map(item => [item.id, 0]));
  const levels = new Map(config.routes.map(item => [item.id, 0]));
  const children = new Map();
  for (const route of routes.values()) {
    const targets = connections(route, config).map(edge => edge.target).filter(id => routes.has(id));
    children.set(route.id, targets);
    for (const id of targets) indegree.set(id, indegree.get(id) + 1);
  }
  const queue = [...routes.keys()].filter(id => indegree.get(id) === 0);
  for (let i = 0; i < queue.length; i++) {
    for (const next of children.get(queue[i])) {
      levels.set(next, Math.max(levels.get(next), levels.get(queue[i]) + 1));
      indegree.set(next, indegree.get(next) - 1);
      if (indegree.get(next) === 0) queue.push(next);
    }
  }
  const columns = [];
  for (const route of routes.values()) {
    const level = levels.get(route.id);
    (columns[level] ??= []).push(route);
  }
  return { columns, cycle: queue.length !== routes.size };
}
