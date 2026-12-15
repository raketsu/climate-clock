// 同源转发：/api/om/{archive|geocode} → Open-Meteo 免费接口。
//
// 为什么要有它：部分校园网/单位出口访问不了 open-meteo.com（TCP 443 被丢包，
// 浏览器报 NetworkError），而网页版跑在浏览器里，取数只能由浏览器发起。
// 页面启动时先探测直连（见 web/app.js probeDirect）：直连能通就一直直连；
// 直连不通才改走这里，由站点自己的边缘节点去访问 Open-Meteo。
//
// 约束（别把它做成开放代理）：
//   - 只接受 GET，只映射两个固定上游，不认识的 target 一律 404；
//   - 参数走白名单 + 正则校验，多余的参数丢弃；
//   - 拒绝跨站调用（带 Origin 且与本站不同源的一律 403），不给 ACAO 头；
//   - 成功响应按目标做边缘缓存（archive 1 天、geocode 7 天），能省掉重复回源，
//     也算替 Open-Meteo 分担压力、替本项目的每日调用额度省数；
//   - 出处标注保留（X-Data-Source，数据 CC BY 4.0 Open-Meteo）。
//
// 运行时是 EdgeOne Makers 的 V8 边缘函数：没有 Node API，也没有 Response.json 便捷方法，
// 响应头用普通对象，缓存与超时都做了可用性判断，缺 API 时自动退化为不缓存。

const UA = 'climate-clock/2.15 (educational; Open-Meteo non-commercial)';
const TIMEOUT_MS = 15000;

const TARGETS = {
  archive: {
    url: 'https://archive-api.open-meteo.com/v1/archive',
    required: ['latitude', 'longitude', 'start_date', 'end_date', 'daily'],
    params: {
      latitude: /^-?\d{1,2}(\.\d{1,8})?$/,
      longitude: /^-?\d{1,3}(\.\d{1,8})?$/,
      start_date: /^\d{4}-\d{2}-\d{2}$/,
      end_date: /^\d{4}-\d{2}-\d{2}$/,
      daily: /^[a-z0-9_,]{1,200}$/,
      timezone: /^[A-Za-z0-9_/+-]{1,32}$/,
      temperature_unit: /^(celsius|fahrenheit)$/,
      precipitation_unit: /^(mm|inch)$/,
      wind_speed_unit: /^(kmh|ms|mph|kn)$/,
    },
    cacheSeconds: 86400,
  },
  geocode: {
    url: 'https://geocoding-api.open-meteo.com/v1/search',
    required: ['name'],
    params: {
      name: /^[^\u0000-\u001f]{1,80}$/,
      count: /^\d{1,2}$/,
      language: /^[a-zA-Z-]{2,10}$/,
      format: /^json$/,
    },
    cacheSeconds: 604800,
  },
};

function fail(status, reason) {
  return new Response(JSON.stringify({ error: true, reason }), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' },
  });
}

function sameOrigin(request, self) {
  const origin = request.headers.get('Origin');
  if (!origin) return true;
  let host;
  try {
    host = new URL(origin).host;
  } catch (err) {
    return false;
  }
  const allowed = [self.host, request.headers.get('Host'), request.headers.get('host')];
  return allowed.filter(Boolean).includes(host);
}

async function openCache() {
  if (typeof caches === 'undefined' || !caches.open) return null;
  try {
    return await caches.open('climate-clock-om-v1');
  } catch (err) {
    return null;
  }
}

// 注意：EdgeOne Makers 的 V8 运行时会调用 onRequest，并按方法分发到的 onRequestGet
// 在实测里不生效（POST/GET 都进 onRequest），所以这里统一在 onRequest 里判断方法。
export async function onRequest(context) {
  const { request, params } = context;
  if (String((request && request.method) || 'GET').toUpperCase() !== 'GET') {
    return fail(405, '同源转发只支持 GET');
  }
  const name = String((params && params.target) || '').toLowerCase();
  const target = TARGETS[name];
  if (!target) return fail(404, '未知的转发目标，仅支持 /api/om/archive 与 /api/om/geocode');

  let self;
  try {
    self = new URL(request.url);
  } catch (err) {
    return fail(400, '请求地址无法解析');
  }
  if (!sameOrigin(request, self)) {
    return fail(403, '只允许本站页面调用同源转发');
  }

  const query = new URLSearchParams();
  for (const [key, pattern] of Object.entries(target.params)) {
    const value = self.searchParams.get(key);
    if (value === null) continue;
    if (!pattern.test(value)) return fail(400, `参数 ${key} 不合法`);
    query.set(key, value);
  }
  for (const key of target.required) {
    if (!query.has(key)) return fail(400, `缺少参数 ${key}`);
  }

  const upstream = `${target.url}?${query.toString()}`;
  const cache = await openCache();
  const cacheKey = `${self.origin}/__om_cache/${name}?${query.toString()}`;

  if (cache) {
    try {
      const hit = await cache.match(cacheKey);
      if (hit) return hit;
    } catch (err) {
      // 缓存读失败不影响转发
    }
  }

  const controller = typeof AbortController === 'undefined' ? null : new AbortController();
  const timer = controller ? setTimeout(() => controller.abort(), TIMEOUT_MS) : null;
  let upstreamResp;
  try {
    upstreamResp = await fetch(upstream, {
      method: 'GET',
      headers: { 'User-Agent': UA, Accept: 'application/json' },
      signal: controller ? controller.signal : undefined,
    });
  } catch (err) {
    const aborted = err && (err.name === 'AbortError' || String(err).includes('abort'));
    return fail(aborted ? 504 : 502,
      aborted ? '上游 Open-Meteo 响应超时' : `无法连接 Open-Meteo：${(err && err.message) || err}`);
  } finally {
    if (timer) clearTimeout(timer);
  }

  const body = await upstreamResp.text();
  const headers = {
    'Content-Type': upstreamResp.headers.get('content-type') || 'application/json; charset=utf-8',
    'X-Climate-Proxy': name,
    'X-Data-Source': 'Open-Meteo (CC BY 4.0)',
  };
  if (upstreamResp.ok) {
    headers['Cache-Control'] = `public, max-age=${target.cacheSeconds}`;
  } else {
    headers['Cache-Control'] = 'no-store';
  }
  const response = new Response(body, { status: upstreamResp.status, headers });

  if (cache && upstreamResp.ok) {
    try {
      await cache.put(cacheKey, response.clone());
    } catch (err) {
      // 缓存写失败不影响本次响应
    }
  }
  return response;
}

