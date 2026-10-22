"""Standalone graph viewer: all data, styles and interactions travel in one HTML file."""

from __future__ import annotations

import html
import json


def render_graph_html(graph: dict, title: str = "Graphe") -> str:
    # A JSON script is still parsed as HTML: escape '<' so notes cannot close it.
    data = json.dumps(graph, ensure_ascii=False, allow_nan=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    before, after = _HTML.split("__GRAPH_DATA__")
    return before.replace("__TITLE__", html.escape(title)) + data + after


_HTML = r'''<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { color-scheme: dark; font-family: system-ui, sans-serif; color: #eee; background: #202124; }
  * { box-sizing: border-box; }
  body { margin: 0; height: 100dvh; display: flex; flex-direction: column; }
  header { padding: 12px 16px; background: #292b30; border-bottom: 1px solid #454750; }
  h1 { font-size: 18px; margin: 0 0 10px; overflow-wrap: anywhere; }
  .toolbar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  button { color: inherit; background: #353841; border: 1px solid #636773; border-radius: 6px; padding: 7px 11px; cursor: pointer; font: inherit; }
  button:hover { background: #484d59; }
  button:focus-visible, svg:focus-visible { outline: 2px solid #b9d9ff; outline-offset: -2px; }
  #zoom-level { min-width: 60px; text-align: center; font-variant-numeric: tabular-nums; }
  .hint { margin: 10px 0 0; font-size: 13px; color: #c1c5ce; }
  main { display: flex; flex: 1; min-height: 0; }
  #graph { display: block; flex: 1; width: 100%; min-width: 0; touch-action: none; cursor: grab; }
  #graph.dragging { cursor: grabbing; }
  .node { cursor: grab; }
  .node text { pointer-events: none; font-size: 13px; font-family: system-ui, sans-serif; }
  .node.selected circle, .node:focus-visible circle { stroke: #fff; stroke-width: 4; }
  .edge { cursor: pointer; }
  .edge.selected .edge-line, .edge:focus-visible .edge-line { stroke-width: 5; }
  aside { width: 300px; flex-shrink: 0; padding: 18px; border-left: 1px solid #454750; background: #27292e; overflow: auto; }
  aside h2 { margin: 0 0 10px; font-size: 18px; overflow-wrap: anywhere; }
  aside p { line-height: 1.5; }
  #detail-type, #summary { color: #c1c5ce; }
  #detail-text { white-space: pre-wrap; overflow-wrap: anywhere; }
  #relations { display: grid; gap: 8px; }
  #relations button { text-align: left; overflow-wrap: anywhere; }
  @media (max-width: 650px) {
    main { flex-direction: column; }
    #graph { min-height: 150px; }
    aside { width: 100%; max-height: 35%; border-left: 0; border-top: 1px solid #454750; }
  }
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <div class="toolbar" aria-label="Navigation du graphe">
    <button id="zoom-in" type="button" aria-label="Zoomer">+</button>
    <button id="zoom-out" type="button" aria-label="Dézoomer">−</button>
    <span id="zoom-level" aria-live="polite"></span>
    <button id="fit" type="button">Tout afficher</button>
    <button id="reset" type="button">Positions initiales</button>
    <span id="summary"></span>
  </div>
  <p class="hint">Cliquez un nœud ou un lien pour lire ses informations. Glissez un nœud pour le déplacer, le fond pour naviguer. Molette ou pincement pour zoomer. Au clavier : + / −, flèches, 0 pour tout afficher.</p>
</header>
<main>
  <svg id="graph" xmlns="http://www.w3.org/2000/svg" tabindex="0" aria-label="Graphe interactif">
    <g id="viewport"><g id="edges"></g><g id="nodes"></g></g>
  </svg>
  <aside aria-label="Informations" aria-live="polite">
    <h2 id="detail-title">Explorer le graphe</h2>
    <p id="detail-type"></p>
    <p id="detail-text">Sélectionnez un nœud ou un lien pour afficher son nom, son type et ses notes.</p>
    <div id="relations"></div>
  </aside>
</main>
<script id="graph-data" type="application/json">__GRAPH_DATA__</script>
<script>
(() => {
  'use strict';
  const data = JSON.parse(document.getElementById('graph-data').textContent);
  const svg = document.getElementById('graph');
  const viewport = document.getElementById('viewport');
  const nodes = new Map(data.nodes.map(node => [node.id, {...node}]));
  const edges = data.edges.filter(edge => nodes.has(edge.source) && nodes.has(edge.target));
  const nodeElements = new Map(), edgeElements = new Map();
  const adjacency = new Map([...nodes.keys()].map(id => [id, []]));
  const initialPositions = new Map([...nodes].map(([id, node]) => [id, {x: node.x, y: node.y}]));
  const camera = {x: 0, y: 0, scale: 1};
  let width = 1, height = 1, selected = null, drag = null, pinch = null;
  const pointers = new Map();
  const element = (tag, attributes, parent) => {
    const result = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, value] of Object.entries(attributes)) result.setAttribute(key, value);
    parent.appendChild(result);
    return result;
  };
  const updateCamera = () => {
    viewport.setAttribute('transform', `translate(${camera.x} ${camera.y}) scale(${camera.scale})`);
    document.getElementById('zoom-level').textContent = `${Math.round(camera.scale * 100)} %`;
  };
  const world = point => ({x: (point.x - camera.x) / camera.scale, y: (point.y - camera.y) / camera.scale});
  const local = event => {
    const rect = svg.getBoundingClientRect();
    return {x: event.clientX - rect.left, y: event.clientY - rect.top};
  };
  const zoomAt = (scale, point, anchor = world(point)) => {
    camera.scale = Math.min(20, Math.max(0.01, scale));
    camera.x = point.x - anchor.x * camera.scale;
    camera.y = point.y - anchor.y * camera.scale;
    updateCamera();
  };
  const fit = () => {
    if (!nodes.size) {
      camera.x = width / 2; camera.y = height / 2; camera.scale = 1;
    } else {
      let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
      for (const node of nodes.values()) {
        left = Math.min(left, node.x - 90); right = Math.max(right, node.x + 90);
        top = Math.min(top, node.y - 110); bottom = Math.max(bottom, node.y + 90);
      }
      camera.scale = Math.min(2, (width - 32) / (right - left), (height - 32) / (bottom - top));
      camera.scale = Math.max(0.01, camera.scale);
      camera.x = width / 2 - (left + right) / 2 * camera.scale;
      camera.y = height / 2 - (top + bottom) / 2 * camera.scale;
    }
    updateCamera();
  };
  const edgePath = edge => {
    const a = nodes.get(edge.source), b = nodes.get(edge.target);
    if (a === b) return `M ${a.x} ${a.y} C ${a.x + 90} ${a.y - 100}, ${a.x - 90} ${a.y - 100}, ${a.x} ${a.y}`;
    const dx = b.x - a.x, dy = b.y - a.y, length = Math.max(Math.hypot(dx, dy), 1);
    return `M ${a.x} ${a.y} Q ${(a.x + b.x) / 2 - dy / length * 18} ${(a.y + b.y) / 2 + dx / length * 18}, ${b.x} ${b.y}`;
  };
  const updateEdge = edge => {
    for (const path of edgeElements.get(edge.id).querySelectorAll('path')) path.setAttribute('d', edgePath(edge));
  };
  const updateNode = node => {
    nodeElements.get(node.id).setAttribute('transform', `translate(${node.x} ${node.y})`);
    for (const edge of adjacency.get(node.id)) updateEdge(edge);
  };
  const relationButton = (label, callback) => {
    const button = document.createElement('button');
    button.type = 'button'; button.textContent = label;
    button.addEventListener('click', callback);
    document.getElementById('relations').appendChild(button);
  };
  const focusNode = id => {
    const node = nodes.get(id);
    camera.x = width / 2 - node.x * camera.scale;
    camera.y = height / 2 - node.y * camera.scale;
    updateCamera(); select('node', id);
  };
  const select = (kind, id) => {
    if (selected) (selected.kind === 'node' ? nodeElements : edgeElements).get(selected.id).classList.remove('selected');
    selected = kind ? {kind, id} : null;
    document.getElementById('relations').replaceChildren();
    const title = document.getElementById('detail-title');
    const type = document.getElementById('detail-type');
    const text = document.getElementById('detail-text');
    if (!selected) {
      title.textContent = nodes.size ? 'Explorer le graphe' : 'Graphe vide';
      type.textContent = '';
      text.textContent = nodes.size ? 'Sélectionnez un nœud ou un lien pour afficher son nom, son type et ses notes.' : 'Ce graphe ne contient aucun nœud.';
      return;
    }
    const item = kind === 'node' ? nodes.get(id) : edges.find(edge => edge.id === id);
    (kind === 'node' ? nodeElements : edgeElements).get(id).classList.add('selected');
    title.textContent = kind === 'node' ? item.name : `${nodes.get(item.source).name} — ${nodes.get(item.target).name}`;
    type.textContent = `${kind === 'node' ? 'Nœud' : 'Lien'} · ${item.type || 'Sans type'}`;
    text.textContent = item.text || 'Aucune note.';
    if (kind === 'node') {
      for (const edge of adjacency.get(id)) {
        const other = nodes.get(edge.source === id ? edge.target : edge.source);
        relationButton(`${edge.type || 'Lien'} · ${other.name}`, () => select('edge', edge.id));
      }
    } else {
      for (const nodeId of new Set([item.source, item.target])) {
        relationButton(nodes.get(nodeId).name, () => focusNode(nodeId));
      }
    }
  };
  const keyboardSelect = (event, kind, id) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault(); select(kind, id);
    }
  };
  for (const edge of edges) {
    adjacency.get(edge.source).push(edge);
    if (edge.target !== edge.source) adjacency.get(edge.target).push(edge);
    const group = element('g', {class: 'edge', tabindex: 0, role: 'button', 'aria-label': `${nodes.get(edge.source).name} — ${nodes.get(edge.target).name} : ${edge.type || 'Sans type'}`}, document.getElementById('edges'));
    group.dataset.edgeId = edge.id;
    const line = element('path', {class: 'edge-line', fill: 'none', stroke: edge.color, 'stroke-width': 2, 'stroke-dasharray': edge.dash || '', 'stroke-linecap': 'round'}, group);
    element('path', {fill: 'none', stroke: 'transparent', 'stroke-width': 16}, group);
    element('title', {}, line).textContent = `${edge.type || 'Sans type'}\n${edge.text}`;
    group.addEventListener('keydown', event => keyboardSelect(event, 'edge', edge.id));
    edgeElements.set(edge.id, group);
    updateEdge(edge);
  }
  for (const node of nodes.values()) {
    const group = element('g', {class: 'node', tabindex: 0, role: 'button', 'aria-label': node.name}, document.getElementById('nodes'));
    group.dataset.nodeId = node.id;
    element('circle', {r: 58, fill: node.color, stroke: node.color, 'stroke-width': 2}, group);
    const label = element('text', {'text-anchor': 'middle', dy: '0.35em', fill: node.textColor}, group);
    label.textContent = node.name;
    // Measure in the browser so accented characters and wide glyphs fit too.
    if (label.getComputedTextLength() > 94) {
      const characters = Array.from(node.name);
      do { characters.pop(); label.textContent = characters.join('') + '…'; }
      while (characters.length && label.getComputedTextLength() > 94);
    }
    element('title', {}, group).textContent = `${node.name}\n${node.type || 'Sans type'}\n${node.text}`;
    group.addEventListener('keydown', event => keyboardSelect(event, 'node', node.id));
    nodeElements.set(node.id, group);
    updateNode(node);
  }
  const startPinch = () => {
    const [a, b] = [...pointers.values()];
    const midpoint = {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2};
    pinch = {distance: Math.max(1, Math.hypot(b.x - a.x, b.y - a.y)), scale: camera.scale, anchor: world(midpoint)};
    drag = null;
  };
  svg.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    const point = local(event);
    pointers.set(event.pointerId, point);
    svg.setPointerCapture(event.pointerId);
    if (pointers.size >= 2) { startPinch(); return; }
    const node = event.target.closest('.node');
    const edge = event.target.closest('.edge');
    if (node) select('node', node.dataset.nodeId);
    else if (edge) select('edge', edge.dataset.edgeId);
    drag = {node: node ? nodes.get(node.dataset.nodeId) : null, point, moved: false, background: !node && !edge};
    svg.classList.add('dragging');
  });
  svg.addEventListener('pointermove', event => {
    if (!pointers.has(event.pointerId)) return;
    const point = local(event);
    pointers.set(event.pointerId, point);
    if (pinch && pointers.size >= 2) {
      const [a, b] = [...pointers.values()];
      zoomAt(pinch.scale * Math.hypot(b.x - a.x, b.y - a.y) / pinch.distance,
        {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2}, pinch.anchor);
    } else if (drag) {
      const dx = point.x - drag.point.x, dy = point.y - drag.point.y;
      if (dx || dy) drag.moved = true;
      if (drag.node) {
        drag.node.x += dx / camera.scale; drag.node.y += dy / camera.scale;
        updateNode(drag.node);
      } else {
        camera.x += dx; camera.y += dy; updateCamera();
      }
      drag.point = point;
    }
  });
  const endPointer = event => {
    if (!pointers.has(event.pointerId)) return;
    pointers.delete(event.pointerId);
    if (event.type === 'pointerup' && drag && !drag.moved && drag.background) select(null);
    drag = null; pinch = null;
    svg.classList.remove('dragging');
    if (pointers.size >= 2) startPinch();
    else if (pointers.size === 1) drag = {point: [...pointers.values()][0], moved: true, background: false};
  };
  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) svg.addEventListener(name, endPointer);
  svg.addEventListener('wheel', event => {
    event.preventDefault();
    zoomAt(camera.scale * (event.deltaY < 0 ? 1.15 : 1 / 1.15), local(event));
  }, {passive: false});
  svg.addEventListener('keydown', event => {
    const center = {x: width / 2, y: height / 2};
    if (event.key === '+' || event.key === '=') zoomAt(camera.scale * 1.15, center);
    else if (event.key === '-') zoomAt(camera.scale / 1.15, center);
    else if (event.key === '0') fit();
    else if (event.key === 'Escape') select(null);
    else if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) {
      camera.x += event.key === 'ArrowLeft' ? 50 : event.key === 'ArrowRight' ? -50 : 0;
      camera.y += event.key === 'ArrowUp' ? 50 : event.key === 'ArrowDown' ? -50 : 0;
      updateCamera();
    } else return;
    event.preventDefault();
  });
  document.getElementById('zoom-in').addEventListener('click', () => zoomAt(camera.scale * 1.15, {x: width / 2, y: height / 2}));
  document.getElementById('zoom-out').addEventListener('click', () => zoomAt(camera.scale / 1.15, {x: width / 2, y: height / 2}));
  document.getElementById('fit').addEventListener('click', fit);
  document.getElementById('reset').addEventListener('click', () => {
    for (const [id, position] of initialPositions) Object.assign(nodes.get(id), position);
    for (const node of nodes.values()) updateNode(node);
    fit();
  });
  document.getElementById('summary').textContent = `${nodes.size} nœud(s) · ${edges.length} lien(s)`;
  select(null);
  new ResizeObserver(() => {
    const rect = svg.getBoundingClientRect();
    const previousWidth = width, previousHeight = height;
    width = Math.max(1, rect.width); height = Math.max(1, rect.height);
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    if (previousWidth === 1) fit();
    else { camera.x += (width - previousWidth) / 2; camera.y += (height - previousHeight) / 2; updateCamera(); }
  }).observe(svg);
})();
</script>
</body>
</html>
'''
