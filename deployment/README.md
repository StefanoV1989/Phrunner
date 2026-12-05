# Linux service example (trusted loopback only)

Example systemd template, not a public Internet deployment. One service and Unix account per application. Install the verified binary and ini in /opt/phrunner, readable by the instance account, and put its private configuration in /etc/phrunner/myapp.toml. Keep the code tree read-only for the service account where practical; grant write permission only to application runtime directories. Example: create system user and group phrunner-myapp, choose a unique loopback port, configure its root as /srv/sites/myapp, then copy phrunner@.service to /etc/systemd/system/.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now phrunner@myapp
sudo systemctl status phrunner@myapp
sudo journalctl -u phrunner@myapp
sudo systemctl restart phrunner@myapp
```

Do not run as root. The unit restarts on failure and uses SIGTERM. Config and source updates require restart; no nginx-style live config reload or public TLS support yet. The example has not been tested on a deployed system. ProtectHome means /home-based roots are not available with this template. No production endorsement.
