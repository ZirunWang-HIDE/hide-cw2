/* HIDE — Habitat Image & Data Exchange · CW2 front end
 * Plain ES2017, no build step, no external libraries.
 * Talks to: Logic Apps (CRUD + upload intent), Blob storage (SAS PUT),
 * Azure Function grid-fuzz, Azure AI Translator, Custom Question Answering.
 * Falls back to the local mock backend (tests/mock_server.py) when no endpoints are configured.
 */
(function () {
  "use strict";

  /* ------------------------------------------------------------------ data */
  var SPECIES = [
    { code: "GOSHAWK",      name: "Northern Goshawk", sensitivityClass: "red",   redListStatus: "Red — Birds of Conservation Concern 5" },
    { code: "BARN_OWL",     name: "Barn Owl",         sensitivityClass: "amber", redListStatus: "Amber — BoCC5" },
    { code: "OTTER",        name: "Eurasian Otter",   sensitivityClass: "amber", redListStatus: "Near Threatened (GB)" },
    { code: "PINE_MARTEN",  name: "Pine Marten",      sensitivityClass: "amber", redListStatus: "Near Threatened (GB)" },
    { code: "RED_SQUIRREL", name: "Red Squirrel",     sensitivityClass: "amber", redListStatus: "Near Threatened (GB)" },
    { code: "ROE_DEER",     name: "Roe Deer",         sensitivityClass: "green", redListStatus: "Least Concern" },
    { code: "COMMON_FROG",  name: "Common Frog",      sensitivityClass: "green", redListStatus: "Least Concern" }
  ];
  var RECORDERS = [
    { id: "rec-anna", name: "Anna — volunteer recorder" },
    { id: "rec-tom",  name: "Tom — warden" },
    { id: "rec-eira", name: "Eira — ecologist" }
  ];
  var LS_KEY = "hide.cfg.v1";
  var DEFAULTS = JSON.parse(JSON.stringify(window.HIDE_CONFIG || {}));
  var cfg, records = [], current = null, logCount = 0;

  /* ---------------------------------------------------------------- helpers */
  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function loadCfg() {
    var saved = {};
    try { saved = JSON.parse(localStorage.getItem(LS_KEY) || "{}"); } catch (e) { saved = {}; }
    var base = JSON.parse(JSON.stringify(DEFAULTS));
    base.endpoints = Object.assign({}, DEFAULTS.endpoints || {}, saved.endpoints || {});
    base.translator = Object.assign({}, DEFAULTS.translator || {}, saved.translator || {});
    base.qna = Object.assign({}, DEFAULTS.qna || {}, saved.qna || {});
    if (saved.functionBase !== undefined) base.functionBase = saved.functionBase;
    if (saved.functionKey !== undefined) base.functionKey = saved.functionKey;
    base.authBase = saved.authBase || DEFAULTS.authBase || "https://func-hide-2612.azurewebsites.net/api";
    return base;
  }
  function saveCfg() { localStorage.setItem(LS_KEY, JSON.stringify(cfg)); }
  function isMock() { return !cfg.endpoints || !cfg.endpoints.create; }
  function fmtDate(iso) {
    if (!iso) return "—";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  }
  function appendQuery(url, params) {
    var qs = Object.keys(params).filter(function (k) {
      return params[k] !== undefined && params[k] !== null && params[k] !== "";
    }).map(function (k) {
      return encodeURIComponent(k) + "=" + encodeURIComponent(params[k]);
    }).join("&");
    if (!qs) return url;
    return url + (url.indexOf("?") >= 0 ? "&" : "?") + qs;
  }
  function asArray(d) {
    if (Array.isArray(d)) return d;
    if (d && Array.isArray(d.documents)) return d.documents;
    if (d && Array.isArray(d.value)) return d.value;
    if (d && d.body !== undefined) {
      var b = d.body;
      if (typeof b === "string") { try { b = JSON.parse(b); } catch (e) { b = null; } }
      return asArray(b);
    }
    return d ? [d] : [];
  }
  function prettyUrl(url) {
    return String(url).replace(/([?&](sig|code|key|sp|sv|se)=)[^&]+/g, "$1…");
  }
  // recursively find the first string inside an object that satisfies pred (used to normalise connector outputs)
  function deepFind(obj, pred, depth) {
    depth = depth || 0;
    if (depth > 6 || obj === null || obj === undefined) return "";
    if (typeof obj === "string") return pred(obj) ? obj : "";
    if (typeof obj === "object") {
      for (var k in obj) {
        if (Object.prototype.hasOwnProperty.call(obj, k)) {
          var f = deepFind(obj[k], pred, depth + 1);
          if (f) return f;
        }
      }
    }
    return "";
  }

  /* ------------------------------------------------------------- API calls */
  function logCall(method, url, status, ms) {
    logCount += 1;
    $("logCount").textContent = String(logCount);
    var ok = status >= 200 && status < 300;
    var div = document.createElement("div");
    div.className = "logrow";
    div.innerHTML = '<span class="m ' + esc(method) + '">' + esc(method) + '</span>' +
      '<span class="u" title="' + esc(url) + '">' + esc(prettyUrl(url)) + '</span>' +
      '<span class="s ' + (ok ? "ok" : "err") + '">' + (status || "ERR") + '</span>' +
      '<span class="t">' + Math.round(ms) + ' ms</span>';
    var rows = $("logRows");
    rows.insertBefore(div, rows.firstChild);
    while (rows.childNodes.length > 40) rows.removeChild(rows.lastChild);
  }

  async function call(method, url, body, headers) {
    var t0 = performance.now();
    var opts = { method: method, headers: headers || {} };
    if (body !== undefined && body !== null) {
      if (typeof body === "string" || body instanceof Blob || body instanceof ArrayBuffer) {
        opts.body = body;
      } else {
        opts.body = JSON.stringify(body);
        if (!opts.headers["Content-Type"]) opts.headers["Content-Type"] = "application/json";
      }
    }
    var res, text = "";
    try {
      res = await fetch(url, opts);
      text = await res.text();
    } catch (err) {
      logCall(method, url, 0, performance.now() - t0);
      var hint = "";
      if (/127\.0\.0\.1|localhost/.test(url) && location.protocol === "https:") {
        hint = " (Browser loopback permission needed: click the site-settings icon in the address bar -> allow 'Local network access', or serve the front end on http://127.0.0.1 — and make sure local Flask app.py is running)";
      }
      throw new Error("Network error: " + (err.message || err) + hint);
    }
    var ms = performance.now() - t0;
    logCall(method, url, res.status, ms);
    var data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
    if (!res.ok) {
      var msg = (data && (data.error || data.message || data.Message)) ||
        (typeof data === "string" ? data.slice(0, 200) : "") || res.statusText;
      var err2 = new Error(res.status + " " + msg);
      err2.status = res.status;
      throw err2;
    }
    return data;
  }


  /* =========================================================================
   * Bearer authentication — Pinia-style store + HTTP interceptor + guards
   * Mirrors the Angular reference concepts:
   *   - AuthStore          <-> Pinia store (reactive state + subscribers + getters)
   *   - authFetch()        <-> auth.interceptor.ts (attaches Authorization: Bearer)
   *   - canActivate()      <-> route guards (admin.guard.ts canActivate)
   * ======================================================================== */
  var DEFAULT_AUTH_BASE = "https://func-hide-2612.azurewebsites.net/api";
  var AUTH_SESSION_KEY = "hide.auth.sessions.v1";
  var ROLE_PERMS_FALLBACK = {
    viewer: ["read"],
    recorder: ["read", "create", "update", "upload"],
    warden: ["read", "create", "update", "delete", "verify", "manageUsers", "upload"]
  };

  function authSessionsRead() {
    try { return JSON.parse(localStorage.getItem(AUTH_SESSION_KEY) || "{}") || {}; } catch (e) { return {}; }
  }
  function authSessionsWrite(all) { localStorage.setItem(AUTH_SESSION_KEY, JSON.stringify(all)); }

  var AuthStore = {
    state: { token: null, user: null },
    _subs: [],
    subscribe: function (fn) { this._subs.push(fn); },
    _notify: function () {
      var self = this;
      this._subs.forEach(function (fn) { try { fn(self.state); } catch (e) { } });
    },
    loadForBackend: function () {
      var all = authSessionsRead();
      var s = all[cfg.authBase] || null;
      this.state = s ? { token: s.token, user: s.user } : { token: null, user: null };
      this._notify();
    },
    setAuth: function (data) {
      var all = authSessionsRead();
      all[cfg.authBase] = { token: data.token, user: data.user };
      authSessionsWrite(all);
      this.state = { token: data.token, user: data.user };
      this._notify();
    },
    updateUser: function (user) {
      if (!this.state.token) return;
      var all = authSessionsRead();
      all[cfg.authBase] = { token: this.state.token, user: user };
      authSessionsWrite(all);
      this.state.user = user;
      this._notify();
    },
    clear: function () {
      var all = authSessionsRead();
      delete all[cfg.authBase];
      authSessionsWrite(all);
      this.state = { token: null, user: null };
      this._notify();
    },
    isAuthenticated: function () { return !!(this.state.token && this.state.user); },
    hasPermission: function (perm) {
      if (!this.isAuthenticated()) return false;
      var perms = this.state.user.permissions || ROLE_PERMS_FALLBACK[this.state.user.role] || [];
      return perms.indexOf(perm) !== -1;
    }
  };

  // Angular HttpInterceptor equivalent: automatically attaches `Authorization: Bearer <token>`
  async function authFetch(method, path, body) {
    var base = (cfg.authBase || DEFAULT_AUTH_BASE).replace(/\/+$/, "");
    var url = /^https?:\/\//i.test(path) ? path : base + path;
    var headers = {};
    if (AuthStore.state.token) headers["Authorization"] = "Bearer " + AuthStore.state.token;
    try {
      return await call(method, url, body, headers);
    } catch (err) {
      if (err.status === 401 && AuthStore.state.token && path.indexOf("/auth/login") === -1 && path.indexOf("/auth/register") === -1) {
        AuthStore.clear();
        showToast("Token rejected / revoked (401) — please sign in again", true);
      }
      throw err;
    }
  }

  function authBaseLabel() {
    var b = cfg.authBase || DEFAULT_AUTH_BASE;
    return b.indexOf("127.0.0.1") >= 0 || b.indexOf("localhost") >= 0 ? "Local Flask" : "Cloud Function";
  }

  // Routes and the permission needed to activate them (like Angular canActivate guards)
  var ROUTE_PERMISSIONS = { gallery: null, helper: null, report: "create", verify: "verify", users: "manageUsers", settings: "manageUsers" };
  var pendingView = null;
  var authMode = "login";

  function canActivate(view) {
    var perm = ROUTE_PERMISSIONS[view];
    if (!perm || AuthStore.hasPermission(perm)) return true;
    pendingView = view;
    var msg;
    if (!AuthStore.isAuthenticated()) {
      msg = "Route guard blocked #" + view + ": this route needs a Bearer login with '" + perm + "' permission. Sign in below (try anna for Report, warden for Verification/Users).";
    } else {
      msg = "403 Forbidden by route guard: your role '" + AuthStore.state.user.role + "' lacks '" + perm + "'. Switch to a higher-privilege account (warden) to open #" + view + ".";
    }
    showToast(msg, true);
    openAuthModal(msg);
    return false;
  }

  function setAuthMode(mode) {
    authMode = mode;
    $("tabLogin").classList.toggle("active", mode === "login");
    $("tabRegister").classList.toggle("active", mode === "register");
    $("loginForm").classList.toggle("hidden", mode !== "login");
    $("registerForm").classList.toggle("hidden", mode !== "register");
    $("authTitle").textContent = mode === "login" ? "Sign in to HIDE" : "Create HIDE account";
  }

  function openAuthModal(notice) {
    $("authNotice").textContent = notice || "";
    $("authNotice").classList.toggle("hidden", !notice);
    $("authBackendQuick").value = cfg.authBase || DEFAULT_AUTH_BASE;
    $("authStatus").textContent = "Active backend: " + (cfg.authBase || DEFAULT_AUTH_BASE) + " · mode: " + authBaseLabel();
    setAuthMode("login");
    $("authModal").classList.remove("hidden");
  }
  function closeAuthModal() { $("authModal").classList.add("hidden"); }

  function renderUserArea() {
    var ua = $("userArea");
    if (AuthStore.isAuthenticated()) {
      var u = AuthStore.state.user;
      ua.innerHTML = '<span class="userchip" title="' + esc(authBaseLabel() + " · " + (u.permissions || []).join(", ")) + '">Welcome, <b>' + esc(u.displayName || u.username) + '</b> <span class="rolebadge role-' + esc(u.role) + '">' + esc(u.role) + '</span></span>' +
        '<button class="ghost small" id="btnLogout" title="POST /auth/logout — revokes token server-side">Logout</button>';
      $("btnLogout").addEventListener("click", doLogout);
    } else {
      ua.innerHTML = '<button class="primary small" id="btnOpenAuth">Login / Register</button>';
      $("btnOpenAuth").addEventListener("click", function () { openAuthModal(""); });
    }
    renderTabLocks();
  }

  function renderTabLocks() {
    Object.keys(ROUTE_PERMISSIONS).forEach(function (view) {
      var perm = ROUTE_PERMISSIONS[view];
      var el = document.querySelector('.lockpill[data-lock="' + view + '"]');
      if (el) el.classList.toggle("off", !perm || AuthStore.hasPermission(perm));
    });
    if ($("set_authBase")) $("set_authBase").value = cfg.authBase || DEFAULT_AUTH_BASE;
    if ($("authBackendQuick")) $("authBackendQuick").value = cfg.authBase || DEFAULT_AUTH_BASE;
  }

  async function refreshMe() {
    if (!AuthStore.state.token) return;
    try {
      var r = await authFetch("GET", "/auth/me");
      if (r && r.user) AuthStore.updateUser(r.user);
    } catch (e) { /* 401 handled in authFetch */ }
  }

  async function doLogin(username, password) {
    var r = await authFetch("POST", "/auth/login", { username: username, password: password });
    AuthStore.setAuth(r);
    showToast("Logged in as " + r.user.username + " (" + r.user.role + ") via " + authBaseLabel());
    closeAuthModal();
    var target = pendingView;
    pendingView = null;
    if (target) showView(target);
    else showView("gallery");
    fetchRecords().catch(function () { });
  }

  async function doLogout() {
    try { await authFetch("POST", "/auth/logout", {}); } catch (e) { }
    AuthStore.clear();
    renderVerify();
    renderGallery();
    showToast("Logged out — Bearer token revoked server-side (POST /auth/logout)");
    if (ROUTE_PERMISSIONS[activeView()] && !AuthStore.hasPermission(ROUTE_PERMISSIONS[activeView()])) showView("gallery");
  }

  function activeView() {
    var sec = document.querySelector("section.view.active");
    return sec ? sec.id.replace("view-", "") : "gallery";
  }

  function setAuthBackend(url) {
    url = (url || DEFAULT_AUTH_BASE).trim().replace(/\/+$/, "");
    cfg.authBase = url;
    saveCfg();
    AuthStore.loadForBackend();
    renderUserArea();
    refreshMe();
    showToast("Auth gateway switched to " + url + " (session is per-backend)");
  }

  // CRUD gateway route: mock stays local; Azure writes go via Bearer gateway -> Logic Apps -> Cosmos DB
  async function crudWrite(method, op, body, params) {
    if (isMock()) return call(method, resolveUrl(op, params || {}), body);
    var path = op === "remove"
      ? "/records?id=" + encodeURIComponent(params.id) + "&recorderId=" + encodeURIComponent(params.recorderId || "")
      : "/records";
    return authFetch(method, path, body);
  }

  /* ------------------------------------------------------- users admin CRUD */
  async function loadUsers() {
    if (!AuthStore.hasPermission("manageUsers")) return;
    $("usersWho").innerHTML = 'Signed in as <b>' + esc(AuthStore.state.user.username) + '</b> (<b>' + esc(AuthStore.state.user.role) + '</b>) via <code>' + esc(cfg.authBase || DEFAULT_AUTH_BASE) + '</code>';
    $("usersTbody").innerHTML = '<tr><td colspan="6">Loading…</td></tr>';
    try {
      var r = await authFetch("GET", "/users");
      var list = (r && r.users) || [];
      $("usersTbody").innerHTML = list.map(function (u) {
        var self = u.username === AuthStore.state.user.username;
        var opts = ["viewer", "recorder", "warden"].map(function (role) {
          return '<option value="' + role + '"' + (role === u.role ? " selected" : "") + '>' + role + '</option>';
        }).join("");
        return '<tr data-user="' + esc(u.username) + '">' +
          '<td><b>' + esc(u.username) + '</b>' + (self ? ' <span class="hint">(you)</span>' : '') + '</td>' +
          '<td>' + esc(u.displayName || u.username) + '</td>' +
          '<td><input type="email" class="uEmail" value="' + esc(u.email || "") + '" style="width:100%"></td>' +
          '<td><select class="uRole">' + opts + '</select></td>' +
          '<td><input type="checkbox" class="uActive"' + (u.active ? " checked" : "") + '></td>' +
          '<td><button class="primary small uSave" data-u="' + esc(u.username) + '">Save</button> ' +
          '<button class="danger small uDel" data-u="' + esc(u.username) + '"' + (self ? " disabled" : "") + '>Delete</button></td>' +
          '</tr>';
      }).join("");
    } catch (e) {
      $("usersTbody").innerHTML = '<tr><td colspan="6">Error: ' + esc(e.message) + '</td></tr>';
    }
  }

  function bindAuthEvents() {
    $("authClose").addEventListener("click", closeAuthModal);
    $("authModal").addEventListener("click", function (e) { if (e.target === $("authModal")) closeAuthModal(); });
    $("tabLogin").addEventListener("click", function () { setAuthMode("login"); });
    $("tabRegister").addEventListener("click", function () { setAuthMode("register"); });
    $("authBackendQuick").addEventListener("change", function () { setAuthBackend(this.value); });

    document.querySelectorAll(".demo[data-u]").forEach(function (b) {
      b.addEventListener("click", async function () {
        var u = b.dataset.u, p = b.dataset.p;
        $("loginUser").value = u; $("loginPass").value = p;
        b.disabled = true;
        $("authStatus").textContent = "POST " + cfg.authBase + "/auth/login …";
        try { await doLogin(u, p); }
        catch (e) {
          $("authStatus").textContent = "Login failed: " + e.message;
          showToast("Login failed: " + e.message, true);
        } finally { b.disabled = false; }
      });
    });

    $("loginForm").addEventListener("submit", async function (ev) {
      ev.preventDefault();
      $("authStatus").textContent = "POST " + cfg.authBase + "/auth/login …";
      try { await doLogin($("loginUser").value.trim(), $("loginPass").value); }
      catch (e) {
        $("authStatus").textContent = "Error: " + e.message;
        showToast("Login failed: " + e.message, true);
      }
    });

    $("registerForm").addEventListener("submit", async function (ev) {
      ev.preventDefault();
      var body = {
        username: $("regUser").value.trim(),
        password: $("regPass").value,
        role: $("regRole").value,
        displayName: $("regDisplay").value.trim() || $("regUser").value.trim(),
        email: $("regEmail").value.trim()
      };
      $("authStatus").textContent = "POST " + cfg.authBase + "/auth/register …";
      try {
        var r = await authFetch("POST", "/auth/register", body);
        AuthStore.setAuth(r);
        showToast("Registered & logged in: " + r.user.username + " (" + r.user.role + ")");
        closeAuthModal();
        var target = pendingView; pendingView = null;
        showView(target || "gallery");
      } catch (e) {
        $("authStatus").textContent = "Register failed: " + e.message;
        showToast("Register failed: " + e.message, true);
      }
    });

    $("usersRefresh").addEventListener("click", function () { loadUsers(); });
    $("usersTbody").addEventListener("click", async function (e) {
      var btn = e.target.closest("button[data-u]");
      if (!btn) return;
      var uname = btn.dataset.u;
      var row = document.querySelector('#usersTbody tr[data-user="' + uname + '"]');
      try {
        if (btn.classList.contains("uSave")) {
          await authFetch("PATCH", "/users/" + encodeURIComponent(uname), {
            role: row.querySelector(".uRole").value,
            active: row.querySelector(".uActive").checked,
            email: row.querySelector(".uEmail").value.trim()
          });
          showToast("User " + uname + " updated (PATCH 200)");
          await loadUsers();
          if (uname === AuthStore.state.user.username) await refreshMe();
        } else if (btn.classList.contains("uDel")) {
          await authFetch("DELETE", "/users/" + encodeURIComponent(uname));
          showToast("User " + uname + " deleted (DELETE 200)");
          await loadUsers();
        }
      } catch (err) {
        showToast("User operation failed: " + err.message, true);
      }
    });

    $("newUserForm").addEventListener("submit", async function (ev) {
      ev.preventDefault();
      try {
        await authFetch("POST", "/users", {
          username: $("nuUsername").value.trim(),
          password: $("nuPassword").value,
          role: $("nuRole").value,
          email: $("nuEmail").value.trim()
        });
        showToast("User created via POST /api/users");
        $("newUserForm").reset();
        await loadUsers();
      } catch (e) { showToast("Create user failed: " + e.message, true); }
    });

    $("btnGwCloud").addEventListener("click", function () { setAuthBackend(DEFAULT_AUTH_BASE); fillSettings(); });
    $("btnGwLocal").addEventListener("click", function () { setAuthBackend("http://127.0.0.1:5000/api"); fillSettings(); });
  }

  function resolveUrl(op, p) {
    p = p || {};
    if (isMock()) {
      switch (op) {
        case "create": return "/api/records";
        case "list": return "/api/records";
        case "get": return "/api/records/" + encodeURIComponent(p.id) + "?recorderId=" + encodeURIComponent(p.recorderId || "");
        case "update": return "/api/records/" + encodeURIComponent(p.id);
        case "remove": return "/api/records/" + encodeURIComponent(p.id) + "?recorderId=" + encodeURIComponent(p.recorderId || "");
        case "uploadIntent": return "/api/upload-intent";
      }
    }
    var u = (cfg.endpoints && cfg.endpoints[op]) || "";
    if (!u) throw new Error("Endpoint '" + op + "' is not configured (Settings tab)");
    if (op === "get" || op === "remove") u = appendQuery(u, { id: p.id, recorderId: p.recorderId });
    return u;
  }

  async function fetchRecords() {
    var data = await call("GET", resolveUrl("list"), null);
    records = asArray(data).filter(function (r) { return r && r.id; })
      .sort(function (a, b) { return String(b.createdAt || "").localeCompare(String(a.createdAt || "")); });
    renderGallery();
    renderVerify();
  }

  /* ------------------------------------------- advanced feature 1: function */
  async function gridFuzz(lat, lng) {
    var url;
    if (isMock()) {
      url = "/api/grid-fuzz";
    } else {
      if (!cfg.functionBase) throw new Error("Azure Function URL is not configured (Settings tab)");
      url = appendQuery(cfg.functionBase.replace(/\/+$/, "") + "/api/grid-fuzz", { code: cfg.functionKey || "" });
    }
    var g = await call("POST", url, { lat: lat, lng: lng });
    if (!g || !g.gridRef) throw new Error("grid-fuzz returned no gridRef");
    return g;
  }

  /* ------------------------------------------ advanced feature 2: translator */
  async function translateText(text) {
    var t = cfg.translator || {};
    if (isMock()) {
      var d = await call("POST", "/api/translate", { text: text, to: t.to || "zh-Hans" });
      return d.translatedText;
    }
    if (!t.key) throw new Error("Translator key is not configured (Settings tab)");
    var url = appendQuery((t.endpoint || "https://api.cognitive.microsofttranslator.com").replace(/\/+$/, "") + "/translate",
      { "api-version": "3.0", from: "en", to: t.to || "zh-Hans" });
    var r = await call("POST", url, [{ Text: text }], {
      "Content-Type": "application/json",
      "Ocp-Apim-Subscription-Key": t.key,
      "Ocp-Apim-Subscription-Region": t.region || "francecentral"
    });
    return (r && r[0] && r[0].translations && r[0].translations[0] && r[0].translations[0].text) || "";
  }

  /* ---------------------------------------- advanced feature 3: QnA helper */
  async function askHelper(question) {
    var q = cfg.qna || {};
    if (isMock()) {
      var d = await call("POST", "/api/qna", { question: question });
      return { answer: d.answer, confidence: d.score, source: d.source };
    }
    if (!q.endpoint || !q.key) throw new Error("QnA endpoint/key is not configured (Settings tab)");
    var url = appendQuery(q.endpoint.replace(/\/+$/, "") + "/language/:query-knowledgebases", {
      projectName: q.projectName || "hide-helper",
      deploymentName: q.deploymentName || "production",
      "api-version": "2021-10-01"
    });
    var r = await call("POST", url, { question: question, top: 1, scoreThreshold: 0.0, includeUnstructuredSources: true },
      { "Ocp-Apim-Subscription-Key": q.key });
    var a = r && r.answers && r.answers[0];
    return {
      answer: a ? a.answer : "(no answer returned)",
      confidence: a ? (a.score !== undefined ? a.score : a.confidenceScore) : 0,
      source: a ? a.source : ""
    };
  }

  /* ------------------------------------------------------------- rendering */
  function statusTag(s) {
    s = s || "unverified";
    return '<span class="tag ' + esc(s) + '">' + esc(s) + '</span>';
  }
  function cardHtml(r, withActions) {
    var sp = SPECIES.filter(function (x) { return x.code === r.speciesCode; })[0] || {};
    var pub = r.publication || {};
    var sens = r.sensitivityClass || sp.sensitivityClass || "green";
    var thumb;
    if (r.blob && r.blob.url && r.mediaType === "photo" && pub.visibleTo !== "wardens") {
      thumb = '<img src="' + esc(r.blob.url) + '" alt="" loading="lazy">';
    } else {
      thumb = '<div class="ph">' + esc((r.mediaType || "file").toUpperCase()) + '</div>';
    }
    var btns = withActions
      ? '<div class="cardbtns"><button class="primary small" data-act="verify" data-id="' + esc(r.id) + '">Verify</button>' +
        '<button class="danger small" data-act="reject" data-id="' + esc(r.id) + '">Reject</button></div>'
      : "";
    return '<article class="card" data-id="' + esc(r.id) + '">' +
      '<div class="thumb">' + thumb + '</div>' +
      '<div class="cardbody">' +
        '<h4>' + esc(r.title || "(untitled)") + '</h4>' +
        '<div class="sp">' + esc(r.speciesName || sp.name || r.speciesCode || "") + '</div>' +
        '<div class="tags"><span class="tag grid">⌖ ' + esc(r.gridRef || "—") + '</span>' +
          '<span class="tag ' + esc(sens) + '">' + esc(sens) + '</span>' + statusTag(r.verificationStatus) + '</div>' +
        '<div class="cardfoot"><span>' + esc(r.county || "") + ' · ' + esc(fmtDate(r.observedAt)) + '</span>' +
          '<span>' + esc(r.recorderId || "") + '</span></div>' +
        btns +
      '</div></article>';
  }
  function renderGallery() {
    var q = ($("galSearch").value || "").trim().toLowerCase();
    var sp = $("galSpecies").value;
    var list = records.filter(function (r) {
      if (sp && r.speciesCode !== sp) return false;
      if (!q) return true;
      return [r.title, r.speciesName, r.speciesCode, r.county, r.gridRef, r.description, r.recorderId].join(" ").toLowerCase().indexOf(q) >= 0;
    });
    $("galGrid").innerHTML = list.map(function (r) { return cardHtml(r, false); }).join("");
    var empty = $("galEmpty");
    if (list.length === 0) {
      empty.innerHTML = records.length === 0
        ? "No records yet — open <b>Report a sighting</b> to upload the first one."
        : "No records match your filter.";
      empty.classList.remove("hidden");
    } else {
      empty.classList.add("hidden");
    }
  }
  function renderVerify() {
    var pending = records.filter(function (r) { return (r.verificationStatus || "unverified") === "unverified"; });
    $("verifyList").innerHTML = pending.map(function (r) { return cardHtml(r, true); }).join("");
    $("verifyEmpty").classList.toggle("hidden", pending.length > 0);
  }

  /* ---------------------------------------------------------- detail modal */
  function openDetail(id) {
    var r = records.filter(function (x) { return x.id === id; })[0];
    if (!r) return;
    current = r;
    var pub = r.publication || { visibleTo: "public", grid: r.gridRef };
    var ret = r.retention || { class: "standard" };
    var blob = r.blob || null;
    var media;
    if (blob && blob.url && r.mediaType === "photo" && pub.visibleTo !== "wardens") {
      media = '<img src="' + esc(blob.url) + '" alt="sighting photo">';
    } else if (blob && blob.url && r.mediaType === "video" && pub.visibleTo !== "wardens") {
      media = '<video controls src="' + esc(blob.url) + '"></video>';
    } else {
      media = '<div class="ph">' + (pub.visibleTo === "wardens" ? "EVIDENCE · wardens only" : (r.mediaType || "file").toUpperCase()) + "</div>";
    }
    var sens = r.sensitivityClass || "green";
    $("modalBody").innerHTML =
      '<div class="detail-head"><h2>' + esc(r.title || "(untitled)") + '</h2>' +
        '<span class="sp">' + esc(r.speciesName || r.speciesCode || "") + '</span></div>' +
      '<div class="detail-meta">' +
        '<span class="tag grid">⌖ ' + esc(r.gridRef || "—") + ' · 10 km grid</span>' +
        '<span class="tag ' + esc(sens) + '">' + esc(sens) + '</span>' + statusTag(r.verificationStatus) +
        '<span class="tag">' + esc(r.mediaType || "") + '</span>' +
        '<span class="tag">' + esc(r.county || "") + '</span>' +
        '<span class="tag">' + esc(r.observedAt ? fmtDate(r.observedAt) : "") + '</span>' +
      '</div>' +
      '<div class="detail-grid">' +
        '<div>' +
          '<div class="detail-media">' + media + '</div>' +
          '<dl class="kv">' +
            '<dt>id (mediaId)</dt><dd>' + esc(r.id) + '</dd>' +
            '<dt>recorderId (partition key)</dt><dd>' + esc(r.recorderId || "") + '</dd>' +
            '<dt>publication.visibleTo</dt><dd>' + esc(pub.visibleTo || "") + '</dd>' +
            '<dt>retention.class</dt><dd>' + esc(ret.class || "") + '</dd>' +
            '<dt>blob</dt><dd>' + (blob ? esc((blob.container || "") + "/" + (blob.name || "") + " · " + (blob.bytes || 0) + " bytes") : "—") + '</dd>' +
            '<dt>createdAt</dt><dd>' + esc(r.createdAt || "") + '</dd>' +
            '<dt>updatedAt</dt><dd>' + esc(r.updatedAt || "") + '</dd>' +
          '</dl>' +
        '</div>' +
        '<div>' +
          '<label class="fieldrow">Title <input id="dTitle" type="text" value="' + esc(r.title || "") + '"></label>' +
          '<label class="fieldrow">Description <textarea id="dDesc" rows="4">' + esc(r.description || "") + '</textarea></label>' +
          '<div class="hint" id="dPermHint" style="margin-top:10px"></div>' +
          '<div class="detail-actions">' +
            '<button class="primary small" id="dSave">Save changes · PUT</button>' +
            '<button class="ghost small" id="dTranslate">Translate description</button>' +
            '<button class="danger small" id="dDelete">Delete · DELETE</button>' +
          '</div>' +
          '<div id="dTranslated" class="translated hidden"></div>' +
          '<h3 style="margin-top:16px">Raw document · Cosmos DB <code>hidemetadata</code></h3>' +
          '<pre class="json" id="dJson">' + esc(JSON.stringify(r, null, 2)) + '</pre>' +
        '</div>' +
      '</div>';
    $("modal").classList.remove("hidden");
    updateDetailPermHint();
    $("dSave").addEventListener("click", saveDetail);
    $("dDelete").addEventListener("click", deleteDetail);
    $("dTranslate").addEventListener("click", translateDetail);
  }
  function closeDetail() { $("modal").classList.add("hidden"); current = null; }

  function updateDetailPermHint() {
    var el = $("dPermHint");
    if (!el) return;
    if (AuthStore.isAuthenticated()) {
      el.innerHTML = 'Bearer gateway (' + esc(authBaseLabel()) + '): <b>' + esc(AuthStore.state.user.username) + '</b> (' + esc(AuthStore.state.user.role) + ') · write ops require matching role — server returns 403 otherwise.';
    } else {
      el.textContent = 'Public read-only session — click Save/Delete to test 401 guard, or sign in first (anna / warden).';
    }
  }
  async function saveDetail() {
    if (!current) return;
    var updated = Object.assign({}, current, {
      title: $("dTitle").value.trim(),
      description: $("dDesc").value.trim(),
      updatedAt: new Date().toISOString()
    });
    try {
      await crudWrite("PUT", "update", updated, { id: current.id });
      var idx = records.findIndex(function (x) { return x.id === updated.id; });
      if (idx >= 0) records[idx] = updated;
      current = updated;
      renderGallery(); renderVerify(); openDetail(updated.id);
      showToast("Updated " + updated.id + " — PUT 200");
    } catch (e) {
      showToast("Update failed: " + e.message, true);
      if (e.status === 401) openAuthModal("Write rejected with HTTP 401 (missing/expired/revoked Bearer token). Please sign in.");
    }
  }
  async function deleteDetail() {
    if (!current) return;
    if (!confirm("Delete record " + current.id + "?\n\nThis calls DELETE on the Logic App and removes the Cosmos DB document.")) return;
    try {
      await crudWrite("DELETE", "remove", null, { id: current.id, recorderId: current.recorderId });
      records = records.filter(function (x) { return x.id !== current.id; });
      closeDetail();
      renderGallery(); renderVerify();
      showToast("Deleted — DELETE 200");
    } catch (e) {
      showToast("Delete failed: " + e.message, true);
      if (e.status === 401) openAuthModal("Delete rejected with HTTP 401. Only a logged-in warden can delete.");
    }
  }
  async function translateDetail() {
    if (!current) return;
    var text = ($("dDesc").value || "").trim() || current.title || "";
    if (!text) { showToast("Nothing to translate", true); return; }
    var box = $("dTranslated");
    box.classList.remove("hidden");
    box.textContent = "Translating…";
    try {
      var t = await translateText(text);
      box.innerHTML = '<span class="hint">Azure AI Translator → ' + esc((cfg.translator || {}).to || "zh-Hans") + '</span><br>' + esc(t);
    } catch (e) { box.textContent = "Translate failed: " + e.message; }
  }

  /* ----------------------------------------------------------- report flow */
  function setStep(name, state) {
    var li = document.querySelector('#reportSteps li[data-step="' + name + '"]');
    if (!li) return;
    li.classList.remove("active", "done", "fail");
    if (state) li.classList.add(state);
  }
  function resetSteps() {
    ["fuzz", "intent", "blob", "create"].forEach(function (n) { setStep(n, ""); });
  }
  function restoreDefaults() {
    var d = new Date(Date.now() - new Date().getTimezoneOffset() * 60000);
    $("fObserved").value = d.toISOString().slice(0, 16);
    $("gridResult").innerHTML = 'Grid reference: <b>—</b> <span class="hint">press the button; raw coordinates are not stored</span>';
  }
  async function onFuzzClick() {
    try {
      var g = await gridFuzz(parseFloat($("fLat").value), parseFloat($("fLng").value));
      $("gridResult").innerHTML = 'Grid reference: <b>' + esc(g.gridRef) + '</b> <span class="hint">computed by Azure Function grid-fuzz · raw coordinates are not stored</span>';
    } catch (e) { showToast(e.message, true); }
  }

  async function submitReport(ev) {
    ev.preventDefault();
    var btn = $("btnSubmit");
    btn.disabled = true;
    resetSteps();
    try {
      var recorderId = $("fRecorder").value;
      var sp = SPECIES.filter(function (s) { return s.code === $("fSpecies").value; })[0] || SPECIES[SPECIES.length - 1];
      var mediaType = $("fMediaType").value;
      var file = $("fFile").files[0] || null;
      var lat = parseFloat($("fLat").value);
      var lng = parseFloat($("fLng").value);
      if (isNaN(lat) || isNaN(lng)) throw new Error("Enter latitude and longitude first");

      /* 1 — grid fuzz via Azure Function */
      setStep("fuzz", "active");
      var g = await gridFuzz(lat, lng);
      setStep("fuzz", "done");
      $("gridResult").innerHTML = 'Grid reference: <b>' + esc(g.gridRef) + '</b> <span class="hint">computed by Azure Function grid-fuzz · raw coordinates are not stored</span>';

      var evidence = sp.sensitivityClass === "red";
      var blobInfo = null;

      if (file) {
        /* 2 — upload intent (SAS) via Logic App */
        setStep("intent", "active");
        var intent = await call("POST", resolveUrl("uploadIntent"), {
          fileName: file.name,
          contentType: file.type || "application/octet-stream",
          visibility: evidence ? "evidence" : "public"
        });
        var sasUrl = intent.sasUrl || intent.SasUrl || intent.sasuri || intent["SAS URL"] ||
          deepFind(intent, function (s) { return /^https?:\/\//i.test(s) && /[?&]sig=/.test(s); }) ||
          deepFind(intent, function (s) { return s.indexOf("/api/blob-put/") === 0; });
        var webUrl = intent.webUrl || intent.WebUrl || intent["Web URL"] ||
          deepFind(intent, function (s) { return /^https?:\/\//i.test(s) && !/[?&]sig=/.test(s); });
        var blobName = intent.blobName || intent.BlobName ||
          (sasUrl ? decodeURIComponent(sasUrl.split("?")[0].split("/").pop()) : file.name);
        if (!sasUrl) throw new Error("upload-intent did not return a SAS URL: " + JSON.stringify(intent).slice(0, 200));
        setStep("intent", "done");

        /* 3 — PUT the bytes straight to Blob storage */
        setStep("blob", "active");
        await call("PUT", sasUrl, file, {
          "x-ms-blob-type": "BlockBlob",
          "Content-Type": file.type || "application/octet-stream"
        });
        setStep("blob", "done");
        blobInfo = {
          container: evidence ? "evidence" : "public",
          name: blobName,
          contentType: file.type || "application/octet-stream",
          bytes: file.size,
          url: webUrl || ""
        };
      }

      /* 4 — create the metadata record via Logic App → Cosmos DB */
      setStep("create", "active");
      var now = new Date().toISOString();
      var observed = $("fObserved").value ? new Date($("fObserved").value).toISOString() : now;
      var doc = {
        id: "m-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 6),
        recorderId: recorderId,
        speciesCode: sp.code,
        speciesName: sp.name,
        sensitivityClass: sp.sensitivityClass,
        mediaType: mediaType,
        title: $("fTitle").value.trim() || (sp.name + " (" + mediaType + ")"),
        description: $("fDesc").value.trim(),
        observedAt: observed,
        county: $("fCounty").value.trim() || "Highland",
        gridRef: g.gridRef,
        gridPrecisionKm: 10,
        publication: { visibleTo: evidence ? "wardens" : "public", grid: g.gridRef },
        blob: blobInfo,
        verificationStatus: "unverified",
        retention: { class: evidence ? "sealed" : "standard" },
        createdAt: now,
        updatedAt: now
      };
      var created = await crudWrite("POST", "create", doc, {});
      setStep("create", "done");
      $("reportResult").textContent = JSON.stringify(created || doc, null, 2);
      showToast("Record " + doc.id + " created — POST 201");

      $("reportForm").reset();
      restoreDefaults();
      await fetchRecords();
    } catch (err) {
      var act = document.querySelector("#reportSteps li.active");
      if (act) { act.classList.remove("active"); act.classList.add("fail"); }
      $("reportResult").textContent = "ERROR: " + err.message;
      showToast("Failed: " + err.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  /* ------------------------------------------------------------- verify ops */
  async function verifyRecord(id, status) {
    var r = records.filter(function (x) { return x.id === id; })[0];
    if (!r) return;
    var updated = Object.assign({}, r, { verificationStatus: status, updatedAt: new Date().toISOString() });
    try {
      await crudWrite("PUT", "update", updated, { id: r.id });
      var idx = records.findIndex(function (x) { return x.id === id; });
      if (idx >= 0) records[idx] = updated;
      renderGallery(); renderVerify();
      showToast("Record " + id + " → " + status);
    } catch (e) { showToast("Failed: " + e.message, true); }
  }

  /* ------------------------------------------------------------------ chat */
  function addMsg(who, text) {
    var d = document.createElement("div");
    d.className = "msg " + who;
    d.textContent = text;
    $("chatLog").appendChild(d);
    $("chatLog").scrollTop = $("chatLog").scrollHeight;
    return d;
  }
  async function onChat(ev) {
    ev.preventDefault();
    var q = $("chatInput").value.trim();
    if (!q) return;
    $("chatInput").value = "";
    addMsg("user", q);
    var pending = addMsg("bot", "…");
    try {
      var a = await askHelper(q);
      var conf = Number(a.confidence || 0).toFixed(2);
      pending.innerHTML = esc(a.answer) + '<span class="conf">score ' + conf + (a.source ? ' · source: ' + esc(a.source) : '') + '</span>';
    } catch (e) {
      pending.textContent = "HIDE Helper error: " + e.message;
    }
    $("chatLog").scrollTop = $("chatLog").scrollHeight;
  }

  /* -------------------------------------------------------------- settings */
  function fillSettings() {
    var e = cfg.endpoints || {}, t = cfg.translator || {}, q = cfg.qna || {};
    ["create", "list", "get", "update", "remove", "uploadIntent"].forEach(function (k) {
      $("set_" + k).value = e[k] || "";
    });
    $("set_authBase").value = cfg.authBase || DEFAULT_AUTH_BASE;
    $("set_fnBase").value = cfg.functionBase || "";
    $("set_fnKey").value = cfg.functionKey || "";
    $("set_trKey").value = t.key || "";
    $("set_trRegion").value = t.region || "francecentral";
    $("set_trTo").value = t.to || "zh-Hans";
    $("set_qnaEndpoint").value = q.endpoint || "";
    $("set_qnaKey").value = q.key || "";
    $("set_qnaProject").value = q.projectName || "hide-helper";
    $("set_qnaDeployment").value = q.deploymentName || "production";
    $("cfgHint").textContent = isMock()
      ? "Current mode: LOCAL MOCK — no Logic App URLs configured yet; API calls go to the local mock backend on this origin."
      : "Current mode: AZURE — Logic App endpoint(s) configured.";
  }
  function refreshMode() {
    var b = $("modeBadge");
    if (isMock()) { b.textContent = "LOCAL MOCK"; b.className = "badge mock"; }
    else { b.textContent = "AZURE"; b.className = "badge azure"; }
  }
  function saveSettings() {
    var e = {};
    ["create", "list", "get", "update", "remove", "uploadIntent"].forEach(function (k) {
      e[k] = $("set_" + k).value.trim();
    });
    cfg.endpoints = e;
    cfg.authBase = $("set_authBase").value.trim() || DEFAULT_AUTH_BASE;
    AuthStore.loadForBackend();
    renderTabLocks();
    cfg.functionBase = $("set_fnBase").value.trim();
    cfg.functionKey = $("set_fnKey").value.trim();
    cfg.translator = {
      endpoint: "https://api.cognitive.microsofttranslator.com",
      key: $("set_trKey").value.trim(),
      region: $("set_trRegion").value.trim() || "francecentral",
      to: $("set_trTo").value.trim() || "zh-Hans"
    };
    cfg.qna = {
      endpoint: $("set_qnaEndpoint").value.trim(),
      key: $("set_qnaKey").value.trim(),
      projectName: $("set_qnaProject").value.trim() || "hide-helper",
      deploymentName: $("set_qnaDeployment").value.trim() || "production"
    };
    saveCfg();
    refreshMode();
    fillSettings();
    fetchRecords().catch(function (err) { showToast("Load failed: " + err.message, true); });
    showToast(isMock() ? "Saved — still LOCAL MOCK (create URL empty)" : "Saved — AZURE mode");
  }
  function resetSettings() {
    localStorage.removeItem(LS_KEY);
    cfg = loadCfg();
    refreshMode();
    fillSettings();
    fetchRecords().catch(function () { });
    showToast("Settings reset to config.js defaults");
  }

  /* ------------------------------------------------------------------ misc */
  var toastTimer = null;
  function showToast(msg, isErr) {
    var t = $("toast");
    t.textContent = msg;
    t.className = "toast" + (isErr ? " err" : "");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.add("hidden"); }, 4200);
  }
  function showView(name) {
    if (!canActivate(name)) return false;
    document.querySelectorAll("#tabs button").forEach(function (b) {
      b.classList.toggle("active", b.dataset.view === name);
    });
    document.querySelectorAll("section.view").forEach(function (s) {
      s.classList.toggle("active", s.id === "view-" + name);
    });
    if (name === "users") loadUsers();
    if (name === "verify") renderVerify();
    return true;
  }

  function bindEvents() {
    document.querySelectorAll("#tabs button").forEach(function (b) {
      b.addEventListener("click", function () { showView(b.dataset.view); });
    });
    $("toggleLog").addEventListener("click", function () { $("apiLog").classList.toggle("collapsed"); });
    $("logClear").addEventListener("click", function () { $("logRows").innerHTML = ""; logCount = 0; $("logCount").textContent = "0"; });

    $("galSearch").addEventListener("input", renderGallery);
    $("galSpecies").addEventListener("change", renderGallery);
    $("galRefresh").addEventListener("click", function () {
      fetchRecords().then(function () { showToast("Gallery refreshed — GET 200"); })
        .catch(function (e) { showToast("Load failed: " + e.message, true); });
    });
    $("galGrid").addEventListener("click", function (e) {
      var card = e.target.closest(".card");
      if (card) openDetail(card.dataset.id);
    });

    $("reportForm").addEventListener("submit", submitReport);
    $("btnFuzz").addEventListener("click", onFuzzClick);

    $("verifyRefresh").addEventListener("click", function () {
      fetchRecords().then(function () { showToast("Queue refreshed — GET 200"); })
        .catch(function (e) { showToast("Load failed: " + e.message, true); });
    });
    $("verifyList").addEventListener("click", function (e) {
      var btn = e.target.closest("button[data-act]");
      if (btn) { verifyRecord(btn.dataset.id, btn.dataset.act === "verify" ? "verified" : "rejected"); return; }
      var card = e.target.closest(".card");
      if (card) openDetail(card.dataset.id);
    });

    $("chatForm").addEventListener("submit", onChat);

    $("btnSaveCfg").addEventListener("click", saveSettings);
    $("btnResetCfg").addEventListener("click", resetSettings);

    $("modalClose").addEventListener("click", closeDetail);
    $("modal").addEventListener("click", function (e) { if (e.target === $("modal")) closeDetail(); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        if (!$("modal").classList.contains("hidden")) closeDetail();
        if (!$("authModal").classList.contains("hidden")) closeAuthModal();
      }
    });
    bindAuthEvents();
  }

  function init() {
    cfg = loadCfg();
    AuthStore.loadForBackend();
    AuthStore.subscribe(function () { renderUserArea(); });
    $("fRecorder").innerHTML = RECORDERS.map(function (r) {
      return '<option value="' + esc(r.id) + '">' + esc(r.name) + '</option>';
    }).join("");
    $("fSpecies").innerHTML = SPECIES.map(function (s) {
      return '<option value="' + esc(s.code) + '">' + esc(s.name) + ' · ' + esc(s.sensitivityClass) + '</option>';
    }).join("");
    $("galSpecies").innerHTML = '<option value="">All species</option>' + SPECIES.map(function (s) {
      return '<option value="' + esc(s.code) + '">' + esc(s.name) + '</option>';
    }).join("");
    $("fSpecies").value = "ROE_DEER";
    restoreDefaults();
    bindEvents();
    refreshMode();
    fillSettings();
    renderUserArea();
    if (AuthStore.state.token) refreshMe();
    fetchRecords().catch(function (e) { showToast("Load failed: " + e.message, true); });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
