'use strict';

// Liquid glass for the three summary boxes on Matches, the only boxes the dashboard sets
// over a picture. Each box holds its own copy of the sky, lined up with the banner behind
// it, and an SVG filter bends that copy near the rim the way light bends through the
// rounded edge of a pane of glass, splitting red, green and blue slightly apart.
//
// The method follows liquid-glass by Sam Asante (MIT, github.com/samasante/liquid-glass):
// a displacement map drawn from a rounded rectangle's distance field, read by
// feDisplacementMap. That library is a React component and this page has no build step,
// so this is a small standalone version of the same idea. When reduced transparency or
// forced colors are asked for, the boxes stay plain cards.
(() => {
  const summary = document.querySelector('#view-matches .summary');
  if (!summary || !window.ResizeObserver) return;
  const SVG = 'http://www.w3.org/2000/svg';
  const plain = matchMedia('(prefers-reduced-transparency: reduce), (forced-colors: active)');

  const RIM = 24;      // how far in from the edge the glass curves, in CSS pixels
  const BEND = 18;     // how far past the edge the rim reaches for sky
  const FROST = 0.5;   // a slight softening of the sky inside, as a blur radius
  const SPLIT = 0.1;   // red bends this much less than green, blue this much more
  // The copy reaches past each box far enough that the bend always finds sky.
  const PAD = Math.ceil(BEND * (1 + SPLIT)) + 4;

  const defs = document.createElementNS(SVG, 'svg');
  defs.setAttribute('class', 'glass-filters');
  defs.setAttribute('aria-hidden', 'true');
  document.body.append(defs);

  const tiles = [...summary.querySelectorAll('.stat')].map(tile => {
    const lens = document.createElement('div');
    lens.className = 'stat-lens';
    lens.style.inset = `${-PAD}px`;
    tile.prepend(lens);
    return {tile, lens, filter: null, key: ''};
  });

  // The rim as a displacement map: red and green carry the horizontal and vertical
  // shift, 128 meaning none. Inside the rim the sky passes straight through; toward the
  // edge each point shows sky from further out, so the sky around the box seems to wrap
  // over its curved edge.
  function rimMap(width, height, radius) {
    const fullWidth = Math.round(width + 2 * PAD), fullHeight = Math.round(height + 2 * PAD);
    const canvas = document.createElement('canvas');
    canvas.width = fullWidth; canvas.height = fullHeight;
    const context = canvas.getContext('2d');
    const image = context.createImageData(fullWidth, fullHeight);
    const halfWidth = width / 2, halfHeight = height / 2;
    // A rounder field than the box keeps the two straight edges from meeting in a seam
    // where the rim is wider than the corner radius.
    const round = Math.min(Math.max(radius, RIM), halfWidth, halfHeight);
    for (let y = 0; y < fullHeight; y++) {
      for (let x = 0; x < fullWidth; x++) {
        const px = x + 0.5 - fullWidth / 2, py = y + 0.5 - fullHeight / 2;
        const qx = Math.abs(px) - halfWidth + round, qy = Math.abs(py) - halfHeight + round;
        let nx, ny, edge;
        if (qx > 0 && qy > 0) {
          const length = Math.hypot(qx, qy);
          nx = qx / length; ny = qy / length; edge = length - round;
        } else if (qx > qy) {
          nx = 1; ny = 0; edge = qx - round;
        } else {
          nx = 0; ny = 1; edge = qy - round;
        }
        // edge is negative inside the box: how far in from the rim this point lies.
        const t = Math.min(1, Math.max(0, 1 + edge / RIM));
        const strength = t ** 1.6;
        const index = (y * fullWidth + x) * 4;
        image.data[index] = Math.round(128 + 127 * strength * nx * Math.sign(px));
        image.data[index + 1] = Math.round(128 + 127 * strength * ny * Math.sign(py));
        image.data[index + 2] = 128;
        image.data[index + 3] = 255;
      }
    }
    context.putImageData(image, 0, 0);
    return canvas.toDataURL();
  }

  function svgNode(name, attributes, parent) {
    const element = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    parent?.append(element);
    return element;
  }

  // Blur slightly, bend each color channel by its own amount, then add them back up.
  function rimFilter(id, map, width, height) {
    const filter = svgNode('filter', {id, x: 0, y: 0, width: 1, height: 1, 'color-interpolation-filters': 'sRGB'});
    svgNode('feImage', {href: map, x: 0, y: 0, width: width + 2 * PAD, height: height + 2 * PAD, preserveAspectRatio: 'none', result: 'rim'}, filter);
    svgNode('feGaussianBlur', {in: 'SourceGraphic', stdDeviation: FROST, result: 'sky'}, filter);
    [['red', 1 - SPLIT], ['green', 1], ['blue', 1 + SPLIT]].forEach(([name, factor], channel) => {
      svgNode('feDisplacementMap', {in: 'sky', in2: 'rim', scale: 2 * BEND * factor, xChannelSelector: 'R', yChannelSelector: 'G', result: `${name}-bent`}, filter);
      // Keep this channel and full alpha; screen adds the three back together below.
      const matrix = [0, 1, 2, 3].map(row => [0, 1, 2, 3, 4].map(column => Number(column === row && (row === channel || row === 3))).join(' '));
      svgNode('feColorMatrix', {in: `${name}-bent`, type: 'matrix', values: matrix.join(' '), result: name}, filter);
    });
    svgNode('feBlend', {in: 'red', in2: 'green', mode: 'screen', result: 'red-green'}, filter);
    svgNode('feBlend', {in: 'red-green', in2: 'blue', mode: 'screen'}, filter);
    return filter;
  }

  // A new map only when a box changes shape, under a fresh filter id rather than edited
  // in place, as liquid-glass does for Safari. Where a browser cannot draw the filter
  // (Playwright's WebKit draws nothing for it), the lens is skipped and the box shows
  // the banner's own sky through its tint: clear glass without the bend.
  let serial = 0;
  function shape(item) {
    const box = item.tile.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const radius = parseFloat(getComputedStyle(item.tile).borderTopLeftRadius) || 0;
    const key = `${Math.round(box.width)}x${Math.round(box.height)}x${radius}`;
    if (key === item.key) return;
    item.key = key;
    const id = `glass-rim-${++serial}`;
    const filter = rimFilter(id, rimMap(box.width, box.height, radius), box.width, box.height);
    defs.append(filter);
    item.lens.style.filter = `url(#${id})`;
    item.filter?.remove();
    item.filter = filter;
  }

  // The sky photo's own size, needed to repeat the banner's "cover" crop.
  const photoSizes = new Map();
  function photoSize(url) {
    if (!photoSizes.has(url)) {
      photoSizes.set(url, null);
      const image = new Image();
      image.onload = () => { photoSizes.set(url, {width: image.naturalWidth, height: image.naturalHeight}); align(); };
      image.src = url;
    }
    return photoSizes.get(url);
  }

  // Line each copy up with the banner: the same photo, crop, dusk shade and fade to the
  // page, all offset by where the box sits on the page. The banner is body::before, so
  // its size and crop are read from there rather than repeated here.
  function align() {
    if (!summary.classList.contains('is-glass')) return;
    const banner = getComputedStyle(document.body, '::before');
    const url = banner.backgroundImage.match(/url\(["']?(.*?)["']?\)\s*$/)?.[1];
    const photo = url && photoSize(url);
    if (!photo) return;
    const [focusX = 50, focusY = 50] = banner.backgroundPosition.split(',').pop().trim().split(/\s+/).map(parseFloat);
    const page = document.body.getBoundingClientRect();
    const width = page.width, height = parseFloat(banner.height);
    const scale = Math.max(width / photo.width, height / photo.height);
    const photoWidth = photo.width * scale, photoHeight = photo.height * scale;
    const photoX = (width - photoWidth) * focusX / 100, photoY = (height - photoHeight) * focusY / 100;
    for (const item of tiles) {
      const box = item.tile.getBoundingClientRect();
      if (!box.width) continue;
      const x = box.left - page.left - PAD, y = box.top - page.top - PAD;
      const style = item.lens.style;
      style.setProperty('--lens-sky-size', `${width}px ${height}px`);
      style.setProperty('--lens-sky-position', `${-x}px ${-y}px`);
      style.setProperty('--lens-photo-size', `${photoWidth}px ${photoHeight}px`);
      style.setProperty('--lens-photo-position', `${photoX - x}px ${photoY - y}px`);
    }
  }

  function update() {
    if (!summary.classList.contains('is-glass')) return;
    tiles.forEach(shape);
    align();
  }

  // Boxes move when anything above them changes size, and the banner animates its
  // height when they do, so the copies follow it frame by frame until it settles.
  const watch = new ResizeObserver(update);
  for (const element of [document.body, ...document.querySelectorAll('.page-heading, #task-status, #warnings'), ...tiles.map(item => item.tile)]) watch.observe(element);
  let followUntil = 0;
  document.body.addEventListener('transitionrun', event => {
    if (event.pseudoElement !== '::before') return;
    const following = performance.now() < followUntil;
    followUntil = performance.now() + 600;
    if (following) return;
    const step = () => { align(); if (performance.now() < followUntil) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  });
  new MutationObserver(align).observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});

  function apply() {
    summary.classList.toggle('is-glass', !plain.matches);
    update();
  }
  plain.addEventListener('change', apply);
  apply();
})();

// The account menu, which opens over the banner and the buttons under it, is the same
// glass frosted: it blurs what lies behind it under a tint, with the boxes' lit edge. A
// bend there would warp those buttons and their labels at the rim, and Chrome's
// backdrop-filter leaves a band at the edge unbent. The blur is checked in Blink browsers
// (Chrome, Edge) only: the Firefox and WebKit builds tested draw no blur under the menu
// while claiming to, which would leave the buttons showing through its labels, so there,
// and with reduced transparency or forced colors, the menu stays solid.
(() => {
  const menu = document.querySelector('#account-menu');
  if (!menu || !('userAgentData' in navigator) || !CSS.supports('backdrop-filter', 'blur(1px)')) return;
  const plain = matchMedia('(prefers-reduced-transparency: reduce), (forced-colors: active)');
  const apply = () => menu.classList.toggle('is-glass', !plain.matches);
  plain.addEventListener('change', apply);
  apply();
})();
