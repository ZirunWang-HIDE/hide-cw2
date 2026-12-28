#!/usr/bin/env bash
# =============================================================================
# HIDE — CW2 Azure resource bootstrap (France Central, single resource group)
# Run in Azure Cloud Shell (bash) after uploading this file + hide-func.zip +
# hide-frontend.zip into the same folder:
#
#     bash create-resources.sh
#
# Re-runnable: existing resources are skipped / updated in place.
# Creates: resource group, storage account (static website + public/evidence
# containers + CORS), Cosmos DB serverless (hidedb / hidemetadata, pk /recorderId),
# Function App (Python 3.11) with the grid-fuzz code, Azure AI Translator (F0),
# Azure AI Language (F0, for Custom Question Answering), and publishes the front end.
# Prints every endpoint/key you need to paste into the Logic Apps + the HIDE Settings tab.
# =============================================================================
set -euo pipefail

RG="${RG:-rg-hide-cw2}"
LOC="${LOC:-francecentral}"
SUFFIX="${SUFFIX:-$(printf '%04d' $((RANDOM % 9000 + 1000)))}"

ST="sthide${SUFFIX}"
COSMOS="cosmos-hide-${SUFFIX}"
FUNC="func-hide-${SUFFIX}"
TR="tr-hide-${SUFFIX}"
LANG="lang-hide-${SUFFIX}"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FUNC_ZIP="${FUNC_ZIP:-$HERE/hide-func.zip}"
FRONT_ZIP="${FRONT_ZIP:-$HERE/hide-frontend.zip}"

echo "=============================================="
echo " RG=$RG  LOC=$LOC  SUFFIX=$SUFFIX"
echo " storage=$ST  cosmos=$COSMOS  function=$FUNC"
echo " translator=$TR  language=$LANG"
echo "=============================================="

# ---- 0. login check ---------------------------------------------------------
az account show -o table >/dev/null

# ---- 1. resource group ------------------------------------------------------
az group create -n "$RG" -l "$LOC" -o table

# ---- 2. storage account: static website + containers + CORS -----------------
az storage account create -n "$ST" -g "$RG" -l "$LOC" \
  --sku Standard_LRS --kind StorageV2 --allow-blob-public-access true \
  --min-tls-version TLS1_2 -o table

az storage blob service-properties update --account-name "$ST" \
  --static-website --index-document index.html --404-document index.html -o none

az storage container create --account-name "$ST" -n public   --public-access blob -o none
az storage container create --account-name "$ST" -n evidence --public-access off  -o none

# the browser PUTs file bytes straight to Blob with a SAS URL -> needs CORS
az storage cors add --account-name "$ST" --services b \
  --methods PUT GET HEAD OPTIONS --origins '*' --allowed-headers '*' \
  --exposed-headers '*' --max-age 3600 -o none

# ---- 3. Cosmos DB for NoSQL (serverless = cheapest for coursework) ----------
az cosmosdb create -n "$COSMOS" -g "$RG" -l "$LOC" \
  --kind GlobalDocumentDB --capabilities EnableServerless -o table

az cosmosdb sql database create -a "$COSMOS" -g "$RG" -n hidedb -o none
az cosmosdb sql container create -a "$COSMOS" -g "$RG" -d hidedb -n hidemetadata \
  -p /recorderId -o none

# ---- 4. Function App (Python 3.11, Consumption plan) + grid-fuzz code -------
az functionapp create -g "$RG" -n "$FUNC" --storage-account "$ST" \
  --consumption-plan-location "$LOC" --runtime python --runtime-version 3.11 \
  --functions-version 4 --os-type Linux -o table

if [ -f "$FUNC_ZIP" ]; then
  echo "Deploying Function code from $FUNC_ZIP ..."
  az functionapp deployment source config-zip -g "$RG" -n "$FUNC" --src "$FUNC_ZIP" -o none
else
  echo "!! $FUNC_ZIP not found - upload function_app.py via VS Code or Core Tools later."
fi

# ---- 5. Azure AI Translator (F0) + Azure AI Language (F0, CQA) --------------
az cognitiveservices account create -n "$TR" -g "$RG" -l "$LOC" \
  --kind TextTranslation --sku F0 --yes -o none
az cognitiveservices account create -n "$LANG" -g "$RG" -l "$LOC" \
  --kind Language --sku F0 --yes -o none

# ---- 6. publish the static front end to $web (the pipeline does this too) ---
if [ -f "$FRONT_ZIP" ]; then
  TMP="$(mktemp -d)"
  unzip -o -q "$FRONT_ZIP" -d "$TMP/site"
  az storage blob upload-batch --account-name "$ST" -d '$web' -s "$TMP/site" --overwrite -o none
  rm -rf "$TMP"
else
  echo "!! $FRONT_ZIP not found - publish the front end with the pipeline or Storage Explorer."
fi

# ---- 7. summary: names, URLs, keys ------------------------------------------
WEB_URL="$(az storage account show -n "$ST" -g "$RG" --query primaryEndpoints.web -o tsv)"
BLOB_URL="$(az storage account show -n "$ST" -g "$RG" --query primaryEndpoints.blob -o tsv)"
FUNC_HOST="$(az functionapp show -n "$FUNC" -g "$RG" --query defaultHostName -o tsv)"
FN_KEY="$(az functionapp keys list -g "$RG" -n "$FUNC" --query functionKeys.default -o tsv)"
COSMOS_KEY="$(az cosmosdb keys list -n "$COSMOS" -g "$RG" --query primaryMasterKey -o tsv)"
TR_KEY="$(az cognitiveservices account keys list -n "$TR" -g "$RG" --query key1 -o tsv)"
LANG_KEY="$(az cognitiveservices account keys list -n "$LANG" -g "$RG" --query key1 -o tsv)"

cat <<EOF

================================================================================
 HIDE — values for the Logic Apps designer and the HIDE Settings tab
================================================================================
 Static website (open this)        : $WEB_URL
 Blob endpoint                     : $BLOB_URL
 Storage account name              : $ST
 Cosmos DB account / endpoint      : $COSMOS  ·  https://$COSMOS.documents.azure.com:443/
 Cosmos DB database / container    : hidedb / hidemetadata  (partition key /recorderId)
 Cosmos DB key                     : $COSMOS_KEY

 Azure Function (grid-fuzz) base   : https://$FUNC_HOST
 Azure Function key                : $FN_KEY
 Function URL                      : https://$FUNC_HOST/api/grid-fuzz?code=$FN_KEY

 Azure AI Translator key           : $TR_KEY
 Azure AI Translator region        : $LOC
 Translator endpoint               : https://api.cognitive.microsofttranslator.com

 Azure AI Language (QnA) endpoint  : https://$LANG.cognitiveservices.azure.com
 Azure AI Language (QnA) key       : $LANG_KEY
 (create the "hide-helper" project in Language Studio and import docs/qna-kb.tsv,
  then deploy it as "production" — see logicapp/README.md section 7)

 Logic Apps to create in the portal (same resource group, France Central):
   hide-api-create  ·  hide-api-list  ·  hide-api-get  ·  hide-api-update
   hide-api-delete  ·  hide-api-upload-intent        (recipes: logicapp/README.md)
================================================================================
Tip: open the static website, go to the Settings tab, paste the values above, press Save.
EOF
