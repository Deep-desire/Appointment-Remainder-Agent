# Deploying to Azure

**Status: written and compiled, never deployed.** Expect to fix something on the first run.

The template creates a container registry, Key Vault, Cosmos DB (serverless, six containers),
Log Analytics, a Container Apps environment, the API (one replica) and a Static Web App.

## Before you start

- An Azure subscription where you may create role assignments (Owner, or Contributor plus
  User Access Administrator).
- Accounts and keys: Twilio, Deepgram, Azure OpenAI, Google OAuth.
- A Microsoft Entra app registration (below).

## 1. Entra app registration

In the Entra admin centre, **App registrations > New registration**, single tenant.

1. **Authentication**: add the platform *Single-page application*. Redirect URI: the web address
   (you get it in step 2; also add `http://localhost:5173` to try sign-in locally).
2. **Expose an API**: keep the URI `api://<client id>` and add the scope `access_as_user`.
3. **Manifest**: set `requestedAccessTokenVersion` to `2`.
4. **App roles**: create `Admin`, `Staff` and `Viewer` for users and groups.
5. **Enterprise applications > your app > Users and groups**: give each person one role.
   Someone with no role can sign in to Microsoft but is refused by the app.

## 2. First run: everything except the API

```sh
az group create -n reminders -l centralindia
az deployment group create -g reminders -f infra/main.bicep -p name=remind
```

Note the outputs `registryName`, `vaultName`, `apiUrl`, `webUrl` and `webAppName`.

## 3. Secrets and image

Give yourself the role **Key Vault Secrets Officer** on the vault, then store each secret.
`COSMOS-KEY` is already there.

```sh
for s in APP-SECRET TWILIO-AUTH-TOKEN DEEPGRAM-API-KEY \
         AZURE-OPENAI-API-KEY GOOGLE-CLIENT-SECRET; do
  read -rs -p "$s: " value; echo
  az keyvault secret set --vault-name <vaultName> --name "$s" --value "$value" > /dev/null
done
az acr build -r <registryName> -t reminder-api:latest backend
```

`APP-SECRET` is any random text of 32 characters or more.

## 4. Second run: the API

```sh
az deployment group create -g reminders -f infra/main.bicep -p name=remind deployApp=true \
  appEnv=staging allowedTestNumbers=+91XXXXXXXXXX \
  twilioAccountSid=... twilioPhoneNumber=+1... \
  azureOpenAiEndpoint=https://....openai.azure.com azureOpenAiDeployment=... \
  googleClientId=... entraTenantId=... entraClientId=...
```

Add `<apiUrl>/auth/google/callback` to the Google OAuth client's redirect addresses.

## 5. Web app

```sh
cd frontend
npm ci
VITE_API_BASE_URL=<apiUrl> npm run build
npx @azure/static-web-apps-cli deploy dist --env production \
  --deployment-token "$(az staticwebapp secrets list -n <webAppName> --query properties.apiKey -o tsv)"
```

## 6. Releases after the first

`.github/workflows/release.yml` rebuilds and updates both, when you run it by hand. Its comment
lists the variables and secrets it needs.

## Check, then go live

In `staging` only `allowedTestNumbers` can be dialled. Make the real phone tests (Hindi, English,
interruptions, silence, voicemail, wrong person) before changing to `appEnv=production`.
