#!/usr/bin/env bash
# HIDE CW2 - re-generate + publish config.js / status.json from the live resources.
# Used after cqa_setup.py has provisioned the hide-helper project on an already deployed stack.
#   bash ~/refresh_assets.sh            (default: runtime base = regional endpoint)
#   LANG_RT=https://lang-hide-2612.cognitiveservices.azure.com bash ~/refresh_assets.sh
set -uo pipefail
RG="rg-hide-cw2"; LOC="francecentral"; SUFFIX="2612"; SUB="028d43b2-50fe-4276-9cc3-58e789681e45"
ST="sthide$SUFFIX"; COSMOS="cosmos-hide-$SUFFIX"; FUNC="func-hide-$SUFFIX"; TR="tr-hide-$SUFFIX"; LANG="lang-hide-$SUFFIX"; CONN="hide-cosmos-$SUFFIX"
WORK="$HOME/h2"; SITE="$HOME/site"

az account set -s "$SUB" 2>/dev/null
export RG LOC SUFFIX SUB ST COSMOS FUNC TR LANG CONN SITE
export FN_KEY="$(az functionapp keys list -g "$RG" -n "$FUNC" --query functionKeys.default -o tsv 2>/dev/null)"
export TR_KEY="$(az cognitiveservices account keys list -n "$TR" -g "$RG" --query key1 -o tsv 2>/dev/null)"
export LANG_KEY="$(az cognitiveservices account keys list -n "$LANG" -g "$RG" --query key1 -o tsv 2>/dev/null)"
export LANG_LOC="$LOC"
export LANG_RT="${LANG_RT:-https://${LOC}.api.cognitive.microsoft.com}"
export WEB_URL="$(az storage account show -n "$ST" -g "$RG" --query primaryEndpoints.web -o tsv)"
export BLOB_URL="$(az storage account show -n "$ST" -g "$RG" --query primaryEndpoints.blob -o tsv)"
H="$(curl -s -m 20 "https://${FUNC}.azurewebsites.net/api/health?code=${FN_KEY}" || true)"
case "$H" in *'"ok"'*) export HEALTH_OK="yes";; *) export HEALTH_OK="no";; esac
export STEP_NOTE="done"
for op in create list get update delete; do
  U="$(az rest --method post --uri "https://management.azure.com/subscriptions/${SUB}/resourceGroups/${RG}/providers/Microsoft.Logic/workflows/hide-api-${op}/triggers/manual/listCallbackUrl?api-version=2016-06-01" --query value -o tsv 2>/dev/null || true)"
  export "URL_${op^^}=$U"
done
echo "keys: fn=${#FN_KEY} tr=${#TR_KEY} lang=${#LANG_KEY} health=${HEALTH_OK} url_list=${#URL_LIST}"
python3 "$WORK/mkassets.py"
az storage blob upload --account-name "$ST" -c '$web' -n config.js -f "$SITE/config.js" --overwrite --content-type application/javascript -o none && echo "config.js -> \$web ok" || echo "!! config.js upload failed"
az storage blob delete --account-name "$ST" -c '$web' -n status.json --auth-mode key -o none 2>/dev/null || true
echo "config.js qna block:"; grep -A6 '"qna"' "$SITE/config.js"
echo "DONE_REFRESH"
