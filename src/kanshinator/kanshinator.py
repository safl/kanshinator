#!/usr/bin/env python3
import argparse
import errno
import re
import sys
from json import loads
from pathlib import Path
import signal
import subprocess
from subprocess import run
from typing import Any, Dict, List

try:
    import tomllib
except ImportError:
    import tomli as tomllib

from dataclasses import dataclass

__version__ = "0.0.1"

DEFAULT_KANSHINATOR_CONFIG_PATH = (
    Path.home() / ".config" / "kanshinator" / "config.toml"
)
OUTPUT_MODE_ORDERING = ["width", "height", "refresh"]  # Used by sorted / max / min
OUTPUT_IDENT_KEYS = ["make", "model", "serial"]


def set_mode(kanshination):
    """Sets mode using functions such as "max" / "min", or explicitly"""

    funcs = {"min": min, "max": max}

    for output, output_config in kanshination:
        mode = output_config.get("mode", "max")
        match mode:
            case list():
                output_config["mode"] = "x".join([str(val) for val in mode])

            case str() if mode in ["min", "max"]:
                data = funcs.get(mode)(
                    output.modes,
                    key=lambda x: tuple(x.get(key) for key in OUTPUT_MODE_ORDERING),
                )
                output_config["mode"] = "x".join(
                    [str(val) for val in [data.get("width"), data.get("height")]]
                )
            case _:
                print(f"Unhandled mode({mode})")


def set_scale(kanshination):
    """Sets scale based on weak assumption that HIPDI is higher than 3440 x 1440"""

    for output, output_config in kanshination:
        if not output_config.get("scale", None):
            continue

        width, height = [int(val) for val in output_config.get("mode").split("x")[:2]]
        pixels = width * height
        if pixels > (3440 * 1440):
            output_config["scale"] = 2.0


def set_position_left_to_right(kanshination):
    """
    Place outputs next to each other in the order they are described in
    kanchinator.toml

    Note that this function assumes that set_mode() has been called.
    """

    offset = 0
    for output, output_config in kanshination:
        width, height = [int(val) for val in output_config.get("mode").split("x")[:2]]
        output_config["position"] = f"{offset},0"
        offset += int(width / output_config.get("scale", 1.0))


@dataclass
class SwayOutput:
    """A selective representation of Display Outputs as reported by 'swaymsg'"""

    name: str  # As reported by 'swaymsg'
    modes: List[Dict[str, Any]]  # As reported by 'swaymsg'
    ident: str  # A white-space delimited concatenation of OUTPUT_IDENT_KEYS

    @classmethod
    def from_data(cls, data):
        return cls(
            name=data.get("name"),
            modes=data.get("modes"),
            ident=" ".join([data.get(key, "UNKNOWN") for key in OUTPUT_IDENT_KEYS]),
        )


@dataclass
class Profile:
    """
    Representation of a 'profile' in a Kanshi configuration
    """

    name: str
    outputs: Dict[str, Dict[Any, Any]]


@dataclass
class KanshinatorConfig:
    """Representation of a default Kanshinator Configuration"""

    kanshi_config: Path
    kanshi_launch: bool

    @classmethod
    def default(cls):
        return cls(kanshi_config=None, kanshi_launch=False)

    @classmethod
    def from_data(cls, data):
        path = data.get("kanshi_config", None)

        return cls(
            kanshi_config=Path(path).expanduser() if path else path,
            kanshi_launch=data.get("kanshi_launch", False),
        )


class SwayOutputCollection:
    """
    A collection of 'Output' instances and related helper functions

    Helper functions are provided to to populate the collection by parsing the output
    of 'swaymsg' and retrieve output-instances from the collection by matching on the
    combination of "make", "model", and "serial".
    """

    def __init__(self):
        self.outputs: List[SwayOutput] = []

    def populate(self):
        """Populates the collection using output 'swaymsg -t get_outputs'"""

        proc = run(
            ["swaymsg", "-t", "get_outputs"],
            capture_output=True,
            text=True,
            check=True,
            encoding="UTF-8",
        )

        self.outputs = [SwayOutput.from_data(data) for data in loads(proc.stdout)]

    def get_output_by_pattern(self, pattern: str):
        """Returns an 'Output' that whose 'ident' matches the given 'pattern'"""

        for output in self.outputs:
            if re.match(pattern, output.ident):
                return output

        return None

    def as_profile(self):
        """Returns a profile for the outputs in the collection"""

        kanshination = [(output, {"mode": "max"}) for output in self.outputs]
        set_mode(kanshination)
        set_scale(kanshination)
        set_position_left_to_right(kanshination)

        profile = Profile("auto", outputs={})
        for output, output_config in kanshination:
            profile.outputs[output.name] = output_config

        return profile


def scfg_from_profiles(profiles: List[Profile]):
    """
    Returns a string representation of a Kanshi configuration file in the
    "simple-configuration-file" (sfg) format from a list of profiles
    """

    lines = []
    for profile in profiles:
        lines.append(f"# profile({profile.name}): emitted; provided below")
        lines.append('profile "%s" {' % profile.name)
        for name, attrs in profile.outputs.items():
            lines.append('    output "%s" {' % name)
            for key, val in attrs.items():
                lines.append(f"        {key} {val}")
            lines.append("    }")
        lines.append("}")

    return "\n".join(lines)


def data_to_profiles(profile_configs: Dict[Any, Any], outputs: SwayOutputCollection):

    profiles = []
    for name, profile_config in profile_configs.items():
        profile_outputs = profile_config.get("output", {}).items()

        kanshination = []
        for output_pattern, output_config in profile_outputs:
            output = outputs.get_output_by_pattern(output_pattern)
            if not output:
                break

            kanshination.append((output, output_config))

        if len(kanshination) != len(profile_outputs):
            print(f"# profile({name}): skipped; no match for pattern({output_pattern})")
            continue

        set_mode(kanshination)
        set_scale(kanshination)
        set_position_left_to_right(kanshination)

        profile = Profile(name, outputs={})
        for output, output_config in kanshination:
            profile.outputs[output.name] = output_config
        profiles.append(profile)

    return profiles


def parse_args():
    """Parse command-line interface."""

    parser = argparse.ArgumentParser(
        prog=Path(sys.argv[0]).stem,
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_KANSHINATOR_CONFIG_PATH,
        help="Path to kanshinator configuraiton file",
    )

    parser.add_argument(
        "--profile",
        type=str,
        help="Only emit this profile.",
    )

    return parser.parse_args()


def main(args=None):

    if args is None:
        args = parse_args()

    outputs = SwayOutputCollection()
    outputs.populate()

    if args.config.exists():
        data = tomllib.loads(args.config.read_text())

        config = KanshinatorConfig.from_data(data.get("kanshinator", {}))
        if args.profile:
            profiles = data_to_profiles(
                {args.profile: data.get("profile", {}).get(args.profile, {})}, outputs
            )
        else:
            profiles = data_to_profiles(data.get("profile", {}), outputs)

    else:
        config = KanshinatorConfig.default()
        profiles = [outputs.as_profile()]

    # Overwrite or dump to stdout
    scfg = scfg_from_profiles(profiles)
    if config.kanshi_config and config.kanshi_config.exists():
        config.kanshi_config.write_text(scfg)
    else:
        print(scfg)

    if config.kanshi_launch:
        try:
            with subprocess.Popen(["kanshi"]) as process:
                try:
                    process.wait()
                except KeyboardInterrupt:
                    process.send_signal(signal.SIGINT)
                    process.terminate()
        except subprocess.SubprocessError as e:
            print(f"Subprocess error: {e}")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(errno.EINTR)
