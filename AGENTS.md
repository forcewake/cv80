# Working on the CV80 utility

## Calling the CLI

Run `./cv80 --help` in the checkout to discover the commands. Python callers can pass the absolute path to `cv80` and each argument as a separate subprocess argument, including photo paths with spaces.

| Command | Result |
| --- | --- |
| `prepare INPUT OUTPUT --preset photo` | Creates a local preview JPEG and exits. Works offline on a Mac. |
| `devices` | Writes a JSON array to stdout. Each entry includes `address`, `name` when known, `paired`, `connected` and `services`. |
| `status --address ADDRESS` | Writes a JSON object with integer `device`, `print`, `charging` and `battery` codes, plus the `mcu` version string. Battery is a level reported by the device. |
| `print --prepared OUTPUT --address ADDRESS` | Sends the preview bytes once. Exit status zero follows the printer’s completion event. |
| `profile list` / `profile show NAME` | Reports the active pack and the stored settings in JSON. Use `--profile NAME` on a render to select a pack for a single sheet. |
| `profile chart NAME OUTPUT --zone midtones` | Generates a local calibration JPEG. After a user chooses a cell from the print, pass its label and the original JPEG to `profile pick NAME OUTPUT CELL`. |
| `sheet diptych OUTPUT LEFT RIGHT` | Creates a two-photo JPEG. Other sheet types are `qr` (one photo and a URL) and `qr-test` (URL only). |
| `prepare INPUT OUTPUT --recipe RECIPE` | Writes the rendered JPEG and a JSON record of its digest, profile and preset. Pass the recipe to `print --prepared OUTPUT --recipe RECIPE` to verify the bytes and record the actual settings. |
| `history --limit 10` | Returns local print attempts and outcomes as JSON. `print --measure` adds available post-print telemetry to the receipt. |

For a requested print, use the selected device's address and wait for the command to exit. Keep stderr separate from stdout when reading JSON. A nonzero exit reporting unknown completion can mean that the sheet already printed. Check the physical outcome before retrying. Redact Bluetooth addresses when sharing logs.

The [paper calibration example](examples/paper-calibration/README.md) includes original chart JPEGs for `profile pick`, portable profiles for `profile import`, and scans for visual comparison. Replay the example in a temporary `CV80_PROFILE_DIR`. A chart cell is relative to that chart's embedded starting profile. Read the matching recipe to identify the settings baked into a prepared photo.

## Changing the code

- `./cv80` launches [the CLI](cv80_cli/cli.py). Use `main(argv)` from that module for in-process calls. [macos.py](cv80_cli/macos.py) builds and caches the Swift helpers, selects the printer and holds the per-device lock throughout the Bluetooth session.
- [rendering.py](cv80_cli/rendering.py) prepares photos, sheets, charts and recipes. The `prepare` and `print` commands share the same image pipeline. Keep the resulting JPEG identical for the same input and preset. The `print --prepared` path preserves the supplied JPEG bytes.
- `cv80_protocol.py` owns the RFCOMM framing and print sequence. Keep image verification and print completion as separate events. Preserve the single submission of the physical print command when a reply is lost.
- `platform/image/prepare.swift` owns rasterization and presets. `platform/macos/` contains the Bluetooth helpers. The RFCOMM bridge writes protocol bytes to stdout and diagnostics to stderr.
- `cv80_profiles.py` owns the versioned pack format, chart provenance, cell choices and registry. `platform/calibration/chart.swift` draws the colour targets. Keep the RGB and B&W transforms compatible across the Mac and Android implementations. [Paper profiles](docs/paper-profiles.md)
- `cv80_jobs.py` stores local SQLite receipts. For tests or isolated experiments set `CV80_HISTORY_DIR` and `CV80_PROFILE_DIR` to temporary directories.
- `cv80_finder.py` installs the Finder workflow. The AppKit preview lives in `platform/finder/preview.swift`. Build and test the native Android client from `android/`. [Android instructions](android/README.md)
- Run `python3 -m unittest -v` from the root for the [Python test suite](tests/). Use the [simulated printer](tests/printer.py) for automated print tests. Reserve physical printing for an explicitly requested hardware test.
- Record new firmware-specific behavior in [the protocol notes](docs/protocol.md). Use small synthetic inputs and remove device identifiers from test data.
