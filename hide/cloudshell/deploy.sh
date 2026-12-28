#!/usr/bin/env bash
# =============================================================================
# HIDE CW2 - one-shot deployment (France Central), run inside Azure Cloud Shell.
# Everything is created with ARM / az CLI; any failure is written to status.json.
# =============================================================================
set -uo pipefail

RG="rg-hide-cw2"
LOC="francecentral"
SUFFIX="2612"
SUB="028d43b2-50fe-4276-9cc3-58e789681e45"

ST="sthide${SUFFIX}"
COSMOS="cosmos-hide-${SUFFIX}"
FUNC="func-hide-${SUFFIX}"
TR="tr-hide-${SUFFIX}"
LANG="lang-hide-${SUFFIX}"
CONN="hide-cosmos-${SUFFIX}"
WORK="$HOME/h2"
SITE="$HOME/site"

export RG LOC SUFFIX SUB ST COSMOS FUNC TR LANG CONN SITE
export FN_KEY="" TR_KEY="" LANG_KEY="" WEB_URL="" BLOB_URL=""
export URL_CREATE="" URL_LIST="" URL_GET="" URL_UPDATE="" URL_DELETE=""
export HEALTH_OK="no" STEP_NOTE="running"

mkdir -p "$SITE"
cd "$WORK" || exit 1

log() { echo "[$(date -u +%H:%M:%S)] $*"; }

finalize() {
  log "finalize: STEP_NOTE=$STEP_NOTE"
  python3 "$WORK/mkassets.py" || log "mkassets failed"
  log "finalize done (status.json stays private in $HOME, never uploaded)"
}
trap finalize EXIT

az config set extension.use_dynamic_install=yes_without_prompt -o none 2>/dev/null || true
az config set extension.dynamic_install_allow_preview=true -o none 2>/dev/null || true

# ---- 0. subscription + resource-provider registration -----------------------
az account set -s "$SUB" 2>/dev/null
log "account: $(az account show --query name -o tsv 2>&1)"

ensure_rp() {
  ns="$1"
  st="$(az provider show -n "$ns" --subscription "$SUB" --query registrationState -o tsv 2>/dev/null || true)"
  if [ "$st" != "Registered" ]; then
    log "registering $ns (state=$st)"
    az provider register -n "$ns" --subscription "$SUB" -o none 2>/dev/null || true
    for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25; do
      sleep 4
      st="$(az provider show -n "$ns" --subscription "$SUB" --query registrationState -o tsv 2>/dev/null || true)"
      [ "$st" = "Registered" ] && break
    done
  fi
  log "rp $ns: $st"
}
for ns in Microsoft.Storage Microsoft.Web Microsoft.DocumentDB Microsoft.CognitiveServices Microsoft.Logic Microsoft.Insights; do
  ensure_rp "$ns"
done

# ---- 1. resource group ------------------------------------------------------
if az group create -n "$RG" -l "$LOC" -o none; then log "rg ok"; else STEP_NOTE="rg failed"; exit 1; fi

# ---- 2. storage account: static website + containers + CORS -----------------
if az storage account show -n "$ST" -g "$RG" -o none 2>/dev/null; then log "storage exists"; else if az storage account create -n "$ST" -g "$RG" -l "$LOC" --sku Standard_LRS --kind StorageV2 --allow-blob-public-access true --min-tls-version TLS1_2 -o none; then log "storage ok"; else STEP_NOTE="storage create failed"; exit 1; fi; fi
az storage blob service-properties update --account-name "$ST" --static-website --index-document index.html --404-document index.html -o none && log "static website ok" || log "!! static website failed"
az storage container create --account-name "$ST" -n public --public-access blob -o none && log "container public ok" || log "!! container public failed"
az storage container create --account-name "$ST" -n evidence --public-access off -o none && log "container evidence ok" || log "!! container evidence failed"
az storage cors add --account-name "$ST" --services b --methods PUT GET HEAD OPTIONS --origins '*' --allowed-headers '*' --exposed-headers '*' --max-age 3600 -o none && log "cors ok" || log "!! cors failed"

# ---- 3. Cosmos DB for NoSQL (serverless) ------------------------------------
if az cosmosdb show -n "$COSMOS" -g "$RG" -o none 2>/dev/null; then log "cosmos exists"; else if az cosmosdb create -n "$COSMOS" -g "$RG" --locations regionName="$LOC" --capabilities EnableServerless -o none; then log "cosmos ok"; else STEP_NOTE="cosmos create failed"; exit 1; fi; fi
az cosmosdb sql database create -a "$COSMOS" -g "$RG" -n hidedb -o none && log "cosmos db ok" || log "!! cosmos db failed"
az cosmosdb sql container create -a "$COSMOS" -g "$RG" -d hidedb -n hidemetadata -p /recorderId -o none && log "cosmos container ok" || log "!! cosmos container failed"

# ---- 4. Function App (Python 3.11, Consumption) + code ----------------------
if az functionapp show -g "$RG" -n "$FUNC" -o none 2>/dev/null; then log "func app exists"; else if az functionapp create -g "$RG" -n "$FUNC" --storage-account "$ST" --consumption-plan-location "$LOC" --runtime python --runtime-version 3.11 --functions-version 4 --os-type Linux -o none; then log "func app ok"; else STEP_NOTE="functionapp create failed"; exit 1; fi; fi
az functionapp config appsettings set -g "$RG" -n "$FUNC" --settings SCM_DO_BUILD_DURING_DEPLOYMENT=true ENABLE_ORYX_BUILD=true -o none && log "func settings ok" || log "!! func settings failed"
if az functionapp deployment source config-zip -g "$RG" -n "$FUNC" --src "$WORK/hide-func.zip" -o none; then log "func zip deployed"; else log "!! func zip deploy failed"; fi
FN_KEY="$(az functionapp keys list -g "$RG" -n "$FUNC" --query functionKeys.default -o tsv 2>/dev/null)"
export FN_KEY
log "fn key length: ${#FN_KEY}"

for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
  H="$(curl -s -m 20 "https://${FUNC}.azurewebsites.net/api/health?code=${FN_KEY}" || true)"
  log "health try $i: ${H:0:120}"
  case "$H" in *'"ok"'*) HEALTH_OK="yes"; break;; esac
  sleep 10
done
export HEALTH_OK

# ---- 5. Azure AI Translator (F0) + Azure AI Language (F0, CQA) --------------
if az cognitiveservices account show -n "$TR" -g "$RG" -o none 2>/dev/null; then log "translator exists"; else if az cognitiveservices account create -n "$TR" -g "$RG" -l "$LOC" --kind TextTranslation --sku F0 --yes -o none; then log "translator ok"; else log "!! translator create failed"; fi; fi
LANG_LOC="$LOC"
if az cognitiveservices account show -n "$LANG" -g "$RG" -o none 2>/dev/null; then log "language exists"; else
  # The student subscription refuses accounts of kind "Language" (InvalidApiSetId in francecentral,
  # RequestDisallowedByAzure in every other region), so we provision the Foundry multi-service
  # account instead (kind AIServices, S0 - F0 is not offered for AIServices). It includes
  # Custom Question Answering, which is all the app needs.
  printf '{"location":"%s","kind":"AIServices","sku":{"name":"S0"},"properties":{}}' "$LOC" > "$WORK/lang.json"
  if az rest --method put --uri "https://management.azure.com/subscriptions/${SUB}/resourceGroups/${RG}/providers/Microsoft.CognitiveServices/accounts/${LANG}?api-version=2024-10-01" --body @"$WORK/lang.json" -o none 2>/dev/null; then log "language ok (AIServices S0, $LOC)"; else log "!! language create failed"; fi
fi
# Custom subdomain: required for Entra ID token auth on the CQA authoring API (takes ~1 min to resolve).
if [ "$(az cognitiveservices account show -n "$LANG" -g "$RG" --query properties.customSubDomainName -o tsv 2>/dev/null)" != "$LANG" ]; then
  az cognitiveservices account update -n "$LANG" -g "$RG" --custom-domain "$LANG" -o none 2>/dev/null && log "custom domain ok" || log "!! custom domain failed"
fi
# Data-plane role: on an AIServices account the authoring API rejects the account key, so the
# signed-in user needs "Cognitive Services Language Owner" on the account to import/deploy the KB.
UPN="$(az ad signed-in-user show --query userPrincipalName -o tsv 2>/dev/null || true)"
if [ -n "$UPN" ]; then
  if az role assignment create --assignee "$UPN" --role "Cognitive Services Language Owner" --scope "/subscriptions/${SUB}/resourceGroups/${RG}/providers/Microsoft.CognitiveServices/accounts/${LANG}" -o none 2>/dev/null; then
    log "cqa role ok ($UPN)"; sleep 45
  else
    log "cqa role: az role assignment create returned non-zero (already assigned is fine)"
  fi
fi
export LANG_LOC
TR_KEY="$(az cognitiveservices account keys list -n "$TR" -g "$RG" --query key1 -o tsv 2>/dev/null)"
LANG_KEY="$(az cognitiveservices account keys list -n "$LANG" -g "$RG" --query key1 -o tsv 2>/dev/null)"
export TR_KEY LANG_KEY

# ---- 5b. Custom Question Answering project (hide-helper) via cqa_setup.py -----
# Runtime predictions use the subscription key on the regional endpoint; authoring uses an
# Entra ID bearer token on the custom subdomain (cqa_setup.py takes it from `az account get-access-token`).
LANG_RT="https://${LANG_LOC}.api.cognitive.microsoft.com"
if [ -n "$LANG_KEY" ] && [ -f "$WORK/cqa_setup.py" ] && [ -f "$WORK/qna-kb.tsv" ]; then
  export LANG_RT
  mkdir -p "$WORK/proj" && cd "$WORK/proj" || true
  ( cd "$WORK/proj" && python3 "$WORK/mkassets.py" >/dev/null && python3 "$WORK/cqa_setup.py" "$HOME/status.json" --tsv "$WORK/qna-kb.tsv" --runtime-base "$LANG_RT" > "$WORK/cqa.log" 2>&1 )
  log "cqa: $(tail -3 "$WORK/cqa.log" | tr '\n' ' ' | cut -c1-260)"
  if [ -f "$WORK/proj/cqa_result.json" ]; then
    RT="$(python3 -c "import json;print(json.load(open('$WORK/proj/cqa_result.json')).get('runtimeBase',''))" 2>/dev/null || true)"
    [ -n "$RT" ] && LANG_RT="$RT" && log "cqa runtime base: $LANG_RT"
  fi
  export LANG_RT
  cd "$WORK" || exit 1
else
  log "!! cqa_setup skipped (missing LANG_KEY / cqa_setup.py / qna-kb.tsv)"
fi

# ---- 6. Cosmos DB connector connection (Microsoft.Web/connections) ----------
COSMOS_KEY="$(az cosmosdb keys list -n "$COSMOS" -g "$RG" --query primaryMasterKey -o tsv 2>/dev/null)"
API_ID="/subscriptions/${SUB}/providers/Microsoft.Web/locations/${LOC}/managedApis/documentdb"
CONN_ID="/subscriptions/${SUB}/resourceGroups/${RG}/providers/Microsoft.Web/connections/${CONN}"
python3 - "$COSMOS" "$COSMOS_KEY" "$CONN" "$API_ID" "$LOC" > conn.json <<'PY'
import json, sys
cosmos, key, conn, api, loc = sys.argv[1:6]
print(json.dumps({
  "location": loc,
  "properties": {
    "displayName": conn,
    "api": {"id": api},
    # NB: the documentdb connector's connection parameters are camelCase (accessKey / databaseAccount);
    # any other spelling makes the connections PUT fail with a bare InternalServerError.
    "parameterValues": {"accessKey": key, "databaseAccount": cosmos}
  }
}))
PY
if az rest --method put --uri "https://management.azure.com${CONN_ID}?api-version=2016-06-01" --body @conn.json -o none; then log "connection ok"; else log "!! connection put failed"; fi

# ---- 7. Logic Apps workflows (create / list / get / update / delete) --------
python3 "$WORK/gen.py" "$COSMOS" "$CONN_ID" "$API_ID" "$CONN" "$WORK" "$LOC" && log "workflow defs generated"
for op in create list get update delete; do
  WF="hide-api-${op}"
  if az rest --method put --uri "https://management.azure.com/subscriptions/${SUB}/resourceGroups/${RG}/providers/Microsoft.Logic/workflows/${WF}?api-version=2016-06-01" --body @"${WORK}/wf_${op}.json" -o none; then log "workflow ${op} ok"; else log "!! workflow ${op} failed"; fi
done
sleep 6
for op in create list get update delete; do
  WF="hide-api-${op}"
  U="$(az rest --method post --uri "https://management.azure.com/subscriptions/${SUB}/resourceGroups/${RG}/providers/Microsoft.Logic/workflows/${WF}/triggers/manual/listCallbackUrl?api-version=2016-06-01" --query value -o tsv 2>/dev/null || true)"
  export "URL_${op^^}=$U"
  log "url ${op}: ${U:0:100}"
done

# ---- 8. static front end -> $web ---------------------------------------------
unzip -o -q "$WORK/hide-frontend.zip" -d "$SITE" && log "site unzipped" || log "!! unzip failed"
WEB_URL="$(az storage account show -n "$ST" -g "$RG" --query primaryEndpoints.web -o tsv)"
BLOB_URL="$(az storage account show -n "$ST" -g "$RG" --query primaryEndpoints.blob -o tsv)"
export WEB_URL BLOB_URL
python3 "$WORK/mkassets.py" && log "assets written"
az storage blob upload-batch --account-name "$ST" -d '$web' -s "$SITE" --overwrite -o none && log "site uploaded" || log "!! site upload failed"

STEP_NOTE="done"
log "ALL DONE web=${WEB_URL}"
