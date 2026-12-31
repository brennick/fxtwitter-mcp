// Read from the environment, so that the password never appears in a command line.
using 'main.bicep'

param appName = readEnvironmentVariable('APP_NAME')
param location = readEnvironmentVariable('LOCATION')
param containerRegistryName = readEnvironmentVariable('ACR_NAME')
param containerImage = readEnvironmentVariable('IMAGE')
param approvalPassword = readEnvironmentVariable('APPROVAL_PASSWORD')
param allowRegistration = bool(readEnvironmentVariable('ALLOW_REGISTRATION'))
param minReplicas = int(readEnvironmentVariable('MIN_REPLICAS'))
param customDomain = readEnvironmentVariable('CUSTOM_DOMAIN')
param restrictIngress = bool(readEnvironmentVariable('RESTRICT_INGRESS', readEnvironmentVariable('CLAUDE_ONLY', 'false')))
param chatgptIps = json(readEnvironmentVariable('CHATGPT_IPS', '[]'))
param signInIps = filter(split(replace(readEnvironmentVariable('SIGN_IN_IPS'), ' ', ''), ','), ip => !empty(ip))
