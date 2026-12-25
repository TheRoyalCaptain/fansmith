# Contributing

Thank you for helping. Hardware reports are as welcome as code.

## Development

You never need real fans: everything runs against a simulated `/sys`.

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-pytest
pytest                                   # tests
python3 -m fansmith.app.main --demo      # the app on simulated hardware
python3 tools/build_deb.py               # the package, in dist/
```

## Rules

- Branch from `main` and open a pull request. CI must pass.
- Code, comments and commit messages are in English.
- A change to fan control or safety needs a test that fails without it.
- New UI text goes through `_()` and gets a Dutch line in `po/nl.po`.
- Adding a fan driver: say in the pull request which board you verified it on, including that
  "Automatic (BIOS)" hands control back.
- Never add personal data, serial numbers or paths from your own machine.
- Contributions are licensed under GPL-3.0-or-later. Name the source of any code you did not write.
