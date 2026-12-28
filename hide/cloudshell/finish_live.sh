#!/usr/bin/env bash
# HIDE CW2 - finish the live stack after the kit has been extracted into ~/h2:
#   1) redeploy hide-func.zip (stdlib SAS - no pip dependency)
#   2) regenerate + redeploy the 5 Logic Apps workflows (create=POST list=GET get=GET update=PUT delete=DELETE)
#   3) provision the Custom Question Answering project (cqa_setup.py, Entra ID authoring)
#   4) regenerate config.js + status.json, publish config.js, expose status.json on public for the laptop
set -uo pipefail
RG="rg-hide-cw2"; LOC="francecentral"; SUFFIX="2612"; SUB="028d43b2-50fe-4276-9cc3-58e789681e45"
ST="sthide$SUFFIX"; COSMOS="cosmos-hide-$SUFFIX"; FUNC="func-hide-$SUFFIX"; TR="tr-hide-$SUFFIX"; LANG="lang-hide-$SUFFIX"; CONN="hide-cosmos-$SUFFIX"
WORK="$HOME/h2"; SITE="$HOME/site"
log() { echo "[$(date -u +%H:%M:%S)] $*"; }
az account set -s "$SUB" 2>/dev/null
cd "$WORK" || exit 1
export RG LOC SUFFIX SUB ST COSMOS FUNC TR LANG CONN SITE

# ---- 1) function ------------------------------------------------------------
if az functionapp deployment source config-zip -g "$RG" -n "$FUNC" --src "$WORK/hide-func.zip" -o none; then log "func zip submitted"; else log "!! func zip submit failed"; fi
FN_KEY="$(az functionapp keys list -g "$RG" -n "$FUNC" --query functionKeys.default -o tsv 2>/dev/null)"
export FN_KEY
for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
  U="$(curl -s -m 25 -X POST "https://${FUNC}.azurewebsites.net/api/upload-intent?code=${FN_KEY}" -H "Content-Type: application/json" -d '{"fileName":"smoke.jpg","contentType":"image/jpeg","visibility":"public"}' || true)"
  case "$U" in *sasUrl*) log "function new code live (try $i): ${U:0:110}"; break;; *) log "upload-intent try $i: ${U:0:90}"; sleep 8;; esac
done

# ---- 2) workflows -----------------------------------------------------------
API_ID="/subscriptions/${SUB}/providers/Microsoft.Web/locations/${LOC}/managedApis/documentdb"
CONN_ID="/subscriptions/${SUB}/resourceGroups/${RG}/providers/Microsoft.Web/connections/${CONN}"
python3 "$WORK/gen.py" "$COSMOS" "$CONN_ID" "$API_ID" "$CONN" "$WORK" "$LOC" >/dev/null && log "workflow defs generated"
for op in create list get update delete; do
  if az rest --method put --uri "https://management.azure.com/subscriptions/${SUB}/resourceGroups/${RG}/providers/Microsoft.Logic/workflows/hide-api-${op}?api-version=2016-06-01" --body @"${WORK}/wf_${op}.json" -o none 2>/dev/null; then log "wf ${op} ok"; else log "!! wf ${op} failed"; fi
done
sleep 8
for op in create list get update delete; do
  U="$(az rest --method post --uri "https://management.azure.com/subscriptions/${SUB}/resourceGroups/${RG}/providers/Microsoft.Logic/workflows/hide-api-${op}/triggers/manual/listCallbackUrl?api-version=2016-06-01" --query value -o tsv 2>/dev/null || true)"
  export "URL_${op^^}=$U"
  log "url ${op}: ${U:0:96}"
done

# ---- 3) CQA project ---------------------------------------------------------
export LANG_LOC="$LOC" LANG_RT="https://${LOC}.api.cognitive.microsoft.com"
export TR_KEY="$(az cognitiveservices account keys list -n "$TR" -g "$RG" --query key1 -o tsv 2>/dev/null)"
export LANG_KEY="$(az cognitiveservices account keys list -n "$LANG" -g "$RG" --query key1 -o tsv 2>/dev/null)"
export WEB_URL="$(az storage account show -n "$ST" -g "$RG" --query primaryEndpoints.web -o tsv)"
export BLOB_URL="$(az storage account show -n "$ST" -g "$RG" --query primaryEndpoints.blob -o tsv)"
export HEALTH_OK="yes" STEP_NOTE="done"
mkdir -p "$WORK/proj"
python3 "$WORK/mkassets.py" >/dev/null
log "keys: fn=${#FN_KEY} tr=${#TR_KEY} lang=${#LANG_KEY} proj_dir=$WORK/proj"
if [ -z "${FORCE_CQA:-}" ] && [ -f "$WORK/proj/cqa_result.json" ]; then
  log "cqa_result.json already present - skipping cqa_setup (set FORCE_CQA=1 to rerun)"
else
  ( cd "$WORK/proj" && python3 "$WORK/cqa_setup.py" "$HOME/status.json" --tsv "$WORK/qna-kb.tsv" --runtime-base "$LANG_RT" > "$WORK/cqa.log" 2>&1; echo "exit=$?" >> "$WORK/cqa.log" )
  log "---- cqa.log (trimmed) ----"
  cut -c1-230 "$WORK/cqa.log" | grep -av "^\[deploy\] *[0-9]*s status=$" | tail -45
  RT="$(python3 -c "import json;print(json.load(open('$WORK/proj/cqa_result.json')).get('runtimeBase',''))" 2>/dev/null || true)"
  [ -n "$RT" ] && export LANG_RT="$RT" && log "cqa runtime base: $LANG_RT"
fi

# ---- 4) publish config.js only (never publish status.json or logs publicly) ----
bash "$WORK/refresh_assets.sh" 2>&1 | tail -22
log "FINISH_DONE"
