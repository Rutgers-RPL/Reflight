"""Run a single Renode Monitor batch and publish completed output files."""

from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory, mkdtemp
import uuid

from .capture import write_decoded, write_gpio
from .scenario import NANOSECONDS, Scenario, prepare_flight_tables
from .schema import ConfigError, input_file


class RunError(RuntimeError):
    """Renode failed to complete the requested simulation."""


@dataclass(frozen=True)
class Result:
    directory: Path
    elapsed_ns: int
    reason: str


def _quoted(value: Path | str) -> str:
    argument = value.as_posix() if isinstance(value, Path) else value
    if any(ord(char) < 32 or char in '"\\;' for char in argument):
        raise ConfigError(f"unsupported character in Renode argument {argument!r}")
    return f'"{argument}"'


def _last_lines(transcript: str) -> str:
    diagnostics = [line.strip() for line in transcript.splitlines()
                   if line.strip() and not line.lstrip().startswith("(monitor)")]
    return "\n".join(diagnostics[-10:])


def _run_monitor(executable: str, commands: list[str], scratch: Path, end_ns: int,
                 log: Path, verbose: bool) -> None:
    marker = f"REFLIGHT_COMPLETE_{uuid.uuid4().hex}"
    batch = "; ".join([*commands, f'echo "{marker}"', "quit"])
    native_config = scratch / "renode.config"
    native_config.write_text(f"[general]\nhistory-path = {(scratch / 'history').as_posix()}\n",
                             encoding="utf-8")
    arguments = [executable, "--disable-gui", "--console", "--plain", "--config",
                 str(native_config), "-e", batch]
    try:
        with log.open("wb") as stream:
            result = subprocess.run(arguments, cwd=scratch, stdin=subprocess.DEVNULL,
                                    stdout=stream, stderr=subprocess.STDOUT,
                                    timeout=max(60, 30 + 10 * end_ns / NANOSECONDS))
    except subprocess.TimeoutExpired as exc:
        raise RunError("Renode timed out") from exc
    except OSError as exc:
        raise RunError(f"could not launch Renode: {exc}") from exc
    transcript = log.read_text(encoding="utf-8", errors="replace")
    if verbose:
        print(transcript, end="")
    lines = transcript.splitlines()
    elapsed = re.findall(r"(?m)^REFLIGHT_ELAPSED_NS=([0-9]+)\s*$", transcript)
    failed = re.search(r"(?im)^Fatal error:|CPU abort detected|CPU aborted|^\S+ \[ERROR\]",
                       transcript)
    if (result.returncode != 0 or marker not in lines or failed
            or elapsed != [str(end_ns)]):
        raise RunError(f"Renode failed (exit {result.returncode})\n{_last_lines(transcript)}")


def _firmware(path: Path) -> Path:
    path = input_file(path, "--firmware")
    with path.open("rb") as stream:
        if stream.read(4) != b"\x7fELF":
            raise ConfigError(f"--firmware is not an ELF file: {path}")
    return path


def _sources(scratch: Path) -> str:
    model_dir = scratch / "models"
    model_dir.mkdir()
    for resource in sorted(resources.files("reflight").joinpath("renode_models").iterdir(),
                           key=lambda item: item.name):
        if resource.name.endswith(".cs") and resource.is_file():
            (model_dir / resource.name).write_bytes(resource.read_bytes())
    files = sorted(model_dir.glob("*.cs"))
    if not files:
        raise RunError("the Reflight installation is missing Renode sources")
    return "include " + " ".join(_quoted(file) for file in files)


def run(firmware: Path, platform: Path, scenario: Scenario, *,
        output_dir: Path | None = None, renode_path: Path | None = None,
        verbose: bool = False) -> Result:
    firmware = _firmware(firmware)
    platform = input_file(platform, "--platform")
    if platform.suffix.lower() != ".repl":
        raise ConfigError("--platform must be a Renode .repl file")
    executable = (str(input_file(renode_path, "--renode-path"))
                  if renode_path is not None else shutil.which("renode"))
    if executable is None:
        raise RunError("Renode was not found on PATH. Use --renode-path.")
    output_root = (output_dir or scenario.directory).resolve()
    output_root.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix=".reflight-", dir=output_root.parent) as directory:
        scratch = Path(directory)
        tables, end_ns, reason = prepare_flight_tables(scenario, scratch)
        commands = ['mach create "reflight"', _sources(scratch),
                    "machine LoadPlatformDescription " + _quoted(platform)]
        if verbose:
            commands.append("logLevel -1")
        for name, sensor in sorted(scenario.sensors.items()):
            commands.append(f"{name} SetFlightSeed {scenario.random_seed} {_quoted(name)}")
            if sensor.source is not None:
                table = tables[sensor.source]
                commands.append(f"{name} LoadFlightTable {_quoted(table.path)}")
                for key, header in sorted(sensor.columns.items()):
                    commands.append(f"{name} MapFlightColumn {_quoted(key)} {table.columns[header]}")
            for field in sorted(sensor.bias.keys() | sensor.noise.keys()):
                bias, noise = sensor.bias.get(field, 0), sensor.noise.get(field, 0)
                commands.append(f'{name} SetFlightAdjustment {_quoted(field)} "{bias!r}" "{noise!r}"')
            commands.append(f"{name} ValidateFlightInput")

        for name, flash in scenario.flash.items():
            if flash.image is not None:
                commands.append(f"{name} LoadMainArray {_quoted(flash.image)}")
            else:
                commands.append(f"{name} ValidateFlash")
        commands.append("sysbus LoadELF " + _quoted(firmware))
        stage = scratch / "output"
        stage.mkdir()
        log = stage / "renode.log"
        uart = scenario.telemetry
        uart_times = scratch / "uart-times.csv"
        gpio_events = scratch / "gpio-events.csv"
        if uart is not None:
            commands.append(f"{uart.peripheral} CreateFileBackend {_quoted(stage / uart.file)}")
            if uart.packet is not None:
                commands.append(f'machine ReflightCaptureUart {_quoted(uart.peripheral)} {_quoted(uart_times)}')
        if scenario.gpio:
            commands.append(f"machine ReflightOpenGpioCapture {_quoted(gpio_events)}")
            for index, name in enumerate(scenario.gpio.values()):
                commands.append(f"machine ReflightCaptureGpio {_quoted(name)} {index}")

        commands.append(f"emulation ReflightRunForNanoseconds {end_ns}")
        if uart is not None:
            commands.append(f"{uart.peripheral} CloseFileBackend {_quoted(stage / uart.file)}")
        if scenario.gpio or (uart is not None and uart.packet is not None):
            commands.append("machine ReflightCloseCaptures")
        for name, flash in scenario.flash.items():
            if flash.export is not None:
                commands.append(f"{name} ExportMainArray {_quoted(stage / flash.export)}")

        output_root.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destination = Path(mkdtemp(prefix=f"{timestamp}-", dir=output_root))
        try:
            _run_monitor(executable, commands, scratch, end_ns, log, verbose)
            if uart is not None and uart.packet is not None:
                write_decoded(stage / uart.file, uart_times, uart.packet)
            if scenario.gpio:
                write_gpio(gpio_events, stage / "gpio_events.csv", tuple(scenario.gpio))
        except (RunError, OSError, ValueError, KeyboardInterrupt) as exc:
            if log.is_file():
                saved_log = log.replace(destination / log.name)
                detail = f"Renode log: {saved_log}"
            else:
                detail = f"Run directory: {destination}"
            if isinstance(exc, KeyboardInterrupt):
                raise
            raise RunError(f"{exc}\n{detail}") from exc

        for artifact in stage.iterdir():
            artifact.replace(destination / artifact.name)
    return Result(destination, end_ns, reason)
