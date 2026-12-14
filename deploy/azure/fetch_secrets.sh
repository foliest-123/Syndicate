#!/usr/bin/env bash
# Read model settings from Azure Key Vault with the VM's managed identity and
# write them as an env file for systemd (run as ExecStartPre of studio-api).
# Key Vault names can't contain "_", so secret MODEL-PROVIDER -> MODEL_PROVIDER.
# Secrets that don't exist are skipped.
# Usage: fetch_secrets.sh <vault-name> <out-file> [SETTING_NAME...]  (default: model settings)
set -euo pipefail

VAULT="${1:?vault name}"
OUT="${2:?output file}"
shift 2
NAMES=("$@")
[ ${#NAMES[@]} -gt 0 ] || NAMES=(
  MODEL_PROVIDER MODEL_ID MODEL_BUDGET_USD MODEL_PRICE_PER_MTOK MODEL_TIMEOUT_S
  AZURE_OPENAI_ENDPOINT AZURE_OPENAI_API_KEY
  ANTHROPIC_FOUNDRY_RESOURCE ANTHROPIC_FOUNDRY_API_KEY
  ANTHROPIC_API_KEY OPENAI_API_KEY
  AWS_REGION AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
)

TOKEN="$(curl -fsS -H Metadata:true \
  'http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https%3A%2F%2Fvault.azure.net' \
  | jq -r .access_token)"

umask 077
TMP="$(mktemp "$OUT.XXXX")"
count=0
for name in "${NAMES[@]}"; do
  secret="${name//_/-}"
  code="$(curl -sS -o "$TMP.body" -w '%{http_code}' -H "Authorization: Bearer $TOKEN" \
    "https://$VAULT.vault.azure.net/secrets/$secret?api-version=7.4")"
  if [ "$code" = 200 ]; then
    value="$(jq -r .value "$TMP.body")"
    value="${value//\\/\\\\}"; value="${value//\"/\\\"}"
    printf '%s="%s"\n' "$name" "$value" >>"$TMP"
    count=$((count + 1))
  elif [ "$code" != 404 ]; then
    rm -f "$TMP" "$TMP.body"
    echo "Key Vault $VAULT: HTTP $code reading $secret (check the VM identity's access)" >&2
    exit 1
  fi
done
rm -f "$TMP.body"
mv "$TMP" "$OUT"
echo "Loaded $count setting(s) from Key Vault $VAULT"
