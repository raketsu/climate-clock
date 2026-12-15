/* 气候数据速查 网页版 · 前端
 *
 * 注意：这里刻意不使用顶层静态 import。静态 import 一旦失败（file:// 打开、
 * 静态服务器不提供同级目录、.mjs 的 MIME 不对），整个模块都不会执行，
 * 页面就会永远停在 HTML 里的初始文案上，且看不到任何原因。
 * 改成在 boot() 里动态 import，任何失败都能落到 setStatus 上。
 */

const $ = (id) => document.getElementById(id);

// 统计时段固定：2017 年（IFS 起始）到当前年。当年未过完的月份由后端剔除，
// 所以不需要让用户选时段，少一个容易选错的地方。
const START_YEAR = 2017;
const END_YEAR = new Date().getFullYear();
const statusEl = $('status');
const statusText = $('statusText');

// 供 index.html 的看门狗判断脚本是否真的执行起来了
window.__ccBootStarted = true;

// Pyodide 运行时（约 13 MB：入口脚本 + pyodide.asm.mjs + pyodide.asm.wasm
// + python_stdlib.zip + pyodide-lock.json）。**必须五个文件全部可达**，第一个成功
// 就停。jsDelivr 主域（cdn.jsdelivr.net）在国内常年不通，所以先走它的 Gcore 节点；
// npmmirror（淘宝源）试过但不能用：它对 python_stdlib.zip 返回 451，会白下 9.6 MB
// wasm 再报错。本地 vendor/ 只在 http(s) 页面才有意义。
//
// 注意 entry：CDN 上 `.mjs` 是对的，但静态托管（EdgeOne 等）会按扩展名把它当
// application/octet-stream 下发，浏览器直接拒绝动态 import()。所以本地那份用
// scripts/prepare_vendor.py 生成的 `.js` 副本（内容相同、内部引用已改成 .js）。
const PYODIDE_VERSION = '314.0.8';
const RUNTIMES = [
  { label: '本地', indexURL: './vendor/pyodide/', entry: 'pyodide.js' },
  { label: 'Gcore', indexURL: `https://gcore.jsdelivr.net/npm/pyodide@${PYODIDE_VERSION}/`, entry: 'pyodide.mjs' },
  { label: 'unpkg', indexURL: `https://unpkg.com/pyodide@${PYODIDE_VERSION}/`, entry: 'pyodide.mjs' },
  { label: 'jsDelivr', indexURL: `https://cdn.jsdelivr.net/npm/pyodide@${PYODIDE_VERSION}/`, entry: 'pyodide.mjs' },
];

const HTTP_PAGE = /^https?:$/.test(location.protocol);
const IS_FILE = location.protocol === 'file:';
const EMBEDDED = !!window.__CC_EMBEDDED__;

// 单文件版把运行时也内嵌在 HTML 里（gzip+base64，约 8 MB，解压后 13 MB）。
// 不依赖任何网络：直连 jsDelivr / unpkg 都不通的网络里，三个镜像全超时，
// 从文件管理器打开的单文件版就会卡 65 秒再报「无法加载 Pyodide 运行时」。
// 内嵌那份用伪造源地址 + fetch 钩子 + 动态 import 钩子喂给 Pyodide，见 installEmbeddedRuntime。
const EMBEDDED_RUNTIME = window.__CC_EMBEDDED_RUNTIME__ || null;
const CDN_RUNTIMES = RUNTIMES.filter((r) => r.indexURL.startsWith('http'));
const EMBEDDED_SOURCE = EMBEDDED_RUNTIME
  ? { label: '内嵌', indexURL: EMBEDDED_RUNTIME.base, entry: 'pyodide.mjs', embedded: true }
  : null;

// 用手机文件管理器打开时地址是 content://…（安卓）或 file://（桌面），页面没有
// 同源目录，./vendor/pyodide/ 必然 404——直接跳过，少等一轮。
// http(s) 页面：本地 → 内嵌 → 镜像；文件页面：内嵌 → 镜像。
const runtimeOrder = HTTP_PAGE
  ? [RUNTIMES[0], ...(EMBEDDED_SOURCE ? [EMBEDDED_SOURCE] : []), ...CDN_RUNTIMES]
  : [...(EMBEDDED_SOURCE ? [EMBEDDED_SOURCE] : []), ...CDN_RUNTIMES];

// 数据通道：浏览器直连 Open-Meteo 优先；探测到直连不通（部分校园网出口把
// open-meteo.com 的 443 丢包）时改走本站同源转发 /api/om/*（EdgeOne 边缘函数，
// 源码 web/edge-functions/api/om/[target].js）。file:///content:// 页面没有同源
// 后端，PROXY_BASE 为空，只走直连。
const DIRECT_GEOCODE = 'https://geocoding-api.open-meteo.com/v1/search';
const PROXY_BASE = HTTP_PAGE ? '/api/om' : '';
let transportLabel = '直连 Open-Meteo';
let proxyFirst = false;

/** 探测浏览器能否直连 Open-Meteo：4 秒内拿到合法 JSON 算通。
 * 只发 1 次 count=1 的最小请求（算 1 次免费调用），换来的是校园网里不用先白等
 * 60 秒超时；被认证页劫持（非 2xx 或不是 JSON）也算不通。 */
async function probeDirect(timeoutMs = 4000) {
  const ctrl = typeof AbortController === 'undefined' ? null : new AbortController();
  const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
  try {
    const resp = await fetch(`${DIRECT_GEOCODE}?name=Beijing&count=1&language=en`, {
      cache: 'no-store',
      signal: ctrl ? ctrl.signal : undefined,
    });
    if (!resp.ok) return false;
    const data = await resp.json();
    return !!(data && Array.isArray(data.results));
  } catch (err) {
    return false;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/** 把探测结果交给 Python 桥接（set_transport）。直连通：直连优先、转发兜底；
 * 直连不通：转发优先、直连兜底。两者都配着，网络中途变了也能自愈。 */
async function setupTransport(pyodide, probe) {
  const directOk = await probe;
  if (!PROXY_BASE) {
    transportLabel = '直连 Open-Meteo';
    return;
  }
  proxyFirst = !directOk;
  try {
    const setter = pyodide.globals.get('set_transport');
    setter(PROXY_BASE, directOk ? '0' : '1');
  } catch (err) {
    console.warn('[climate-clock] 设置取数通道失败', err);
  }
  transportLabel = directOk
    ? '直连 Open-Meteo（失败时自动转本站同源转发）'
    : '本站同源转发（直连 Open-Meteo 不可达）';
  console.info(`[climate-clock] 直连探测：${directOk ? '可用' : '不可用'}，`
    + `取数通道：${transportLabel}`);
}

let runtimeLabel = '';
let bootFailed = false;

let statusBase = '';
let ticker = null;

function setStatus(text, kind = 'busy') {
  statusEl.dataset.kind = kind;
  statusText.textContent = text;
}

/** 带秒表的进度提示：让用户知道页面没有卡死 */
function progress(text) {
  statusBase = text;
  if (ticker) clearInterval(ticker);
  const t0 = performance.now();
  setStatus(text);
  ticker = setInterval(() => {
    const s = Math.round((performance.now() - t0) / 1000);
    if (s >= 3) setStatus(`${statusBase}（已用 ${s} 秒）`);
  }, 1000);
}

function stopProgress(text, kind) {
  if (ticker) clearInterval(ticker);
  ticker = null;
  setStatus(text, kind);
}

/** 让出一次事件循环，让“正在获取…”先画出来。
 * 刻意不用 requestAnimationFrame：headless 与后台标签页不保证回调，
 * 曾导致点“加载风向”后进度条永远停在“正在获取…”。 */
function nextTick(ms = 40) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function base64ToBytes(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) out[i] = bin.charCodeAt(i);
  return out;
}

/** gzip 解压（DecompressionStream：Chrome 80+ / Edge / Safari 16.4+ / Firefox 113+） */
async function gunzip(bytes) {
  if (typeof DecompressionStream === 'undefined') {
    throw new Error('浏览器不支持解压内嵌运行时（缺少 DecompressionStream），请换新版浏览器');
  }
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

/** 内嵌运行时：把 window.__CC_EMBEDDED_RUNTIME__ 伪装成一个普通的 http 源。
 * Pyodide 加载文件只走两条路：fetch() 取二进制 / 取 lock，动态 import() 取
 * pyodide.asm.mjs。前者靠拦截 window.fetch，后者靠打包时把 pyodide.mjs 里那句
 * import(e) 换成 globalThis.__ccLoadModule(e)（见 scripts/build_standalone.py）。
 * 伪造的源地址 cc-embedded.invalid 永远不发真实请求——不匹配就原样交给真 fetch。 */
function installEmbeddedRuntime(rt) {
  const base = rt.base;
  const files = rt.files || {};
  const loaded = new Map(); // name -> Promise<{bytes, type}>
  const blobUrls = new Map(); // name -> Promise<blobUrl>

  function nameOf(url) {
    const u = String(url);
    if (!u.startsWith(base)) return null;
    return u.slice(base.length).split(/[?#]/)[0];
  }

  function load(name) {
    if (!loaded.has(name)) {
      loaded.set(name, (async () => {
        const f = files[name];
        if (!f) throw new Error(`内嵌运行时里缺少 ${name}`);
        let bytes = base64ToBytes(f.data);
        if (f.gz) bytes = await gunzip(bytes);
        return { bytes, type: f.type || 'application/octet-stream' };
      })());
    }
    return loaded.get(name);
  }

  if (installEmbeddedRuntime.installed) return base;
  installEmbeddedRuntime.installed = true;

  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    // Pyodide 的 browser_getBinaryResponse 传进来的是 URL 对象（只有 .href，没有 .url），
    // 只判断 string / Request 会漏掉它，结果真的去解析 cc-embedded.invalid 然后超时。
    const url = typeof input === 'string'
      ? input
      : input instanceof URL
        ? input.href
        : (input && input.url) || '';
    const name = nameOf(url);
    if (name === null) return realFetch(input, init);
    const { bytes, type } = await load(name);
    return new Response(bytes, {
      status: 200,
      headers: { 'Content-Type': type, 'Content-Length': String(bytes.byteLength) },
    });
  };

  globalThis.__ccLoadModule = async (url) => {
    const name = nameOf(url);
    if (name === null) return import(url);
    if (!blobUrls.has(name)) {
      blobUrls.set(name, (async () => {
        const { bytes } = await load(name);
        const text = new TextDecoder('utf-8').decode(bytes);
        return URL.createObjectURL(new Blob([text], { type: 'text/javascript' }));
      })());
    }
    return import(await blobUrls.get(name));
  };

  return base;
}

/** 给 promise 加超时：某些 CDN 会「连上了但不回包」，没有超时就会永远卡住 */
function withTimeout(promise, ms, label) {
  let timer = null;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`${label} 无响应（超过 ${ms / 1000} 秒）`)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

/** 上次成功过（或失败过）的源，下次直接按这个顺序试，省掉几十秒空等 */
const RUNTIME_KEY = 'cc.runtime';

function preferredOrder() {
  let saved = '';
  try {
    saved = localStorage.getItem(RUNTIME_KEY) || '';
  } catch (err) {
    // Safari 隐私模式 / content:// 下 localStorage 可能不可用，忽略即可
  }
  const order = runtimeOrder.slice();
  if (saved) order.sort((a, b) => (b.label === saved) - (a.label === saved));
  // 文件页面（file:// / content://）没有同源目录，内嵌是唯一不依赖网络的源，永远排第一；
  // http(s) 页面仍让同源 vendor/ 优先（秒开，不用解压 13 MB），按上次结果排。
  const i = (!HTTP_PAGE && EMBEDDED_SOURCE) ? order.indexOf(EMBEDDED_SOURCE) : -1;
  if (i > 0) order.unshift(order.splice(i, 1)[0]);
  return order;
}

/** 依次尝试各运行时源（本地 / 内嵌 / 镜像），全部失败才抛错 */
async function loadRuntime() {
  const failures = [];
  const order = preferredOrder();
  for (const r of order) {
    const t0 = performance.now();
    try {
      let mod;
      if (r.embedded) {
        progress('正在解压内嵌的 Pyodide 运行时（约 13 MB，不走网络）…');
        installEmbeddedRuntime(EMBEDDED_RUNTIME);
        mod = await withTimeout(
          globalThis.__ccLoadModule(r.indexURL + r.entry), 30000, `${r.label} 入口脚本`,
        );
      } else {
        progress(`正在加载 Pyodide 运行时（${r.label}，约 13 MB，首次较慢，之后走缓存）…`);
        // 入口脚本只有十几 KB，30 秒还不来就换源（手机弱网下 DNS/TLS 握手经常要十几秒）；
        // wasm 有 9.6 MB，慢网下留足 3 分钟，否则会在下载到一半时被误判失败。
        mod = await withTimeout(import(r.indexURL + r.entry), 30000, `${r.label} 入口脚本`);
      }
      const py = await withTimeout(
        mod.loadPyodide({ indexURL: r.indexURL }), 180000, `${r.label} 运行时文件`,
      );
      runtimeLabel = r.label;
      try {
        localStorage.setItem(RUNTIME_KEY, r.label);
      } catch (err) {
        // 存不了就算了，只影响下次的尝试顺序
      }
      console.info(`[climate-clock] Pyodide 来自 ${r.label}（${r.indexURL}），`
        + `用时 ${((performance.now() - t0) / 1000).toFixed(1)} 秒`);
      return py;
    } catch (err) {
      console.warn(`[climate-clock] ${r.label}运行时加载失败`, err);
      failures.push(`${r.label}：${err && err.message ? err.message : err}`);
    }
  }
  const hint = HTTP_PAGE
    ? '上面的源都被拦或都不通，请换网络（如关掉代理、用移动数据）后重试。'
    : EMBEDDED_SOURCE
      ? '单文件版已内嵌运行时，仍失败多半是浏览器太旧（不支持 DecompressionStream，'
        + '无法解压），请换新版 Chrome / Edge / Safari 打开同一个文件。'
      : `当前页面是用文件管理器直接打开的（地址以 ${location.protocol} 开头），`
        + '这种方式拿不到同目录的运行时文件，只能走网络镜像；'
        + '若镜像也不通，请改用 python scripts/build_standalone.py 打出的单文件版'
        + '（已内嵌运行时，离线可用），或把整个 web/ 目录放到静态托管'
        + '（或用 python scripts/serve_web.py）再用浏览器访问。';
  throw new Error(`无法加载 Pyodide 运行时（已试 ${order.length} 个源）。`
    + `${failures.join(' / ')}。${hint}`);
}

/** 核心包与桥接脚本：单文件版内嵌时直接用，否则从同级目录取 */
async function loadPayload() {
  if (window.__CC_EMBEDDED__) {
    return {
      zip: base64ToBytes(window.__CC_EMBEDDED__.zip),
      bridge: window.__CC_EMBEDDED__.bridge,
    };
  }

  const zipResp = await fetch('./pkg/climate_clock.zip', { cache: 'no-store' });
  if (!zipResp.ok) {
    throw new Error(
      `核心包读取失败（HTTP ${zipResp.status}）。` +
      `当前页面地址是 ${location.href}，请用 python scripts/serve_web.py 启动的地址打开。`
    );
  }
  const bridgeResp = await fetch('./bridge.py', { cache: 'no-store' });
  if (!bridgeResp.ok) {
    throw new Error(`桥接脚本读取失败（HTTP ${bridgeResp.status}）`);
  }
  return {
    zip: new Uint8Array(await zipResp.arrayBuffer()),
    bridge: await bridgeResp.text(),
  };
}

let renderFn = null;
let renderAtFn = null;
let windFn = null;
let stationFn = null;
let searchFn = null;
let renderLocFn = null;
let mode = 'city';
let lastHtml = '';
let lastName = '';
let lastSummary = null;
// 同名地点待选：{ list, start, end }
let choicePending = null;
const CHOICE_LIMIT = 8;

async function boot() {
  // 单文件版把核心包内嵌在 HTML 里，不需要同源 fetch，因此 file:// 也能跑；
  // 多文件版必须走 HTTP，否则拿不到 pkg/ 与 bridge.py。
  if (!HTTP_PAGE && !EMBEDDED) {
    stopProgress(
      '当前页面的打开方式（' + location.protocol + '）拿不到同目录的核心包。'
      + '请访问 http://127.0.0.1:8765/ ，或打开同目录下的 standalone.html（单文件版）。',
      'error'
    );
    return;
  }

  // 只有 http(s) 页面才有同源转发可探测；探测与运行时加载并行，不额外占用启动时间
  const directProbe = PROXY_BASE ? probeDirect() : Promise.resolve(true);

  try {
    const pyodide = await loadRuntime();

    progress('正在解包 climate_clock 核心包…');
    const payload = await loadPayload();
    // unpackArchive 只接受 Uint8Array，传 ArrayBuffer 会抛 RuntimeError
    await pyodide.unpackArchive(payload.zip, 'zip');

    progress('正在初始化地名索引（1.7 万个中国地名 + 境外城镇）…');
    await pyodide.runPythonAsync(payload.bridge);

    renderFn = pyodide.globals.get('render');
    renderAtFn = pyodide.globals.get('render_at');
    windFn = pyodide.globals.get('render_wind');
    stationFn = pyodide.globals.get('render_station');
    searchFn = pyodide.globals.get('search');
    renderLocFn = pyodide.globals.get('render_location');
    const diag = JSON.parse(pyodide.globals.get('diagnose')());

    progress('正在检测数据通道（直连 Open-Meteo / 本站同源转发）…');
    await setupTransport(pyodide, directProbe);

    $('diag').textContent =
      `Python ${diag.python} · ${diag.platform} · ` +
      `${diag.china_places.toLocaleString()} 个中国地名 / ` +
      `${diag.world_places.toLocaleString()} 个境外城镇 / ` +
      `${diag.world_countries} 个国家 · ` +
      `运行时取自${runtimeLabel} · 数据通道：${transportLabel}`;

    $('go').disabled = false;
    $('go').textContent = '生成气候图';
    $('periodNote').textContent = `${START_YEAR}–${END_YEAR}`;
    bootFailed = false;
    stopProgress(proxyFirst
      ? '就绪。当前网络直连 Open-Meteo 不通，数据请求已改走本站同源转发。'
      : '就绪。数据请求会从你的浏览器直接发往 Open-Meteo。', 'ok');
  } catch (err) {
    console.error('[climate-clock] 初始化失败', err);
    stopProgress(`初始化失败：${(err && err.message) || err}`, 'error');
    // 让同一个按钮变成「重试」：手机上好换网络再点一次，不用重新找页面
    bootFailed = true;
    $('go').disabled = false;
    $('go').textContent = '重试加载';
  }
}

function renderSummary(s) {
  const box = $('summary');
  const items = [
    ['数据来源', s.source === 'station' ? '实测站' : (s.model || 'ERA5 / IFS 格点')],
    ['数据点', s.place || '—'],
    ['数据点距离', s.distance || '—'],
    ['海拔', s.elevation == null ? '—'
      : `${Math.round(s.elevation)} m${s.offshore ? '（海面）' : ''}`],
    ['统计时段', s.period || '—'],
    ['年平均气温', s.mean_temp == null ? '—' : `${s.mean_temp.toFixed(2)} ℃`],
    ['年降水量', s.precip == null ? '—' : `${s.precip.toFixed(1)} mm`],
    ['气候型', s.regime || '—'],
    ['主导风向', s.wind || '未加载'],
  ];
  if (!s.station && s.station_preview && s.station_preview.length) {
    // 还没点按钮：只报距离与方位，明确写成“未查询”，避免误以为已有实测数据
    const pv = s.station_preview[0];
    const span = pv.span ? ` · 记录 ${pv.span}` : '';
    items.push(['最近实测站', `${pv.name} · ${pv.distance}${span} · 未查询`]);
  }
  if (s.station) {
    const st = s.station;
    items.push([
      st.primary ? '实测站（本报告数据）' : '最近实测站（对照）',
      `${st.name} · ${st.distance} · ${st.mean_temp} ℃ / ${st.precip} mm`,
    ]);
  }
  box.innerHTML = items
    .map(([k, v]) => `<div>${k}<b>${v}</b></div>`)
    .join('')
    // 站点没被采用的原因（缺哪几年、有效率多少）要写全，不能只说“未采用”
    + (s.note ? `<div class="note-line">${s.note}</div>` : '')
    + (s.model_mixed
      ? '<div class="warn">所选时段跨越 2016/2017 换源分界：2016 及以前为 ERA5 0.25°、'
        + '2017 年起为 IFS 9 km，交界处约有 1 ℃ 台阶。</div>'
      : '');
  box.hidden = false;
}

function fitFrame() {
  const frame = $('frame');
  try {
    const doc = frame.contentDocument;
    if (doc) {
      frame.style.height = Math.max(600, doc.documentElement.scrollHeight + 24) + 'px';
      wireFrame(doc);
    }
  } catch (_) {
    /* 跨域或未就绪时保持默认高度 */
  }
}

function frameDoc() {
  try {
    return $('frame').contentDocument || null;
  } catch (_) {
    return null;
  }
}

/** 让报告里的「下载图表 SVG」在页面内也能用。
 *
 * iframe 带 sandbox 且不给 allow-scripts，报告里的内联 onclick 根本不会执行，
 * 按钮点了等于没点。这里由父页面代管：监听 iframe 文档的点击，取出目标图表
 * 的 SVG 后**在父页面**触发下载——既不用放开 allow-scripts，也不依赖
 * allow-downloads。报告被单独保存、直接打开时，仍走它自己的内联脚本。 */
function wireFrame(doc) {
  if (!doc || doc.__ccSvgWired) return;
  doc.__ccSvgWired = true;
  doc.addEventListener('click', (event) => {
    const node = event.target;
    const button = node && node.closest ? node.closest('[data-svg-target]') : null;
    if (!button) return;
    event.preventDefault();
    downloadSvgFrom(button.getAttribute('data-svg-target'),
      button.getAttribute('data-svg-name'));
  });
}

function downloadSvgFrom(targetId, fileName) {
  const doc = frameDoc();
  if (!doc) {
    setStatus('读不到报告内容（跨域限制），请改用「下载 HTML 报告」。', 'error');
    return;
  }
  const holder = doc.getElementById(targetId) || doc.querySelector('.chart');
  const svg = holder && holder.querySelector('svg');
  if (!svg) {
    setStatus('报告里没有找到可下载的图表。', 'error');
    return;
  }
  const name = fileName || `${lastName || '气候图'}_气候图.svg`;
  const text = `<?xml version="1.0" encoding="UTF-8"?>\n${svg.outerHTML}`;
  const blob = new Blob([text], { type: 'image/svg+xml;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
  setStatus(`已开始下载 ${name}。`, 'ok');
}

/** 两张图共用一套坐标：实测站插进来后，主图按两边的并集重画，就地换掉它的 SVG。
 *  同时改 lastHtml 里那一份，否则「下载 HTML 报告」导出的还是旧刻度的图。 */
function applyGridSvg(svg) {
  if (!svg || !lastHtml) return;
  const doc = frameDoc();
  const holder = doc && doc.getElementById('gridChart');
  if (holder) holder.innerHTML = svg;
  lastHtml = lastHtml.replace(
    /(<div class="chart" id="gridChart">)[\s\S]*?(<\/div>)/,
    (_match, head, tail) => head + svg + tail
  );
}

function setMode(next) {
  mode = next;
  // 换到经纬度模式时，残留的同名候选列表会让人以为还能点
  if (next === 'coord') clearChoices();
  const isCoord = next === 'coord';
  $('cityWrap').hidden = isCoord;
  $('coordWrap').hidden = !isCoord;
  $('city').disabled = isCoord;
  ['lonDeg', 'lonMin', 'lonHemi', 'latDeg', 'latMin', 'latHemi'].forEach((id) => {
    $(id).disabled = !isCoord;
  });
  document.querySelectorAll('.modes button').forEach((btn) => {
    btn.setAttribute('aria-selected', btn.dataset.mode === next ? 'true' : 'false');
  });
}

/** 读「度 / 分 / 半球」三格，合成为十进制度；度留空则返回 null */
function readCoord() {
  const lonDeg = Number($('lonDeg').value);
  const latDeg = Number($('latDeg').value);
  if (!$('lonDeg').value.trim() || !$('latDeg').value.trim()
      || !Number.isFinite(lonDeg) || !Number.isFinite(latDeg)) {
    return null;
  }
  const lonMin = Number($('lonMin').value) || 0;
  const latMin = Number($('latMin').value) || 0;
  if (lonMin >= 60 || latMin >= 60 || lonMin < 0 || latMin < 0) return null;
  const lon = (lonDeg + lonMin / 60) * Number($('lonHemi').value);
  const lat = (latDeg + latMin / 60) * Number($('latHemi').value);
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return null;
  return { lat, lon };
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[ch]));
}

function clearChoices() {
  const box = $('choices');
  box.hidden = true;
  box.innerHTML = '';
  choicePending = null;
}

/** 同名地点列表：每条整行可点，显示行政区与坐标，避免「路桥」选到河北那个 */
function showChoices(city, list, start, end) {
  const box = $('choices');
  box.innerHTML = `<p>「${escapeHtml(city)}」有 ${list.length} 个同名地点，请选一个：</p>`
    + list.map((c, index) => {
      const chain = [c.admin2, c.admin1, c.country].filter(Boolean).join(' / ');
      const pop = c.population
        ? ` · 人口约 ${Math.round(c.population).toLocaleString()}`
        : '';
      return `<button type="button" class="choice" data-choice="${index}">`
        + `<b>${escapeHtml(c.name)}</b>`
        + (chain ? ` ${escapeHtml(chain)}` : '')
        + `<span>${c.latitude.toFixed(4)}, ${c.longitude.toFixed(4)}${pop}</span>`
        + '</button>';
    })
    .join('');
  box.hidden = false;
  choicePending = { list, start, end };
  stopProgress(`「${city}」有 ${list.length} 个同名地点，请在上面选一个。`, 'busy');
}

/** 取数 + 落地：坐标模式与「同名地点选定后」共用这一段 */
async function runQuery(call, label) {
  $('go').disabled = true;
  progress(`正在查询「${label}」…（首次要等 Open-Meteo 返回 ${END_YEAR - START_YEAR + 1} 年日值）`);
  await nextTick();

  const started = performance.now();
  let payload;
  try {
    payload = JSON.parse(call());
  } catch (err) {
    console.error(err);
    stopProgress(`执行失败：${(err && err.message) || err}`, 'error');
    $('go').disabled = false;
    return;
  }

  const seconds = ((performance.now() - started) / 1000).toFixed(1);

  if (!payload.ok) {
    const hint = /浏览器请求失败|NetworkError/.test(payload.error)
      ? '（若提示跨域，说明接口未放行浏览器直连，需要加一层代理）'
      : '';
    stopProgress(`查询未成功：${payload.error}${hint}`, 'error');
    $('go').disabled = false;
    return;
  }

  lastHtml = payload.html;
  lastSummary = payload.summary;
  lastName = payload.summary.place || label;
  $('frame').srcdoc = payload.html;
  $('frameWrap').hidden = false;
  $('tools').hidden = false;
  $('wind').hidden = !!payload.summary.wind;
  $('wind').disabled = false;
  // 最近实测站只给距离与方位，是否取数由这个按钮决定
  const preview = payload.summary.station_preview || [];
  $('station').hidden = preview.length === 0;
  $('station').disabled = false;
  $('station').textContent = '查询最近实测站';
  renderSummary(payload.summary);

  const source = payload.summary.source === 'station'
    ? '实测站'
    : (payload.summary.model || '格点');
  const note = payload.summary.note ? ` · ${payload.summary.note}` : '';
  stopProgress(`已生成「${payload.summary.title}」· ${source} · 用时 ${seconds} 秒${note}`, 'ok');
  $('go').disabled = false;
}

async function query(event) {
  event.preventDefault();
  // 上次初始化失败时，同一个按钮当作「重试加载运行时」
  if (bootFailed) {
    $('go').disabled = true;
    $('go').textContent = '加载中…';
    boot();
    return;
  }
  if (!renderFn || !renderAtFn) return;

  const start = START_YEAR;
  const end = END_YEAR;
  clearChoices();

  if (mode === 'coord') {
    const coord = readCoord();
    if (!coord) {
      setStatus('请填写纬度与经度的「度」（0–90 / 0–180），分填 0–59.9；'
        + '读数超范围时同样无法查询。', 'error');
      return;
    }
    await runQuery(
      () => renderAtFn(coord.lat, coord.lon, start, end),
      `${coord.lat.toFixed(4)}, ${coord.lon.toFixed(4)}`,
    );
    return;
  }

  const city = $('city').value.trim();
  if (!city) {
    // 与经纬度一致的「未输入」提示：不预填城市名，空着就明确说清怎么填
    setStatus('请填写城市名（如：北京 / 台州 / 三门），也可以切到「按经纬度」输入坐标。', 'error');
    $('city').focus();
    return;
  }

  // 先只解析地名（不取数）：同名地区要让用户自己选，不能替用户猜
  $('go').disabled = true;
  progress(`正在查找「${city}」…`);
  await nextTick();

  let found;
  try {
    found = JSON.parse(searchFn(city, CHOICE_LIMIT));
  } catch (err) {
    console.error(err);
    stopProgress(`查找失败：${(err && err.message) || err}`, 'error');
    $('go').disabled = false;
    return;
  }
  if (!found.ok) {
    stopProgress(`查找未成功：${found.error}`, 'error');
    $('go').disabled = false;
    return;
  }

  const list = found.candidates || [];
  if (!list.length) {
    stopProgress(`未找到城市「${city}」，可去掉「县/区/市」后缀、改用拼音，或切到「按经纬度」。`, 'error');
    $('go').disabled = false;
    return;
  }

  // 只把「同名」的算作歧义（「三门」不会因为「三门峡」「三门坡」而要求选择）
  const same = list.filter((c) => c.same_name);
  const usable = same.length ? same : list;
  if (usable.length >= 2) {
    showChoices(city, usable, start, end);
    $('go').disabled = false;
    return;
  }

  const pick = usable[0];
  await runQuery(
    () => renderLocFn(JSON.stringify(pick), start, end),
    pick.label || pick.name || city,
  );
}

async function loadWind() {
  if (!windFn || !lastSummary || !lastSummary.wind_target) return;
  const [lat, lon] = lastSummary.wind_target;
  $('wind').disabled = true;
  progress('正在获取风向数据（只请求 2 个变量，比整份重取便宜）…');
  await nextTick();

  let payload;
  try {
    const start = lastSummary.start_year || START_YEAR;
    const end = lastSummary.end_year || END_YEAR;
    payload = JSON.parse(windFn(lat, lon, start, end));
  } catch (err) {
    console.error(err);
    stopProgress(`风向获取失败：${(err && err.message) || err}`, 'error');
    $('wind').disabled = false;
    return;
  }

  if (!payload.ok) {
    stopProgress(`风向获取失败：${payload.error}`, 'error');
    $('wind').disabled = false;
    return;
  }

  try {
    // 就地插入，不重建 iframe：否则已经加载的实测站区块会一起消失
    const zone = $('frame').contentDocument
      && $('frame').contentDocument.getElementById('windZone');
    if (zone) {
      zone.innerHTML = payload.html;
    } else {
      $('frame').srcdoc = lastHtml.replace('<!--wind-zone-->', () => payload.html);
    }
    lastHtml = lastHtml.replace('<!--wind-zone-->', () => payload.html);
  } catch (err) {
    console.error(err);
    stopProgress(`风向已取到，但插入报告失败：${(err && err.message) || err}`, 'error');
    $('wind').disabled = false;
    return;
  }
  lastSummary.wind = payload.summary.wind;
  renderSummary(lastSummary);
  fitFrame();
  $('wind').hidden = true;
  stopProgress('风向已加载。', 'ok');
}

/** 按需查询最近实测站：先给距离方位，点这里才真的向 NOAA 取数 */
async function loadStation() {
  if (!stationFn || !lastSummary || !lastSummary.query_target) return;
  const [lat, lon] = lastSummary.query_target;
  $('station').disabled = true;
  progress('正在向 NOAA 取最近实测站的日值（GHCN-Daily，通常几秒）…');
  await nextTick();

  const started = performance.now();
  let payload;
  try {
    // 带上格点的年均温/年降水，让区块里直接给出「实测 − 格点」的差值
    payload = JSON.parse(
      stationFn(lat, lon, START_YEAR, END_YEAR, lastSummary.grid_distance_km,
        lastSummary.mean_temp, lastSummary.precip)
    );
  } catch (err) {
    console.error(err);
    stopProgress(`实测站查询失败：${(err && err.message) || err}`, 'error');
    $('station').disabled = false;
    return;
  }
  const seconds = ((performance.now() - started) / 1000).toFixed(1);

  if (!payload.ok) {
    stopProgress(`实测站查询未成功：${payload.error}`, 'error');
    $('station').disabled = false;
    return;
  }

  // 没查到站时不要把“未采用”的话写进报告：报告是交给别人看的成品，
  // 网络失败之类应当只出现在状态栏，重试成功后再插入。
  if (payload.station) {
    // 插在格点主图上方：两个数据源的图与表上下并置，便于直接对比
    const doc = frameDoc();
    const zone = doc && doc.getElementById('stationTopZone');
    const slot = '<div id="stationTopZone"></div>';
    if (zone) {
      zone.innerHTML = payload.html;
    } else {
      $('frame').srcdoc = lastHtml.replace(slot, () => `<div id="stationTopZone">${payload.html}</div>`);
    }
    // 下载用的 HTML 也要带上这段，否则「下载」会丢掉刚查到的实测站
    lastHtml = lastHtml.replace(
      slot,
      () => `<div id="stationTopZone">${payload.html}</div>`
    );
    // 站点取值范围超出主图原刻度时，两张图一起按新刻度重画（坐标必须一致）
    applyGridSvg(payload.grid_svg);
  }

  lastSummary.station = payload.station;
  if (payload.note) lastSummary.note = payload.note;
  renderSummary(lastSummary);
  fitFrame();

  if (payload.station) {
    $('station').hidden = true;
    const st = payload.station;
    stopProgress(
      `已加载实测站 ${st.name}（${st.id}）· ${st.distance} · ${st.mean_temp} ℃ / `
      + `${st.precip} mm · 实测站图已置于格点图上方 · 用时 ${seconds} 秒`, 'ok'
    );
  } else {
    // 留着按钮，方便网络恢复后重试
    $('station').disabled = false;
    $('station').textContent = '重新查询实测站';
    stopProgress(payload.note || '附近 200 km 内没有记录完整的实测站。', 'error');
  }
}

function download() {
  if (!lastHtml) return;
  const blob = new Blob([lastHtml], { type: 'text/html;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${lastName}_气候图.html`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

function reset() {
  $('frameWrap').hidden = true;
  $('tools').hidden = true;
  $('summary').hidden = true;
  $('frame').srcdoc = '';
  lastHtml = '';
  lastSummary = null;
  clearChoices();
  $('wind').hidden = true;
  $('wind').disabled = false;
  $('station').hidden = true;
  $('station').disabled = false;
  setStatus('就绪。数据请求会从你的浏览器直接发往 Open-Meteo。', 'ok');
}

$('q').addEventListener('submit', query);
$('choices').addEventListener('click', (event) => {
  const btn = event.target.closest('[data-choice]');
  if (!btn || !choicePending) return;
  const pick = choicePending.list[Number(btn.dataset.choice)];
  const { start, end } = choicePending;
  if (!pick) return;
  clearChoices();
  // 按选定的这一条出报告：名称、行政区、坐标都以它为准，不再重新排序
  runQuery(() => renderLocFn(JSON.stringify(pick), start, end), pick.label || pick.name);
});
$('wind').addEventListener('click', () => {
  loadWind();
});
$('station').addEventListener('click', () => {
  loadStation();
});
$('download').addEventListener('click', download);
$('again').addEventListener('click', reset);
$('frame').addEventListener('load', fitFrame);
document.querySelectorAll('.modes button').forEach((btn) => {
  btn.addEventListener('click', () => setMode(btn.dataset.mode));
});

setMode('city');
boot();
