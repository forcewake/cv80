# Working on the CV80 utility

## Calling the CLI

Run `./cv80 --help` in the checkout to discover the commands. Python callers can pass the absolute path to `cv80` and each argument as a separate subprocess argument, including photo paths with spaces.

| Command | Result |
| --- | --- |
| `prepare INPUT OUTPUT --preset photo` | Creates a local preview JPEG and exits. Works offline on a Mac. |
| `devices` | Writes a JSON array to stdout. Each entry includes `address`, `name` when known, `paired`, `connected` and `services`. |
| `status --address ADDRESS` | Writes a JSON object with integer `device`, `print`, `charging` and `battery` codes, plus the `mcu` version string. Battery is a level reported by the device. |
| `print --prepared OUTPUT --address ADDRESS` | Sends the preview bytes once. Exit status zero follows the printer’s completion event. |

For a requested print, use the selected device's address and wait for the command to exit. Keep stderr separate from stdout when reading JSON. A nonzero exit reporting unknown completion can mean that the sheet already printed. Check the physical outcome before retrying. Redact Bluetooth addresses when sharing logs.

## Changing the code

- `cv80` owns the CLI, build cache, per-device lock and helper processes. The `prepare` and `print` commands share the same image pipeline. Keep the resulting JPEG identical for the same input and preset. The `print --prepared` path preserves the supplied JPEG bytes.
- `cv80_protocol.py` owns the RFCOMM framing and print sequence. Keep image verification and print completion as separate events. Preserve the single submission of the physical print command when a reply is lost.
- `platform/image/prepare.swift` owns rasterization and presets. `platform/macos/` contains the Bluetooth helpers. The RFCOMM bridge writes protocol bytes to stdout and diagnostics to stderr.
- Run `python3 -m unittest -v` for local checks. Use the simulator for automated print tests. Reserve physical printing for an explicitly requested hardware test.
- Record new firmware-specific behavior in [the protocol notes](docs/protocol.md). Use small synthetic inputs and remove device identifiers from test data.
