# Dedicated IP relay for API-Sports

API-Sports suspends free accounts whose requests come from shared or changing
IP addresses, such as GitHub's cloud runners or a proxy. Their support
recommends sending every request from one IP address that only we use. This
folder sets that up on a free Oracle Cloud server.

How it works:

```
GitHub Actions ──SSH tunnel──▶ your Oracle server (fixed IP) ──HTTPS──▶ api-sports.io
```

- The server runs a small proxy (tinyproxy) that is reachable only through the
  SSH tunnel. It forwards only to `*.api-sports.io` and refuses every other site.
- A `relay` login can only open that tunnel: it has no shell and no other forwarding.
- The engine refuses to contact API-Sports unless the tunnel is open
  (`APISPORTS_PROXY`). So a request can never go out from a shared IP again.
- Your API key still travels encrypted (HTTPS) from GitHub to API-Sports, so
  the server never sees it.

## One-time setup (about 20 minutes)

### 1. Create the free server

1. Sign up at **https://cloud.oracle.com** for an **Always Free** account.
   - Oracle asks for a card to verify you, but doesn't charge for Always Free resources.
   - The *home region* can't be changed later. Pick one near Europe or Africa,
     for example **UK South (London)**, **Germany Central (Frankfurt)** or
     **South Africa Central (Johannesburg)**.
2. In the console, open **Menu ☰ → Compute → Instances → Create instance**.
   - **Name:** `edge-relay`
   - **Image:** click *Change image* → **Canonical Ubuntu 24.04**
   - **Shape:** click *Change shape* → *Specialty and previous generation* →
     **VM.Standard.E2.1.Micro** (marked *Always Free-eligible*). If you see
     "out of capacity", try **Ampere → VM.Standard.A1.Flex** with 1 OCPU and 6 GB.
   - **Networking:** keep the defaults, and make sure **Assign a public IPv4 address** is ticked.
   - **Add SSH keys:** choose **Generate a key pair for me**, then click
     **Save private key**. It downloads a file like `ssh-key-2027-01-02.key`.
     Keep it; it's your own admin login.
   - Click **Create**. After a minute or two the state turns **Running**.
     Copy the **Public IP address** from the instance page.

### 2. Run the setup command on the server

On Windows, open **PowerShell** (Start menu → type *PowerShell*) and log in to
the server. Change the file name and IP to yours:

```
ssh -i $HOME\Downloads\ssh-key-2027-01-02.key ubuntu@YOUR_SERVER_IP
```

Type `yes` if it asks about the fingerprint. You're in when the prompt shows `ubuntu@edge-relay`.
Then paste this single line and press Enter:

```
curl -fsSL https://raw.githubusercontent.com/talk2brownn/talk2brownn/main/relay/setup.sh | sudo bash
```

It takes about a minute. It finishes by printing two checks, which should
both say **yes**, then the two secrets to copy.

### 3. Add the two secrets to GitHub

Open https://github.com/talk2brownn/talk2brownn/settings/secrets/actions and
click **New repository secret** twice:

| Name | Value |
|---|---|
| `RELAY_HOST` | the IP address the script printed |
| `RELAY_SSH_KEY` | the key it printed, from `-----BEGIN OPENSSH PRIVATE KEY-----` to `-----END OPENSSH PRIVATE KEY-----`, including both lines |

### 4. Tell API-Sports

Reply to support: *"All my requests now come from my dedicated server at
YOUR_SERVER_IP, used only by me. Could you please reinstate my account?"*

Once they confirm, the 06:12 and 18:12 runs use the relay automatically.

## Good to know

- **Keep the server running.** If you delete it and make a new one, the IP
  changes: run step 2 again, update both secrets and tell API-Sports the new IP.
- **Idle servers:** Oracle can reclaim Always Free servers that stay almost idle
  for 7 days. This relay uses very little CPU, so upgrading the account to
  **Pay As You Go** (Billing → Upgrade) avoids that. Always Free resources stay
  free after the upgrade, and you're only charged if you create paid resources.
- **Running the script again is safe.** It keeps the same key, so the GitHub secret stays valid.
- **If the tunnel fails,** the daily run shows a warning. It skips only the
  API-Sports sports; European football, draws and the site still update.
