# Security

Fansmith runs a service as root and can update itself, so please report problems privately:
use **Security → Report a vulnerability** on GitHub. Do not open a public issue.

Supported: the newest release only.

## Design

- The app runs as your user. The service validates every request and never accepts file paths.
- polkit decides who may change what. Enabling fans, safety limits and updates need an
  administrator password.
- Updates come from an APT repository signed with a dedicated key that is only used for Fansmith.
  Whoever controls that key or the maintainer's GitHub account can ship software that runs as
  root. Set updates to "Do not download" if you do not accept that.
