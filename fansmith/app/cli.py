"""fansmith-ctl: switch profiles and set speeds from a terminal or a keyboard shortcut."""

import argparse
import os
import sys

from gi.repository import GLib

from .. import report
from ..client import DBusClient
from .i18n import _
from .names import profile_name, with_entries


def ask(client, method, **args):
    """Call the service and wait for the answer."""
    answer = []
    client.call(method, args, lambda result, error: answer.append((result, error)))
    context = GLib.MainContext.default()
    while not answer:
        context.iteration(True)
    result, error = answer[0]
    if error:
        sys.exit(_("Error: {code}").format(code=error))
    return result


def find_profile(state, wanted):
    wanted = wanted.casefold()
    wanted = {"bios": "auto", "ultra-silent": "ultra_silent"}.get(wanted, wanted)
    for profile in state["profiles"]:
        if wanted in (profile["id"].casefold(), profile_name(profile).casefold()):
            return profile["id"]
    sys.exit(_("Unknown profile: {name}").format(name=wanted))


def main(argv=None, client=None):
    parser = argparse.ArgumentParser(prog="fansmith-ctl", description=_("Control Fansmith."))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help=_("show fans and temperatures"))
    commands.add_parser("profiles", help=_("list the profiles"))
    use = commands.add_parser("use", help=_("activate a profile"))
    use.add_argument("profile")
    every = commands.add_parser("all", help=_("set all fans to a percentage"))
    every.add_argument("percent", type=int)
    commands.add_parser("report", help=_("print an anonymous hardware report"))
    args = parser.parse_args(argv)
    if args.command == "report":
        print(report.build())
        return 0
    client = client or DBusClient()
    if os.geteuid() == 0:
        sys.exit("Run this as your own user.")
    state = ask(client, "get_state")

    if args.command == "status":
        print(_("Profile: {name}").format(name=next(
            profile_name(p) for p in state["profiles"] if p["id"] == state["effective"])))
        for fan in state["fans"]:
            rpm = "-" if fan["rpm"] is None else f"{fan['rpm']} rpm"
            percent = "-" if fan["percent"] is None else f"{fan['percent']} %"
            name = fan["name"] or f"{fan['chip']} {fan['channel']}"
            print(f"  {name:<24}{rpm:>10}{percent:>7}")
        for sensor in state["sensors"]:
            if sensor["temp"] is not None and sensor["kind"] in ("cpu", "gpu"):
                print(f"  {sensor['chip'] + ' ' + sensor['label']:<24}{sensor['temp']:>7.0f} °C")
    elif args.command == "profiles":
        for profile in state["profiles"]:
            mark = "*" if profile["id"] == state["active"] else " "
            print(f"{mark} {profile_name(profile)}")
    elif args.command == "use":
        ask(client, "set_profile", profile_id=find_profile(state, args.profile))
    else:
        entries = {f["id"]: {"percent": args.percent} for f in state["fans"]
                   if f["controllable"] and f["enabled"]}
        profile_id = ask(client, "save_profile", data=with_entries(state, entries))
        ask(client, "set_profile", profile_id=profile_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
