# Deploy ROIzor Studio to an Azure VM

How it runs on the VM:

- **nginx (HTTPS)** serves the built frontend and proxies `/api/syndicate` to the
  Python API, which stays on `127.0.0.1:8000`.
- **Sign-in** uses Microsoft Entra ID through your app registration. oauth2-proxy
  runs on `127.0.0.1:4180`, and every request must be signed in.
- **Approver identity:** nginx passes the signed-in account to the API. The API
  records that account as the reviewer on every approval and removed approval,
  whatever the browser sends. The frontend's reviewer field shows it and is locked.
- **Secrets** (the app's client secret and the model keys) stay in Azure Key Vault.
  The VM reads them with its managed identity.

## 1. Create the VM (from your machine, Azure CLI)

```bash
az group create -n studio-rg -l eastus
az vm create -g studio-rg -n studio-vm --image Ubuntu2204 --size Standard_B2s \
  --admin-username azureuser --generate-ssh-keys --public-ip-sku Standard \
  --public-ip-address-dns-name studio-<unique>
az vm open-port -g studio-rg -n studio-vm --port 80,443
```

The VM's DNS name is `studio-<unique>.eastus.cloudapp.azure.com`; this guide calls it
`$DOMAIN`. Port 80 is only used for the certificate and redirects to HTTPS.

## 2. App registration (Entra ID)

```bash
DOMAIN=studio-<unique>.eastus.cloudapp.azure.com
APP_ID=$(az ad app create --display-name "ROIzor Studio" --sign-in-audience AzureADMyOrg \
  --web-redirect-uris "https://$DOMAIN/oauth2/callback" --query appId -o tsv)
az ad sp create --id $APP_ID
TENANT_ID=$(az account show --query tenantId -o tsv)
CLIENT_SECRET=$(az ad app credential reset --id $APP_ID --display-name studio-vm \
  --years 1 --query password -o tsv)
```

**Choose who can sign in.** Go to Entra admin center → Enterprise applications →
ROIzor Studio → Properties, and set **Assignment required** to **Yes**. Then add the
approvers under **Users and groups**. Without this step, anyone in your tenant can
sign in and approve offers.

The approver is recorded as the account's sign-in name (UPN), for example
`priya.sharma@contoso.com`.

## 3. Key Vault

```bash
KV=studio-kv-<unique>      # globally unique, 3-24 chars
az keyvault create -g studio-rg -n $KV --enable-rbac-authorization true

# Give the VM an identity and read-only access to secrets
PRINCIPAL=$(az vm identity assign -g studio-rg -n studio-vm --query systemAssignedIdentity -o tsv)
az role assignment create --assignee-object-id $PRINCIPAL --assignee-principal-type ServicePrincipal \
  --role "Key Vault Secrets User" --scope $(az keyvault show -n $KV --query id -o tsv)

# You need "Key Vault Secrets Officer" on the vault to write secrets
az keyvault secret set --vault-name $KV -n OAUTH2-PROXY-CLIENT-SECRET --value "$CLIENT_SECRET"

# Model settings (optional; without them Studio runs offline)
az keyvault secret set --vault-name $KV -n MODEL-PROVIDER --value azure
az keyvault secret set --vault-name $KV -n AZURE-OPENAI-ENDPOINT --value "https://..."
az keyvault secret set --vault-name $KV -n AZURE-OPENAI-API-KEY --value "<key>"
```

Key Vault secret names can't contain `_`, so use `-` instead:
`AZURE_OPENAI_API_KEY` becomes `AZURE-OPENAI-API-KEY`. Any setting from
`.env.example` works (see the list in `fetch_secrets.sh`). Missing ones are skipped.
Each time a service starts, it reads its secrets into memory (`/run/...`), never to disk.
Vault values override `.env`, so keep keys out of `.env`.

Print the values you'll need on the VM:

```bash
echo "STUDIO_DOMAIN=$DOMAIN ENTRA_TENANT_ID=$TENANT_ID ENTRA_CLIENT_ID=$APP_ID KEY_VAULT_NAME=$KV"
```

## 4. Get the code onto the VM and run setup

```bash
ssh azureuser@$DOMAIN
git clone <your-repo-url> gradient_starter_repo && cd gradient_starter_repo
git checkout vijay

STUDIO_DOMAIN=... ENTRA_TENANT_ID=... ENTRA_CLIENT_ID=... KEY_VAULT_NAME=... \
  CERT_EMAIL=you@example.com bash deploy/azure/setup_vm.sh
```

The script does the following:

- Installs nginx, certbot, Node 20, uv and oauth2-proxy.
- Syncs the Python dependencies and generates `data/out`.
- Builds the frontend.
- Gets a Let's Encrypt certificate. It renews automatically.
- Installs and starts the `studio-api` and `oauth2-proxy` services.

Then open `https://$DOMAIN/` and sign in.

## Updating

Run setup again with the same variables:

```bash
git pull && STUDIO_DOMAIN=... ENTRA_TENANT_ID=... ENTRA_CLIENT_ID=... KEY_VAULT_NAME=... \
  bash deploy/azure/setup_vm.sh
```

After you rotate a secret in the vault, restart the service that uses it:
`sudo systemctl restart studio-api` (model keys) or
`sudo systemctl restart oauth2-proxy` (client secret).
The client secret expires after the `--years` you gave it, so set a reminder.

Settings saved from the Studio UI apply only until the service restarts. They are
never written to Key Vault.

## Troubleshooting

- API logs: `sudo journalctl -u studio-api -f`
- Sign-in logs: `sudo journalctl -u oauth2-proxy -f`
- nginx logs: `sudo tail -f /var/log/nginx/error.log`
- Key Vault **403**: the role assignment hasn't taken effect yet; wait a minute and restart.
- **AADSTS50011 (redirect URI mismatch):** the app registration's redirect URI must be
  exactly `https://$DOMAIN/oauth2/callback`.
- **Signed in but "access denied":** the user isn't assigned to the enterprise app (step 2).
- **Sign everyone out:** delete `/etc/oauth2-proxy/cookie.env`, rerun setup, then
  restart oauth2-proxy.
