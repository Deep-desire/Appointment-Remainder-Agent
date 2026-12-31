// Everything the app needs in one resource group. See infra/README.md for the order of steps.
//
// Not included on purpose: Service Bus (the call queue is in the API's memory, which is why the
// app runs exactly one replica).

@description('Short name used in resource names: lower-case letters and digits.')
@minLength(3)
@maxLength(12)
param name string

param location string = resourceGroup().location

@description('staging dials only ALLOWED_TEST_NUMBERS; production dials any customer.')
@allowed(['staging', 'production'])
param appEnv string = 'staging'

@description('False on the first run, until the image is pushed and the secrets are stored.')
param deployApp bool = false

@description('Image tag in the registry, for example the commit ID.')
param imageTag string = 'latest'

param tenantId string = 'client1'
param allowedTestNumbers string = ''
param twilioAccountSid string = ''
param twilioPhoneNumber string = ''
param azureOpenAiEndpoint string = ''
param azureOpenAiDeployment string = ''
param azureOpenAiApiVersion string = '2024-10-21'
param googleClientId string = ''
param entraTenantId string = ''
param entraClientId string = ''

var suffix = uniqueString(resourceGroup().id, name)
var appName = '${name}-api'
var databaseName = 'appointmentdb'
var containers = ['config', 'appointments', 'customers', 'calls', 'knowledge', 'audit']
// Role definition IDs built into Azure.
var acrPullRole = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
var secretsUserRole = '4633458b-17de-408a-b874-0445c86b69e6'
// Secrets you store yourself in Key Vault. COSMOS-KEY is written by this template.
var secretNames = [
  'APP-SECRET'
  'COSMOS-KEY'
  'TWILIO-AUTH-TOKEN'
  'DEEPGRAM-API-KEY'
  'AZURE-OPENAI-API-KEY'
  'GOOGLE-CLIENT-SECRET'
]

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${name}-identity'
  location: location
}

resource logs 'Microsoft.OperationalInsights/workspaces@2026-03-01' = {
  name: '${name}-logs'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource registry 'Microsoft.ContainerRegistry/registries@2026-11-01' = {
  name: '${name}${suffix}'
  location: location
  sku: { name: 'Standard' }
  properties: { adminUserEnabled: false }
}

resource pull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: registry
  name: guid(registry.id, identity.id, acrPullRole)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPullRole)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource vault 'Microsoft.KeyVault/vaults@2026-05-15' = {
  name: '${name}${take(suffix, 10)}'
  location: location
  properties: {
    tenantId: tenant().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
  }
}

resource readSecrets 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: vault
  name: guid(vault.id, identity.id, secretsUserRole)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', secretsUserRole)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource cosmos 'Microsoft.DocumentDB/databaseAccounts@2026-03-15' = {
  name: '${name}-${suffix}'
  location: location
  kind: 'GlobalDocumentDB'
  properties: {
    databaseAccountOfferType: 'Standard'
    consistencyPolicy: { defaultConsistencyLevel: 'Session' }
    locations: [{ locationName: location, failoverPriority: 0 }]
    capabilities: [{ name: 'EnableServerless' }]
  }
}

resource database 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2026-03-15' = {
  parent: cosmos
  name: databaseName
  properties: { resource: { id: databaseName } }
}

resource tables 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2026-03-15' = [
  for container in containers: {
    parent: database
    name: container
    properties: {
      resource: {
        id: container
        partitionKey: { paths: ['/tenantId'], kind: 'Hash' }
      }
    }
  }
]

resource cosmosKey 'Microsoft.KeyVault/vaults/secrets@2026-05-15' = {
  parent: vault
  name: 'COSMOS-KEY'
  properties: { value: cosmos.listKeys().primaryMasterKey }
}

resource web 'Microsoft.Web/staticSites@2025-03-01' = {
  name: '${name}-web'
  // Static Web Apps exists in a few regions only; the content is served from the edge.
  location: 'eastasia'
  sku: { name: 'Free', tier: 'Free' }
  properties: {}
}

resource environment 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: '${name}-env'
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

var apiUrl = 'https://${appName}.${environment.properties.defaultDomain}'
var webUrl = 'https://${web.properties.defaultHostname}'

var plainSettings = {
  APP_ENV: appEnv
  MOCK_MODE: 'false'
  PUBLIC_BASE_URL: apiUrl
  FRONTEND_URL: webUrl
  ALLOWED_TEST_NUMBERS: allowedTestNumbers
  TENANT_ID: tenantId
  AZURE_OPENAI_ENDPOINT: azureOpenAiEndpoint
  AZURE_OPENAI_DEPLOYMENT: azureOpenAiDeployment
  AZURE_OPENAI_API_VERSION: azureOpenAiApiVersion
  COSMOS_ENDPOINT: cosmos.properties.documentEndpoint
  COSMOS_DATABASE: databaseName
  TWILIO_ACCOUNT_SID: twilioAccountSid
  TWILIO_PHONE_NUMBER: twilioPhoneNumber
  GOOGLE_CLIENT_ID: googleClientId
  GOOGLE_REDIRECT_URI: '${apiUrl}/auth/google/callback'
  ENTRA_TENANT_ID: entraTenantId
  ENTRA_CLIENT_ID: entraClientId
}

resource api 'Microsoft.App/containerApps@2026-07-01' = if (deployApp) {
  name: appName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  dependsOn: [pull, readSecrets, cosmosKey, tables]
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      ingress: { external: true, targetPort: 8000, transport: 'auto', allowInsecure: false }
      registries: [{ server: registry.properties.loginServer, identity: identity.id }]
      secrets: [
        for secret in secretNames: {
          name: toLower(secret)
          keyVaultUrl: '${vault.properties.vaultUri}secrets/${secret}'
          identity: identity.id
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'api'
          image: '${registry.properties.loginServer}/reminder-api:${imageTag}'
          resources: { cpu: json('1.0'), memory: '2Gi' }
          env: concat(
            map(items(plainSettings), item => { name: item.key, value: item.value }),
            map(secretNames, secret => { name: replace(secret, '-', '_'), secretRef: toLower(secret) })
          )
          probes: [
            { type: 'Liveness', httpGet: { path: '/health', port: 8000 }, periodSeconds: 30 }
            { type: 'Readiness', httpGet: { path: '/health', port: 8000 } }
          ]
        }
      ]
      // Exactly one: live calls and the call queue are in this process's memory.
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

output registryName string = registry.name
output vaultName string = vault.name
output apiUrl string = apiUrl
output webUrl string = webUrl
output webAppName string = web.name
