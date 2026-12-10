# Security notes

RemoteLink is remote-control software. Its commands can transmit input, launch applications, expose a screen stream, and request lock/unlock or power actions. Review the Android client, Windows agent, tunnel configuration, and install scripts before use.

- Use test devices and accounts while evaluating the reconstruction.
- Do not commit passwords, pairing tokens, device identity files, tunnel addresses, certificate/private-key files, local config, or logs.
- Do not publish security reports containing live endpoints or credentials. Use GitHub private vulnerability reporting if enabled for the repository; otherwise contact the maintainer privately.
- The Windows installer modifies services, credential-provider registration, firewall rules, startup tasks, and may download additional software. Review it before execution.
