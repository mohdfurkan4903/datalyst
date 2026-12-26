# Domain, HTTPS and proxy

A proxy stands in front of Datalyst. It handles HTTPS and sends each request to the API or the web app. HTTPS protects passwords, and browsers only allow the microphone with it (or on `localhost`).

- **No proxy yet:** use the included [Caddy](#caddy-included). It gets and renews the certificate itself.
- **You already run Nginx:** use [our config](#nginx).
- **Something else,** such as Traefik or a cloud load balancer: see [Any other proxy](#any-other-proxy).

## First: the domain

At your domain provider, add a DNS record that points to the server:

| Type | Name | Value |
|---|---|---|
| A | `datalyst` | The server's public IP address |

Then open ports 80 and 443 in the server's firewall and in your cloud's network settings.

## Caddy (included)

Set the domain in `deploy/.env`:

```dotenv
SITE_ADDRESS=datalyst.example.com
```

Start Datalyst, or run the same command again after a change:

```bash
docker compose -f deploy/compose.yaml up -d
```

Caddy gets a free certificate from Let's Encrypt and renews it. If it doesn't work, the reason is in its log:

```bash
docker compose -f deploy/compose.yaml logs proxy
```

The usual causes are a DNS record that doesn't point to the server yet, or a closed port 80 or 443.

**Your own certificate**, for example inside a company network. Put `cert.pem` and `key.pem` in `deploy/certs`, and create `deploy/compose.override.yaml`:

```yaml
services:
  proxy:
    volumes:
      - ./certs:/certs:ro
```

Add this line to `deploy/Caddyfile`, under the first line:

```
tls /certs/cert.pem /certs/key.pem
```

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml up -d
```

Replace the files yourself before the certificate expires, then restart `proxy`.

**Other ports:** set `HTTP_PORT` and `HTTPS_PORT` in `deploy/.env`. Automatic certificates need 80 and 443.

## Nginx

These steps are for Ubuntu and Debian.

1. Start Datalyst without Caddy. The API then listens on `127.0.0.1:8000` and the web app on `127.0.0.1:8501`. (Skip this if you run Datalyst [without Docker](install-without-docker.md).)

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.own-proxy.yaml up -d
```

Use both `-f` options in every later command too, such as upgrades. Otherwise Caddy starts again.

2. Install Nginx and Certbot, which gets and renews the certificate:

```bash
sudo apt install -y nginx certbot python3-certbot-nginx
```

3. Copy [our config](../deploy/nginx.conf), with your domain in it:

```bash
sed 's/datalyst.example.com/YOUR-DOMAIN/' deploy/nginx.conf | sudo tee /etc/nginx/conf.d/datalyst.conf
```

4. Check it and load it:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

5. Turn on HTTPS. Certbot adds it to the config and renews the certificate on its own:

```bash
sudo certbot --nginx --redirect -d YOUR-DOMAIN
```

To use your own certificate instead of step 5, add these lines next to `listen 80`:

```nginx
listen 443 ssl;
ssl_certificate     /etc/ssl/datalyst/cert.pem;
ssl_certificate_key /etc/ssl/datalyst/key.pem;
```

If you change `API_PORT` or `UI_PORT` in `deploy/.env`, change the ports in the config too. If you allow uploads above 200 MB, raise `client_max_body_size`.

## Any other proxy

Start Datalyst as in step 1 for Nginx, then send:

| Path | To |
|---|---|
| `/api/*`, `/health`, `/ready` | API, port 8000 |
| `/mcp`, `/oauth/*` | API, port 8000 |
| `/.well-known/oauth-authorization-server` | API, port 8000 |
| `/.well-known/oauth-protected-resource` and `/.well-known/oauth-protected-resource/mcp` | API, port 8000 |
| Everything else | Web app, port 8501 |

The proxy must:

- support **WebSockets** for the web app;
- pass the original **`Host`** header and set **`X-Forwarded-Proto`** to `https`. If it can't, set `DATALYST__MCP__PUBLIC_URL` to the site's address;
- add the caller's address to **`X-Forwarded-For`**, at the end. Without it, all people seem to come from one address, and wrong passwords of one can lock an account for everyone;
- allow requests as large as your **upload limit** (200 MB);
- wait at least **5 minutes** for an answer;
- allow `microphone=(self)` if it sends a `Permissions-Policy` header.

If the proxy runs on another machine, the ports in `deploy/compose.own-proxy.yaml` must listen on a private address it can reach, never on a public one.
