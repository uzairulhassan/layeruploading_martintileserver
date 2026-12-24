/**
 * Decorative 3D scene for the sign-in and error pages.
 *
 * It shows what the app does: three data layers (areas, lines and points) float above a
 * basemap, settle onto it and become one shared map, then lift off again.
 * On error pages (data-scene="missing") one sheet in the stack is an empty outline.
 *
 * Every sheet is a 100 x 100 plan drawn in a group that carries the camera matrix.
 */
(() => {
  const scene = document.querySelector("[data-scene]");
  if (!scene) return;

  const missing = scene.dataset.scene === "missing";
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const SLAB = 4;
  const SPREAD = 27; // gap between floating sheets
  const INTRO_MS = 2600;
  const LOOP_MS = 11000;

  const clamp = (value) => Math.min(1, Math.max(0, value));
  const ease = (value) => (value < 0.5 ? 4 * value ** 3 : 1 - (-2 * value + 2) ** 3 / 2);
  /** 0 before ``from``, 1 after ``to``, eased in between (milliseconds). */
  const phase = (time, from, to) => ease(clamp((time - from) / (to - from)));

  function add(parent, tag, className, attributes = {}) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    if (className) node.setAttribute("class", className);
    Object.entries(attributes).forEach(([name, value]) => node.setAttribute(name, value));
    return parent.appendChild(node);
  }

  /* -- Camera -- */

  const camera = {};

  function aim(turn, tilt) {
    const angle = ((45 + turn) * Math.PI) / 180;
    Object.assign(camera, { cos: Math.cos(angle), sin: Math.sin(angle), flat: tilt, rise: Math.sqrt(1 - tilt * tilt) });
  }

  function project(x, y, z = 0) {
    const [px, py] = [x - 50, y - 50];
    return [px * camera.cos - py * camera.sin, (px * camera.sin + py * camera.cos) * camera.flat - z * camera.rise];
  }

  function planAt(z) {
    const [x, y] = project(0, 0, z);
    return `matrix(${camera.cos} ${camera.sin * camera.flat} ${-camera.sin} ${camera.cos * camera.flat} ${x} ${y})`;
  }

  /* -- Drawing -- */

  const svg = add(scene, "svg", "", { viewBox: "-80 -108 160 162", "aria-hidden": "true" });
  const plan = { width: 100, height: 100, rx: 5 };

  const slab = Array.from({ length: SLAB * 2 }, () => add(svg, "rect", "scene-slab", plan));
  const ground = add(svg, "g");
  add(ground, "rect", "scene-ground", plan);
  add(ground, "path", "scene-park", { d: "M58 8h34v24H70c-8 0-12-6-12-14Z" });
  add(ground, "path", "scene-park", { d: "M8 66h20c8 0 12 5 12 13v13H8Z" });
  add(ground, "path", "scene-street", { d: "M0 36H100M0 62H100M42 0V100M74 36V100M20 0V62" });
  const guides = [[1.5, 1.5], [98.5, 1.5], [1.5, 98.5], [98.5, 98.5]].map(([x, y]) => ({ x, y, node: add(svg, "line", "scene-guide") }));

  function sheet(label, isMissing = false) {
    const node = add(svg, "g");
    const flat = add(node, "g");
    const paper = add(flat, "rect", isMissing ? "scene-sheet is-missing" : "scene-sheet", plan);
    return { node, flat, paper, content: add(flat, "g"), label };
  }

  const areas = sheet("Areas");
  ["M6 6h28v24H6Z", "M46 6h48v24H46Z", "M6 42h30v16H6Z", "M48 42h20v16H48Z", "M80 42h14v16H80Z", "M6 68h30v26H6Z", "M48 68h20v26H48Z", "M80 68h14v26H80Z"]
    .forEach((d) => add(areas.content, "path", "scene-area", { d }));

  const lines = sheet("Lines", missing);
  let track = null;
  let train = null;
  if (!missing) {
    track = add(lines.content, "path", "scene-line", { d: "M4 36H30C44 36 42 62 56 62H96" });
    add(lines.content, "path", "scene-line is-second", { d: "M42 4V30C42 46 74 44 74 60V96" });
    train = add(lines.content, "circle", "scene-train", { r: 2.3 });
  }

  const points = sheet("Points");
  const pins = [[20, 20], [42, 36], [66, 18], [74, 62], [28, 74], [56, 62], [88, 40]].map(([x, y]) => {
    const node = add(points.node, "g", "scene-pin");
    add(node, "path", "", { d: "M0 0C-2.6-3.3-4-5.200-4-7.5a4 4 0 0 1 8 0C4-5.200 2.600-3.3 0 0Z" });
    add(node, "circle", "", { cy: -7.6, r: 1.5 });
    return { x, y, node };
  });

  const pulse = add(svg, "circle", "scene-pulse", { r: 4 });
  const sheets = [areas, lines, points];

  function tag(text, className = "") {
    const node = add(svg, "g", `scene-tag ${className}`);
    const width = text.length * 2.05 + 8;
    add(node, "rect", "", { x: -width / 2, y: -4.2, width, height: 8.4, rx: 4.2 });
    add(node, "text", "", { y: 1.25 }).textContent = text;
    return node;
  }
  sheets.forEach((item) => { item.tag = tag(missing && item === lines ? "Missing" : item.label); });
  const mapTag = tag("One shared map", "is-map");

  const place = (node, [x, y], scale = 1) => node.setAttribute("transform", `translate(${x} ${y}) scale(${scale})`);

  /** ``lift``: 1 when the sheets float, 0 when they lie on the map. ``age`` drives the entrance. */
  function draw(lift, age, travel) {
    slab.forEach((edge, i) => edge.setAttribute("transform", planAt(i / 2 - SLAB)));
    ground.setAttribute("transform", planAt(0));

    sheets.forEach((item, i) => {
      const arrived = phase(age, 250 + i * 550, 1500 + i * 550);
      item.z = (i + 1) * SPREAD * lift + (1 - arrived) * 34 + 0.1;
      item.flat.setAttribute("transform", planAt(item.z));
      item.node.style.opacity = arrived;
      item.paper.style.opacity = lift;
      const [x, y] = project(100, 0, item.z);
      place(item.tag, [x - 1, y], 0.6 + lift * 0.4);
      item.tag.style.opacity = arrived * clamp(lift * 2 - 1);
    });

    pins.forEach((pin, i) => {
      const popped = phase(age, 1700 + i * 90, 2250 + i * 90);
      place(pin.node, project(pin.x, pin.y, points.z), popped);
    });

    const top = points.z;
    guides.forEach(({ x, y, node }) => {
      const [x1, y1] = project(x, y);
      const [x2, y2] = project(x, y, top);
      Object.entries({ x1, y1, x2, y2 }).forEach(([name, value]) => node.setAttribute(name, value));
      node.style.opacity = lift * phase(age, 1200, 2200);
    });

    if (train) {
      const at = track.getPointAtLength(track.getTotalLength() * travel);
      train.setAttribute("cx", at.x);
      train.setAttribute("cy", at.y);
      train.style.opacity = clamp(travel * 14) * clamp((1 - travel) * 14);
    }

    const merged = 1 - lift;
    const [px, py] = project(74, 62, points.z);
    place(pulse, [px, py], 1 + ((travel * 3) % 1) * 2.4);
    pulse.style.opacity = merged * (1 - ((travel * 3) % 1));
    place(mapTag, project(50, 50, 22 + merged * 8), 0.7 + merged * 0.45);
    mapTag.style.opacity = clamp(merged * 2 - 1);
  }

  /** Float, settle onto the map, rest, lift off. */
  const liftAt = (time) => 1 - phase(time, 3200, 4700) + phase(time, 8900, 10400);

  aim(0, 0.5);
  if (still) {
    draw(1, INTRO_MS * 2, 0.5);
    return;
  }

  const pointer = { x: 0, y: 0 };
  const eased = { x: 0, y: 0 };
  window.addEventListener("pointermove", (event) => {
    pointer.x = event.clientX / window.innerWidth - 0.5;
    pointer.y = event.clientY / window.innerHeight - 0.5;
  }, { passive: true });

  let started = 0;
  requestAnimationFrame(function frame(now) {
    requestAnimationFrame(frame);
    if (!scene.clientWidth) return; // hidden on small screens
    started ||= now;
    const age = now - started;
    const time = Math.max(0, age - INTRO_MS) % LOOP_MS;
    eased.x += (pointer.x - eased.x) * 0.07;
    eased.y += (pointer.y - eased.y) * 0.07;
    aim(eased.x * 10, 0.5 - eased.y * 0.07);
    draw(missing ? 1 : liftAt(time), age, (age % 5500) / 5500);
  });
})();
