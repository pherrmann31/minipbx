import { useLayoutEffect, useRef } from 'react';
import { routeKinds } from './config.mjs';
import { connections, layout, link } from './graph.mjs';

export default function RouteGraph({ config, change, onEdit, disabled }) {
  const canvas = useRef(null);
  const surface = useRef(null);
  const nodes = useRef(new Map());
  const ports = useRef(new Map());
  const { columns, cycle } = layout(config);

  useLayoutEffect(() => {
    const container = surface.current;
    const context = canvas.current.getContext('2d');
    function draw() {
      const parent = container.getBoundingClientRect();
      // Keep exceptionally large layouts editable with the connection selectors.
      const width = Math.min(8192, Math.ceil(parent.width));
      const height = Math.min(8192, Math.ceil(parent.height));
      canvas.current.width = width;
      canvas.current.height = height;
      context.strokeStyle = getComputedStyle(container).getPropertyValue('--wire').trim();
      context.fillStyle = context.strokeStyle;
      context.lineWidth = 2;
      for (const route of config.routes) {
        for (const edge of connections(route, config)) {
          const from = ports.current.get(route.id + ':' + edge.key)?.getBoundingClientRect();
          const to = nodes.current.get(edge.target)?.getBoundingClientRect();
          if (!from || !to) continue;
          const x = from.right - parent.left, y = from.top + from.height / 2 - parent.top;
          const endX = to.left - parent.left, endY = to.top + 27 - parent.top;
          const bend = Math.max(20, (endX - x) / 2);
          context.beginPath();
          context.moveTo(x, y);
          context.bezierCurveTo(x + bend, y, endX - bend, endY, endX, endY);
          context.stroke();
          context.beginPath();
          context.moveTo(endX, endY);
          context.lineTo(endX - 7, endY - 5);
          context.lineTo(endX - 7, endY + 5);
          context.fill();
        }
      }
    }
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(container);
    for (const node of nodes.current.values()) observer.observe(node);
    const theme = new MutationObserver(draw);
    theme.observe(document.documentElement, { attributeFilter: ['data-theme'] });
    return () => { observer.disconnect(); theme.disconnect(); };
  }, [config]);

  return <>
    {cycle && <p className="notice error" role="alert">Der Entwurf enthält eine Schleife. Ändere einen Verbindungsausgang.</p>}
    {!config.routes.length && <p className="empty">Lege das erste Rufziel an, um den Ablauf zu erstellen.</p>}
    {config.numbers.length > 0 && <div className="graph-ingress">
      <h3>Rufnummern und Testwahlen</h3>
      <div>
        {config.numbers.map(number => <label key={number.did}>
          <span>{number.name} · <code>{number.test_number}</code></span>
          <select aria-label={'Eingang ' + number.test_number} value={number.destination}
            disabled={disabled} onChange={event => {
              const destination = event.target.value;
              change({ ...config, numbers: config.numbers.map(item =>
                item.did === number.did ? { ...item, destination } : item) });
            }}>
            <option value="">Ziel wählen</option>
            {config.routes.map(route => <option value={route.id} key={route.id}>{route.name}</option>)}
          </select>
        </label>)}
      </div>
    </div>}
    <div className="graph-scroll" tabIndex="0" aria-label="Grafischer Rufablauf">
      <div className="graph-surface" ref={surface}>
        <canvas aria-hidden="true" ref={canvas} />
        {columns.map((column, i) => <div className="graph-column" key={i}>
          {column.map(route => <article className={'graph-node kind-' + route.kind}
            key={route.id} ref={element => {
              if (element) nodes.current.set(route.id, element);
              else nodes.current.delete(route.id);
            }}>
            <div className="graph-node-head">
              <small>{routeKinds[route.kind]}</small>
              <button className="text-button" type="button" disabled={disabled}
                onClick={() => onEdit(config.routes.indexOf(route))}>{route.name}</button>
              {config.numbers.filter(number => number.destination === route.id).map(number =>
                <code className="graph-did" key={number.did}>{number.test_number} · {number.did}</code>)}
            </div>
            {connections(route, config).map(edge => <label key={edge.key} className="graph-port"
              ref={element => {
                const key = route.id + ':' + edge.key;
                if (element) ports.current.set(key, element);
                else ports.current.delete(key);
              }}>
              <span>{edge.title}</span>
              <select aria-label={route.name + ' · ' + edge.title} value={edge.target ?? ''}
                disabled={disabled} onChange={event => change(link(config, edge, event.target.value))}>
                <option value="">{edge.optional ? 'Auflegen' : 'Ziel wählen'}</option>
                {config.routes.filter(item => item.id !== route.id).map(item =>
                  <option value={item.id} key={item.id}>{item.name}</option>)}
              </select>
            </label>)}
          </article>)}
        </div>)}
      </div>
    </div>
  </>;
}
