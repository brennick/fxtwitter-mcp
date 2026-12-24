@description('Name of the Container App and related resources. It becomes part of the URL.')
param appName string

@description('Azure region.')
param location string = resourceGroup().location

@description('Name of the existing Azure Container Registry.')
param containerRegistryName string

@description('Fully-qualified container image including its immutable tag.')
param containerImage string

@secure()
@minLength(16)
@description('What the owner types to approve a connection.')
param approvalPassword string

@description('Also accept clients that register themselves. Claude does not need it.')
param allowRegistration bool = false

@minValue(0)
@maxValue(1)
@description('0 stops the server when nobody uses it. 1 keeps it running.')
param minReplicas int = 0

@description('Your own hostname for the server, such as mcp.example.com. Its DNS records have to exist first. Empty uses the address that Azure gives.')
param customDomain string = ''

var resourceToken = uniqueString(resourceGroup().id, appName)
var acrPullRoleId = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
var shareName = 'state'
var port = 8000
var azureHostname = '${appName}.${environment.properties.defaultDomain}'
var hostname = empty(customDomain) ? azureHostname : customDomain

// Azure asks the container by its own address. The server only answers to its public hostname.
var healthCheck = {
  path: '/health'
  port: port
  httpHeaders: [
    {
      name: 'Host'
      value: hostname
    }
  ]
}

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: containerRegistryName
}

// Holds oauth.json: known clients, and hashes of the tokens they were given.
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: take('fx${resourceToken}', 24)
  location: location
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    allowBlobPublicAccess: false
    // Container Apps mounts a share with the account key. Managed identity is still in preview.
    allowSharedKeyAccess: true
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }

  resource files 'fileServices' = {
    name: 'default'

    resource share 'shares' = {
      name: shareName
      properties: {
        shareQuota: 1
      }
    }
  }
}

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${appName}-logs-${resourceToken}'
  location: location
  properties: {
    retentionInDays: 30
    sku: {
      name: 'PerGB2018'
    }
  }
}

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${appName}-env-${resourceToken}'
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

  resource stateStorage 'storages' = {
    name: shareName
    properties: {
      azureFile: {
        accountName: storage.name
        accountKey: storage.listKeys().keys[0].value
        shareName: shareName
        accessMode: 'ReadWrite'
      }
    }
    dependsOn: [
      storage::files::share
    ]
  }
}

resource workloadIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${appName}-identity-${resourceToken}'
  location: location
}

resource registryPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, workloadIdentity.id, acrPullRoleId)
  scope: registry
  properties: {
    principalId: workloadIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPullRoleId)
  }
}

resource app 'Microsoft.App/containerApps@2025-07-01' = {
  name: appName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${workloadIdentity.id}': {}
    }
  }
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: port
        transport: 'http'
        allowInsecure: false
        // Auto binds the certificate below once Azure has issued it. The certificate cannot come
        // first, because Azure only issues one for a hostname that an app already has.
        customDomains: empty(customDomain)
          ? []
          : [
              {
                name: customDomain
                bindingType: 'Auto'
              }
            ]
      }
      secrets: [
        {
          name: 'approval-password'
          value: approvalPassword
        }
      ]
      registries: [
        {
          server: registry.properties.loginServer
          identity: workloadIdentity.id
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'server'
          image: containerImage
          env: [
            {
              name: 'PUBLIC_URL'
              value: 'https://${hostname}'
            }
            {
              name: 'APPROVAL_PASSWORD'
              secretRef: 'approval-password'
            }
            {
              name: 'ALLOW_REGISTRATION'
              value: string(allowRegistration)
            }
            {
              // Only Azure's ingress can reach the container, and it adds the caller's address at
              // the end of X-Forwarded-For. Uvicorn takes the last address that is not in these
              // private ranges, so an address that the caller made up is never used.
              name: 'TRUSTED_PROXIES'
              value: '100.64.0.0/10,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16'
            }
          ]
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          volumeMounts: [
            {
              volumeName: 'state'
              mountPath: '/data'
            }
          ]
          probes: [
            {
              type: 'Startup'
              httpGet: healthCheck
              periodSeconds: 2
              timeoutSeconds: 2
              failureThreshold: 60
            }
            {
              type: 'Liveness'
              httpGet: healthCheck
              periodSeconds: 30
              timeoutSeconds: 5
              failureThreshold: 3
            }
          ]
        }
      ]
      volumes: [
        {
          name: 'state'
          storageType: 'AzureFile'
          storageName: environment::stateStorage.name
          mountOptions: 'uid=1000,gid=1000,file_mode=0600,dir_mode=0700,nobrl'
        }
      ]
      scale: {
        minReplicas: minReplicas
        // Never more than one. The server keeps its state in one file and assumes it is alone.
        maxReplicas: 1
      }
    }
  }
  dependsOn: [
    registryPull
  ]
}

// Free, and renewed by Azure for as long as the DNS records stay in place.
resource certificate 'Microsoft.App/managedEnvironments/managedCertificates@2025-07-01' = if (!empty(customDomain)) {
  parent: environment
  name: '${appName}-cert-${uniqueString(customDomain)}'
  location: location
  properties: {
    subjectName: customDomain
    domainControlValidation: 'CNAME'
  }
  dependsOn: [
    app
  ]
}

output mcpUrl string = 'https://${hostname}/mcp'
