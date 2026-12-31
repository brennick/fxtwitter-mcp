# fxtwitter-mcp

An MCP server that lets Claude, ChatGPT and Codex read X posts without opening a browser. It covers the whole [FxTwitter API](https://docs.fxembed.com/api/twitter/), runs on Azure Container Apps, and only lets in apps that you approve with a password. Sign-in comes from [mcp-oauth-starter](https://github.com/brennick/mcp-oauth-starter).

It only reads. It cannot post, like or follow, and it sees only what is public.

## Tools

| Tool | What it returns |
| --- | --- |
| `get_post` | One post, with its media, poll, quoted post and community note. Articles come in full. |
| `get_thread` | A whole thread by one author |
| `get_conversation` | A post, its thread and the replies |
| `get_reposters` | Who reposted a post |
| `get_profile` | Bio, counts, join date and verification |
| `get_account_about` | Where an account is based and how often its name changed |
| `get_user_posts` | A user's latest posts and reposts, with or without replies |
| `get_user_articles` | A user's articles |
| `get_user_media` | A user's posts with photos or videos |
| `get_followers`, `get_following` | Who follows a user, and who they follow |
| `get_trends` | What is trending |
| `get_quotes`, `search_posts`, `search_users`, `typeahead` | Turned off by FxTwitter. See [Known limits](#known-limits). |

Posts can be given as a link or an ID, and users as a handle, a profile link or `id:` and a numeric ID.

Results are shortened to what you would want to read, because one page of replies is about 65 KB as FxTwitter sends it. Every tool that shortens has a `full` option that returns all of it. Lists return a `next_cursor` when there is more.

## Deploy to Azure

You need the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), signed in with `az login`. Then run:

```sh
./scripts/deploy-azure.sh
```

The first run generates your approval password and saves it in `.env`, which git ignores. When it is done it prints the URL of your server. Run it again to deploy a new version.

It creates a resource group called `fxtwitter-mcp-rg` in West US 2 with a container registry, the Container App and its environment, a storage account with a small file share, a log workspace, and an identity that lets the app pull its image. To change the name or region, set `RESOURCE_GROUP`, `APP_NAME` or `LOCATION`. The other settings are in [.env.example](.env.example).

To remove everything, delete the resource group.

### Use your own domain

This is optional. It gives the server a shorter address, and as of December 2026 it is the only way to change its logo in Claude. Claude [ignores the icon that a server sends](https://github.com/anthropics/claude-ai-mcp/issues/152) and shows the favicon of the main domain, so on Azure's address you get the Microsoft logo. On `fxtwitter.example.com` you get the icon of `example.com`.

1. Deploy once without a domain.
2. Add two DNS records. For `fxtwitter.example.com` they are:

   | Type | Name | Value |
   | --- | --- | --- |
   | CNAME | `fxtwitter` | The host in the URL that the script printed, without `https://` and `/mcp` |
   | TXT | `asuid.fxtwitter` | What `az containerapp show-custom-domain-verification-id` prints |

   On Cloudflare, set the CNAME to DNS only. Azure cannot issue or renew the certificate through a proxy.
3. Put `CUSTOM_DOMAIN=fxtwitter.example.com` in `.env` and run the script again. The first time takes about seven minutes, because Azure has to issue a certificate.

Azure issues the certificate for free and renews it while both records are in place. The server only answers to one address, so a connector that uses the old one has to be removed and added again.

### Restrict which networks can connect

This is optional. Put these in `.env` and run the script again:

```sh
RESTRICT_INGRESS=true
SIGN_IN_IPS=203.0.113.7
```

Azure then allows [Claude's addresses](https://platform.claude.com/docs/en/api/ip-addresses) and your networks. Existing deployments can keep `CLAUDE_ONLY=true` as the old name for `RESTRICT_INGRESS=true`. Replace the example IP with the public IPv4 address of the network you use to approve connections. Include any other networks where you run Codex locally, separated by commas.

To include ChatGPT, also set `ALLOW_CHATGPT=true` in `.env`. Each deploy uses curl and Python 3 to fetch and check [OpenAI's connector ranges](https://developers.openai.com/api/docs/guides/ip-addresses). Run the script again if OpenAI changes its ranges. A failed download stops the deploy before it changes Azure.

- Other users of each service share its network addresses. Each new connection still needs your approval password.
- With your own domain, [DigiCert's addresses](https://knowledge.digicert.com/alerts/ip-address-domain-validation) are let in too, because Azure cannot renew the certificate otherwise. DigiCert adds addresses now and then. They are in `infra/main.bicep`, so check that list if a renewal fails.

### What it costs

The registry is about $5 a month. The app stops when nobody is using it, so it adds little on top, but the first call after a break has to wait for it to start. With `MIN_REPLICAS=1` it runs all the time, for about $8 a month more. These are West US 2 prices from December 2026.

## Add it to Claude

In Claude, open Settings, then Connectors, choose Add custom connector and paste the URL that the script printed. It ends in `/mcp`. Claude fills in a name based on the address, such as "Azurecontainerapps MCP". Change it to something like "FxTwitter" before you add the connector, because renaming it later means removing it and adding it again.

Claude then opens a page that asks for your approval password.

Then paste an x.com link into a chat and ask about it.

## Add it to ChatGPT

In [ChatGPT Plugins](https://chatgpt.com/plugins), choose **+** and **Add custom MCP server**. Enter a name and description, paste the HTTPS URL ending in `/mcp`, and choose OAuth. If asked for a registration method, select Client ID Metadata Document (CIMD). Create and install the plugin, then approve it on your server's sign-in page. See [OpenAI's setup guide](https://developers.openai.com/plugins/deploy/connect-chatgpt).

## Add it to Codex

Replace the example URL with the one printed by the deploy script.

```sh
codex mcp add fxtwitter --url https://fxtwitter.example.com/mcp --oauth-client-registration cimd
```

Approve the connection in your browser. If sign-in doesn't open automatically, run `codex mcp login fxtwitter`. Check `codex mcp list` for OAuth status. In a new session, ask FxTwitter to read `https://x.com/jack/status/20`.

## Known limits

- **Search is off.** FxTwitter turned off post search, user search, typeahead and quotes. The tools are here and will work when it turns them back on. Until then they return its error.
- **Timelines need a workaround.** Since December 2026 FxTwitter [fails for every timeline without replies](https://github.com/FxEmbed/FxEmbed/issues/2850). `get_user_posts` then loads the timeline with replies and takes the replies out, so a page can have fewer posts than you asked for.
- **Handles are not always found.** FxTwitter often says "User not found" about accounts that exist but that it has not looked up lately. The server then looks for the account's numeric ID, which works better. In a test on December 23, 2026, 21 of 24 handles failed at first and this recovered 6 of them. Reading one of the account's posts first also helps, because it tells the server the ID.
- **One copy only.** Sign-ins are kept in one file, so the app never runs more than one replica. If an app renews its sign-in during a deploy, you may have to approve it again.
- **Clients have to use a metadata document,** as Claude does. For one that registers itself, set `ALLOW_REGISTRATION=true`.

## Development

You need Python 3.11 or newer.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest
ruff check . && ruff format --check . && mypy
```

`pytest -m live` runs every tool against the real FxTwitter API.

To run the server on your own computer:

```sh
export PUBLIC_URL=http://127.0.0.1:8000
export APPROVAL_PASSWORD=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
echo $APPROVAL_PASSWORD
fxtwitter-mcp
```

Then in a second terminal, from the same folder:

```sh
.venv/bin/fastmcp call http://127.0.0.1:8000/mcp get_post post=https://x.com/jack/status/20 --auth oauth
```

## License

[MIT](LICENSE)
