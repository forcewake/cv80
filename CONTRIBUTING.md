# Contributing

Use Python 3.9 or later to run the tests. On macOS, install Xcode Command Line Tools with Swift 5.7 or later so that `xcrun swiftc` can build the native helpers. The project uses the Python standard library and Apple system frameworks.

```sh
python3 -m unittest -v
```

Linux runs the protocol, profile-registry and journal tests with a simulated printer. macOS also renders calibration sheets, checks JPEG pixels, decodes QR codes and exercises the Finder workflow with Automator. The tests use temporary profiles, receipts and service folders. CI compiles all native helpers.

For the Android client, use Java 17 and Android SDK platform 36. From `android/`, run `./gradlew testDebugUnitTest lintDebug assembleDebug`. To run the Android framework tests, start an emulator or connect a test device and run `./gradlew connectedDebugAndroidTest`. [Android setup and usage](android/README.md)

To inspect a preview locally, run `./cv80 prepare examples/test-card.png cv80-preview.jpg --preset standard`. The default preset for photographs is `photo`. Use `--preset bw` for monochrome or `--preset compare` to place the standard and photo treatments on one sheet. For a hardware test, `./cv80 print --prepared cv80-preview.jpg` sends the preview's exact JPEG bytes.

## Reporting a problem

Include the macOS version, command, preset and exact error message. For a device issue, include the MCU version from `./cv80 status` and describe what the printer did. If a print timed out, say whether a sheet came out. Remove device addresses and personal file paths from shared logs.

## Changing the driver

| To change | Start here |
| --- | --- |
| A command, its arguments or print submission | [CLI](cv80_cli/cli.py) |
| Pairing, Swift helper builds or the per-printer lock | [macOS Bluetooth and process code](cv80_cli/macos.py) |
| Prepared JPEGs, sheets and matching recipes | [Python rendering code](cv80_cli/rendering.py) and [Swift image processing](platform/image/prepare.swift) |
| Bluetooth messages, paper packs or print history | [Protocol](cv80_protocol.py), [profiles](cv80_profiles.py) and [receipts](cv80_jobs.py) |
| A simulated printer response | [Scripted printer](tests/printer.py) and [protocol tests](tests/test_protocol.py) |

Run a single suite with its module name, for example `python3 -m unittest -v tests.test_protocol`.

For an image change, show the effect on a synthetic fixture or an image you can share. For a protocol change, include a minimal request and response in hexadecimal and the MCU version that produced them. Add a simulated case when the change affects packet layout, event matching, image processing or submission of a physical job. The packet reference lists the firmware-specific observations. [Protocol notes](docs/protocol.md)

Keep the Android and Mac readers compatible with exported version 1 profiles. Test the neutral profile, an edited colour profile and a monochrome selection when changing the renderer. [Profile format and calibration workflow](docs/paper-profiles.md)
