#!/usr/bin/env bash
# Create or update everything in Azure, then print the URL to add to Claude.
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
export IMAGE="$ACR_NAME.azurecr.io/$APP_NAME:$IMAGE_TAG"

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
curl --fail --silent --show-error --output /dev/null \
  --retry 20 --retry-delay 5 --retry-all-errors "${MCP_URL%/mcp}/health"

echo "Ready. Add this URL to Claude as a custom connector:"
echo "$MCP_URL"
