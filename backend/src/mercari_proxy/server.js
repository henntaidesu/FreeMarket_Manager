// ============================================================
// Node 反代（煤炉 / 雅虎）—— 零依赖单文件 (Node 18+，建议 20/24)
//   node server.js           # 由后端 runner 托管，独立 HTTPS 端口、根挂载（默认 9610）
//
// 基础改造（融入 mercari 系统，源自 github.com/Gosoki/mercari-proxy）：
//   1) /__inject（内部）：后端把账号 Cookie + 目标站点以一次性 token 暂存到本进程内存，
//      需 x-internal-secret 头匹配 MERCARI_PROXY_INTERNAL_SECRET。
//   2) <BASE>/__boot?token=xxx：用户本地浏览器打开此地址，本服务把对应 Cookie
//      通过 Set-Cookie 写到代理域名下，然后 302 跳到 <BASE>/ ——于是已登录态注入完成。
//   3) BASE_PATH：可选子路径前缀（默认空=根挂载）。根挂载时 SPA 导航/刷新/前进后退
//      均正常，是该项目的原始设计与本系统采用的部署方式。
//   4) 多站点：上游**不是**进程级常量。/__boot 把选中的站点写进 __mp_site Cookie，
//      之后每个请求按该 Cookie 决定上游与域名改写规则（见 SITES）。
//   5) 注入会话：/__boot 同时下发一张 HMAC 签名的会话票据（__mp_sess），其余所有路径
//      没票即 403。绝对过期、不续期，最长 1 小时。不按来源地址设限（本机 / 局域网 / 公网 /
//      nginx / 门户转发一视同仁），所以这张票是唯一挡住「开放反向代理」的东西。
//   6) 门户整站代理：页面可能经门户打开，地址形如
//      /api/proxy/<卡片>/__portal__/https/<本代理主机:端口>/<路径>。本进程生成的代理地址
//      一律落在「当前页面所在的那层前缀」底下（见 toProxyUrl / buildClientScript），
//      直连和经门户两种打开方式共用一套改写。
// ============================================================
const http = require("http");
const tls = require("tls");
const crypto = require("crypto");
const { Readable } = require("stream");

const PORT = Number(process.env.PORT) || 9610;
const BIND_HOST = process.env.BIND_HOST || "127.0.0.1";

// 挂载基础路径（无尾斜杠）。默认空 = 根路径（与原版行为一致）。
const BASE = (process.env.BASE_PATH || "").replace(/\/+$/, "");

// 内部注入密钥（后端调用 /__inject 时校验）；为空则不校验（仅本机可达时可接受）。
const INTERNAL_SECRET = process.env.MERCARI_PROXY_INTERNAL_SECRET || "";

// ---------------- 站点注册表 ----------------
// 反代存在的意义是「用我们自己的源，写别人域名的登录态」——浏览器不可能从 9600 端口给
// jp.mercari.com 或 yahoo.co.jp 写 Cookie。所以雅虎必须和煤炉走同一条路，只是上游不同。
//   host  : 根相对路径（非 /__p/）的默认上游
//   reSrc : 哪些域名要被改写成走代理（含各自 CDN）；同时下发给页面内的运行时劫持脚本
const SITES = {
  // 日本站 jp.mercari.com / 美区 www.mercari.com，由 UPSTREAM 覆盖
  mercari: {
    host: process.env.UPSTREAM || "jp.mercari.com",
    // merpay.com：商品页会调 api.merpay.com（KYC 等），不走代理就被 CORS 拦下，整页报「読み込みに失敗」
    reSrc: "(^|\\.)(mercari\\.com|mercari\\.jp|mercdn\\.net|mercari-shops\\.com|merpay\\.com)$",
    // 登录抓取：上游对这些「只有登录后才 200」的接口回了 200，就算登录完成（煤炉没有
    // 一枚能单独认出登录态的 Cookie）。雅虎看 T / Y 两枚 Cookie，由后端判，这里不设。
    authProbe: /^api\.mercari\.jp\/(todolists\/get_count|services\/notification\/v1\/get_unread_count)(\?|$)/,
  },
  // 公开页 paypayfleamarket / 登录态 sec 域 / login.yahoo.co.jp / 静态资源 s.yimg.jp
  yahoo: {
    host: "paypayfleamarket.yahoo.co.jp",
    reSrc: "(^|\\.)(yahoo\\.co\\.jp|yimg\\.jp|yahooapis\\.jp|paypay\\.ne\\.jp)$",
  },
};
for (const [key, s] of Object.entries(SITES)) {
  s.key = key;
  s.re = new RegExp(s.reSrc, "i");
}

const DEFAULT_SITE = "mercari";
//: 记录本次注入选中的站点。必须是 Cookie 而不是进程常量——同一个代理端口要轮流服务
//: 煤炉和雅虎，而根相对请求（/item/xxx）里没有任何信息能推断出该发给哪个上游。
const SITE_COOKIE = "__mp_site";
//: 登录抓取会话 id（见下方「登录抓取」）。只有经「代理登录」的 /__boot 才会下发。
const CAPTURE_COOKIE = "__mp_cap";

function siteOf(req) {
  return SITES[parseCookies(req)[SITE_COOKIE]] || SITES[DEFAULT_SITE];
}

// ---------------- 账号槽位：<BASE>/__acct/<槽位>/... ----------------
// 同一个代理源上同时开多个账号：Cookie 只按主机分、不分端口，所以每个账号的登录态、票据、
// 站点位都落在自己的路径 <BASE>/__acct/<槽位> 下（Cookie Path），浏览器只把这一份带给该路径下的请求。
// 页面里的根相对地址（Next 的 pushState / RSC 请求 / location.assign）由注入脚本补回这段前缀，
// 漏网的再由 handler 按 Referer 307 回来。没有槽位的请求就是旧的根挂载，照旧可用。
const ACCT_SEG = "__acct";
const SLOT_RE = /^[A-Za-z0-9_-]{1,64}$/;

// path → { underBase, slot, mount, rel }；mount = 本次请求在浏览器眼里的挂载点（不含门户前缀）。
function splitMount(path) {
  const underBase = !BASE || path === BASE || path.startsWith(BASE + "/");
  // 只有恰好等于 BASE、或落在 BASE/ 之下，才剥前缀。光用 startsWith 会把 /mpfoo 切成
  // "foo"，进而拼出 https://jp.mercari.comfoo 这种畸形上游地址。
  let rel = BASE && underBase ? path.slice(BASE.length) : path;
  const m = rel.match(/^\/__acct\/([^/]+)(\/.*)?$/);
  if (m && SLOT_RE.test(m[1])) {
    return { underBase, slot: m[1], mount: `${BASE}/${ACCT_SEG}/${m[1]}`, rel: m[2] || "/" };
  }
  return { underBase, slot: "", mount: BASE, rel: rel || "/" };
}

// 地址栏 / Next-Url 里的路径去掉门户前缀与挂载点，还原成上游路径。
function stripMountPath(p, mount) {
  let s = String(p).replace(PORTAL_PREFIX_RE, "");
  if (mount && (s === mount || s.startsWith(mount + "/") || s.startsWith(mount + "?"))) s = s.slice(mount.length);
  return s || "/";
}

// 没带槽位的请求若来自某个槽位的页面（Referer 里有 /__acct/<槽位>/），就是注入脚本没兜住的
// 根相对地址：307 回该槽位（保留方法与请求体）。
// 返回要补回的前缀（槽位，页面在 /__p/<主机>/ 下时连同这一段），没有返回 ""。
// 雅虎登录页在 /__p/login.yahoo.co.jp/ 下，它的表单 action="/config/login/attempt" 只补槽位的话
// 会被发到站点默认主机。
function slotFromReferer(req, host) {
  const ref = String(req.headers["referer"] || "");
  let u;
  try { u = new URL(ref); } catch { return ""; }
  if (u.host !== host) return "";
  const m = u.pathname.match(/\/__acct\/([^/]+)(\/__p\/([^/]+))?(?:\/|$)/);
  if (!m || !SLOT_RE.test(m[1])) return "";
  let pfx = `${BASE}/${ACCT_SEG}/${m[1]}`;
  if (m[3] && /^[a-z0-9.-]+$/i.test(m[3])) pfx += `/__p/${m[3]}`;
  return pfx;
}

// 针对性 JS 文本替换：干掉硬编码 host 检查 / 强制跳转等。默认空，按需补。
const JS_PATCHES = [];

// 转发时要丢掉的 hop-by-hop / 会干扰的头
const DROP_REQ_HEADERS = new Set([
  "host", "connection", "keep-alive", "proxy-connection",
  "transfer-encoding", "upgrade", "accept-encoding", "content-length",
]);
const DROP_RESP_HEADERS = new Set([
  "content-encoding", "content-length", "transfer-encoding", "connection",
]);

// ---------------- 内部端点的来源判断 ----------------
// 浏览器那侧不按来源地址设限（授权全靠下面的注入会话票据），这里只给 /__inject、/__ping
// 这两个后端专用端点认环回用。
function remoteAddr(req) {
  const a = (req.socket && req.socket.remoteAddress) || "";
  // Node 在双栈监听下把 IPv4 报成 IPv4-mapped IPv6（::ffff:192.168.1.5）
  return a.startsWith("::ffff:") ? a.slice(7) : a;
}

function isLoopbackAddr(a) {
  return a === "::1" || /^127\./.test(a);
}

// ---------------- 门户整站代理 ----------------
// 经门户打开时浏览器地址是 /api/proxy/<卡片>/__portal__/https/<本代理主机:端口>/<路径>，
// 门户把 <路径> 转给本进程。匹配到的那段前缀就是「本代理在浏览器眼里的挂载点」。
const PORTAL_MARK = "__portal__";
const PORTAL_PREFIX_RE = /^.*?\/__portal__\/https?\/[^\/?#]+/;

// ---------------- 浏览器那一跳用的是什么协议 ----------------
// SCHEME 是「本进程自己有没有证书」决定的。TLS 由 nginx / cloudflared 终止时回源那跳
// 可能是明文，而 Cookie 的 Secure 标记必须按**浏览器看到的**协议来：页面是 https 而
// Cookie 没带 Secure，__Secure- / __Host- 前缀的那几条会被浏览器整条丢弃，表现为
// 「注入了 N 条但就是没登录」。伪造这个头只会弄坏伪造者自己的会话（多写或少写一个
// Secure），不构成对他人的降级，因此不必限定可信对端。
function reqScheme(req) {
  const p = String(req.headers["x-forwarded-proto"] || "").split(",")[0].trim().toLowerCase();
  return p === "https" || p === "http" ? p : SCHEME;
}

// ---------------- 访问控制：注入会话票据 ----------------
// 这是**唯一**的授权凭据。/__boot 的一次性 token 只有登录了本系统的用户才拿得到，
// 用它换一张 HMAC 签名的票据；其余所有路径（含 /__p/ 与 /__pws__/ WebSocket）没票即 403。
// 票据**绝对过期**：不续期、不滑动，到点必须回系统重新点「Cookie 注入」。于是浏览器里那张
// 通往煤炉/雅虎登录态的门票，生命周期被硬性限制在一小时内。
// 签名密钥复用 INTERNAL_SECRET（由后端进程生成并下发），所以后端一重启全部票据即作废。
const SESSION_COOKIE = "__mp_sess";
const SESSION_TTL_MAX_SEC = 3600;
const SESSION_TTL_SEC = (() => {
  // 口径由 Python 侧 runner.session_ttl_sec() 决定并下发；这里的钳制是独立运行 server.js
  // 时的兜底。两处都只能往「更短」收，不存在放宽的可能，因此即使漂移也不会变得更松。
  const v = Number(process.env.MERCARI_PROXY_SESSION_TTL_SEC);
  return Number.isFinite(v) && v > 0 ? Math.min(v, SESSION_TTL_MAX_SEC) : SESSION_TTL_MAX_SEC;
})();
// 内部端点必须带对密钥：密钥为空时一律拒绝（经 nginx / 门户发布时对端恒为 127.0.0.1，
// 环回判断挡不住外部请求），比较用恒定时间。
function internalSecretOk(req) {
  const got = req.headers["x-internal-secret"];
  if (!INTERNAL_SECRET || typeof got !== "string") return false;
  const a = Buffer.from(got);
  const b = Buffer.from(INTERNAL_SECRET);
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

const SESSION_KEY = INTERNAL_SECRET || crypto.randomBytes(32).toString("hex");

function signSession(expSec, siteKey) {
  // 末尾的随机段让每次 /__boot 的票据都不同（同一秒内连点两个账号也是），
  // 页面存储的「代次」就是按票据算的，见 verifySession 的 gen。
  const body = `${expSec}.${siteKey}.${crypto.randomBytes(6).toString("base64url")}`;
  return `${body}.${crypto.createHmac("sha256", SESSION_KEY).update(body).digest("base64url")}`;
}

function verifySession(req) {
  const raw = parseCookies(req)[SESSION_COOKIE] || "";
  const i = raw.lastIndexOf(".");
  if (i <= 0) return null;
  const body = raw.slice(0, i);
  const sig = Buffer.from(raw.slice(i + 1));
  const want = Buffer.from(
    crypto.createHmac("sha256", SESSION_KEY).update(body).digest("base64url")
  );
  // timingSafeEqual 长度不等时会抛，先挡掉
  if (sig.length !== want.length || !crypto.timingSafeEqual(sig, want)) return null;
  // 过期时间是签进票据里的，改浏览器那份 Cookie 的 Max-Age 没有意义
  const exp = Number(body.slice(0, body.indexOf(".")));
  if (!Number.isFinite(exp) || exp * 1000 <= Date.now()) return null;
  // gen：这张票的「代次」，写进页面脚本用来判断要不要清空市集页面的存储（buildClientScript）。
  // 取哈希而不是票据本身：票据是 HttpOnly 的，原样写进页面就等于交给了页面脚本。
  return { exp, gen: crypto.createHash("sha256").update(raw).digest("hex").slice(0, 16) };
}

function denySession(res) {
  const mins = Math.max(1, Math.round(SESSION_TTL_SEC / 60));
  res.writeHead(403, {
    "content-type": "text/html; charset=utf-8",
    "cache-control": "no-store",
    "x-robots-tag": "noindex, nofollow",
  });
  res.end(
    '<meta charset="utf-8"><h3>注入会话不存在或已过期</h3>' +
      `<p>会话最长 ${mins} 分钟，且不会自动续期。` +
      "请回到系统的「店铺账号」页重新点击「直接访问」。</p>"
  );
}

// 自有 Cookie 不能跟着发给上游：__mp_sess 是本代理的授权票据，交给煤炉/雅虎毫无必要；
// __mp_site 也只是本进程用来选上游的路由标记。
function stripOwnCookies(raw) {
  return String(raw || "")
    .split(";")
    .filter((p) => {
      const eq = p.indexOf("=");
      const n = (eq === -1 ? p : p.slice(0, eq)).trim();
      return n !== SESSION_COOKIE && n !== SITE_COOKIE && n !== CAPTURE_COOKIE;
    })
    .join(";")
    .trim();
}

// ---------------- Cookie 注入暂存（一次性 token） ----------------
const injectionStore = new Map(); // token -> { cookies: [{name,value,httpOnly}], site, expires: ms }

function pruneInjections() {
  const now = Date.now();
  for (const [k, v] of injectionStore) {
    if (!v || v.expires <= now) injectionStore.delete(k);
  }
}

// ---------------- 登录抓取（代理登录） ----------------
// 「添加账号 / 重新登录」不再在服务器上开浏览器：用户在自己的浏览器里经本代理打开市集登录页，
// 本代理把上游下发的每一条 Set-Cookie 连同**原始** Domain / Path / 过期时间记下来
// （发给浏览器的那份被改写成落在代理路径上，原始属性只有这里看得到），后端轮询 /__capture
// 取走，写进服务器的 profile。雅虎 App 授权回跳到 yj-paypay-fleamarket: 的那一跳也在这里截下。
// 页面脚本用 document.cookie 自己写的 Cookie 不经过 Set-Cookie，不在记录之内——登录态都是
// 服务端下发的，那些只是语言 / 分析类的东西。
const captureStore = new Map(); // id -> { site, cookies: Map, authed, redirect, started, expires }
const APP_REDIRECT_SCHEMES = ["yj-paypay-fleamarket:"];

function pruneCaptures() {
  const now = Date.now();
  for (const [k, v] of captureStore) {
    if (!v || v.expires <= now) captureStore.delete(k);
  }
}

function captureOf(req) {
  const id = parseCookies(req)[CAPTURE_COOKIE];
  if (!id) return null;
  const cap = captureStore.get(id);
  return cap && cap.expires > Date.now() ? cap : null;
}

function parseSetCookie(line, upstreamHost) {
  const parts = String(line).split(";");
  const first = parts.shift() || "";
  const eq = first.indexOf("=");
  if (eq <= 0) return null;
  const c = {
    name: first.slice(0, eq).trim(),
    value: first.slice(eq + 1).trim(),
    domain: upstreamHost,
    path: "/",
    secure: false,
    httpOnly: false,
    sameSite: "Lax",
    expires: -1,
  };
  let maxAge = null;
  for (const raw of parts) {
    const i = raw.indexOf("=");
    const k = (i === -1 ? raw : raw.slice(0, i)).trim().toLowerCase();
    const v = i === -1 ? "" : raw.slice(i + 1).trim();
    if (k === "domain" && v) c.domain = v.startsWith(".") ? v : "." + v;
    else if (k === "path" && v.startsWith("/")) c.path = v;
    else if (k === "secure") c.secure = true;
    else if (k === "httponly") c.httpOnly = true;
    else if (k === "samesite") {
      const l = v.toLowerCase();
      c.sameSite = l === "strict" ? "Strict" : l === "none" ? "None" : "Lax";
    } else if (k === "max-age" && /^-?\d+$/.test(v)) maxAge = Number(v);
    else if (k === "expires") {
      const t = Date.parse(v);
      if (Number.isFinite(t)) c.expires = Math.floor(t / 1000);
    }
  }
  // Max-Age 优先于 Expires（RFC 6265）
  if (maxAge !== null) c.expires = maxAge <= 0 ? 0 : Math.floor(Date.now() / 1000) + maxAge;
  return c;
}

function recordCapture(cap, resp, upstreamHost, upstreamPath) {
  const lines = typeof resp.headers.getSetCookie === "function" ? resp.headers.getSetCookie() : [];
  const now = Math.floor(Date.now() / 1000);
  for (const line of lines) {
    const c = parseSetCookie(line, upstreamHost);
    if (!c || c.name === SESSION_COOKIE || c.name === SITE_COOKIE || c.name === CAPTURE_COOKIE) continue;
    const key = `${c.name}|${c.domain}|${c.path}`;
    // 上游删 Cookie 的方式就是写一条已过期的：照样删掉，免得把退出前的旧值写进 profile
    if (c.expires !== -1 && c.expires <= now) cap.cookies.delete(key);
    else cap.cookies.set(key, c);
  }
  const probe = SITES[cap.site] && SITES[cap.site].authProbe;
  if (probe && resp.status >= 200 && resp.status < 300 && probe.test(upstreamHost + upstreamPath)) {
    cap.authed = true;
  }
}

// 后端轮询抓取结果（只认环回 + 内部密钥）。drop=1 取完即删。
function handleCapture(req, res, reqUrl) {
  if (!isLoopbackAddr(remoteAddr(req)) || !internalSecretOk(req)) {
    res.writeHead(403, { "content-type": "text/plain" });
    return res.end("forbidden");
  }
  pruneCaptures();
  const id = reqUrl.searchParams.get("id") || "";
  const cap = captureStore.get(id);
  if (reqUrl.searchParams.get("drop") === "1") captureStore.delete(id);
  res.writeHead(200, { "content-type": "application/json", "cache-control": "no-store" });
  if (!cap) return res.end(JSON.stringify({ alive: false }));
  res.end(
    JSON.stringify({
      alive: true,
      site: cap.site,
      started: cap.started,
      authed: cap.authed,
      redirect: cap.redirect,
      cookies: [...cap.cookies.values()],
    })
  );
}

function appRedirectDone(res, cap, location) {
  cap.redirect = location;
  res.writeHead(200, {
    "content-type": "text/html; charset=utf-8",
    "cache-control": "no-store",
    "x-robots-tag": "noindex, nofollow",
  });
  res.end('<meta charset="utf-8"><h3>登录完成</h3><p>可以关闭此页，回到系统页面。</p>');
}

const handler = async (req, res) => {
  try {
    const PROXY_HOST = req.headers.host || `localhost:${PORT}`;
    const reqUrl = new URL(req.url, `http://${PROXY_HOST}`);
    const path = reqUrl.pathname;

    // 1) CORS 预检
    if (req.method === "OPTIONS") {
      res.writeHead(204, corsHeaders(req));
      return res.end();
    }

    // 2) 身份探针：让 runner 确认「127.0.0.1 上应答的确实是我刚拉起的那个进程」。
    //    旧版本没有这个路由，会把 /__ping 当普通路径转发给上游，于是返回的不是这段 JSON——
    //    这正是 runner 用来识别残留进程的依据。
    if (path === "/__ping") {
      if (!isLoopbackAddr(remoteAddr(req)) ||
          !internalSecretOk(req)) {
        res.writeHead(403, { "content-type": "text/plain" });
        return res.end("forbidden");
      }
      res.writeHead(200, { "content-type": "application/json" });
      return res.end(JSON.stringify({ ok: true, proxy: "mercari-proxy", pid: process.pid }));
    }

    // 3) 内部注入端点（后端 → 本进程，不经 BASE 前缀；浏览器经 Vite 只能到 BASE 下，触达不到）
    if (path === "/__inject") return handleInject(req, res);
    if (path === "/__capture") return handleCapture(req, res, reqUrl);

    const mt = splitMount(path);
    const { mount, rel } = mt;

    // 4) Cookie 注入引导页：写 Cookie 后跳转进代理站
    if (mt.underBase && rel === "/__boot") return handleBoot(req, res, reqUrl, PROXY_HOST, mt);

    // 5) 漏掉槽位前缀的请求按 Referer 送回所属槽位，见 slotFromReferer
    if (!mt.slot) {
      const s = slotFromReferer(req, PROXY_HOST);
      if (s) {
        res.writeHead(307, {
          location: `${s}${rel}${reqUrl.search}`,
          "cache-control": "no-store",
        });
        return res.end();
      }
    }

    // 6) 授权闸门：除上面几个自有端点外，一切都要一张有效的注入会话票据。
    //    不按来源地址设限，这是唯一挡住「开放反向代理」的东西。
    const sess = verifySession(req);
    if (!sess) return denySession(res);

    // 7) 解析上游目标；上游站点由（本槽位的）__mp_site Cookie 决定
    const site = siteOf(req);
    const target = resolveTarget(rel, site);
    if (!target) {
      res.writeHead(403, { "content-type": "text/plain; charset=utf-8" });
      return res.end("forbidden upstream host");
    }
    const { upstreamHost, upstreamPath } = target;
    const upstreamUrl = `https://${upstreamHost}${upstreamPath}${reqUrl.search}`;

    // 7) 组装转发请求头（DPoP / Authorization / Cookie 透传，自有 Cookie 除外）
    const fwd = {};
    for (const [k, v] of Object.entries(req.headers)) {
      const lk = k.toLowerCase();
      if (DROP_REQ_HEADERS.has(lk)) continue;
      if (lk.startsWith("cf-") || lk.startsWith("x-forwarded-") || lk === "x-real-ip") continue;
      if (lk === "cookie") {
        const c = stripOwnCookies(v);
        if (c) fwd[k] = c;
        continue;
      }
      // 经门户打开时，Next.js 把地址栏里带门户前缀的路径原样放进这两个头，上游认不得，
      // 回一份对不上的 RSC 负载（点进去一片空白、刷新又好了）。Next-Url 还原成上游路径；
      // 路由状态树是编码过的 JSON，混进了门户路径就整条丢掉，上游按首次进入处理。
      // 账号槽位同理：地址栏带着 /__acct/<槽位>。
      if (lk === "next-url") {
        fwd[k] = stripMountPath(v, mount);
        continue;
      }
      if (lk === "next-router-state-tree" &&
          (String(v).includes(PORTAL_MARK) || String(v).includes(ACCT_SEG))) continue;
      fwd[k] = v;
    }
    // Origin / Referer 还原成「发起请求的那个页面」在上游的真实地址。页面可能在 /__p/<主机>/ 底下
    // （雅虎登录页在 login.yahoo.co.jp），一律写成站点默认主机的话，登录接口的来源校验对不上，
    // 提交手机号就回「予期せぬエラー」。
    const pageUrl = upstreamPageUrl(fwd["referer"], PROXY_HOST, mount, site);
    if (fwd["origin"]) fwd["origin"] = pageUrl ? new URL(pageUrl).origin : `https://${site.host}`;
    if (fwd["referer"]) fwd["referer"] = pageUrl || `https://${site.host}/`;

    // 8) body
    const hasBody = !["GET", "HEAD"].includes(req.method);
    const body = hasBody ? await readBody(req) : undefined;

    const resp = await fetch(upstreamUrl, {
      method: req.method,
      headers: fwd,
      body,
      redirect: "manual",
    });

    // 9) 登录抓取：记 Set-Cookie；App 授权回跳到自定义 scheme 时截下并就地收尾
    const cap = captureOf(req);
    if (cap) {
      recordCapture(cap, resp, upstreamHost, upstreamPath);
      const loc = resp.headers.get("location") || "";
      if (APP_REDIRECT_SCHEMES.some((p) => loc.startsWith(p))) return appRedirectDone(res, cap, loc);
    }

    // 处理响应头
    const outHeaders = {};
    for (const [k, v] of resp.headers) {
      if (k.toLowerCase() === "set-cookie") continue;
      if (DROP_RESP_HEADERS.has(k.toLowerCase())) continue;
      outHeaders[k] = v;
    }
    stripSecurityHeaders(outHeaders);
    applyCors(outHeaders, req);
    // 这个域名对外可达，但它是一条通往账号登录态的隧道，不该被任何搜索引擎收录。
    outHeaders["x-robots-tag"] = "noindex, nofollow";
    const cookies = rewriteSetCookie(resp, reqScheme(req), mount);
    if (cookies.length) outHeaders["set-cookie"] = cookies;
    rewriteLocation(outHeaders, upstreamHost, PROXY_HOST, site, mount);

    const ctype = (resp.headers.get("content-type") || "").toLowerCase();

    // 10) HTML：注入运行时劫持脚本 + 改写绝对 URL 属性
    if (ctype.includes("text/html")) {
      let html = await resp.text();
      // 页面在 /__p/<主机>/ 下时，它的根相对地址属于那台主机，补前缀要连这一段一起补
      const local = mount + (/^\/__p\//.test(rel) ? `/__p/${upstreamHost}` : "");
      html = injectAndRewriteHtml(html, PROXY_HOST, site, sess.gen, { ...mt, local });
      res.writeHead(resp.status, outHeaders);
      return res.end(html);
    }

    // 11) JS：仅当配置了补丁时才改（默认不动，保住 DPoP htu）
    const isJs = ctype.includes("javascript") || new URL(upstreamUrl).pathname.endsWith(".js");
    if (JS_PATCHES.length && isJs) {
      let text = await resp.text();
      for (const p of JS_PATCHES) text = text.split(p.from).join(p.to);
      res.writeHead(resp.status, outHeaders);
      return res.end(text);
    }

    // 12) 其它原样透传（流式）
    res.writeHead(resp.status, outHeaders);
    if (resp.body) Readable.fromWeb(resp.body).pipe(res);
    else res.end();
  } catch (e) {
    res.writeHead(502, { "content-type": "text/plain; charset=utf-8" });
    res.end("proxy error: " + (e && e.message ? e.message : String(e)));
  }
};

// ---------------- 内部注入 / 引导 ----------------
async function handleInject(req, res) {
  // 端口现在对局域网可达，但这个端点只由后端从 127.0.0.1 调用，没有任何理由跟着暴露出去。
  if (!isLoopbackAddr(remoteAddr(req))) {
    res.writeHead(403, { "content-type": "text/plain" });
    return res.end("forbidden: loopback only");
  }
  if (req.method !== "POST") {
    res.writeHead(405, { "content-type": "text/plain" });
    return res.end("method not allowed");
  }
  if (!internalSecretOk(req)) {
    res.writeHead(403, { "content-type": "text/plain" });
    return res.end("forbidden");
  }
  let raw;
  try {
    raw = await readBody(req);
  } catch {
    raw = undefined;
  }
  let payload;
  try {
    payload = JSON.parse((raw && raw.toString("utf-8")) || "{}");
  } catch {
    res.writeHead(400, { "content-type": "text/plain" });
    return res.end("bad json");
  }
  const token = String(payload.token || "");
  const cookies = Array.isArray(payload.cookies) ? payload.cookies : [];
  const ttlSec = Number(payload.ttl_sec) > 0 ? Number(payload.ttl_sec) : 120;
  const site = String(payload.site || "");
  // 代理登录：不带 Cookie（浏览器从未登录开始），而是带一个抓取 id 与起始页
  const capture = typeof payload.capture === "string" ? payload.capture : "";
  const start = typeof payload.start === "string" ? payload.start : "";
  const slot = typeof payload.slot === "string" ? payload.slot : "";
  if (slot && !SLOT_RE.test(slot)) {
    res.writeHead(400, { "content-type": "text/plain" });
    return res.end("bad slot");
  }
  if (!token || (!cookies.length && !capture)) {
    res.writeHead(400, { "content-type": "text/plain" });
    return res.end("missing token or cookies");
  }
  if (capture && !/^[A-Za-z0-9_-]{16,64}$/.test(capture)) {
    res.writeHead(400, { "content-type": "text/plain" });
    return res.end("bad capture id");
  }
  // 站点未知就直接拒绝，不要退回默认：那会把雅虎账号的 Cookie 注到煤炉上游去，
  // 用户只看到「注入成功但没登录」，而两边都没有任何报错。
  if (site && !SITES[site]) {
    res.writeHead(400, { "content-type": "text/plain" });
    return res.end(`unknown site: ${site}`);
  }
  pruneInjections();
  const siteKey = site || DEFAULT_SITE;
  // 起始页只能是该站点自己的 https 地址：它会被拼进 /__boot 的 Location
  let startUrl = "";
  if (start) {
    try {
      const u = new URL(start);
      if (u.protocol === "https:" && SITES[siteKey].re.test(u.hostname)) startUrl = u.toString();
    } catch {}
    if (!startUrl) {
      res.writeHead(400, { "content-type": "text/plain" });
      return res.end("bad start url");
    }
  }
  injectionStore.set(token, {
    cookies,
    site: siteKey,
    capture,
    start: startUrl,
    slot,
    expires: Date.now() + ttlSec * 1000,
  });
  res.writeHead(200, { "content-type": "application/json" });
  res.end(JSON.stringify({ ok: true, count: cookies.length }));
}

// 导出的 Cookie 是 JS 字符串，而页面脚本用 document.cookie 种的那些可以直接带日文
// （雅虎就有）。只收可打印 ASCII，其余整条跳过，不连累其余的：
//   - 原样拼进 Set-Cookie，Node 会抛 ERR_INVALID_CHAR，整个 /__boot 变成 502——经
//     Cloudflare 时还被换成它自己的错误页，看不到原因；
//   - 按 UTF-8 字节写出也不行：经门户时它的 httpx 会把这条存进客户端 Cookie 罐子，
//     给 302 预备下一跳请求时按 ASCII 编码 Cookie 头，当场抛异常，门户回 500。
// 登录用的那几枚（雅虎 Y/T/A/SSL…、煤炉 op_sess…）都是服务端种的 ASCII，跳过的只是
// 搜索记录这类页面脚本自己记的东西。
function asciiOrNull(s) {
  const v = String(s);
  return /^[\x20-\x7e]*$/.test(v) ? v : null;
}

// 一次 /__boot 响应里 Set-Cookie 的字节上限，超出的分批经后续 302 写完。
// 经门户时，它前面那层反代（nginx 默认 proxy_buffer_size 4KB）装不下一个带几十条
// Set-Cookie 的响应头，直接回 502（经 Cloudflare 还被换成它自己的错误页）。全新浏览器
// 不会触发；用过几次的浏览器在卡片路径下积了一堆旧 Cookie，每条都要一行清除，再加上
// 雅虎单枚就上 KB 的登录 Cookie 与门户给每行改写的 Path，就超了。
const BOOT_CHUNK_BYTES = 2200;
// 每行另计的开销：门户把 Path 改写成卡片路径（/api/proxy/<卡片>/…），外加首部名与换行。
const BOOT_LINE_OVERHEAD = 64;
const bootContinuations = new Map(); // id -> { chunks: [[setCookie...]...], expires: ms }

function pruneBootContinuations() {
  const now = Date.now();
  for (const [k, v] of bootContinuations) {
    if (!v || v.expires <= now) bootContinuations.delete(k);
  }
}

function chunkSetCookies(list) {
  const chunks = [];
  let cur = [];
  let size = 0;
  for (const s of list) {
    const cost = s.length + BOOT_LINE_OVERHEAD;
    if (cur.length && size + cost > BOOT_CHUNK_BYTES) {
      chunks.push(cur);
      cur = [];
      size = 0;
    }
    cur.push(s);
    size += cost;
  }
  if (cur.length) chunks.push(cur);
  return chunks;
}

// 发出一批 Set-Cookie；还有剩下的就把剩余批次暂存在一个一次性续传 id 下，跳回 /__boot 续写。
function sendBootChunk(res, chunks, finalLocation, mount) {
  const first = chunks.shift() || [];
  let location = finalLocation || `${mount}/`;
  if (chunks.length) {
    pruneBootContinuations();
    const id = crypto.randomBytes(18).toString("base64url");
    bootContinuations.set(id, { chunks, finalLocation, mount, expires: Date.now() + 60 * 1000 });
    location = `${mount}/__boot?cont=${id}`;
  }
  res.writeHead(302, {
    "set-cookie": first,
    location,
    "cache-control": "no-store",
    // token 走 query string（用户浏览器要直接导航过来，没法用 POST 交接）。它是一次性的
    // ——injectionStore.delete 已经把它作废了——但在被使用前的 TTL 窗口内，这个 URL
    // 会留在浏览器历史里。no-referrer 保证它至少不会随后续请求的 Referer 头外泄出去。
    "referrer-policy": "no-referrer",
    "x-robots-tag": "noindex, nofollow",
    "content-type": "text/plain; charset=utf-8",
  });
  res.end("cookie injected, redirecting...");
}

function handleBoot(req, res, reqUrl, proxyHost, mt) {
  const cont = reqUrl.searchParams.get("cont") || "";
  if (cont) {
    pruneBootContinuations();
    const pending = bootContinuations.get(cont);
    bootContinuations.delete(cont); // 一次性
    if (!pending) {
      res.writeHead(400, { "content-type": "text/html; charset=utf-8" });
      return res.end("<h3>注入链接已失效或已被使用，请在系统里重新点击「直接访问」。</h3>");
    }
    return sendBootChunk(res, pending.chunks, pending.finalLocation, pending.mount);
  }
  pruneInjections();
  const token = reqUrl.searchParams.get("token") || "";
  const entry = token ? injectionStore.get(token) : null;
  if (!entry) {
    res.writeHead(400, { "content-type": "text/html; charset=utf-8" });
    return res.end("<h3>注入链接已失效或已被使用，请在系统里重新点击「直接访问」。</h3>");
  }
  // 引导必须发生在该账号自己的槽位路径下：只有这样请求才带着该槽位的旧 Cookie（好清掉），
  // 写下的 Cookie 也落在这条路径上。地址不对就先跳过去，token 留着不作废。
  if ((entry.slot || "") !== mt.slot) {
    const to = entry.slot ? `${BASE}/${ACCT_SEG}/${entry.slot}` : BASE;
    res.writeHead(302, {
      location: `${to}/__boot?token=${encodeURIComponent(token)}`,
      "cache-control": "no-store",
      "referrer-policy": "no-referrer",
    });
    return res.end();
  }
  injectionStore.delete(token); // 一次性
  const { mount } = mt;
  const cookiePath = mount || "/";
  const rootPath = BASE || "/";
  const siteKey = SITES[entry.site] ? entry.site : DEFAULT_SITE;
  // https 下必须带 Secure：__Secure- / __Host- 前缀的 Cookie 缺了它会被浏览器整条丢弃，
  // 于是「注入了 N 条」但关键那条根本没落地。http 回退时不能加，否则一条都写不进去。
  const secure = reqScheme(req) === "https" ? "; Secure" : "";
  // 导出的 profile Cookie 里理论上不会有同名的，真有的话会在下面把刚写的票据/路由位
  // 覆盖掉（签名伪造不了，所以后果是会话当场失效），不如在这里就摘干净。
  const injected = entry.cookies.filter(
    (c) => c.name !== SESSION_COOKIE && c.name !== SITE_COOKIE
  );
  const fresh = new Set(injected.map((c) => c.name));

  const present = Object.keys(parseCookies(req)).map(asciiOrNull).filter(Boolean);
  // 槽位引导时，根路径上的同名 Cookie（旧版根挂载留下的）也一并清掉：它们对所有槽位都可见，
  // 留着会和本槽位的混在一起发给上游。
  // 这些清除必须排在同名 Cookie 的写入**之前**：经门户时它把每条 Set-Cookie 的 Path 都改成
  // 卡片路径，根路径与槽位路径落成同一条，排在后面的清除会把刚写的 __mp_site 删掉，
  // 站点于是退回默认的煤炉——雅虎账号「直接访问」打开的就成了煤炉。
  const rootClears = mt.slot ? present.map((name) => `${name}=; Path=${rootPath}; Max-Age=0`) : [];
  const ownNames = new Set([SITE_COOKIE, SESSION_COOKIE, CAPTURE_COOKIE]);

  // 票据与路由位放第一批：后面哪一跳断了，至少会话本身是立住的。
  const setCookies = rootClears.filter((s) => ownNames.has(s.slice(0, s.indexOf("="))));
  setCookies.push(`${SITE_COOKIE}=${siteKey}; Path=${cookiePath}; SameSite=Lax${secure}`);
  // 注入会话票据。Max-Age 只是让浏览器到点自己扔掉，真正说了算的是签进票据里的 exp。
  const sessExp = Math.floor(Date.now() / 1000) + SESSION_TTL_SEC;
  setCookies.push(
    `${SESSION_COOKIE}=${signSession(sessExp, siteKey)}; Path=${cookiePath}` +
      `; Max-Age=${SESSION_TTL_SEC}; HttpOnly; SameSite=Lax${secure}`
  );
  // 先清掉浏览器里残留的旧 Cookie。它们属于上一次注入的账号（甚至上一个市集），
  // 留着只会拼出一个半新半旧的会话——换账号注入后仍显示旧账号就是这么来的，
  // 也避免把煤炉的登录态随请求发到雅虎上游去。
  // 代理登录：下发抓取 id，并开一份抓取记录。普通 Cookie 访问时，上一次残留的抓取 id
  // 由下面的清理循环一并删掉（它不在豁免名单里），之后的请求就不会再被记录。
  if (entry.capture) {
    pruneCaptures();
    captureStore.set(entry.capture, {
      site: siteKey,
      cookies: new Map(),
      authed: false,
      redirect: null,
      started: Date.now(),
      expires: Date.now() + SESSION_TTL_SEC * 1000,
    });
    setCookies.push(
      `${CAPTURE_COOKIE}=${entry.capture}; Path=${cookiePath}` +
        `; Max-Age=${SESSION_TTL_SEC}; HttpOnly; SameSite=Lax${secure}`
    );
  }
  // 其余根路径清除：注入的 Cookie 在最后才写，排在这里同样不会顶掉它们
  setCookies.push(...rootClears.filter((s) => !ownNames.has(s.slice(0, s.indexOf("=")))));
  for (const name of present) {
    if (fresh.has(name) || name === SITE_COOKIE || name === SESSION_COOKIE) continue;
    if (entry.capture && name === CAPTURE_COOKIE) continue;
    setCookies.push(`${name}=; Path=${cookiePath}; Max-Age=0`);
  }
  for (const c of injected) {
    const name = asciiOrNull(c.name);
    const value = asciiOrNull(c.value);
    if (name === null || value === null) continue;
    let s = `${name}=${value}; Path=${cookiePath}; SameSite=Lax${secure}`;
    if (c.httpOnly) s += "; HttpOnly";
    setCookies.push(s);
  }
  const finalLocation = entry.start ? toProxyUrl(entry.start, proxyHost, SITES[siteKey], mount) : "";
  sendBootChunk(res, chunkSetCookies(setCookies), finalLocation, mount);
}

// http 还是 https：设了 TLS_CERT/TLS_KEY 就走 https
const TLS_CERT = process.env.TLS_CERT;
const TLS_KEY = process.env.TLS_KEY;
const SCHEME = TLS_CERT && TLS_KEY ? "https" : "http";
let server;
if (SCHEME === "https") {
  const https = require("https");
  const fs = require("fs");
  server = https.createServer(
    { cert: fs.readFileSync(TLS_CERT), key: fs.readFileSync(TLS_KEY) },
    handler
  );
} else {
  server = http.createServer(handler);
}

// ---------------- WebSocket 代理：<BASE>/__pws__/<host>/<path> ----------------
server.on("upgrade", (req, clientSock, head) => {
  // WebSocket 同样要票：漏掉这里就等于给未授权访客留了一条绕开 HTTP 闸门的通道。
  if (!verifySession(req)) return clientSock.destroy();
  const q = req.url.indexOf("?");
  const wsPath = splitMount(q === -1 ? req.url : req.url.slice(0, q)).rel + (q === -1 ? "" : req.url.slice(q));
  const m = wsPath.match(/^\/__pws__\/([^/]+)(\/.*)?$/);
  if (!m) return clientSock.destroy();
  const host = m[1];
  if (!isAllowedUpstreamHost(host, siteOf(req))) return clientSock.destroy();
  const path = m[2] || "/";
  const upstream = tls.connect(443, host, { servername: host }, () => {
    const lines = [`GET ${path} HTTP/1.1`, `Host: ${host}`];
    for (const [k, v] of Object.entries(req.headers)) {
      const lk = k.toLowerCase();
      if (lk === "host") continue;
      if (lk === "origin") { lines.push(`Origin: https://${siteOf(req).host}`); continue; }
      lines.push(`${k}: ${v}`);
    }
    upstream.write(lines.join("\r\n") + "\r\n\r\n");
    if (head && head.length) upstream.write(head);
    clientSock.pipe(upstream);
    upstream.pipe(clientSock);
  });
  upstream.on("error", () => clientSock.destroy());
  clientSock.on("error", () => upstream.destroy());
});

// ---------------- 路由 ----------------
// /__p/<host>/<path...> => https://<host>/<path...>；其它走当前站点上游（rel 已剥离 BASE）
// /__p/ 与 /__pws__/ 的目标主机只能是当前站点的域名（与 toProxyUrl 的改写口径同一个 site.re）。
// 不校验的话它就是一个带着注入登录 Cookie 的开放代理：/__p/evil.com/ 会把 Cookie 原样送出去。
// 端口一律不收：上游固定 443，带端口只会被用来探内网。
function isAllowedUpstreamHost(host, site) {
  return typeof host === "string" && /^[a-z0-9.-]+$/i.test(host) && site.re.test(host);
}

function resolveTarget(rel, site) {
  const m = rel.match(/^\/__p\/([^/]+)(\/.*)?$/);
  if (m) {
    if (!isAllowedUpstreamHost(m[1], site)) return null;
    return { upstreamHost: m[1], upstreamPath: m[2] || "/" };
  }
  return { upstreamHost: site.host, upstreamPath: rel };
}

// Next 的 /_next/static/ 是公开、不可变、不认登录态的构建产物，原样留给浏览器直连 CDN。
// 改写它会让页面卡死在未水合（一片空白、不报错）：Turbopack 运行时用「加载时的 URL」与
// 「chunk 执行时 <script> 的 src 属性」作同一个键，Next 按原始绝对地址请求 chunk，
// 而执行时属性已是 /__p/...，两边永远对不上。直连 CDN 需要摘掉 crossorigin（CDN 的 CORS
// 不放行本代理的源），见 injectAndRewriteHtml 与注入脚本。
const STATIC_ASSET_RE = /^\/_next\/static\//;

function toProxyUrl(absUrl, proxyHost, site, mount) {
  try {
    const u = new URL(absUrl);
    if (u.hostname === proxyHost) return absUrl;
    if (!site.re.test(u.hostname)) return absUrl;
    if (STATIC_ASSET_RE.test(u.pathname)) return absUrl;
    // 根相对 <BASE>/__p/...：直连时落在本代理的源上（没有 mixed-content）；经门户打开时
    // 门户会把 HTML 属性与 Location 里的根相对地址折到当前上游（本代理）底下。
    // 写成 //host 的话要靠门户认出这个主机名，localhost 这种不带点的名字它不认。
    return `${mount}/__p/${u.hostname}${u.pathname}${u.search}`;
  } catch {
    return absUrl;
  }
}

// 浏览器发来的 Referer（本代理上的地址）→ 该页面在上游的绝对地址；认不出返回 ""。
function upstreamPageUrl(referer, proxyHost, mount, site) {
  let u;
  try { u = new URL(String(referer || "")); } catch { return ""; }
  if (u.host !== proxyHost) return "";
  const p = stripMountPath(u.pathname, mount);
  const m = p.match(/^\/__p\/([^/]+)(\/.*)?$/);
  if (m) {
    if (!isAllowedUpstreamHost(m[1], site)) return "";
    return `https://${m[1]}${m[2] || "/"}${u.search}`;
  }
  return `https://${site.host}${p}${u.search}`;
}

// ---------------- 头处理 ----------------
function stripSecurityHeaders(h) {
  for (const k of Object.keys(h)) {
    const lk = k.toLowerCase();
    if ([
      "content-security-policy", "content-security-policy-report-only", "x-frame-options",
      "cross-origin-opener-policy", "cross-origin-embedder-policy", "cross-origin-resource-policy",
      "report-to", "nel",
    ].includes(lk)) delete h[k];
  }
}

// 只回显**本代理自己的源**，其余一律不发 CORS 头。页面里指向上游域名的请求都已被改写成
// 同源，跨源放行没有任何用处；而反射任意 Origin 再配上 allow-credentials，等于把一个带着
// 煤炉/雅虎登录态的源开放给全网读取（SameSite=Lax 只挡住一部分，不是可以依赖的边界）。
function corsOrigin(req) {
  const o = req.headers["origin"];
  return o && o === `${reqScheme(req)}://${req.headers.host || ""}` ? o : "";
}
function corsHeaders(req) {
  const o = corsOrigin(req);
  if (!o) return {};
  return {
    "access-control-allow-origin": o,
    "access-control-allow-credentials": "true",
    "access-control-allow-methods": "GET,POST,PUT,DELETE,PATCH,OPTIONS",
    "access-control-allow-headers": req.headers["access-control-request-headers"] || "*",
    "access-control-max-age": "86400",
  };
}
function applyCors(h, req) {
  const o = corsOrigin(req);
  if (!o) return;
  h["access-control-allow-origin"] = o;
  h["access-control-allow-credentials"] = "true";
  h["access-control-expose-headers"] = "*";
}

// 去掉 Domain，下放 SameSite；BASE 非空时把 Path 收敛到 BASE，避免 Cookie 外溢到 SPA。
function rewriteSetCookie(resp, scheme, mount) {
  const cookies = typeof resp.headers.getSetCookie === "function" ? resp.headers.getSetCookie() : [];
  return cookies
    // 上游无权改写本代理自己的状态位：__mp_sess 是授权票据，__mp_site 决定后续根相对
    // 请求发往哪个市集。签名伪造不了，但放任覆盖会让会话平白失效、或把请求指向另一个上游。
    .filter((c) => {
      const eq = c.indexOf("=");
      const n = (eq === -1 ? c : c.slice(0, eq)).trim();
      return n !== SESSION_COOKIE && n !== SITE_COOKIE && n !== CAPTURE_COOKIE;
    })
    .map((c) => {
    let out = c.replace(/;\s*Domain=[^;]+/i, "");
    // 只有**浏览器那一跳**退回 http 时才需要摘掉 Secure；https 下摘了反而会让浏览器整条
    // 丢弃 __Secure- / __Host- 前缀的 Cookie（前缀语义强制要求 Secure），登录态随即失效。
    if (scheme !== "https") out = out.replace(/;\s*Secure/i, "");
    out = out.replace(/;\s*SameSite=None/i, "; SameSite=Lax");
    if (mount) {
      if (/;\s*Path=[^;]*/i.test(out)) out = out.replace(/;\s*Path=[^;]*/i, `; Path=${mount}`);
      else out += `; Path=${mount}`;
    }
    return out;
  });
}

function rewriteLocation(h, upstreamHost, proxyHost, site, mount) {
  const key = Object.keys(h).find((k) => k.toLowerCase() === "location");
  if (!key) return;
  const loc = h[key];
  let abs = loc;
  if (loc.startsWith("//")) abs = "https:" + loc;
  else if (loc.startsWith("/")) abs = `https://${upstreamHost}${loc}`;
  h[key] = toProxyUrl(abs, proxyHost, site, mount);
}

// ---------------- HTML 注入 + 属性改写 ----------------
function injectAndRewriteHtml(html, proxyHost, site, gen, mt) {
  const { mount } = mt;
  const local = mt.local || mount;
  // 根相对地址补上挂载点（槽位 / 子路径），否则点出去就离开了本账号的 Cookie 路径
  const underMount = (v) => v === mount || v.startsWith(mount + "/");
  // 直连 CDN 的静态资源（见 STATIC_ASSET_RE）摘掉 crossorigin：带着它浏览器要做 CORS 校验，
  // 而 CDN 只放行市集自己的源，本代理的源会被整条拦下（CSS / JS 全挂）。
  html = html.replace(/<(?:script|link)\b[^>]*>/gi, (tag) =>
    /\/_next\/static\//.test(tag) ? tag.replace(/\s+crossorigin(?:\s*=\s*("|')[^"']*\1)?/gi, "") : tag
  );
  html = html.replace(/\b(src|href|action)\s*=\s*("|')(.*?)\2/gi, (full, attr, q, val) => {
    let nv = val;
    if (/^https?:\/\//i.test(val)) nv = toProxyUrl(val, proxyHost, site, mount);
    else if (val.startsWith("//")) nv = toProxyUrl("https:" + val, proxyHost, site, mount);
    else if (local && val.startsWith("/") && !underMount(val)) nv = local + val;
    return `${attr}=${q}${nv}${q}`;
  });
  html = html.replace(/\bsrcset\s*=\s*("|')(.*?)\1/gi, (full, q, val) => {
    const nv = val.split(",").map((part) => {
      const seg = part.trim();
      const sp = seg.indexOf(" ");
      const url = sp === -1 ? seg : seg.slice(0, sp);
      const desc = sp === -1 ? "" : seg.slice(sp);
      let nu = url;
      if (/^https?:\/\//i.test(url)) nu = toProxyUrl(url, proxyHost, site, mount);
      else if (url.startsWith("//")) nu = toProxyUrl("https:" + url, proxyHost, site, mount);
      else if (local && url.startsWith("/") && !underMount(url)) nu = local + url;
      return nu + desc;
    }).join(", ");
    return `srcset=${q}${nv}${q}`;
  });
  const tag = `<script>${buildClientScript(proxyHost, site, gen, mt)}</script>`;
  const m = html.match(/<head[^>]*>/i);
  if (m) {
    const idx = m.index + m[0].length;
    return html.slice(0, idx) + tag + html.slice(idx);
  }
  return tag + html;
}

// ---------------- 注入页面的运行时劫持脚本 ----------------
function buildClientScript(proxyHost, site, gen, mt) {
  return `
(function(){
  var BASE=${JSON.stringify(BASE)},MOUNT=${JSON.stringify(mt.mount)},SLOT=${JSON.stringify(mt.slot)};
  // 市集页面的 localStorage / sessionStorage 收进自己的命名空间（NS），票据换了（GEN 变了）
  // 就在页面脚本跑之前清空这一片。煤炉把访问令牌存在 localStorage（authTokenData），
  // 只换 Cookie 的话页面照旧拿上一个账号的令牌调接口——换账号访问仍显示旧账号就是这么来的。
  // 经门户打开时那片存储和本系统共用（门户按「门户用户 + 卡片」分），所以只能清自己这一片，
  // 也顺带让市集页面读不到本系统存的东西。门户的包装在本层之前或之后套上都成立：
  // 本层只管它拿到的那一个 Storage 底下以 NS 开头的键。
  // 账号槽位各用一片（localStorage 按源共享，同时开着的几个账号否则会互相覆盖令牌）。
  // 用 __mpa: 而不是在 __mp: 底下再分：旧根挂载的清空只认 __mp: 开头，不会波及槽位。
  var NS=SLOT?"__mpa:"+SLOT+":":"__mp:",GEN=${JSON.stringify(gen || "")};
  var GEN_KEY=SLOT?"__mpa_gen:"+SLOT:"__mp_gen";
  function nsStorage(base){
    function keys(){var o=[];for(var i=0;i<base.length;i++){var k=base.key(i);if(k!==null&&k.indexOf(NS)===0)o.push(k.slice(NS.length));}return o;}
    function wipe(){keys().forEach(function(k){base.removeItem(NS+k);});}
    // 换票清空时留下「弹窗看过了 / 语言选过了」这类标记（hasSeenLanguageSwitchModal、
    // mercariDaysSeenDialogPromotionName、showedAutoLikePopup…），否则每次 Cookie 访问都像新访客，
    // 活动 / 语言弹窗全部重弹。它们不含登录态，跨账号留着无害；令牌、参与状态照旧清掉。
    var KEEP=/seen|shown|showed|hasChosen/i;
    function wipeForNewTicket(){keys().forEach(function(k){if(!KEEP.test(k))base.removeItem(NS+k);});}
    if(base.getItem(GEN_KEY)!==GEN){wipeForNewTicket();base.setItem(GEN_KEY,GEN);}
    function m(f){return {value:f,writable:true,configurable:true};}
    var api=Object.create(Storage.prototype,{
      getItem:m(function(k){return base.getItem(NS+k);}),
      setItem:m(function(k,v){base.setItem(NS+k,v);}),
      removeItem:m(function(k){base.removeItem(NS+k);}),
      clear:m(wipe),
      key:m(function(i){var ks=keys();return ks[i]===undefined?null:ks[i];})
    });
    return new Proxy(api,{
      get:function(t,k){if(k==="length")return keys().length;if(typeof k==="symbol"||k in t)return t[k];var v=base.getItem(NS+k);return v===null?undefined:v;},
      set:function(t,k,v){if(typeof k==="symbol")t[k]=v;else base.setItem(NS+k,v);return true;},
      has:function(t,k){return typeof k==="symbol"||k in t?k in t:base.getItem(NS+k)!==null;},
      deleteProperty:function(t,k){if(typeof k!=="symbol")base.removeItem(NS+k);return true;},
      ownKeys:function(){return keys();},
      getOwnPropertyDescriptor:function(t,k){if(typeof k==="symbol")return undefined;var v=base.getItem(NS+k);return v===null?undefined:{value:v,writable:true,enumerable:true,configurable:true};},
      defineProperty:function(t,k,d){if(typeof k!=="symbol"&&"value" in d)base.setItem(NS+k,d.value);return true;}
    });
  }
  var viewToBase=new Map(),baseToView=new Map();
  ["localStorage","sessionStorage"].forEach(function(name){
    try{
      var owner=Object.prototype.hasOwnProperty.call(window,name)?window:Window.prototype;
      var d=Object.getOwnPropertyDescriptor(owner,name);
      if(!d||!d.get||!d.configurable) return;
      var base=d.get.call(window);
      if(!base) return;
      var view=nsStorage(base);
      viewToBase.set(view,base);baseToView.set(base,view);
      Object.defineProperty(window,name,{configurable:true,enumerable:d.enumerable,get:function(){return view;}});
    }catch(e){}
  });
  // 包装出来的 view 不是浏览器认的 Storage：new StorageEvent({storageArea: localStorage}) 会直接抛错。
  // 煤炉存登录令牌时正是这么派发的，一抛就跳过了后面的 signIn=true——首次打开右上角停在加载态、
  // 刷新才出来。构造时换回真身，读 storageArea 时再换回 view，页面里的 === localStorage 比较照常成立。
  try{
    var _SE=window.StorageEvent;
    if(_SE&&viewToBase.size){
      var SE=function(type,init){
        if(init&&viewToBase.has(init.storageArea)){var o={};for(var k in init)o[k]=init[k];o.storageArea=viewToBase.get(init.storageArea);init=o;}
        return Reflect.construct(_SE,[type,init],new.target||SE);
      };
      SE.prototype=_SE.prototype;
      Object.setPrototypeOf(SE,_SE);
      Object.defineProperty(_SE.prototype,"constructor",{value:SE,configurable:true,writable:true});
      window.StorageEvent=SE;
      var sa=Object.getOwnPropertyDescriptor(_SE.prototype,"storageArea");
      if(sa&&sa.get&&sa.configurable) Object.defineProperty(_SE.prototype,"storageArea",{configurable:true,enumerable:sa.enumerable,get:function(){var a=sa.get.call(this);return baseToView.get(a)||a;}});
    }
  }catch(e){}
  // 经门户打开时，本代理在浏览器里挂在门户的那段前缀底下；地址要拼在它后面，
  // 拼成本代理自己的主机名的话，浏览器会绕过门户直连一个它根本连不上的地址。
  // 页面加载那一刻取一次：之后的 pushState 由门户自己的钩子维持前缀不变。
  var EXT=(location.pathname.match(new RegExp(${JSON.stringify(PORTAL_PREFIX_RE.source)}))||[""])[0];
  var PFX=EXT+MOUNT,ROOT=location.host+PFX;
  var RE=new RegExp(${JSON.stringify(site.reSrc)},"i");
  function under(p,pre){return p===pre||p.indexOf(pre+"/")===0;}
  // 页面本身在 /__p/<主机>/ 下（雅虎登录页在 login.yahoo.co.jp）时，它的根相对地址
  // （fetch("/api/v2/id_check")）属于那台主机，补前缀要连这一段一起补，否则会被发到站点默认主机。
  var LOCAL=PFX;
  (function(){
    var lp=location.pathname;
    if(!under(lp,PFX)) return;
    var segs=lp.slice(PFX.length).split("/");
    if(segs[1]==="__p"&&segs[2]) LOCAL=PFX+"/__p/"+segs[2];
  })();
  // 本源上的地址补回挂载点：页面（Next 的 pushState / RSC 请求 / location.assign）以为自己在
  // 上游根路径上，拼出来的都是 /item/xxx，不补就离开了本账号的 Cookie 路径。
  // 经门户打开时只动门户前缀底下的（门户自己的 /api/... 不能碰），根相对的由门户先折进来。
  function fixLocal(u,input){
    if(!MOUNT||!/^(https?|wss?):$/.test(u.protocol)) return input;
    var p=u.pathname;
    if(under(p,PFX)) return input;
    if(EXT){ if(!under(p,EXT)) return input; p=p.slice(EXT.length)||"/"; }
    if(BASE&&under(p,BASE)) p=p.slice(BASE.length)||"/";
    return u.protocol+"//"+u.host+LOCAL+p+u.search+u.hash;
  }
  // /_next/static/ 直连 CDN（服务端 STATIC_ASSET_RE 的同一口径），运行时插入的 script/link
  // 也得摘掉 crossorigin，否则 CDN 的 CORS 不放行本代理的源。
  var STATIC_RE=new RegExp(${JSON.stringify(STATIC_ASSET_RE.source)});
  function isStatic(v){try{var u=new URL(v,location.href);return RE.test(u.hostname)&&STATIC_RE.test(u.pathname);}catch(e){return false;}}
  function toProxy(input){
    try{
      var u=new URL(input, location.href);
      if(u.host===location.host) return fixLocal(u,input);
      if(!RE.test(u.hostname)) return input;
      if(u.protocol==="ws:"||u.protocol==="wss:")
        return (location.protocol==="https:"?"wss:":"ws:")+"//"+ROOT+"/__pws__/"+u.hostname+u.pathname+u.search;
      return location.protocol+"//"+ROOT+"/__p/"+u.hostname+u.pathname+u.search;
    }catch(e){ return input; }
  }
  var _fetch=window.fetch;
  window.fetch=function(input,init){
    try{
      if(typeof input==="string") input=toProxy(input);
      else if(input instanceof URL) input=toProxy(input.href);
      else if(input&&input.url){ var nu=toProxy(input.url); if(nu!==input.url) input=new Request(nu,input); }
    }catch(e){}
    return _fetch.call(this,input,init);
  };
  var _open=XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open=function(m,url){ arguments[1]=toProxy(url); return _open.apply(this,arguments); };
  var _WS=window.WebSocket;
  window.WebSocket=function(url,p){ return new _WS(toProxy(url),p); };
  window.WebSocket.prototype=_WS.prototype;
  try{ ["CONNECTING","OPEN","CLOSING","CLOSED"].forEach(function(k){ window.WebSocket[k]=_WS[k]; }); }catch(e){}
  ["src","href"].forEach(function(prop){
    [HTMLScriptElement,HTMLImageElement,HTMLLinkElement,HTMLIFrameElement].forEach(function(K){
      if(!K) return;
      var d=Object.getOwnPropertyDescriptor(K.prototype,prop);
      if(!d||!d.set) return;
      Object.defineProperty(K.prototype,prop,{
        configurable:true, enumerable:d.enumerable,
        get:function(){ return d.get.call(this); },
        set:function(v){ d.set.call(this,elemUrl(this,v)); }
      });
    });
  });
  var _setAttr=Element.prototype.setAttribute;
  var _rmAttr=Element.prototype.removeAttribute;
  function elemUrl(el,v){
    if(isStatic(v)){ _rmAttr.call(el,"crossorigin"); return v; }
    return toProxy(v);
  }
  Element.prototype.setAttribute=function(n,v){
    var ln=String(n).toLowerCase();
    if(ln==="src"||ln==="href") v=elemUrl(this,v);
    else if(ln==="crossorigin"&&isStatic(this.getAttribute("src")||this.getAttribute("href")||"")) return;
    return _setAttr.call(this,n,v);
  };
  [HTMLScriptElement,HTMLLinkElement].forEach(function(K){
    var d=Object.getOwnPropertyDescriptor(K.prototype,"crossOrigin");
    if(!d||!d.set) return;
    Object.defineProperty(K.prototype,"crossOrigin",{
      configurable:true, enumerable:d.enumerable,
      get:function(){ return d.get.call(this); },
      set:function(v){ if(!isStatic(this.getAttribute("src")||this.getAttribute("href")||"")) d.set.call(this,v); }
    });
  });
  if(!MOUNT) return;
  // 以下只在挂载点下（账号槽位 / 子路径）需要：让页面始终留在本账号的路径里。
  // Next 用 pushState/replaceState 改地址栏（地址是上游路径），补回前缀
  ["pushState","replaceState"].forEach(function(n){
    var o=history[n];
    history[n]=function(s,t,url){ if(url!=null&&url!==""){ try{ url=toProxy(String(url)); }catch(e){} } return o.call(this,s,t,url); };
  });
  // 整页跳转（location.assign / href= / replace）改不到调用方，交给 Navigation API 拦下来换地址。
  // 带表单体的不拦（换地址会丢掉请求体），由服务端按 Referer 307 回来。
  try{
    if(window.navigation) navigation.addEventListener("navigate",function(e){
      try{
        if(!e.cancelable||e.hashChange||e.formData||e.navigationType==="traverse") return;
        var d=e.destination.url,f=toProxy(d);
        if(f===d) return;
        e.preventDefault();
        if(e.navigationType==="replace") location.replace(f); else location.assign(f);
      }catch(x){}
    });
  }catch(e){}
  // 页面脚本写的 Cookie 一律落在本挂载点：写到 / 下的话对所有账号可见，会被带给别的账号的上游
  try{
    var cd=Object.getOwnPropertyDescriptor(Document.prototype,"cookie");
    if(cd&&cd.set) Object.defineProperty(Document.prototype,"cookie",{
      configurable:true, enumerable:cd.enumerable,
      get:function(){ return cd.get.call(this); },
      set:function(v){ cd.set.call(this,String(v).replace(/;\\s*(path|domain)\\s*=[^;]*/gi,"")+"; path="+PFX); }
    });
  }catch(e){}
  // Cookie Store API 绕过 document.cookie（Datadog 等用它），同样收进本挂载点
  try{
    var CS=window.CookieStore&&CookieStore.prototype;
    if(CS) ["set","delete"].forEach(function(n){
      var o=CS[n];
      CS[n]=function(a,b){
        var opt=typeof a==="string"?(n==="set"?{name:a,value:b}:{name:a}):Object.assign({},a);
        delete opt.domain; opt.path=PFX;
        return o.call(this,opt);
      };
    });
  }catch(e){}
  if(!SLOT) return;
  // IndexedDB / BroadcastChannel 也按源共享：煤炉的 auth-sdk 把 DPoP 密钥放在 IndexedDB、
  // 登录态变化经 BroadcastChannel 通知别的标签页，同时开着的两个账号会互相踩。名字都加上槽位。
  var SNS="__mpa:"+SLOT+":";
  try{
    var IP=IDBFactory.prototype,_io=IP.open,_idel=IP.deleteDatabase;
    IP.open=function(n){ arguments[0]=SNS+n; return _io.apply(this,arguments); };
    IP.deleteDatabase=function(n){ arguments[0]=SNS+n; return _idel.apply(this,arguments); };
  }catch(e){}
  try{
    var _BC=window.BroadcastChannel;
    if(_BC){ var BC=function(n){ return new _BC(SNS+n); }; BC.prototype=_BC.prototype; window.BroadcastChannel=BC; }
  }catch(e){}
  // Service Worker 的作用域是整个源，装上就会拦下所有账号的请求
  try{ if(navigator.serviceWorker) navigator.serviceWorker.register=function(){ return Promise.reject(new Error("service worker disabled by proxy")); }; }catch(e){}
})();
`;
}

// ---------------- utils ----------------
// 同名取第一条：浏览器按 Path 由长到短排，第一条就是本槽位的那份（旧版根路径上残留的排在后面）。
function parseCookies(req) {
  const out = {};
  for (const part of (((req.headers && req.headers.cookie) || "").split(";"))) {
    const i = part.indexOf("=");
    if (i === -1) continue;
    const k = part.slice(0, i).trim();
    if (!(k in out)) out[k] = part.slice(i + 1).trim();
  }
  return out;
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => resolve(chunks.length ? Buffer.concat(chunks) : undefined));
    req.on("error", reject);
  });
}

server.listen(PORT, BIND_HOST, () => {
  console.log(`mercari-proxy (node) → ${SCHEME}://${BIND_HOST}:${PORT}${BASE || ""}`);
  const sites = Object.values(SITES).map((s) => `${s.key}=${s.host}`).join("  ");
  console.log(`站点: ${sites}  默认: ${DEFAULT_SITE}  BASE_PATH: ${BASE || "(none)"}`);
});
