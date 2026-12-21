# Host Faro Web

The archive contains the built Faro web interface, the Mapanare transfer policy, and the Rust source needed to build the protocol client. Visitors open the public HTTPS URL in their browser. The gateway signs in to the server they enter, so credentials and file contents pass through the host you operate.

## On a Linux VPS

1. Choose a hostname such as `app.faroapp.dev`. Point its DNS A record at the server's public IPv4 address. Add an AAAA record only if IPv6 reaches the same server. Use DNS-only mode when using the included Caddy configuration behind Cloudflare DNS.
2. Install Docker Engine with Compose. Allow inbound TCP 80 and 443 to Caddy. Allow outbound DNS, HTTPS for builds and certificates, and the supported remote control ports. Passive FTP also opens an outbound data connection to the same server on its advertised port above 1023.
3. Copy `faro-hosted.tar.gz` to the VPS. On a host with 80 and 443 available, run these commands in a fresh directory.

```sh
tar -xzf faro-hosted.tar.gz
printf 'FARO_HOST=app.faroapp.dev\n' > .env
docker compose up -d --build
docker compose ps
curl --fail https://app.faroapp.dev/healthz
```

The health endpoint returns `ok`. Open the same hostname, select **New connection**, then enter a server you own. For SFTP, compare the displayed SSH fingerprint with the server administrator's fingerprint. Upload a small file, download it, and check the bytes. An upstream with a firewall allowlist needs the gateway's outbound IP address.

## Behind an existing HTTPS reverse proxy

Build the image with `docker build -t faro-web:hosted .`. Publish its port only on the loopback address and route the public hostname through the existing proxy.

```sh
docker run -d --name faro-web --restart unless-stopped --read-only \
  --tmpfs /tmp:size=128m,mode=1777,nosuid,nodev,noexec \
  --cap-drop ALL --security-opt no-new-privileges --pids-limit 128 --memory 768m \
  -p 127.0.0.1:9080:8080 -e FARO_PUBLIC_ORIGIN=https://app.faroapp.dev faro-web:hosted
```

Preserve the original Host, set `X-Forwarded-Proto` to `https`, strip alternate forwarded-scheme headers, and overwrite `X-Faro-Client-IP` with the connecting client's IP. Forward the entire site including `/api/` to the private service. Keep request bodies and credentials out of proxy logs. The supplied Caddyfile implements these settings.

## Service limits

The hosted client accepts publicly routable servers on SFTP 22 or 2222 and FTP or explicit FTPS 21 or 2121. It pins the validated address for the session. Plain FTP sends credentials and file contents unencrypted on the gateway-to-server connection.

Each visitor gets a secure session cookie. Credentials are held in process memory until disconnect, idle expiry (one hour), or restart. Transfers use temporary memory-backed storage in the supplied Compose configuration. The service caps files at 16 MiB and runs up to four protocol operations at once. Run one gateway process and one replica with this in-memory session store.

## Rebuild the archive from a checkout

With sibling Mapanare and Faro checkouts, build the Wasm policy and frontend as described in the demo README. From the Mapanare root run `python demos/faro-web/deploy/package.py`. The resulting `demos/faro-web/build/faro-hosted.tar.gz` can be built on the VPS independently of either checkout.
