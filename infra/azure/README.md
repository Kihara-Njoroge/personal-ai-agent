# Azure deployment (Terraform + GitHub Actions)

This stack provisions:

- Resource group, **Azure Container Registry**, **Container Apps Environment**
- **Azure Database for PostgreSQL** (Flexible Server, Burstable)
- Optional **Azure Cache for Redis** (Basic)
- Optional **Container Apps** for the FastAPI API and static Next.js export (nginx), gated by `deploy_container_apps`

Docker images are defined under `/docker` at the repo root.

## Prerequisites

- [Terraform](https://www.terraform.io/) `>= 1.5`, [Azure CLI](https://learn.microsoft.com/en-us/cli/azure/install-azure-cli)
- An Azure subscription

## One-time: federated credentials for GitHub Actions (OIDC)

1. In Microsoft Entra ID, register an App (or use an existing CI app).
2. Create a **Federated credential** (OpenID Connect) for your repo, e.g.  
   `repo:YOUR_ORG/personal-ai-agent:ref:refs/heads/main` (and optionally environment `azure-production`).
3. Grant the app **Contributor** (or narrower custom role) on the subscription or target resource group.

Store in GitHub **Secrets** (repository or environment `azure-production`):

| Secret | Purpose |
|--------|---------|
| `AZURE_CLIENT_ID` | App (client) ID |
| `AZURE_TENANT_ID` | Directory (tenant) ID |
| `AZURE_SUBSCRIPTION_ID` | Subscription ID |
| `TF_VAR_SECRET_KEY` | Long random string for JWT signing (Terraform sensitive var) |
| `TF_VAR_OPENAI_API_KEY` | Optional; OpenAI key for the API container |
| `TF_VAR_GOOGLE_CLIENT_SECRET` | Optional |

For **image build / Container App updates**, set these **Repository variables** (Settings → Secrets and variables → Actions → Variables) after the first Terraform apply:

| Variable | Example |
|----------|---------|
| `ACR_NAME` | From `terraform output acr_name` |
| `ACR_LOGIN_SERVER` | From `terraform output acr_login_server` |
| `AZURE_RG_NAME` | From `terraform output resource_group_name` |
| `API_APP_NAME` | Short app name printed in Azure Portal (e.g. `paiagent-xx-api`) |
| `WEB_APP_NAME` | Frontend app name (e.g. `paiagent-xx-web`) |
| `PUBLIC_API_URL` | HTTPS URL of the **API** Container App (for `NEXT_PUBLIC_API_URL` at build time) |

## Terraform: first-time bootstrap

1. Copy variables:

   ```bash
   cd infra/azure
   cp terraform.tfvars.example terraform.tfvars
   # Edit terraform.tfvars — set secret_key via CLI -var instead of committing secrets
   ```

2. **Recommended:** configure a remote backend (see `backend.tf.example`). Without it, CI `terraform apply` will not persist state.

3. First apply **without** Container Apps so ACR and Postgres exist before images:

   ```bash
   terraform init
   terraform apply \
     -var="deploy_container_apps=false" \
     -var="secret_key=$(openssl rand -hex 32)"
   ```

4. Build and push images (replace `REGISTRY` / `RG` from `terraform output`):

   ```bash
   az acr login --name "$(terraform output -raw acr_name)"
   docker build -f docker/backend.Dockerfile -t "$(terraform output -raw acr_login_server)/pai-api:latest" .
   docker push "$(terraform output -raw acr_login_server)/pai-api:latest"

   docker build -f docker/frontend.Dockerfile \
     --build-arg "NEXT_PUBLIC_API_URL=https://YOUR-API-FQDN" \
     -t "$(terraform output -raw acr_login_server)/pai-web:latest" .
   docker push "$(terraform output -raw acr_login_server)/pai-web:latest"
   ```

   Use the API URL you will get after apps exist (see step 5), or rebuild web once the API URL is known.

5. Second apply **with** Container Apps:

   ```bash
   terraform apply \
     -var="deploy_container_apps=true" \
     -var="secret_key=THE_SAME_SECRET_AS_BEFORE"
   ```

6. Run `terraform output` and fill GitHub **Variables** for the `azure-build-push.yml` workflow.

## GitHub Actions workflows

| Workflow | When |
|----------|------|
| `terraform-validate.yml` | `fmt` + `validate` on changes under `infra/azure/` |
| `terraform-apply.yml` | Manual **workflow_dispatch**; uses environment `azure-production` and OIDC |
| `azure-build-push.yml` | Push to `main` touching app code, or manual dispatch; builds Docker images, pushes to ACR, updates Container Apps when Variables are set |

## Notes

- **Google sign-in** only creates a user session; **Gmail/Calendar MCP** still needs Integrations OAuth or env tokens as in `backend/.env.example`.
- PostgreSQL firewall rule `0.0.0.0` → `0.0.0.0` allows Azure PaaS traffic; tighten for production (private endpoints / VNet integration).
- Set `enable_redis = false` in `terraform.tfvars` to skip Redis costs while prototyping (the API tolerates Redis being unavailable but plan caching will be limited).
- Backend uses `POSTGRES_SSL_MODE=require` and `REDIS_SSL=true` when Redis is enabled (Azure TLS).
