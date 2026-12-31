#!/usr/bin/env bash
# Create or update everything in Azure, then print the MCP URL.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ -f .env ]]; then
  set -a
  # This file is intentionally local and git-ignored.
  source .env
  set +a
fi

if [[ -z "${APPROVAL_PASSWORD:-}" ]]; then
  APPROVAL_PASSWORD="$(openssl rand -base64 24 | tr '+/' '-_')"
  (umask 077 && touch .env)
  chmod 600 .env
  sed -i.bak '/^APPROVAL_PASSWORD=/d' .env && rm .env.bak
  echo "APPROVAL_PASSWORD=$APPROVAL_PASSWORD" >> .env
  echo "Generated an approval password. It is in .env. Save it in your password manager."
fi

RESOURCE_GROUP="${RESOURCE_GROUP:-fxtwitter-mcp-rg}"
SUBSCRIPTION_ID="$(az account show --query id --output tsv)"
SUBSCRIPTION_COMPACT="${SUBSCRIPTION_ID//-/}"
IMAGE_TAG="$(date -u +%Y%m%d%H%M%S)"

# infra/main.bicepparam reads these.
export APPROVAL_PASSWORD
export APP_NAME="${APP_NAME:-fxtwitter-mcp}"
export LOCATION="${LOCATION:-westus2}"
export ACR_NAME="${ACR_NAME:-fxtwittermcp${SUBSCRIPTION_COMPACT:0:12}}"
export ALLOW_REGISTRATION="${ALLOW_REGISTRATION:-false}"
export MIN_REPLICAS="${MIN_REPLICAS:-0}"
export CUSTOM_DOMAIN="${CUSTOM_DOMAIN:-}"
export RESTRICT_INGRESS="${RESTRICT_INGRESS:-${CLAUDE_ONLY:-false}}"
export SIGN_IN_IPS="${SIGN_IN_IPS:-}"
export IMAGE="$ACR_NAME.azurecr.io/$APP_NAME:$IMAGE_TAG"

export CHATGPT_IPS='[]'
if [[ "$RESTRICT_INGRESS" == true && "${ALLOW_CHATGPT:-false}" == true ]]; then
  # Refresh before making any Azure changes. A failed fetch must stop the deploy.
  CHATGPT_IPS="$(curl -fsS --max-time 30 --retry 2 https://openai.com/chatgpt-connectors.json |
    python3 scripts/chatgpt_ips.py)"
fi

echo "Deploying $APP_NAME to $RESOURCE_GROUP in $LOCATION"

az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none

az deployment group create \
  --resource-group "$RESOURCE_GROUP" \
  --template-file infra/registry.bicep \
  --parameters registryName="$ACR_NAME" location="$LOCATION" \
  --output none

az acr build --registry "$ACR_NAME" --image "$APP_NAME:$IMAGE_TAG" .

MCP_URL="$(az deployment group create \
  --resource-group "$RESOURCE_GROUP" \
  --parameters infra/main.bicepparam \
  --query properties.outputs.mcpUrl.value \
  --output tsv)"

echo "Waiting for the server to answer"
for _ in {1..20}; do
  STATUS="$(curl --silent --max-time 60 --output /dev/null --write-out '%{http_code}' "${MCP_URL%/mcp}/health" || true)"
  [[ "$STATUS" == 200 || ("$STATUS" == 403 && "$RESTRICT_INGRESS" == true) ]] && break
  sleep 5
done
if [[ "$STATUS" == 403 && "$RESTRICT_INGRESS" == true ]]; then
  echo "Azure turns this computer away, because its address is not in SIGN_IN_IPS."
  echo "You cannot open the approval page from here."
elif [[ "$STATUS" != 200 ]]; then
  echo "The server does not answer. Its health check returned $STATUS." >&2
  exit 1
fi

echo "Ready. Your MCP server URL is:"
echo "$MCP_URL"
