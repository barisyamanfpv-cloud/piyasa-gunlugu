"use strict";
// Dünya teması: arkada dönen küre. Işık, güneşin o anki gerçek konumundan hesaplanır. Görüntüler: NASA Earth Observatory.
const Dunya = (() => {
  const RAD = Math.PI / 180, wrap = d => ((d + 540) % 360 + 360) % 360 - 180;

  // Güneşin tam tepede olduğu nokta (enlem, boylam). Astronomical Almanac'ın kısa formülü, hata 0,01 derece.
  function sunAt(ms) {
    const n = ms / 864e5 - 10957.5, g = (357.528 + 0.9856003 * n) * RAD;
    const l = (280.46 + 0.9856474 * n + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * RAD, e = (23.439 - 4e-7 * n) * RAD;
    const ra = Math.atan2(Math.cos(e) * Math.sin(l), Math.cos(l)) / RAD;
    return { lat: Math.asin(Math.sin(e) * Math.sin(l)) / RAD, lon: wrap(ra - 280.46061837 - 360.98564736629 * n) };
  }
  const vector = (lat, lon) => [Math.cos(lat * RAD) * Math.cos(lon * RAD), Math.cos(lat * RAD) * Math.sin(lon * RAD), Math.sin(lat * RAD)];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  function altitude(ms, lat, lon) { const s = sunAt(ms); return Math.asin(dot(vector(lat, lon), vector(s.lat, s.lon))) / RAD; }
  // Verilen andan sonraki ilk gün doğumu ya da batımı (güneşin üst kenarı ufukta: -0,833 derece).
  function nextEdge(ms, lat, lon) {
    const up = t => altitude(t, lat, lon) > -0.833, now = up(ms);
    let a = ms, b = ms;
    while (up(b) === now && b < ms + 2 * 864e5) { a = b; b += 6e5; }
    while (b - a > 1e3) { const m = (a + b) / 2; if (up(m) === now) a = m; else b = m; }
    return { t: b, rise: !now };
  }

  const VERTEX = "#version 300 es\nvoid main(){ vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); gl_Position = vec4(p * 2. - 1., 0., 1.); }";
  const FRAGMENT = `#version 300 es
precision highp float;
uniform vec2 uCenter; uniform float uRadius, uCloud, uUnit; uniform mat3 uView; uniform vec3 uSun;
uniform sampler2D uDay, uNight, uClouds;
out vec4 color;
const float PI = 3.14159265, D = 4.2, H = .0062, X = 1. / H, TOP = 1.058;
const vec3 TAU = vec3(.052, .118, .275); // havanın dikey kalınlığı: kırmızı az, mavi çok saçılır; şafak rengi buradan çıkar
const float HAZE = .022;

// Eğri atmosferde bir noktadan verilen yöne bakınca geçilen hava kalınlığı (Schüler'in Chapman yaklaşımı).
float air(float h, float c) {
  float s = sqrt(X + h);
  if (c >= 0.) return s / (s * c + 1.) * exp(-h);
  float x0 = sqrt(max(0., 1. - c * c)) * (X + h);
  return 2. * sqrt(x0) * exp(min(X - x0, 20.)) - s / (1. - s * c) * exp(-h);
}
float hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float stars(vec2 px) {
  vec2 c = floor(px / 34.), f = px / 34. - c;
  float a = hash(c), b = hash(c + 71.3);
  if (hash(c + 9.7) < .55) return 0.;
  float d = length((f - .15 - .7 * vec2(a, b)) * 34.);
  return smoothstep(1.25, .2, d) * (.12 + .75 * pow(hash(c + 3.1), 5.));
}
void main() {
  vec2 p = (gl_FragCoord.xy - uCenter) / uRadius;
  vec3 o = vec3(0., 0., D), dir = normalize(vec3(p / sqrt(D * D - 1.), -1.));
  float b = D * dir.z, q2 = max(0., D * D - b * b), q = sqrt(q2);
  vec3 c = vec3(.0005, .0009, .0017) + stars(gl_FragCoord.xy / uUnit) * vec3(.8, .9, 1.);
  float edge = 1. - smoothstep(-1., 1., (length(p) - 1.) * uRadius);
  // Doku türevleri kenarda kopmasın diye küre dışında da en yakın yüzey noktası kullanılır.
  vec3 n = normalize(o + dir * (-b - sqrt(max(0., 1. - q2)))), e = uView * n;
  vec2 uv = vec2(atan(e.y, e.x) / (2. * PI) + .5, acos(clamp(e.z, -1., 1.)) / PI);
  vec2 dx = dFdx(uv), dy = dFdy(uv);
  dx.x -= floor(dx.x + .5); dy.x -= floor(dy.x + .5);
  if (edge > 0.) {
    float mu = dot(n, uSun), cv = max(dot(n, -dir), 0.);
    vec3 ground = textureGrad(uDay, uv, dx, dy).rgb;
    float light = textureGrad(uNight, uv, dx, dy).r;
    vec2 cu = uv + vec2(uCloud, 0.);
    float cloud = smoothstep(.12, .95, textureGrad(uClouds, cu, dx, dy).r) * .92;
    vec3 s = transpose(uView) * vec3(0., 0., 1.); // kuzey ekseni, bulut gölgesinin yönü için
    vec3 east = normalize(cross(s, n) + 1e-5), north = cross(n, east);
    vec2 off = vec2(dot(uSun, east), -dot(uSun, north)) * .0022 / (max(mu, 0.) + .35);
    float shade = 1. - .5 * smoothstep(.12, .95, textureGrad(uClouds, cu + off, dx, dy).r) * smoothstep(0., .2, mu);
    vec3 sunlight = exp(-(TAU * mix(1.15, 1.7, smoothstep(.05, .5, dot(n, -dir))) + HAZE) * air(0., mu)) * smoothstep(-.03, .05, mu) * vec3(1.06, 1.12, 1.2);
    float sky = smoothstep(-.2, .12, mu);
    vec3 dusk = mix(vec3(.95, .30, .12), vec3(.12, .22, .42), smoothstep(-.04, .16, mu)) * sky * sky * .36;
    vec3 lit = sunlight * pow(max(mu, 0.), .85) * 2.9 + dusk;
    float sea = smoothstep(.0, .035, ground.b - ground.r) * (1. - smoothstep(.12, .3, ground.g));
    vec3 half_ = normalize(uSun - dir);
    vec3 glint = sunlight * sea * (1. - cloud) * (pow(max(dot(n, half_), 0.), 260.) * .55 + pow(max(dot(n, half_), 0.), 40.) * .05);
    ground = pow(ground, vec3(1.12)) * 1.3;
    vec3 surface = mix(ground * shade, vec3(.74), cloud) * lit + glint;
    surface += mix(ground, vec3(.3), cloud * .7) * vec3(.011, .017, .034); // ay ışığı kadar: gece tarafı büsbütün kaybolmaz
    float on = 1. - smoothstep(-.12, .02, mu);
    surface += (pow(light, 1.5) * vec3(1.9, 1.12, .52) + pow(light, 5.) * vec3(1.6, 1.5, 1.3)) * on * (1. - cloud * .72);
    c = mix(c, surface * exp(-(TAU + HAZE) * air(0., cv)), edge);
  }
  if (q < TOP) {
    bool ground = q < 1.;
    float reach = sqrt(TOP * TOP - q2), end = ground ? -b - sqrt(1. - q2) : -b, len = ground ? end + b + reach : reach;
    float jitter = hash(gl_FragCoord.xy) - .5, cs = dot(dir, uSun);
    vec3 sum = vec3(0.);
    const int N = 9;
    for (int k = 0; k < N; k++) { // örnekler havanın yoğun olduğu yere, yüzeye doğru sıklaşır
      float a = (float(k) + .5 + jitter * .6) / float(N), w = 2. * a * len / float(N);
      for (int side = 0; side < 2; side++) {
        if (side == 1 && ground) break;
        vec3 x = o + dir * (end + (side == 0 ? -1. : 1.) * a * a * len);
        float r = length(x), h = max(0., (r - 1.) * X);
        sum += exp(-h - (TAU + HAZE) * (air(h, dot(x, uSun) / r) + air(h, dot(x, -dir) / r))) * w;
      }
    }
    float mie = .083 * (1. - .5776) / pow(1.5776 - 1.52 * cs, 1.5) * 1.6;
    vec3 air_ = sum * X * (TAU * .0597 * (1. + cs * cs) * 2.2 + HAZE * mie) * 5.2;
    // Alacakaranlık kuşağı: güneş ufka yakınken ışık havada uzun yol alır, mavi elenir, turuncu kalır.
    vec3 g = o - dir * b;
    float low = dot(ground ? n : g / max(length(g), .01), uSun);
    air_ *= mix(vec3(1.), vec3(1.75, .80, .34), exp(-pow((low - .015) / .105, 2.)) * (ground ? mix(.22, 1., smoothstep(.05, .55, dot(n, -dir))) : .5));
    c += air_ * (ground ? mix(1., .58, smoothstep(.0, .45, dot(n, -dir))) : 1.);
  }
  c = 1. - exp(-c * 1.3);
  color = vec4(pow(c, vec3(1. / 2.2)) + (hash(gl_FragCoord.xy + 5.) - .5) / 255., 1.);
}`;

  const TURN = 360 / 170e3;           // derece/ms: bir tur 170 saniye
  let canvas, gl, at = {}, ready = false, running = false, frame = 0, last = 0, drawn = 0, calm = 0, dirty = true;
  let lon = 34, tilt = 0, zoom = 0, held = 0, pinned = false, flight = null, room = [0, 0], inset = [0, 0], failed = false, view = null, speed = 0, scale = 0, slow = 0;
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const api = { sources: { day: "doku/day.jpg", night: "doku/night.jpg", clouds: "doku/cloud.jpg" }, frames: 0 };

  function shader(type, text) {
    const s = gl.createShader(type);
    gl.shaderSource(s, text);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s));
    return s;
  }

  async function texture(unit, url, color) {
    const img = new Image();
    img.src = url;
    await img.decode();
    if (!gl || gl.isContextLost()) return;
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    if (color) gl.texImage2D(gl.TEXTURE_2D, 0, gl.SRGB8_ALPHA8, gl.RGBA, gl.UNSIGNED_BYTE, img);
    else gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, gl.RED, gl.UNSIGNED_BYTE, img);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const sharp = gl.getExtension("EXT_texture_filter_anisotropic");
    if (sharp) gl.texParameteri(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(8, gl.getParameter(sharp.MAX_TEXTURE_MAX_ANISOTROPY_EXT)));
  }

  async function setup() {
    ready = false;
    gl = canvas.getContext("webgl2", { alpha: false, antialias: false, depth: false, powerPreference: "low-power" });
    if (!gl) throw new Error("WebGL2 yok");
    const program = gl.createProgram();
    gl.attachShader(program, shader(gl.VERTEX_SHADER, VERTEX));
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, FRAGMENT));
    gl.linkProgram(program);
    gl.useProgram(program);
    ["uCenter", "uRadius", "uCloud", "uUnit", "uView", "uSun", "uDay", "uNight", "uClouds"].forEach(n => { at[n] = gl.getUniformLocation(program, n); });
    gl.uniform1i(at.uDay, 0); gl.uniform1i(at.uNight, 1); gl.uniform1i(at.uClouds, 2);
    await Promise.all([texture(0, api.sources.day, true), texture(1, api.sources.night), texture(2, api.sources.clouds)]);
    ready = dirty = true;
    canvas.classList.add("ready");
    if (api.onready) api.onready();
  }

  // Kürenin ekrandaki yeri: üst kenarı başlığın altında, gövdesi panellerin arkasında.
  api.place = (w, h) => {
    const wide = w > h, r = wide ? Math.min(w * .345, h * .5) : w * .45, top = wide ? 70 : 104;
    // Sayfanın üstünde yarım küre. Avrupa öne gelince hafifçe eğilir; sık borsalar birbirinden ayrılır.
    const a = { x: w * .5, y: top + r, r, lat: -10 + 13 * Math.exp(-((wrap(lon - 14) / 38) ** 2)) };
    const W = w - inset[0], H = h - 56 - inset[1], b = { x: inset[0] + W / 2, y: 56 + H / 2, r: Math.min(W, H) * .47, lat: 14 }; // tam ekran; pencere varsa yanında
    const k = zoom * zoom * (3 - 2 * zoom), mix = n => a[n] + (b[n] - a[n]) * k;
    return { x: mix("x"), y: mix("y"), r: mix("r"), lat: mix("lat") + tilt };
  };

  function draw(ms) {
    const w = canvas.clientWidth, h = canvas.clientHeight, W = Math.round(w * scale), HH = Math.round(h * scale);
    if (canvas.width !== W || canvas.height !== HH) { canvas.width = W; canvas.height = HH; }
    const p = api.place(w, h), f = vector(p.lat, lon), e = vector(0, lon + 90), u = vector(p.lat + 90, lon);
    view = { p, e, u, f };
    const s = sunAt(ms), sun = vector(s.lat, s.lon);
    gl.viewport(0, 0, W, HH);
    gl.uniform2f(at.uCenter, p.x * scale, (h - p.y) * scale);
    gl.uniform1f(at.uRadius, p.r * scale);
    gl.uniform1f(at.uUnit, scale);
    gl.uniform1f(at.uCloud, (ms / 864e5 / 40) % 1);
    gl.uniformMatrix3fv(at.uView, false, [...e, ...u, ...f]);
    gl.uniform3f(at.uSun, dot(e, sun), dot(u, sun), dot(f, sun));
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    api.frames++;
    if (api.onframe) api.onframe();
  }

  // Saniyede en çok 30 kare. Sayfa aşağı kayınca küre yavaşlayıp durur: okurken hareket ve pil harcaması olmaz.
  function loop(t) {
    frame = requestAnimationFrame(loop);
    const dt = Math.min(100, t - last);
    if (dt < (held === Infinity ? 15 : 30) || !ready) return; // elle çevrilirken 60 kareye çıkar
    last = t;
    const goal = still.matches || scrollY > api.hold || pinned || t < held ? 0 : 1;
    speed += (goal - speed) * Math.min(1, dt / 700);
    if (Math.abs(goal - speed) < .01) speed = goal;
    // Büyük Okyanus'un boş tarafında iki kat hızlı döner.
    const empty = Math.max(0, 1 - Math.abs(wrap(lon + 165)) / 30);
    if (speed) { lon = wrap(lon - TURN * dt * speed * (1 + empty)); dirty = true; }
    if (flight) { // seçilen şehir öne döner
      const k = still.matches ? 1 : Math.min(1, (t - flight.t) / 1100), s = k * k * (3 - 2 * k);
      lon = wrap(flight.lon + flight.dlon * s); tilt = flight.tilt + flight.dtilt * s; dirty = true;
      if (k === 1) flight = null;
    }
    [0, 1].forEach(i => { // pencere açılınca küre kalan boşluğa kayar
      const gap = room[i] - inset[i];
      if (gap) { inset[i] = still.matches || Math.abs(gap) < .5 ? room[i] : inset[i] + gap * Math.min(1, dt / 160); dirty = true; }
    });
    const want = api.full ? 1 : 0;
    if (zoom !== want) { zoom = still.matches ? want : Math.max(0, Math.min(1, zoom + (want ? 1 : -1) * dt / 900)); if (!want) tilt *= .9; if (!zoom) tilt = 0; dirty = true; }
    if (Date.now() - drawn > 6e4) dirty = true; // dururken de ışık dakikada bir tazelenir
    if (!dirty) { // küre dursa da etiketler yerine otursun; yavaş cihazda da en az 45 çizim sürer
      if (api.onframe && (calm < 45 || Date.now() - drawn < 1800)) { calm++; api.onframe(); }
      return;
    }
    dirty = false;
    drawn = Date.now();
    calm = 0;
    draw(drawn);
    if (speed === 1) slow = dt > 45 ? slow + 1 : Math.max(0, slow - 1);
    if (slow > 25 && scale > 1) { scale = Math.max(1, scale * .8); slow = 0; } // cihaz yetişemiyorsa çözünürlük düşer
  }

  // Şehrin ekrandaki yeri; gölgelendiricideki bakışla aynı hesap. z: 1 tam karşıda, 0,24 kenarda.
  api.project = (lat, lng) => {
    const { p, e, u, f } = view, n = vector(lat, lng), z = dot(n, f), k = p.r * Math.sqrt(4.2 * 4.2 - 1) / (4.2 - z);
    return { x: p.x + dot(n, e) * k, y: p.y - dot(n, u) * k, z };
  };
  // Küre tutulunca hemen durur, imleçle birlikte gelir; bırakıldıktan REST kadar sonra yeniden döner.
  const REST = 4000;
  api.grab = () => { held = Infinity; speed = 0; flight = null; };
  api.drag = (dx, dy) => {
    const p = view ? view.p : { r: 400, lat: 0 }, step = 1 / (1.275 * p.r) / RAD; // ortadaki noktanın imleçle aynı hızda gitmesi için
    lon = wrap(lon - dx * step / Math.max(.35, Math.cos((api.full ? p.lat : 45) * RAD)));
    if (api.full) tilt = Math.max(-80, Math.min(52, tilt + dy * step));
    dirty = true;
  };
  api.release = () => { held = performance.now() + REST; };
  // Şehri öne getirir ve özet açık kaldıkça dönmez; kapanınca bırakılmış gibi sayılır.
  api.focus = (lat, lng) => {
    pinned = true;
    speed = 0;
    flight = { t: performance.now(), lon, tilt, dlon: wrap(lng - lon), dtilt: Math.max(-40, Math.min(44, lat * .8)) - 14 - tilt };
  };
  api.unfocus = () => { pinned = false; flight = null; api.release(); };
  api.room = (left, bottom) => { room = [left, bottom]; };
  api.settle = () => { zoom = api.full ? 1 : 0; tilt = 0; dirty = true; };
  api.full = false;
  api.hold = 120;
  api.touch = () => { dirty = true; };
  api.look = to => { lon = to; dirty = true; };
  api.where = () => ({ lon, lat: view && view.p.lat, speed, scale, ready, failed });
  api.start = c => {
    if (running) return;
    running = true;
    if (!canvas) {
      canvas = c;
      canvas.addEventListener("webglcontextlost", e => { e.preventDefault(); ready = false; });
      canvas.addEventListener("webglcontextrestored", () => setup().catch(console.error));
      addEventListener("resize", () => { dirty = true; });
      scale = Math.min(devicePixelRatio || 1, 1.6);
      setup().catch(e => { failed = true; console.error(e); if (api.onready) api.onready(); });
    }
    dirty = true;
    frame = requestAnimationFrame(loop);
  };
  api.stop = () => { running = false; cancelAnimationFrame(frame); };
  return Object.assign(api, { sunAt, altitude, nextEdge });
})();
