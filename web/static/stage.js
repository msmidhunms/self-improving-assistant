// Orbit in 3D, built in code from smooth shapes: a round body, a ring with moons, a face,
// arms and feet, on a glowing platform. A skin changes colours and extras: Sunny (gold ring,
// moon, cuffs), Duo (two crossed rings, two moons, headphones) and Comet (starry navy body,
// neon ring, shooting-star antenna). Glow comes from soft additive sprites instead of a bloom
// pass: cheaper, and no add-on files. Offers the same methods as the flat character.
import * as THREE from "./vendor/three/three.module.js";

const PALETTES = {
  sunny: {
    body: 0xf0bf9c, ring: 0xe8b54a, ringMetal: 1, ringGlow: 0, glow: 0xffc766, eye: 0x2a170c,
    iris: 0xc0702c, mouth: 0x2a170c, blush: 0xff8c8c, rim: 0xffb45e, platform: 0xffd98a,
  },
  duo: {
    body: 0xd2c0f4, ring: 0xd9a2bf, ringMetal: 0.9, ringGlow: 0, glow: 0xc69bff, eye: 0x231736,
    iris: 0x9c6de2, mouth: 0x231736, blush: 0xff9ccf, rim: 0xc69bff, platform: 0xe3c9ff,
  },
  comet: {
    body: 0x1f3f72, ring: 0x5ff3ff, ringMetal: 0, ringGlow: 1.1, glow: 0x5ff3ff, eye: 0x0a1430,
    iris: 0x52e6ff, mouth: 0xbdf6ff, blush: 0x6fb6ff, rim: 0x48e8ff, platform: 0x7ff6ff,
  },
};
// which extras each skin wears
const EXTRAS = {
  sunny: ["moon1", "cuffs"],
  duo: ["ring2", "moon1", "moon2", "headphones"],
  comet: ["antenna", "stars"],
};
const BODY_Y = 1.38; // the body's centre above the platform

function glowTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 64;
  const g = canvas.getContext("2d");
  const fade = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  fade.addColorStop(0, "rgba(255,255,255,1)");
  fade.addColorStop(0.25, "rgba(255,255,255,.45)");
  fade.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = fade;
  g.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(canvas);
}

// a soft studio to reflect: a dark room with a few bright panels, made once as an environment map
function studio(renderer) {
  const room = new THREE.Scene();
  const panel = (w, h, x, y, z, brightness) => {
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(w, h),
      new THREE.MeshBasicMaterial({ color: new THREE.Color().setScalar(brightness), side: THREE.DoubleSide }),
    );
    mesh.position.set(x, y, z);
    mesh.lookAt(0, 0, 0);
    room.add(mesh);
  };
  room.background = new THREE.Color(0x111318);
  panel(8, 4, 0, 6, 4, 3.2); // key, above and in front
  panel(4, 6, -7, 1, 2, 1.4); // fill, left
  panel(3, 6, 7, 2, -3, 1.8); // rim, right and behind
  panel(12, 2, 0, -5, 0, 0.35); // floor bounce
  const pmrem = new THREE.PMREMGenerator(renderer);
  const map = pmrem.fromScene(room, 0.04).texture;
  pmrem.dispose();
  return map;
}

export function createOrbit(container) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap; // soft edges come from shadow.radius

  const scene = new THREE.Scene();
  scene.environment = studio(renderer);
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100);
  const glowMap = glowTexture();
  const materials = []; // every material whose colour follows the skin: [material, key, property]
  const follow = (material, key, property = "color") => {
    materials.push([material, key, property]);
    return material;
  };
  const shiny = (key, extra = {}) =>
    follow(new THREE.MeshPhysicalMaterial({ roughness: 0.32, clearcoat: 1, clearcoatRoughness: 0.18, ...extra }), key);
  const mesh = (geometry, material, shadow = true) => {
    const m = new THREE.Mesh(geometry, material);
    m.castShadow = shadow;
    return m;
  };
  const glow = (key, size, opacity = 0.8) => {
    const sprite = new THREE.Sprite(
      follow(new THREE.SpriteMaterial({
        map: glowMap, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, opacity,
      }), key),
    );
    sprite.scale.setScalar(size);
    return sprite;
  };

  // ---- lights
  const key = new THREE.DirectionalLight(0xffffff, 2.2);
  key.position.set(3, 7, 5);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  key.shadow.camera.left = key.shadow.camera.bottom = -4;
  key.shadow.camera.right = key.shadow.camera.top = 4;
  key.shadow.radius = 4;
  key.shadow.bias = -0.0005;
  const fill = new THREE.DirectionalLight(0xbfd4ff, 0.5);
  fill.position.set(-5, 3, 4);
  const rimA = new THREE.PointLight(0xffffff, 18, 12);
  rimA.position.set(-3.2, 2.8, -2.5);
  const rimB = new THREE.PointLight(0xffffff, 14, 12);
  rimB.position.set(3.4, 1.6, -2.2);
  follow(rimA, "rim");
  scene.add(key, fill, rimA, rimB, new THREE.HemisphereLight(0xffffff, 0x222233, 0.35));

  // ---- the platform
  const platform = new THREE.Group();
  const base = mesh(
    new THREE.CylinderGeometry(2.15, 2.3, 0.45, 96),
    new THREE.MeshPhysicalMaterial({ color: 0x1b1d24, metalness: 0.6, roughness: 0.28, clearcoat: 1 }),
    false,
  );
  base.position.y = -0.25;
  const top = mesh(
    new THREE.CylinderGeometry(2.02, 2.02, 0.04, 96),
    new THREE.MeshStandardMaterial({ color: 0x5a5f6c, metalness: 0.2, roughness: 0.55 }),
    false,
  );
  top.position.y = 0.01;
  top.receiveShadow = true;
  const rimRing = mesh(
    new THREE.TorusGeometry(2.08, 0.045, 12, 160),
    follow(new THREE.MeshStandardMaterial({ color: 0x000000, emissiveIntensity: 1.1 }), "platform", "emissive"),
    false,
  );
  rimRing.rotation.x = Math.PI / 2;
  rimRing.position.y = 0.03;
  const rimHalo = mesh(
    new THREE.TorusGeometry(2.08, 0.22, 8, 120),
    follow(new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.22, blending: THREE.AdditiveBlending, depthWrite: false }), "platform"),
    false,
  );
  rimHalo.rotation.x = Math.PI / 2;
  rimHalo.position.y = 0.03;
  rimHalo.scale.z = 0.25;
  // a soft dark patch under the feet, so it stands on the platform rather than floats
  const contact = new THREE.Mesh(
    new THREE.PlaneGeometry(2.4, 2.4),
    new THREE.MeshBasicMaterial({ map: glowMap, color: 0x000000, transparent: true, opacity: 0.55, depthWrite: false }),
  );
  contact.rotation.x = -Math.PI / 2;
  contact.position.y = 0.035;
  platform.add(base, top, rimRing, rimHalo, contact);
  scene.add(platform);

  // ---- Orbit
  const orbit = new THREE.Group(); // moves around the platform
  const bodyPivot = new THREE.Group(); // leans and hops; its origin is between the feet
  orbit.add(bodyPivot);
  scene.add(orbit);

  const bodyMaterial = shiny("body", { sheen: 0.4, sheenRoughness: 0.5 });
  const body = mesh(new THREE.SphereGeometry(1, 64, 48), bodyMaterial);
  body.position.y = BODY_Y;
  bodyPivot.add(body);

  // the face sits on the body's surface and turns with `face.rotation` to look around
  const face = new THREE.Group();
  body.add(face);
  const onSurface = (object, lon, lat, lift = 0) => {
    const r = 1 + lift;
    object.position.set(r * Math.sin(lon) * Math.cos(lat), r * Math.sin(lat), r * Math.cos(lon) * Math.cos(lat));
    object.lookAt(object.position.clone().multiplyScalar(2));
    face.add(object);
    return object;
  };
  const eyes = [];
  for (const side of [-1, 1]) {
    const eye = new THREE.Group();
    const dark = mesh(new THREE.SphereGeometry(1, 32, 24), follow(new THREE.MeshPhysicalMaterial({ roughness: 0.15, clearcoat: 1 }), "eye"), false);
    dark.scale.set(0.19, 0.25, 0.07);
    const iris = mesh(new THREE.SphereGeometry(1, 24, 16), follow(new THREE.MeshStandardMaterial({ roughness: 0.3, emissiveIntensity: 0.35 }), "iris"), false);
    iris.scale.set(0.14, 0.1, 0.045);
    iris.position.set(0, -0.095, 0.04);
    follow(iris.material, "iris", "emissive");
    const sparkle = mesh(new THREE.SphereGeometry(1, 12, 8), new THREE.MeshBasicMaterial({ color: 0xffffff }), false);
    sparkle.scale.set(0.045, 0.055, 0.02);
    sparkle.position.set(-0.055 * side, 0.09, 0.06);
    const small = sparkle.clone();
    small.scale.multiplyScalar(0.45);
    small.position.set(0.065 * side, -0.04, 0.065);
    eye.add(dark, iris, sparkle, small);
    onSurface(eye, 0.36 * side, 0.06, -0.02);
    eyes.push(eye);
  }
  const smile = mesh(
    new THREE.TorusGeometry(0.085, 0.017, 8, 24, Math.PI),
    follow(new THREE.MeshStandardMaterial({ roughness: 0.4 }), "mouth"),
    false,
  );
  onSurface(smile, 0, -0.24, 0.0);
  smile.rotateZ(Math.PI);
  for (const side of [-1, 1]) {
    const blush = mesh(
      new THREE.CircleGeometry(0.1, 24),
      follow(new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.4, depthWrite: false }), "blush"),
      false,
    );
    blush.scale.y = 0.6;
    onSurface(blush, 0.58 * side, -0.1, 0.012);
  }

  // arms and feet
  const limbMaterial = shiny("body");
  const arms = [-1, 1].map((side) => {
    const shoulder = new THREE.Group();
    shoulder.position.set(0.9 * side, BODY_Y - 0.05, 0.05);
    const arm = mesh(new THREE.SphereGeometry(1, 32, 24), limbMaterial);
    arm.scale.set(0.17, 0.25, 0.17);
    arm.position.set(0.12 * side, -0.24, 0);
    const cuff = mesh(new THREE.TorusGeometry(0.15, 0.035, 12, 32), shiny("ring", { metalness: 1, roughness: 0.25, clearcoat: 0 }));
    cuff.rotation.x = Math.PI / 2;
    cuff.position.set(0.12 * side, -0.33, 0);
    cuff.name = "cuffs";
    shoulder.add(arm, cuff);
    shoulder.userData.side = side;
    bodyPivot.add(shoulder);
    return shoulder;
  });
  const feet = [-1, 1].map((side) => {
    const foot = mesh(new THREE.SphereGeometry(1, 32, 20), limbMaterial);
    foot.scale.set(0.26, 0.17, 0.32);
    foot.position.set(0.36 * side, 0.15, 0.08);
    orbit.add(foot);
    return foot;
  });

  // the ring, with a moon riding on it; Duo adds a second, crossed ring and a second moon
  const ringTilt = new THREE.Group();
  ringTilt.position.y = BODY_Y;
  ringTilt.rotation.set(Math.PI / 2 - 0.48, 0, 0.16); // the front crosses the forehead
  bodyPivot.add(ringTilt);
  const ringMaterial = shiny("ring", { clearcoat: 0.6, roughness: 0.22 });
  follow(ringMaterial, "ring", "emissive");
  const ring = mesh(new THREE.TorusGeometry(1.48, 0.05, 16, 160), ringMaterial);
  const ringGlow = mesh(
    new THREE.TorusGeometry(1.48, 0.17, 8, 120),
    follow(new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.2, blending: THREE.AdditiveBlending, depthWrite: false }), "glow"),
    false,
  );
  ringGlow.scale.z = 0.35;
  ringTilt.add(ring, ringGlow);
  const ring2Tilt = new THREE.Group();
  ring2Tilt.position.y = BODY_Y;
  ring2Tilt.rotation.set(Math.PI / 2 + 0.5, 0.2, -0.55);
  const ring2 = mesh(new THREE.TorusGeometry(1.42, 0.035, 12, 160), shiny("ring", { metalness: 1, roughness: 0.2, color: 0xe8e8f0 }));
  materials.pop(); // the second ring stays silver
  ring2.name = "ring2";
  ring2Tilt.add(ring2);
  bodyPivot.add(ring2Tilt);
  const moonMaterial = new THREE.MeshPhysicalMaterial({ color: 0xeef1ff, roughness: 0.4, clearcoat: 1 });
  const moons = [
    [ringTilt, 1.48, 0.13, "moon1", 0],
    [ring2Tilt, 1.42, 0.09, "moon2", Math.PI * 0.8],
  ].map(([parent, radius, size, name, phase]) => {
    const pivot = new THREE.Group();
    pivot.rotation.z = phase;
    const moon = mesh(new THREE.SphereGeometry(size, 24, 16), moonMaterial);
    moon.position.x = radius;
    moon.name = name;
    pivot.add(moon);
    parent.add(pivot);
    return pivot;
  });

  // Duo's headphones
  const headphones = new THREE.Group();
  headphones.name = "headphones";
  const white = new THREE.MeshPhysicalMaterial({ color: 0xf6f4fb, roughness: 0.3, clearcoat: 1 });
  const band = mesh(new THREE.TorusGeometry(1.06, 0.06, 12, 64, Math.PI), white);
  band.position.y = BODY_Y;
  headphones.add(band);
  for (const side of [-1, 1]) {
    const cup = mesh(new THREE.CylinderGeometry(0.26, 0.26, 0.2, 32), white);
    cup.rotation.z = Math.PI / 2;
    cup.position.set(1.02 * side, BODY_Y, 0);
    const light = mesh(
      new THREE.TorusGeometry(0.2, 0.03, 8, 32),
      new THREE.MeshStandardMaterial({ color: 0xff9ad9, emissive: 0xff7ad0, emissiveIntensity: 2 }),
      false,
    );
    light.rotation.y = Math.PI / 2;
    light.position.set(1.13 * side, BODY_Y, 0);
    headphones.add(cup, light);
  }
  bodyPivot.add(headphones);

  // Comet's shooting-star antenna and the stars in its body
  const antenna = new THREE.Group();
  antenna.name = "antenna";
  antenna.position.set(0.32, BODY_Y + 0.9, 0);
  antenna.rotation.z = -0.32;
  const stalk = mesh(new THREE.CylinderGeometry(0.02, 0.025, 0.75, 12), new THREE.MeshStandardMaterial({ color: 0xc9d3e6, metalness: 0.8, roughness: 0.3 }));
  stalk.position.y = 0.37;
  const star = mesh(new THREE.SphereGeometry(0.1, 20, 14), new THREE.MeshStandardMaterial({ color: 0xfff3b0, emissive: 0xffe680, emissiveIntensity: 2.5 }), false);
  star.position.y = 0.78;
  const flagShape = new THREE.Shape([new THREE.Vector2(0, 0), new THREE.Vector2(0.55, -0.08), new THREE.Vector2(0, -0.22)]);
  const flag = mesh(new THREE.ShapeGeometry(flagShape), new THREE.MeshStandardMaterial({ color: 0xf3d46b, emissive: 0x6b4c00, side: THREE.DoubleSide }));
  flag.position.set(0.05, 0.8, 0);
  const starGlow = glow("glow", 0.9, 0.9);
  starGlow.material = new THREE.SpriteMaterial({ map: glowMap, color: 0xfff0a0, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true });
  starGlow.position.y = 0.78;
  antenna.add(stalk, star, flag, starGlow);
  bodyPivot.add(antenna);
  const starPoints = [];
  for (let i = 0; i < 40; i++) {
    const v = new THREE.Vector3().randomDirection().multiplyScalar(1.005);
    if (v.z > 0.55 && Math.abs(v.y) < 0.45) continue; // keep the face clear
    starPoints.push(v.x, v.y + BODY_Y, v.z);
  }
  const starGeometry = new THREE.BufferGeometry();
  starGeometry.setAttribute("position", new THREE.Float32BufferAttribute(starPoints, 3));
  const stars = new THREE.Points(starGeometry, new THREE.PointsMaterial({
    size: 0.06, map: glowMap, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, color: 0xffffff,
  }));
  stars.name = "stars";
  bodyPivot.add(stars);

  // glows: a halo behind the body, and thinking dots above the head
  const halo = glow("glow", 4.2, 0.28);
  halo.position.set(0, BODY_Y, -1.2);
  bodyPivot.add(halo);
  const dots = new THREE.Group();
  for (let i = 0; i < 3; i++) {
    const dot = mesh(new THREE.SphereGeometry(0.07, 16, 12), follow(new THREE.MeshBasicMaterial(), "glow"), false);
    dot.position.set(Math.cos((i * Math.PI * 2) / 3) * 0.45, 0, Math.sin((i * Math.PI * 2) / 3) * 0.45);
    const shine = glow("glow", 0.45, 0.7);
    shine.position.copy(dot.position);
    dots.add(dot, shine);
  }
  dots.position.y = BODY_Y + 1.35;
  dots.visible = false;
  bodyPivot.add(dots);

  // ---- skins: colours ease over about a second, extras grow in or shrink away
  const extras = {
    moon1: [moons[0].children[0]],
    moon2: [moons[1].children[0]],
    ring2: [ring2],
    headphones: [headphones],
    antenna: [antenna],
    stars: [stars],
    cuffs: arms.map((a) => a.getObjectByName("cuffs")),
  };
  const extraScale = Object.fromEntries(Object.keys(extras).map((name) => [name, 0]));
  let skin = null;
  let palette = null;
  const target = {};
  function setSkin(name) {
    if (!(name in PALETTES) || name === skin) return;
    skin = name;
    for (const [keyName, value] of Object.entries(PALETTES[name])) target[keyName] = value;
    if (!palette) { // first skin: no fade
      palette = {};
      for (const [keyName, value] of Object.entries(PALETTES[name])) {
        palette[keyName] = typeof value === "number" && keyName.match(/Metal|Glow$/) ? value : new THREE.Color(value);
      }
      for (const n of EXTRAS[name]) extraScale[n] = 1;
    }
    wake();
  }
  function easeSkin(dt) {
    const k = Math.min(1, dt * 4);
    for (const [keyName, value] of Object.entries(target)) {
      if (palette[keyName] instanceof THREE.Color) palette[keyName].lerp(new THREE.Color(value), k);
      else palette[keyName] += (value - palette[keyName]) * k;
    }
    for (const [material, keyName, property] of materials) {
      if (property === "emissive" && keyName === "ring") {
        material.emissive.copy(palette.ring).multiplyScalar(palette.ringGlow > 0.05 ? 1 : 0);
        material.emissiveIntensity = palette.ringGlow;
        material.metalness = palette.ringMetal;
      } else {
        material[property].copy(palette[keyName]);
      }
    }
    for (const [name, objects] of Object.entries(extras)) {
      const wanted = EXTRAS[skin].includes(name) ? 1 : 0;
      extraScale[name] += (wanted - extraScale[name]) * k;
      for (const object of objects) {
        object.visible = extraScale[name] > 0.02;
        object.scale.setScalar(Math.max(0.001, extraScale[name]));
      }
    }
    // the body's sparkle and the rim light follow the skin's glow
    rimB.color.copy(palette.glow);
  }

  // ---- moods and actions
  let mood = "idle";
  let moodSince = 0;
  let action = null;
  let actionUntil = 0;
  let clockTime = 0;
  const pose = { y: 0, lean: 0, tilt: 0, turn: 0, squash: 1, lookX: 0, lookY: 0, armL: 0.45, armR: 0.45, eyeOpen: 1, mouth: 1, ringSpin: 0.25 };
  const now = {};
  Object.assign(now, pose);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");

  // what Orbit does on its own while idle: stand and look around, walk somewhere on the
  // platform, wave, spin, or now and then dance
  let routine = { kind: "stand", until: 3 };
  let walkRange = 1; // how far from the middle it may walk; smaller on narrow screens
  const home = new THREE.Vector2(0, 0);
  let facing = 0;
  let stride = 0;
  let walking = false;
  function nextRoutine(t) {
    const roll = Math.random();
    if (roll < 0.42 && walkRange > 0.2) {
      const angle = Math.random() * Math.PI * 2;
      const distance = Math.random() < 0.25 ? 0 : walkRange * (0.4 + Math.random() * 0.6); // sometimes back to the middle
      routine = { kind: "walk", to: new THREE.Vector2(Math.cos(angle) * distance, Math.sin(angle) * distance * 0.6) };
    } else if (roll < 0.52) routine = { kind: "wave", until: t + 2 };
    else if (roll < 0.6) routine = { kind: "spin", until: t + 1.4, from: t };
    else if (roll < 0.66) routine = { kind: "dance", until: t + 3.2 };
    else routine = { kind: "stand", until: t + 3 + Math.random() * 4 };
  }

  // a few "z"s that float up while it naps
  const zTexture = (() => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 64;
    const g = canvas.getContext("2d");
    g.fillStyle = "#fff";
    g.font = "bold 48px system-ui, sans-serif";
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText("z", 32, 34);
    return new THREE.CanvasTexture(canvas);
  })();
  const zs = [0, 1, 2].map(() => {
    const z = new THREE.Sprite(new THREE.SpriteMaterial({ map: zTexture, transparent: true, depthWrite: false }));
    z.visible = false;
    orbit.add(z);
    return z;
  });

  // the sweeping light while it searches
  const scan = new THREE.Mesh(
    new THREE.CircleGeometry(0.55, 40),
    follow(new THREE.MeshBasicMaterial({ map: glowMap, transparent: true, opacity: 0.9, blending: THREE.AdditiveBlending, depthWrite: false }), "glow"),
  );
  scan.rotation.x = -Math.PI / 2;
  scan.position.y = 0.04;
  scan.visible = false;
  platform.add(scan);

  function blink(t) {
    const phase = t % 4.3;
    return phase < 0.12 ? Math.abs(phase - 0.06) / 0.06 : 1;
  }

  function targetPose(t, playing) {
    const p = { ...pose };
    const since = t - moodSince;
    p.y = Math.sin(t * 1.8) * 0.05;
    p.squash = 1 + Math.sin(t * 2.4) * 0.012;
    p.lookX = Math.sin(t * 0.37) * 0.22 + Math.sin(t * 0.13) * 0.12;
    p.lookY = Math.sin(t * 0.23) * 0.06;
    p.eyeOpen = blink(t);
    p.armL = 0.45 + Math.sin(t * 1.8) * 0.05;
    p.armR = 0.45 + Math.sin(t * 1.8 + 1) * 0.05;
    if (walking) {
      p.y = Math.abs(Math.sin(stride)) * 0.07;
      p.armL = 0.5 + Math.sin(stride) * 0.35;
      p.armR = 0.5 - Math.sin(stride) * 0.35;
      p.lookX = 0;
      p.tilt = Math.sin(stride) * 0.04;
    }
    if (mood === "listening") {
      p.lean = 0.14; p.lookX = 0; p.lookY = 0.02; p.eyeOpen = Math.min(1.15, blink(t) * 1.15);
    } else if (mood === "thinking") {
      p.lookX = 0.22; p.lookY = 0.3; p.ringSpin = 2.6; p.tilt = 0.08;
    } else if (mood === "working") {
      p.lean = 0.06 + Math.sin(t * 9) * 0.05; p.lookX = Math.sin(t * 2) * 0.15; p.lookY = -0.08;
      p.armR = 1.1 + Math.sin(t * 14) * 0.35; p.ringSpin = 1.6;
    } else if (mood === "searching") {
      p.turn = Math.sin(t * 1.6) * 0.55; p.lookX = Math.sin(t * 1.6) * 0.25; p.lookY = -0.12;
      p.lean = 0.08; p.ringSpin = 1.2; p.eyeOpen = Math.min(1.1, blink(t) * 1.1);
    } else if (mood === "speaking") {
      p.y = Math.abs(Math.sin(t * 7)) * 0.07; p.mouth = 1 + Math.abs(Math.sin(t * 11)) * 1.6;
      p.lookX = 0; p.lookY = 0.03; p.armL = 0.6 + Math.sin(t * 3) * 0.15; p.armR = 0.6 - Math.sin(t * 3) * 0.15;
    } else if (mood === "done") {
      const hop = (since % 0.65) / 0.65;
      p.y = since < 1.3 ? Math.sin(hop * Math.PI) * 0.45 : 0;
      p.squash = since < 1.3 ? 1 + Math.sin(hop * Math.PI) * 0.05 : 1;
      p.eyeOpen = 0.3; p.lookX = 0; p.armL = p.armR = 2.4; p.ringSpin = 1.2;
    } else if (mood === "needs-you") {
      p.tilt = Math.sin(t * 2.2) * 0.1; p.armR = 2.6; p.lookX = 0; p.lookY = 0.05;
    } else if (mood === "nap") {
      p.y = -0.06 + Math.sin(t * 0.9) * 0.025; p.squash = 0.97 + Math.sin(t * 0.9) * 0.02;
      p.lean = 0.12; p.tilt = 0.12; p.lookX = 0; p.lookY = -0.15; p.eyeOpen = 0.08;
      p.armL = p.armR = 0.2; p.ringSpin = 0.05;
    }
    if (playing === "wave") {
      p.armR = 2.6 + Math.sin(t * 12) * 0.35; p.lookX = 0; p.tilt = -0.06; p.eyeOpen = blink(t);
    } else if (playing === "dance") {
      p.tilt = Math.sin(t * 8) * 0.22; p.y = Math.abs(Math.sin(t * 8)) * 0.22;
      p.turn = Math.sin(t * 4) * 0.6; p.armL = 1.6 + Math.sin(t * 8) * 0.8; p.armR = 1.6 - Math.sin(t * 8) * 0.8;
      p.eyeOpen = 0.3; p.ringSpin = 3;
    } else if (playing === "spin") {
      p.ringSpin = 6; p.armL = p.armR = 1.3; p.y = 0.1;
    }
    return p;
  }

  // where it walks: somewhere of its own choosing while idle, back to the front to talk
  function move(t, dt) {
    const free = mood === "idle" && !action && !reduced.matches;
    if (free && t > (routine.until ?? Infinity)) nextRoutine(t);
    if (!free && routine.kind !== "stand") routine = { kind: "stand", until: t + 4 };
    // while free it stands where it stopped; otherwise it comes back to the front (or naps in place)
    const goal = free ? (routine.kind === "walk" ? routine.to : null) : mood === "nap" ? null : home;
    const here = new THREE.Vector2(orbit.position.x, orbit.position.z);
    let wantFacing = 0;
    walking = false;
    if (goal && here.distanceTo(goal) > 0.04) {
      const way = goal.clone().sub(here);
      wantFacing = Math.atan2(way.x, way.y);
      // turn first, then walk
      if (Math.abs(Math.atan2(Math.sin(wantFacing - facing), Math.cos(wantFacing - facing))) < 0.6) {
        here.add(way.clampLength(0, dt * 0.9));
        orbit.position.set(here.x, 0, here.y);
        walking = true;
        stride += dt * 9;
      }
    } else if (routine.kind === "walk") {
      routine = { kind: "stand", until: t + 2 + Math.random() * 4 };
    }
    facing += Math.atan2(Math.sin(wantFacing - facing), Math.cos(wantFacing - facing)) * Math.min(1, dt * 5);
    orbit.rotation.y = facing;
    const spin = free && routine.kind === "spin" ? (t - routine.from) / 1.4 : 0;
    if (spin) orbit.rotation.y = facing + Math.min(1, spin) * Math.PI * 2;
    return action || (free && ["wave", "dance", "spin"].includes(routine.kind) ? routine.kind : null);
  }

  function animate(t, dt) {
    const playing = move(t, dt);
    const want = reduced.matches ? { ...pose, eyeOpen: mood === "nap" ? 0.08 : 1 } : targetPose(t, playing);
    const k = Math.min(1, dt * 9);
    for (const name of Object.keys(pose)) now[name] += (want[name] - now[name]) * k;
    now.eyeOpen = want.eyeOpen; // blinks are quick
    bodyPivot.position.y = now.y;
    bodyPivot.rotation.set(now.lean, now.turn, now.tilt);
    body.scale.set(1 / Math.sqrt(now.squash), now.squash, 1 / Math.sqrt(now.squash));
    face.rotation.set(-now.lookY, now.lookX, 0);
    for (const eye of eyes) eye.scale.y = Math.max(0.08, now.eyeOpen);
    smile.scale.set(1, now.mouth, 1);
    arms[0].rotation.z = -now.armL;
    arms[1].rotation.z = now.armR;
    feet.forEach((foot, index) => {
      const step = walking ? Math.sin(stride + index * Math.PI) : 0;
      foot.position.y = 0.15 + Math.max(0, now.y) * 0.4 + Math.max(0, step) * 0.1;
      foot.position.z = 0.08 + step * 0.14;
    });
    contact.position.set(orbit.position.x, contact.position.y, orbit.position.z);
    contact.material.opacity = 0.55 - Math.min(0.3, Math.max(0, now.y));
    for (const [index, pivot] of moons.entries()) pivot.rotation.z += dt * now.ringSpin * (index ? -0.8 : 1);
    ring.rotation.z += dt * now.ringSpin;
    dots.visible = mood === "thinking";
    dots.rotation.y = t * 2.2;
    halo.material.opacity = 0.22 + (["working", "thinking", "searching"].includes(mood) ? Math.sin(t * 5) * 0.08 + 0.08 : 0);
    scan.visible = mood === "searching";
    scan.position.set(Math.sin(t * 1.6) * 1.3 + orbit.position.x, scan.position.y, 1.0 + orbit.position.z);
    zs.forEach((z, index) => {
      const rise = (t * 0.35 + index / 3) % 1;
      z.visible = mood === "nap" && !reduced.matches;
      z.position.set(0.7 + rise * 0.5, BODY_Y + 0.9 + rise * 1.1, 0.2);
      z.scale.setScalar(0.2 + rise * 0.25);
      z.material.opacity = Math.sin(rise * Math.PI);
    });
  }

  // ---- drawing: 30 frames a second while something happens, 15 when idle, none while hidden
  let raf = 0;
  let last = 0;
  let drawn = 0;
  function frame(time) {
    raf = requestAnimationFrame(frame);
    const busy = (mood !== "idle" && mood !== "nap") || action || walking || routine.kind !== "stand";
    const fps = reduced.matches ? 4 : busy ? 30 : mood === "nap" ? 10 : 15;
    if (time - drawn < 1000 / fps - 3) return;
    drawn = time;
    const dt = Math.min(0.1, (time - (last || time)) / 1000);
    last = time;
    clockTime += dt;
    if (action && clockTime > actionUntil) action = null;
    easeSkin(dt);
    animate(clockTime, dt);
    renderer.render(scene, camera);
  }
  function wake() {
    if (!raf && !document.hidden) raf = requestAnimationFrame(frame);
  }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      cancelAnimationFrame(raf);
      raf = 0;
      last = 0;
    } else wake();
  });

  // ---- size: fill the container, and step back on narrow screens so all of Orbit fits
  function resize() {
    const { width, height } = container.getBoundingClientRect();
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    const distance = camera.aspect < 1.1 ? 8.6 / Math.max(0.6, camera.aspect) : 8.6;
    camera.position.set(0, 2.4, distance);
    camera.lookAt(0, 1.3, 0);
    camera.updateProjectionMatrix();
    // walk only as far as keeps the ring on screen
    const seen = 2 * distance * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * camera.aspect;
    walkRange = THREE.MathUtils.clamp((seen - 3.6) / 2, 0, 1.1);
  }
  new ResizeObserver(resize).observe(container);

  container.replaceChildren(renderer.domElement);
  resize();
  wake();

  return {
    setMood(next) {
      if (next === mood) return;
      mood = next;
      moodSince = clockTime;
      wake();
    },
    setSkin,
    act(name, seconds = 1.6) {
      action = name;
      actionUntil = clockTime + seconds;
      wake();
    },
  };
}
