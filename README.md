# HIDE — Habitat Image and Data Exchange (COM682 Cloud Native Development, CW2)

Live Azure implementation of the CW1 habitat-sighting design, plus **self-built Bearer JWT authentication and role-based access control (RBAC)** backed by both a **local Flask backend** and an **Azure Function backend** sharing the same Cosmos DB / Logic Apps data layer.

**Live front end:** <https://sthide2612.z28.web.core.windows.net/> · **Azure region:** France Central (`rg-hide-cw2`)

**GitHub repo:** <https://github.com/ZirunWang-HIDE/hide-cw2> · **Azure DevOps project:** <https://dev.azure.com/hide-cw2-zirun/HIDE-CW2> · **Pipeline `HIDE-Frontend-CI`:** <https://dev.azure.com/hide-cw2-zirun/HIDE-CW2/_build?definitionId=1> (successful build **#2** with published `hide-frontend` artifact and green bonus `$web` deploy)

> **No secrets are committed to this repository.** `hide/frontend/config.js` is an empty template; the live site is configured by `cloudshell/mkassets.py` writing `config.js` directly to the `$web` container (and the pipeline deliberately never overwrites the live `config.js` with the template). Logic App SAS URLs, Function keys and cognitive-service keys live only in Azure App Settings and local uncommitted files.

---

## 1. Repository layout

| Path | Contents |
|---|---|
| `hide/frontend/` | Single-page app (`index.html`, `styles.css`, `app.js`, `config.js` template, `build.js`) — Gallery, Report, Verification, HIDE Helper, Users admin, Settings, live API activity log |
| `hide/auth_backend/` | Local **Flask** backend (`app.py`, `auth_core.py`, `requirements.txt`, `logic_urls.example.json`, `start_auth_backend.bat`) with SQLite persistence |
| `hide/functions/hide-functions/` | Python v2 **Azure Function** (`function_app.py`, `auth_core.py`) hosting `grid-fuzz`, `upload-intent` and the **cloud mirror of the auth gateway** (user store persisted in private Blob container `authstate/auth_users.json`) |
| `hide/pipeline/azure-pipelines.yml` | Azure DevOps YAML pipeline (GitHub trigger) — validate + stamp build + zip artifact `hide-frontend` + bonus deploy to `$web` |
| `hide/cloudshell/` | Repeatable provisioning kit: `deploy.sh`, `gen.py` (5 Logic App ARM workflows), `mkassets.py`, `cqa_setup.py` (CQA project + QnA import + deploy), `qna-kb.tsv` |
| `hide/database/` | Cosmos DB sample document + CW1 SQL schema kept for reference |
| `hide/logicapp/README.md` | Logic Apps REST API connector/workflow documentation |
| `hide/tests/` | `auth_api_test.py` (29 assertions on local Flask + cloud Function), `auth_ui_e2e.py` (19 browser E2E assertions), `live_api_test.py`, mock tests |
| `hide/docs/angular-auth-reference/` | Angular TypeScript reference files matching the Flask Bearer API (`auth.service.ts`, `auth.interceptor.ts`, `auth.store.ts`, `auth.guard.ts`, `app.routes.ts`) |
| `hide/serve_local_demo.py`, `hide/start_local_demo.bat` | One-click local demo (`127.0.0.1:8080` front end + `127.0.0.1:5000` Flask backend) |

---

## 2. Azure architecture

```
Browser (Edge)
  ├─ GET static site ────────────────▶ Blob static website ($web, sthide2612)
  ├─ GET list / get (public reads) ─▶ Logic Apps hide-api-list / hide-api-get ─▶ Cosmos DB hidemetadata
  ├─ login/register/logout/users ───▶ Auth gateway (local Flask 127.0.0.1:5000  OR  Function func-hide-2612)
  │                                     PBKDF2 password hash + JWT HS256 + jti revocation list
  ├─ Bearer POST/PUT/DELETE /records▶ Auth gateway (RBAC check) ─▶ Logic Apps create / update / delete ─▶ Cosmos DB
  ├─ Report location ──────────────▶ Function /api/grid-fuzz ──▶ 10 km grid square (raw lat/lng never stored)
  ├─ Photo upload ─────────────────▶ Function /api/upload-intent (15-min write-only SAS) ─▶ PUT Blob storage
  ├─ Translate description ────────▶ Azure AI Translator (tr-hide-2612, F0)
  └─ HIDE Helper Q&A ──────────────▶ Azure AI Language Custom Question Answering (lang-hide-2612 + srch-hide-2612)
```

---

## 3. Full CRUD REST hosted via Logic Apps (5 Consumption workflows)

All five workflows use an HTTP `Request` trigger with `inputs.method` pinned to its verb, an Azure Cosmos DB connector action (`hide-cosmos-2612`), and a `Response` action. Trigger URL shape:

`https://<workflow-host>.francecentral.logic.azure.com/workflows/<id>/triggers/manual/paths/invoke?api-version=2016-06-01&sp=...&sv=1.0&sig=<SAS signature>` (exact live URIs are shown in the video, the Logic Apps portal trigger panels, and the front-end **API activity log**).

| Brief requirement | Method | Logic App | Backend action |
|---|---|---|---|
| Create (C) | `POST` | `hide-api-create` | `CreateDocument_V3` → Cosmos DB |
| Retrieve all (R · RAI) | `GET` | `hide-api-list` | `QueryDocuments_V5` (`SELECT * FROM c`) |
| Retrieve individual (R · RIPS) | `GET` | `hide-api-get` (`?id=...&recorderId=...`) | `GetDocument_V2` (partition key `/recorderId`) |
| Update (U · UIPS) | `PUT` | `hide-api-update` | `ReplaceDocument_V2` |
| Delete (D · DIPS) | `DELETE` | `hide-api-delete` (`?id=...&recorderId=...`) | `DeleteDocument_V2` |

**Why writes go through the auth gateway:** `POST`/`PUT`/`DELETE` from the UI attach `Authorization: Bearer <jwt>` to `/records` on the gateway, which validates JWT + role permissions and then calls the corresponding Logic App server-side. This prevents anonymous/unprivileged users from invoking create/update/delete even though the 5 Logic App SAS URLs themselves also work directly in Postman. Public reads (`GET` list/individual) call the Logic App URLs directly, so all five Logic App URIs appear in network traces and the API log.

---

## 4. Self-built authentication, RBAC and state sharing (Bearer + Flask / Function)

- **Bearer tokens:** HS256 JWT (`sub`, `role`, `jti`, `iat`, `exp`, 12 h TTL). Passwords stored only as salted **PBKDF2-HMAC-SHA256** (120,000 iterations) hashes.
- **Registration:** public self-registration allows `viewer` or `recorder` only (self-assigning `warden` returns **403**).
- **Logout & revocation:** `POST /api/auth/logout` records the token's `jti` in a server-side revocation list; subsequent requests with that token return **401** (verified by automated tests).
- **User management (`warden` only):** list users, create accounts of any role, promote/demote roles (`PATCH /users/<name>`), enable/disable accounts, delete accounts (guards against deleting yourself or the last active warden).
- **CRUD permission matrix:**

| Permission | `viewer` | `recorder` | `warden` |
|---|:---:|:---:|:---:|
| Read gallery / detail / search (`read`) | ✓ | ✓ | ✓ |
| Create sighting (`create` / `upload`) | — | ✓ | ✓ |
| Update sighting text/media (`update`) | — | ✓ | ✓ |
| Change `verificationStatus` / verify queue (`verify`) | — | — (403) | ✓ |
| Delete record (`delete`) | — (403) | — (403) | ✓ |
| User management tab & `/users` API (`manageUsers`) | — | — | ✓ |
| Settings tab (`manageUsers`) | — | — | ✓ |

**Demo accounts** (seeded on both local Flask and cloud Function backends):

| Username | Password | Role | Display name |
|---|---|---|---|
| `warden` | `Warden123!` | `warden` | Tom — Warden |
| `anna` | `Anna123!` | `recorder` | Anna — Volunteer recorder |
| `viewer` | `Viewer123!` | `viewer` | Public Viewer |

The login dialog also offers **one-click demo login buttons** and a **backend selector** (`Cloud Function` gateway vs `Local Flask 127.0.0.1:5000`), so the same UI can demonstrate both backends on camera.

### Angular / Pinia concept mapping

The front end is a dependency-free vanilla JS SPA (matching the CW1 static hosting constraint) implementing the exact same architectural pattern requested in the brief. Direct Angular equivalents are in `hide/docs/angular-auth-reference/`:

| Angular / Flask reference concept | Live implementation in `hide/frontend/app.js` & `hide/auth_backend/` |
|---|---|
| `AuthService` (`auth.service.ts`) | `doLogin`, `doLogout`, `refreshMe`, `loadUsers` and the user-admin handlers |
| `auth.interceptor.ts` attaching `Authorization: Bearer` | `authFetch(method, path, body)` attaches `Authorization: Bearer <token>` and clears session on 401 |
| Pinia store (`auth.store.ts` — state + getters + reactivity) | `AuthStore` object (`state {token, user}`, `subscribe`/`_notify`, `hasPermission`, `updateUser`) persisted per backend in `localStorage` |
| Route guard `canActivate` (`auth.guard.ts`) | `canActivate(view)` + `ROUTE_PERMISSIONS` blocks guarded tabs, remembers `pendingView` and opens login (or 403 explanation) |
| Flask Blueprint `/api/auth/*`, `/api/users`, `/api/records` | `AuthService.handle()` in `auth_core.py` (shared verbatim by Flask `app.py` and Azure Function `function_app.py`) |

---

## 5. Advanced features (3 working, all demonstrated)

1. **Azure Functions (`func-hide-2612`)** — Python HTTP-triggered functions: `POST /api/grid-fuzz` (WGS84 lat/lng → 10 km National Grid square server-side; exact coordinates never stored) and `POST /api/upload-intent` (HMAC-SHA256 15-minute, single-blob, write-only SAS URL for direct browser → Blob upload). The Function App also hosts the cloud auth gateway.
2. **Custom Question Answering (Azure AI Language)** — Project `hide-helper` deployed to `production` with 14 QnA pairs (`cloudshell/qna-kb.tsv`) backed by Azure Search Free `srch-hide-2612`. The **HIDE Helper** tab answers natural-language questions and displays the model `score` (confidence).
3. **Azure AI Translator (`tr-hide-2612`)** — Translates sighting descriptions (`en` → `zh-Hans` by default) in the detail dialog.

---

## 6. CI/CD — GitHub → Azure DevOps Pipelines

The pipeline is connected to this GitHub repository via the `hide-github-pat` GitHub service connection and runs on the Azure Pipelines `ubuntu-latest` Microsoft-hosted pool (Run button in the DevOps UI or queued via the Builds REST API; YAML `trigger:` block for `main` / `hide/frontend/*` is included in the file for push CI where OAuth CI is enabled):

1. Checks out the repo and validates `index.html`, `styles.css`, `app.js`, `config.js`.
2. Stamps `build.js` with `Build.BuildId`, commit SHA and UTC build time.
3. Packages `hide-frontend.zip` and publishes the **`hide-frontend`** pipeline artifact.
4. **Bonus step:** deploys the zip to the static website `$web` container using a secret pipeline variable `storageKey` (storage account key, never committed to Git), removing the template `config.js` from staging so the live Azure-generated `config.js` (containing SAS URLs and cognitive-service keys) is never overwritten. If `storageKey` is not defined, the bonus step is skipped gracefully after the artifact is published.

---

## 7. Running locally

### 7.1 Local Flask backend (talks to the real Logic Apps + Cosmos DB)

```bash
cd hide/auth_backend
pip install -r requirements.txt
# Put your 5 Logic App trigger URLs into logic_urls.json (copy from logic_urls.example.json)
python app.py --host 127.0.0.1 --port 5000
```

`python auth_api_test.py` in `hide/tests/` runs 29 API assertions against both `http://127.0.0.1:5000/api` and the cloud Function gateway (and CORS preflight).

### 7.2 One-click local demo (avoids Chromium Local Network Access prompts)

Opening a **public HTTPS** site that calls `http://127.0.0.1` triggers Chromium's *Local network access* permission prompt (user must click **Allow** in the browser address-bar prompt, and Private Network Access headers are already handled by `app.py`). For a zero-prompt demo, run both servers on loopback:

- On Windows, double-click `hide/start_local_demo.bat` (or run `python serve_local_demo.py --status <path-to-private-status.json>`).
- Front end: `http://127.0.0.1:8080/` (dynamically serves `config.js` with `authBase = http://127.0.0.1:5000/api` and the real Azure endpoints; nothing secret is written to disk or committed).
- In the UI's login modal dropdown or **Settings → Auth base URL**, you can switch back to `https://func-hide-2612.azurewebsites.net/api` live to compare local vs cloud auth.

### 7.3 Local mock mode (no Azure needed)

`python tests/mock_server.py --reset` serves a self-contained mock backend on `http://127.0.0.1:8787/`.

---

## 8. Deviations from CW1 design (briefly)

| CW1 design | CW2 implementation | Why |
|---|---|---|
| Azure SQL relational store (Record/Media/Audit…) + Cosmos | **Cosmos DB only** (`hidemetadata`, partition key `/recorderId`) | CW2 brief explicitly allows SQL **or** Cosmos; SQL DDL kept in `database/sql-schema-cw1-reference.sql` |
| API-key recorder identity (`apiKeyHash`) | **Bearer JWT + server-side RBAC** (`viewer` / `recorder` / `warden`) + Logic App SAS protection on gateway writes | Stronger user management and CRUD permission control; seeded demo identities |
| Verified-record 409 lock / 423 retention lock / audit table | `verificationStatus` + `retention.class` fields; warden-only verification permission enforced in gateway | Simplified for 5-minute demo scope; verification state changes restricted to wardens |
| Upload-intent via Logic App + Blob connector | `upload-intent` hosted on the Azure Function App (15-min SAS via HMAC-SHA256) | Blob connector SAS action unavailable in France Central on this student subscription; functionally equivalent |
| CQA standalone Language SKU | Multi-service `AIServices` account (`lang-hide-2612`) + Search Free `srch-hide-2612` | Student subscription rejects standalone `kind=Language`; CQA fully working |
