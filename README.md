# Print to a Huawei CV80 from a Mac

[Русская версия](README.ru.md)

Print a photo from your Mac directly to a Huawei CV80 pocket printer over Bluetooth. You can preview the exact crop offline, print in colour or black and white, and compare two colour treatments on one sheet. This independent command-line tool runs locally and works without a phone or the Huawei app.

## Try it offline

Download and unzip the project from GitHub’s **Code → Download ZIP** menu, or clone it. In Terminal, open the project folder containing `cv80`. You’ll need a Mac with Python 3.9 or later and Apple’s Xcode Command Line Tools with Swift 5.7 or later. If the compiler is missing, run `xcode-select --install` once.

Start with the included test card. These commands work with the printer switched off.

```sh
./cv80 prepare examples/test-card.png cv80-preview.jpg --preset standard
open cv80-preview.jpg
```

On first use, the tool builds its Swift helpers in `.build/`. The preview shows the JPEG prepared for printing. You can use the same command with a JPEG, PNG or HEIC photo. The tool applies its orientation, crops it to fill the sheet, and preserves portrait or landscape framing.

## Connect and print

1. Hold the printer’s power button for about three seconds. In **System Settings → Bluetooth** on the Mac, connect to the device named `HUAWEI Printer-…` or `HONOR Printer-…`. When pairing for the first time, press the printer’s power button for about one second to confirm. If macOS asks, allow Bluetooth access for the app running the command.
2. Run `./cv80 devices` to list paired printers, then `./cv80 status` to check the connection. In the JSON output, `print: 0` means ready. Charge the printer if `battery` is 1 or lower.
3. Load 2 × 3 inch ZINK paper. Place the blue calibration card from the pack underneath the sheets, printed side down. To print **one copy** of the JPEG you just previewed, run the command below. [Huawei quick start guide](https://img.mvideo.ru/ins/10021671.pdf)

```sh
./cv80 print --prepared cv80-preview.jpg
```

The `--prepared` option sends the JPEG unchanged. It accepts 1056 × 1664 or 1664 × 1056 pixels, up to 1,153,433 bytes. Choose the preset when running `prepare`. For a paper-and-colour check, the project includes a nine-panel black-and-white calibration sheet. Open it on screen first. To print that exact sheet, use `./cv80 print --prepared examples/bw-calibration.jpg`. [Example images and calibration guide](examples/README.md)

## Choose a preset

Both `prepare` and `print` accept `--preset`. For a regular photo, `./cv80 print portrait.heic` uses the default. Replace `portrait.heic` with your file.

| Preset | Result |
| --- | --- |
| `photo` (default) | Gently lifts shadows and lower midtones and sharpens fine details after resizing. |
| `standard` | Crops and resizes with the image’s original tones. Good for graphics and test cards. |
| `bw` | Converts to neutral grayscale and lifts dark detail. |
| `compare` | Places the same crop at print scale in panels A (Стандарт, `standard`) and B (Фото, `photo`). Identical gray patches at RGB levels 48, 128 and 255 sit below both panels. |

## Troubleshooting

- **Printer missing?** Try `./cv80 devices --scan --all`. This includes nearby devices with unfamiliar names. Pair the printer in System Settings. If the scan reports partial results, `paired` identifies saved pairings and `foundInScan` shows what the scan observed.
- **Several printers or a renamed printer?** Get its Bluetooth address from `./cv80 devices --all`. Pass that address to `status` or `print` with `--address`.
- **Print interrupted?** The message `CV80 reported that printing finished` appears when the printer confirms the job. If the connection drops before confirmation, check whether a sheet came out before sending it again.
- **Colour changes between sheets?** Use the calibration card supplied with each new pack. If colours shift during a run, let the printer cool before the next sheet. [Huawei paper guide](https://consumer.huawei.com/cn/support/content/zh-cn00749431/) · [Print quality guidance](https://consumer.huawei.com/cn/support/content/zh-cn00749440/)

## Compatibility and development

Physical printing was verified on macOS 26.7.1 with CV80 controller firmware `00.73.00`. The `mcu` field in `./cv80 status` shows your version. For firmware-specific behaviour and the Bluetooth message format, see the [protocol notes](docs/protocol.md).

Run `python3 -m unittest -v` for the offline test suite. To work on the project, see the [contribution guide](CONTRIBUTING.md), [agent instructions](AGENTS.md) and [MIT license](LICENSE).
