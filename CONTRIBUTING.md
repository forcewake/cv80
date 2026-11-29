# Contributing

Use Python 3.9 or later to run the tests. On macOS, install Xcode Command Line Tools with Swift 5.7 or later so that `xcrun swiftc` can build the native helpers. The project uses the Python standard library and Apple system frameworks.

```sh
python3 -m unittest -v
```

Linux runs the protocol tests with a simulated printer. On macOS the same command also decodes images, compares the pixels in the JPEG previews and runs the print command against a local simulator. The tests generate their own images. CI compiles the discovery and RFCOMM helpers without opening a Bluetooth connection.

To inspect a preview locally, run `./cv80 prepare examples/test-card.png cv80-preview.jpg --preset standard`. The default preset for photographs is `photo`. Use `--preset bw` for monochrome or `--preset compare` to place the standard and photo treatments on one sheet. For a hardware test, `./cv80 print --prepared cv80-preview.jpg` sends the preview's exact JPEG bytes.

## Reporting a problem

Include the macOS version, command, preset and exact error message. For a device issue, include the MCU version from `./cv80 status` and describe what the printer did. If a print timed out, say whether a sheet came out. Remove device addresses and personal file paths from shared logs.

## Changing the driver

For an image change, show the effect on a synthetic fixture or an image you can share. For a protocol change, include a minimal request and response in hexadecimal and the MCU version that produced them. Add a simulated case when the change affects packet layout, event matching, image processing or submission of a physical job. The packet reference lists the firmware-specific observations. [Protocol notes](docs/protocol.md)
