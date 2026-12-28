# HIDE — Logic Apps REST API (5 Consumption Logic Apps) + CQA setup

The HIDE CRUD API is exposed by **five Consumption Logic Apps** in resource group `rg-hide-cw2`,
region **France Central** (the region the CW2 brief allows when the service is not available in
China/UK):

| Logic App (workflow) | Operation | Cosmos DB connector action |
|---|---|---|
| `hide-api-create` | Create (C) | `CreateDocument_V3` (`POST …/docs`) |
| `hide-api-list` | Retrieve all (R · RAI) | `QueryDocuments_V5` (`GET …/query?queryText=SELECT * FROM c`) |
| `hide-api-get` | Retrieve individual (R · RIPS) | `GetDocument_V2` (`GET …/docs/{id}` + partition-key header) |
| `hide-api-update` | Update (U · UIPS) | `ReplaceDocument_V2` (`PUT …/docs/{id}` + partition-key header) |
| `hide-api-delete` | Delete (D · DIPS) | `DeleteDocument_V2` (`DELETE …/docs/{id}` + partition-key header) |

Each workflow follows the Lab 6 / Lab 8 designer pattern:

```
manual HTTP Request trigger  →  Azure Cosmos DB (managed connector "documentdb")  →  Response (200/201, application/json)
```

Two more pieces complete the API and are **not** Logic Apps:

- **`upload-intent`** — Azure Function `func-hide-2612` (`POST /api/upload-intent`), returns a 15-minute,
  single-blob, write-only SAS URL; the browser then `PUT`s the file bytes straight to Blob storage.
- **`grid-fuzz`** — Azure Function `func-hide-2612` (`POST /api/grid-fuzz`), converts WGS84 lat/lng to a
  10 km British National Grid square server-side (raw coordinates never reach Cosmos DB).

## 1. Deployed resources (suffix `2612`, all in `rg-hide-cw2`, France Central)

| Resource | Name | Notes |
|---|---|---|
| Resource group | `rg-hide-cw2` | everything below lives here |
| Storage account | `sthide2612` | StorageV2, Standard_LRS, blob public access allowed; containers `public` (anonymous read), `evidence` (private), `$web` (static website) |
| Cosmos DB (NoSQL, serverless) | `cosmos-hide-2612` | database `hidedb`, container `hidemetadata`, partition key `/recorderId` |
| Function App (Python 3.11, Consumption, Linux) | `func-hide-2612` | routes `grid-fuzz`, `upload-intent` (SAS signed in-process with HMAC-SHA256 — stdlib only), `health` |
| API connection (managed connector) | `hide-cosmos-2612` | API `documentdb`, connection parameters **`databaseAccount`** = `cosmos-hide-2612`, **`accessKey`** = Cosmos primary key (camelCase — any other spelling makes the PUT fail with a bare `InternalServerError`) |
| Logic Apps | `hide-api-create`, `hide-api-list`, `hide-api-get`, `hide-api-update`, `hide-api-delete` | Consumption plan, HTTP Request trigger with `inputs.method` pinned per verb (POST / GET / GET / PUT / DELETE) |
| Translator | `tr-hide-2612` | kind `TextTranslation`, F0, region `francecentral` |
| Language (CQA) | `lang-hide-2612` | kind **`AIServices`**, S0 (Foundry multi-service account; `kind=Language` is refused on this student subscription in every region). Custom subdomain `lang-hide-2612.cognitiveservices.azure.com`; project `hide-helper`, deployment `production` |

## 2. How it was deployed (automated, reproducible)

Everything is scripted — no portal clicking is needed:

```
hide/cloudshell/deploy.sh            # one-shot: RPs, RG, storage + static website + CORS, Cosmos DB, Function zip,
                                     # Translator, Language (AIServices S0 + custom domain + data-plane role),
                                     # documentdb connection, 5 Logic Apps, frontend upload, config.js + status.json,
                                     # then cqa_setup.py (project + import + deploy + runtime self-test)
hide/cloudshell/gen.py               # generates the 5 workflow ARM payloads (wf_create.json … wf_delete.json)
hide/cloudshell/mkassets.py          # writes config.js (endpoints/keys) and status.json from the collected values
hide/cloudshell/refresh_assets.sh    # regenerates + publishes config.js / status.json on a deployed stack
hide/cloudshell/finish_live.sh       # patches an already deployed stack (new function zip, workflow verbs, CQA, config.js)
hide/cloudshell/create-resources.sh  # original bootstrap (kept for reference; deploy.sh supersedes it)
hide/cloudshell/cqa_setup.py         # creates project hide-helper, imports docs/qna-kb.tsv, deploys production, tests runtime
hide/cloudshell/qna-kb.tsv           # the 14 Q&A pairs (copy of hide/docs/qna-kb.tsv) shipped inside the kit
hide/cloudshell/hide-func.zip        # zipped hide/functions/hide-functions (function_app.py, host.json, requirements.txt)
hide/cloudshell/hide-frontend.zip    # zipped hide/frontend (static website content)
```

Run order:

1. Azure Cloud Shell (or any bash with Azure CLI) → upload the kit (`hide-deploy*.tar.gz` = the 9 files above) and
   `tar xzf ~/hide-deploy*.tar.gz -C ~/h2` → `cd ~/h2 && bash deploy.sh`.
2. `deploy.sh` records `~/status.json` (endpoints, function key, translator/language keys) and uploads it to the
   `public` container for one-shot retrieval — **delete both copies afterwards** (they contain keys).
3. `deploy.sh` then runs `python3 cqa_setup.py ~/status.json --tsv qna-kb.tsv --runtime-base https://francecentral.api.cognitive.microsoft.com`
   itself (REST authoring API 2023-04-01: `PATCH project` → `POST :import` → poll job → `PUT deployments/production`
   → poll job → runtime test). `cqa_setup.py` takes the Entra ID token from `az account get-access-token`
   (resource `https://cognitiveservices.azure.com`), see §5 for why a token + custom subdomain is required.
4. Live verification: `python hide/tests/live_api_test.py status.json` and
   `python hide/tests/live_ui_e2e.py status.json` (headless Edge through CDP).

### Cosmos DB managed connector — the exact operations used

API name `documentdb` (host `https://logic-apis-francecentral.azure-apim.net`, base path `/api/documentdb`),
connection parameters **`accountid`** (account name without `documents.azure.com`) and **`accesskey`**
(primary master key). All 25 operations were read from the connector swagger
(`GET …/managedApis/documentdb?export=true`). The workflow `path` is relative to
`/api/documentdb/{connectionId}`:

| Action | Method | Path (inside `inputs`) | Extras |
|---|---|---|---|
| Create document | `post` | `/v2/cosmosdb/@{encodeURIComponent('cosmos-hide-2612')}/dbs/@{encodeURIComponent('hidedb')}/colls/@{encodeURIComponent('hidemetadata')}/docs` | `body: "@triggerBody()"` |
| Query documents | `get` | `/v5/cosmosdb/…/dbs/…/colls/…/query` | `queries: {"queryText": "SELECT * FROM c"}` |
| Get document | `get` | `…/docs/@{encodeURIComponent(triggerOutputs()?['queries']?['id'])}` | `headers: {"x-ms-documentdb-raw-partitionkey": "@{concat('\"', triggerOutputs()?['queries']?['recorderId'], '\"')}"}` |
| Replace document | `put` | `…/docs/@{encodeURIComponent(triggerBody()?['id'])}` | same partition-key header from `triggerBody()?['recorderId']`; `body: "@triggerBody()"` |
| Delete document | `delete` | `…/docs/@{encodeURIComponent(triggerOutputs()?['queries']?['id'])}` | same partition-key header as Get |

`host` for every action:

```json
{ "connection": { "name": "@parameters('$connections')['documentdb']['connectionId']" } }
```

and the workflow's `$connections` parameter is bound in the ARM envelope
(`properties.parameters.$connections.value.documentdb = {connectionId, connectionName, id}`).

### Workflow definition — `hide-api-get` (full example)

```json
{
  "$schema": "https://schema.management.azure.com/providers/Microsoft.Logic/schemas/2016-06-01/workflowdefinition.json#",
  "contentVersion": "1.0.0.0",
  "parameters": { "$connections": { "defaultValue": {}, "type": "Object" } },
  "triggers": { "manual": { "type": "Request", "kind": "Http", "inputs": { "schema": {} } } },
  "actions": {
    "Get_document": {
      "runAfter": {},
      "type": "ApiConnection",
      "inputs": {
        "host": { "connection": { "name": "@parameters('$connections')['documentdb']['connectionId']" } },
        "method": "get",
        "path": "/v2/cosmosdb/@{encodeURIComponent('cosmos-hide-2612')}/dbs/@{encodeURIComponent('hidedb')}/colls/@{encodeURIComponent('hidemetadata')}/docs/@{encodeURIComponent(triggerOutputs()?['queries']?['id'])}",
        "headers": { "x-ms-documentdb-raw-partitionkey": "@{concat('\"', triggerOutputs()?['queries']?['recorderId'], '\"')}" }
      }
    },
    "Response_document": {
      "runAfter": { "Get_document": ["Succeeded"] },
      "type": "Response",
      "kind": "Http",
      "inputs": { "statusCode": 200, "headers": { "Content-Type": "application/json" }, "body": "@body('Get_document')" }
    }
  },
  "outputs": {}
}
```

The other four differ only in the trigger verb / action (see `gen.py`). The trigger is
`{"type": "Request", "kind": "Http", "inputs": {"method": "GET", "schema": {}}}` — without `method` a
Consumption Request trigger only accepts POST (`TriggerRequestMethodNotValid: expected 'POST' and actual 'GET'`).

- **create** — trigger `POST`; `Create_document` (`post`, `body: "@triggerBody()"`) → Response **201** `@triggerBody()`.
- **list** — trigger `GET`; `Query_documents` (`get`, `queryText: "SELECT * FROM c"`) → Response **200** `@body('Query_documents')`
  (the connector returns `{ "value": [ … ] }`; the front end accepts an array, `.documents`, `.value` or `.body`).
- **get** — trigger `GET`; `Get_document` (`get`, `…/docs/{id}`, partition-key header) → Response **200** `@body('Get_document')`.
- **update** — trigger `PUT`; `Replace_document` (`put`, `body: "@triggerBody()"`) → Response **200** `@triggerBody()`.
- **delete** — trigger `DELETE`; `Delete_document` (`delete`) → Response **200** `{ "deleted": "@{triggerOutputs()?['queries']?['id']}" }`.

## 3. Endpoint table (live values — also written to `config.js` of the deployed site)

| Operation | Logic App | Method | Request URL |
|---|---|---|---|
| Create | `hide-api-create` | POST | `https://prod-….francecentral.logic.azure.com/workflows/…/triggers/manual/paths/invoke?api-version=2016-06-01&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig=…` |
| Retrieve all | `hide-api-list` | GET | same shape |
| Retrieve individual | `hide-api-get` | GET | append `&id={id}&recorderId={recorderId}` |
| Update | `hide-api-update` | PUT | same shape (full document in body) |
| Delete | `hide-api-delete` | DELETE | append `&id={id}&recorderId={recorderId}` |
| Upload intent | Function `upload-intent` | POST | `https://func-hide-2612.azurewebsites.net/api/upload-intent?code=…` |
| Grid fuzz | Function `grid-fuzz` | POST | `https://func-hide-2612.azurewebsites.net/api/grid-fuzz?code=…` |
| Health | Function `health` | GET | `https://func-hide-2612.azurewebsites.net/api/health?code=…` |
| Translator | `tr-hide-2612` | POST | `https://api.cognitive.microsofttranslator.com/translate?api-version=3.0&from=en&to=zh-Hans` |
| HIDE Helper (CQA runtime) | `lang-hide-2612` | POST | `https://francecentral.api.cognitive.microsoft.com/language/:query-knowledgebases?projectName=hide-helper&deploymentName=production&api-version=2021-10-01` + `Ocp-Apim-Subscription-Key` (regional endpoint; the custom subdomain `https://lang-hide-2612.cognitiveservices.azure.com` is the authoring endpoint and takes an Entra ID bearer token) |

Trigger URLs are created by the platform at workflow creation; `deploy.sh` fetches them with
`POST …/workflows/{wf}/triggers/manual/listCallbackUrl?api-version=2016-06-01` and writes them into
`config.js` (`window.HIDE_CONFIG`) — the site therefore runs in **AZURE** mode with no manual Settings entry.
(The Settings tab still allows overriding any value in `localStorage`; "Reset to config.js defaults" restores.)

## 4. Manual portal equivalent (optional — if you prefer to build by hand)

The portal designer route is still valid:

1. Portal → **Create a resource** → **Logic App** (Consumption) → name `hide-api-…`, RG `rg-hide-cw2`, France Central.
2. **Logic app designer** → Blank → trigger **Request** → *When an HTTP request is received* (method POST/GET/PUT/DELETE as above).
3. Add action → **Azure Cosmos DB** → sign in → pick `cosmos-hide-2612` → action from the table in §0:
   - Create / Update: **Create or update document (V2)**, Document = `triggerBody()`.
   - List: **Get documents (V2)**, Query = `SELECT * FROM c`.
   - Get: **Get document (V2)**, Document ID = `triggerOutputs()?['queries']?['id']`, Partition key = `triggerOutputs()?['queries']?['recorderId']`.
   - Delete: **Delete document (V2)**, same two fields.
4. Add action → **Response** → status 200/201, header `Content-Type: application/json`, body as in §2.
5. Save → open trigger → copy **HTTP URL** → paste in the app's **Settings** tab if not using `deploy.sh`.
6. Check **Overview → Run history**: green ticks for trigger + Cosmos action + Response.

Notes on the portal-built version:

- Storage CORS (`PUT,GET,HEAD,OPTIONS` from `*`, headers `*`) is applied by `deploy.sh`
  (`az storage cors add`); add it by hand under Storage → **Resource sharing (CORS)** if building manually.
- `GET` on a missing id makes the Cosmos action fail with 404, so the workflow run fails and the caller
  receives a 5xx (the front end only calls get for ids it already listed).
- Function App settings required for the zip deployment: `SCM_DO_BUILD_DURING_DEPLOYMENT=true`, `ENABLE_ORYX_BUILD=true`.

## 5. Custom Question Answering — "HIDE Helper" (advanced feature)

Project `hide-helper`, deployment `production`, resource `lang-hide-2612`, language `en`.

**Account kind — why `AIServices`:** the subscription refuses `kind=Language` everywhere:
`az cognitiveservices account create --kind Language` in francecentral → `InvalidApiSetId: The account type
'Language' is either invalid or unavailable in given region`, and the same REST PUT in westeurope / northeurope /
uksouth / eastus2 / swedencentral → `Forbidden RequestDisallowedByAzure` (subscription region policy). What works is
the Foundry multi-service account, which includes Custom Question Answering:

```
PUT …/Microsoft.CognitiveServices/accounts/lang-hide-2612?api-version=2024-10-01
{"location":"francecentral","kind":"AIServices","sku":{"name":"S0"},"properties":{}}
az cognitiveservices account update -n lang-hide-2612 -g rg-hide-cw2 --custom-domain lang-hide-2612   # ~1 min
az role assignment create --assignee <upn> --role "Cognitive Services Language Owner" \
    --scope /subscriptions/<sub>/resourceGroups/rg-hide-cw2/providers/Microsoft.CognitiveServices/accounts/lang-hide-2612
```

**Auth split on an `AIServices` account (all observed live):**

| Call | Endpoint | Auth | Result |
|---|---|---|---|
| Authoring (`/language/authoring/…`) | regional, account key | `Ocp-Apim-Subscription-Key` | 401 invalid subscription key / wrong API endpoint |
| Authoring | regional or `services.ai.azure.com`, Entra ID token | `Authorization: Bearer …` | 400 "Please provide a custom subdomain for token authentication" |
| Authoring | custom subdomain `lang-hide-2612.cognitiveservices.azure.com`, account key | key | 401 |
| Authoring | custom subdomain, Entra ID token (audience `https://cognitiveservices.azure.com`) | Bearer | 200 — provided the user holds the data-plane role above |
| Runtime (`/language/:query-knowledgebases`) | regional `https://francecentral.api.cognitive.microsoft.com` | key | 200 with answers (404 `ProjectNotFound` before the project exists) |

**Automated (used):** `hide/cloudshell/cqa_setup.py` reads the token from `az account get-access-token --resource
https://cognitiveservices.azure.com/` (or `--token` / `$CQA_TOKEN`; `--no-aad` falls back to the key) and calls the
authoring REST API (`api-version=2023-04-01`) on the custom subdomain `languageAuthoring` URL of `status.json`:

1. `PATCH {authoring}/language/authoring/query-knowledgebases/projects/hide-helper?api-version=2023-04-01`
   body `{"description": …, "language": "en", "multilingualResource": false, "settings": {"defaultAnswer": …}}`.
2. `POST {authoring}/language/authoring/query-knowledgebases/projects/hide-helper/:import?api-version=2023-04-01`
   body `{"assets": {"qnas": [{"id": 1, "answer": …, "questions": [question], "source": "hidesite", "sourceDisplayName": "HIDE knowledge base", "metadata": {"topic": "hide"}}], "synonyms": [{"alterations": […]}]}}`
   → `202 Accepted` + `Operation-Location` → poll `GET {Operation-Location}` until `"status": "succeeded"`.
3. `PUT {authoring}/language/authoring/query-knowledgebases/projects/hide-helper/deployments/production?api-version=2023-04-01`
   → `202` + `Operation-Location` → poll until `"status": "succeeded"`.
4. Runtime check: `POST {runtime}/language/:query-knowledgebases?projectName=hide-helper&deploymentName=production&api-version=2021-10-01`
   (`--runtime-base`, default regional endpoint; on 401 it retries on `https://{region}.api.cognitive.microsoft.com`)
   header `Ocp-Apim-Subscription-Key`, body `{"question": …, "top": 1, "scoreThreshold": 0.0, "includeUnstructuredSources": true}`
   → `answers[0].answer / .score / .source`. The working base is saved to `cqa_result.json` (`runtimeBase`) and becomes
   `languageEndpoint` in `status.json` / `qna.endpoint` in `config.js`.

The 14 Q&A pairs in `hide/docs/qna-kb.tsv` are the single source of truth (edit the TSV, re-run `cqa_setup.py`).
CORS on both bases allows any origin and the `ocp-apim-subscription-key` + `content-type` headers, so the static
site can call the runtime API directly from the browser.

**Manual alternative (Language Studio):**

1. https://language.cognitive.azure.com → select `lang-hide-2612` → **Custom question answering** → **Create a project**:
   name `hide-helper`, language English, answer retrieval *Off*.
2. **Manage sources** → **+ Add source** → File → `hide/docs/qna-kb.tsv` → source name `hidesite` → wait for ingestion.
3. **Deploy project** → deployment `production` → wait for *Deployment complete*.
4. Keys: `azure cognitiveservices account keys list -n lang-hide-2612 -g rg-hide-cw2 --query key1 -o tsv`
   (portal: `lang-hide-2612` → **Keys and Endpoint**).

## 6. Azure AI Translator — "Translate description" (advanced feature)

Resource `tr-hide-2612` (kind `TextTranslation`, F0, `francecentral`). The browser calls

```
POST https://api.cognitive.microsofttranslator.com/translate?api-version=3.0&from=en&to=zh-Hans
Ocp-Apim-Subscription-Key: <key1 of tr-hide-2612>
Ocp-Apim-Subscription-Region: francecentral
Content-Type: application/json

[{ "Text": "…description…" }]
```

The key/region/target language are in `config.js` (`translator` block) written by `mkassets.py`.

## 7. Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Workflow run history shows `ApiConnection` failed with 401/403 | Connection `hide-cosmos-2612` has a stale key: `az cosmosdb keys list -n cosmos-hide-2612 -g rg-hide-cw2 --query primaryMasterKey -o tsv` and re-`PUT` the connection `parameterValues.accessKey` (camelCase, with `databaseAccount`). |
| `TriggerRequestMethodNotValid: expected 'POST' and actual 'GET'` | The Request trigger has no `inputs.method` → PUT the workflow from `gen.py` (pins POST/GET/GET/PUT/DELETE). |
| `No module named 'azure.storage'` from `upload-intent` | The Oryx pip build did not run; the function no longer depends on `azure-storage-blob` — the SAS is signed with `hmac`/`hashlib` from the standard library, so redeploying the zip is enough. |
| `GET` on a missing id returns 5xx | Cosmos Get returns 404 → workflow fails (`502 NoResponse`); expected (see §4). |
| `PUT`/`DELETE` returns 400 "partition key" | Partition-key header must be the JSON-quoted value: `"rec-anna"` (the workflow does `concat('"', recorderId, '"')`). |
| Function 404 after zip deploy | Remote build still running (Oryx) — wait 1–2 min; check `SCM_DO_BUILD_DURING_DEPLOYMENT=true`. |
| `az cognitiveservices account create --kind Language` → `InvalidApiSetId` / `RequestDisallowedByAzure` | `kind=Language` is blocked on this subscription in every region → use `kind=AIServices`, S0 via REST 2024-10-01 (see §5). |
| CQA authoring 400 "Please provide a custom subdomain for token authentication" | `az cognitiveservices account update -n lang-hide-2612 -g rg-hide-cw2 --custom-domain lang-hide-2612` and use `https://lang-hide-2612.cognitiveservices.azure.com`. |
| CQA authoring 401 `PermissionDenied … lacks the required data action …/projects/write` | The Entra ID user needs the data-plane role: `az role assignment create --assignee <upn> --role "Cognitive Services Language Owner" --scope …/accounts/lang-hide-2612`; allow a few minutes for RBAC propagation. |
| CQA runtime 401 on the custom subdomain | Use the regional base `https://francecentral.api.cognitive.microsoft.com` with `Ocp-Apim-Subscription-Key` (that is what `languageEndpoint` / `qna.endpoint` point to). |
| `az storage account create` → `SubscriptionNotFound` | Resource providers not registered on the student subscription — `deploy.sh` runs `az provider register -n Microsoft.Storage|Web|DocumentDB|CognitiveServices|Logic|Insights` until `Registered`. |
| Upload PUT fails with a CORS error in the browser console | Storage account → **Resource sharing (CORS)** → Blob → allow `PUT`, origins `*`, headers `*`. |
| Upload PUT returns 403 | SAS expired (15 min) or wrong container — submit again. |
| Frontend badge still says LOCAL MOCK | `config.js` has no `endpoints.create` (deploy step 8 failed) → check `~/status.json` note. |
| HIDE Helper answers "could not find that" / 401 | Run `cqa_setup.py` (project/deployment missing) or check the key in `config.js`. |
