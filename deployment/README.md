# Linux service example (trusted loopback only)

Example systemd template, not a public Internet deployment. One service and Unix account per application. Install the verified binary and ini in /opt/phrunner, readable by the instance account, and put its private configuration in /etc/phrunner/myapp.toml. Keep the code tree read-only for the service account where practical; grant write permission only to application runtime directories. Example: create system user and group phrunner-myapp, choose a unique loopback port, configure its root as /srv/sites/myapp, then copy phrunner@.service to /etc/systemd/system/.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now phrunner@myapp
sudo systemctl status phrunner@myapp
sudo journalctl -u phrunner@myapp
sudo systemctl restart phrunner@myapp
```

Do not run as root. The unit restarts on failure and uses SIGTERM. Config updates and persistent source changes require restart; classic PHP source can be atomically replaced with OPcache revalidation. Direct TLS is supported on loopback; no native public multi-domain edge or live config reload yet. The example has not been tested on a deployed system. ProtectHome means /home-based roots are not available with this template. No production endorsement.

## Multiple isolated sites (edge example)

Use one separate Unix account and loopback service per domain, not a shared PHP process. In the v0.3 candidate configure `hosts = ["site-a.example.com"]` under each `[server]` with a unique port. A managed Caddy or Nginx edge may route exact domains to those ports; [Caddyfile.example](Caddyfile.example) shows the routing layout. This is an integration example, not a security-reviewed public deployment. The PHP application must explicitly trust only a controlled edge before using forwarded client addresses/schemes; PHrunner itself does not trust arbitrary forwarded headers. Test TLS, redirects, authentication and cookie flags before external exposure. Validate config with `phrunner --check-config /etc/phrunner/site-a.toml`; the actual server startup additionally tests certificate parsing and binding.

## Native multi-site router (v0.4 candidate)

Copy phrunner-edge.toml to /etc/phrunner/phrunner.toml and phrunner-edge.service to the systemd unit directory. Create a dedicated non-root edge user, and separate backend users/services as above. Start the backends on configured loopback ports, check the global route config with `phrunner check-sites --config /etc/phrunner/phrunner.toml`, then enable the edge service. Edit the route file atomically and use `systemctl reload phrunner-edge` to reload host mappings; invalid input keeps the old map. Changes to listener, TLS paths or admission limits require restart. Admin-controlled configs only. The edge overwrites incoming forwarding headers but the PHP application must explicitly configure trusted proxies if it consumes them. Do not expose public traffic or untrusted tenants before review. Current edge supports bounded buffered HTTP, not streaming or upgrades.
