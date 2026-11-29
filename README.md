# Print to a Huawei CV80 from a Mac or Android

[Русская версия](README.ru.md)

Print to the Huawei CV80 pocket printer using Bluetooth Classic. On a Mac you can preview a photo in Finder, adjust it for a particular pack of paper, or compose a two-photo or QR card. On Android, CV80 Pocket connects directly to a paired printer. Both clients run locally.

## Start on Android

On Android 8 or later, install CV80 Pocket on a connected phone by running `./gradlew installDebug` in the `android/` directory. The build uses JDK 17 and Android SDK 36. Enable USB debugging on the phone and approve the computer.

Pair the CV80 in the phone’s Bluetooth settings, then open **CV80 Pocket**, tap **Choose photo** or share an image to the app, and select **Choose paired printer**. Preview in colour or B&W, then tap **Print one copy → Print**. To use an exported pack, open **Paper pack → Import JSON**. A print-size JPEG prepared on the Mac opens in **Send prepared unchanged** mode. [Android setup and supported photo workflows](android/README.md)

## Try it offline on a Mac

Download and unzip the project from GitHub’s **Code → Download ZIP** menu, or clone it. In Terminal, open the project folder containing `cv80`. You’ll need a Mac with Python 3.9 or later and Apple’s Xcode Command Line Tools with Swift 5.7 or later. If the compiler is missing, run `xcode-select --install` once.

Start with the included test card. These commands work with the printer switched off.

```sh
./cv80 prepare examples/test-card.png cv80-preview.jpg --preset standard
open cv80-preview.jpg
```

On first use, the tool builds its Swift helpers in `.build/`. The preview shows the JPEG prepared for printing. You can use the same command with a JPEG, PNG or HEIC photo. The tool applies its orientation, crops it to fill the sheet, and preserves portrait or landscape framing.

For a Finder preview, run `./cv80 finder-install` once. Select one or two images in Finder, Control-click and choose **Quick Actions → Preview on CV80**. One image opens as a photo, two as a diptych. Choose a preset and paper pack, check the framing, then click **Print One Copy** when ready. You can open the same window with `./cv80 finder portrait.heic` or `./cv80 finder first.heic second.heic`. If you move the checkout, run the installer again.

## Connect and print

1. Hold the printer’s power button for about three seconds. In **System Settings → Bluetooth** on the Mac, connect to the device named `HUAWEI Printer-…` or `HONOR Printer-…`. When pairing for the first time, press the printer’s power button for about one second to confirm. If macOS asks, allow Bluetooth access for the app running the command.
2. Run `./cv80 devices` to list paired printers, then `./cv80 status` to check the connection. In the JSON output, `print: 0` means ready. Charge the printer if `battery` is 1 or lower.
3. Load 2 × 3 inch ZINK paper. Place the blue calibration card from the pack underneath the sheets, printed side down. To print **one copy** of the JPEG you just previewed, run the command below. [Huawei quick start guide](https://img.mvideo.ru/ins/10021671.pdf)

```sh
./cv80 print --prepared cv80-preview.jpg
```

The `--prepared` option sends the JPEG unchanged. It accepts 1056 × 1664 or 1664 × 1056 pixels, up to 1,153,433 bytes. Choose image adjustments when preparing the JPEG.

## Choose a preset

Both `prepare` and `print` accept `--preset`. For a regular photo, `./cv80 print portrait.heic` uses the default. Replace `portrait.heic` with your file.

| Preset | Result |
| --- | --- |
| `photo` (default) | Gently lifts shadows and lower midtones and sharpens fine details after resizing. |
| `standard` | Crops and resizes with the image’s original tones. Good for graphics and test cards. |
| `bw` | Converts to neutral grayscale and lifts dark detail. |
| `compare` | Places the same crop at print scale in panels A (Стандарт, `standard`) and B (Фото, `photo`). A keeps the standard tones. B includes the selected paper correction. Both panels retain neutral reference patches at RGB levels 48, 128 and 255. |

The default framing fills the paper from the centre. Use `--fit contain` to keep the entire photo on white, or `--focus X,Y` to shift a fill crop toward an edge. Coordinates run from `0,0` at the top left to `1,1` at the bottom right.

```sh
./cv80 prepare group.heic group.jpg --fit contain
./cv80 prepare cyclist.heic cyclist.jpg --preset bw --focus 0.25,0.5
```

## Two-photo and QR cards

Each command creates one portrait JPEG for preview. A diptych puts the first photo above the second. A QR card prints a picture and an optional caption alongside a code for a web address you supply. Use a link to an existing recording, video or page. The tool embeds the URL locally.

```sh
./cv80 sheet diptych weekend.jpg bridge.heic canal.heic --caption "Amsterdam in November"
./cv80 sheet qr story.jpg portrait.heic --url https://example.org/recording --caption "Listen to her story"
./cv80 sheet qr-test qr-sizes.jpg --url https://example.org/recording
```

The QR sizing sheet repeats your link at nominal widths of 12, 16 and 20 mm on 50 × 76 mm paper, including the white border. The photo card uses 20 mm. Open the JPEG to preview it. To check actual scanning on your paper, print the sizing sheet once with `./cv80 print --prepared qr-sizes.jpg`.

## Paper packs

If a pack prints gray shadows blue or colours too vividly, make a profile for it. Create a named pack, prepare a chart, then pick the cell you prefer **on paper**. B2 keeps the current shadow settings. Substitute a different cell if it looks better. Prepare each new chart after picking the previous one so it includes your latest settings.

```sh
./cv80 profile create "November pack"
./cv80 profile chart "November pack" shadows.jpg --zone shadows
./cv80 print --prepared shadows.jpg
./cv80 profile pick "November pack" shadows.jpg B2
./cv80 profile use "November pack"
```

You can calibrate shadows, midtones, highlights, colour saturation and black-and-white printing. The active pack applies to future previews and direct prints. Use `--profile none` for a single job, or `./cv80 profile use none` to clear the active selection. [Guide to charts, manual adjustments and sharing profiles](docs/paper-profiles.md) · [Reference images](examples/README.md)

See how the same CV80 printed two packs of 2 × 3 inch paper. On the second pack, correcting midtones reduced a green cast on skin. A separate highlight adjustment brought a backlit curtain closer to gray. The example includes the exact printable charts, both importable profiles, scans of the blue Smart Sheets and the portrait before and after the highlight adjustment. [Paper calibration example](examples/paper-calibration/README.md)

## Print history and measurements

Use `--recipe` with `prepare` or `sheet` to save the JPEG’s SHA-256, preset, layout and paper-profile snapshot. Supply the matching JSON when printing the prepared JPEG so its receipt includes the paper pack’s name and settings. With `--measure`, the Mac requests additional device readings after the printer confirms completion.

```sh
./cv80 prepare portrait.heic print.jpg --preset bw --recipe print.json
./cv80 print --prepared print.jpg --recipe print.json --measure
./cv80 history --limit 5
./cv80 status --details
```

`history` reads local receipts, including outcomes such as `confirmed`, `failed` and `unknown`. `status --details` requests temperature, lifetime print count and paper-type code on firmware `00.73.00`. Unavailable fields appear as `null` with a reason. Battery is a device-reported level.

## Troubleshooting

- **Printer missing?** Try `./cv80 devices --scan --all`. This includes nearby devices with unfamiliar names. Pair the printer in System Settings. If the scan reports partial results, `paired` identifies saved pairings and `foundInScan` shows what the scan observed.
- **Several printers or a renamed printer?** Get its Bluetooth address from `./cv80 devices --all`. Pass that address to `status` or `print` with `--address`.
- **Print interrupted?** The message `CV80 reported that printing finished` appears when the printer confirms the job. If the connection drops before confirmation, check whether a sheet came out before sending it again.
- **Colour changes between sheets?** Use the calibration card supplied with each new pack. If colours shift during a run, let the printer cool before the next sheet. [Huawei paper guide](https://consumer.huawei.com/cn/support/content/zh-cn00749431/) · [Print quality guidance](https://consumer.huawei.com/cn/support/content/zh-cn00749440/)
- **Lines across a print?** Compare the physical sheet with the prepared JPEG. A uniform RGB 128 target makes it easy to see both a tint and repeating lines. Record the stock, line direction and any temperature reading when comparing prints. [Gray target](examples/paper-calibration/charts/neutral-gray-128.jpg) · [Physical results](examples/paper-calibration/observations.md)

## Compatibility and development

The Mac client printed on physical hardware with macOS 26.7.1 and CV80 controller firmware `00.73.00`. The Android app’s photo workflows were tested on an Android 16 emulator. A physical handset-to-printer test is pending. The `mcu` field in `./cv80 status` shows your version. For firmware-specific behaviour and the Bluetooth message format, see the [protocol notes](docs/protocol.md).

Run `python3 -m unittest -v` for the offline test suite. To work on the project, see the [contribution guide](CONTRIBUTING.md), [agent instructions](AGENTS.md) and [MIT license](LICENSE).
