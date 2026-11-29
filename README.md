# Photo printing for the Huawei CV80

Print a 2 × 3 inch ZINK photo from Finder, the Mac command line or your Android gallery. The app prepares the image locally and sends it straight to the printer over Bluetooth. Each pack of paper can have its own colour profile, which you can carry from Mac to phone.

[Start on Mac](#first-print-on-mac) · [Android](#android) · [Sample prints](#what-fits-on-one-sheet) · [Paper profiles](#calibrate-your-paper) · [Русский](README.ru.md)

[![Two scans of the same portrait. The green cast in the curtain on print 223 is much weaker on print 225.](docs/images/window-prints.jpg)](examples/paper-calibration/scans/window-highlights-comparison.jpg)

**Same portrait, same paper pack.** On the left, print #223 has a midtone correction. On the right, #225 adds a highlight correction. The folds of the curtain come closer to gray while the shaded cheek barely changes. Some cyan remains in the window. [Charts, scans and the profile behind these prints](examples/paper-calibration/README.md)

## First print on Mac

Clone or unzip the project and open Terminal in the folder containing `cv80`. You need Python 3.9+ and the Xcode Command Line Tools with Swift 5.7+. If the tools are missing, run `xcode-select --install`.

**1. Preview a photo with the printer off.** Try the included portrait. This example uses the default `photo` preset and bypasses any active pack. The first run compiles the Swift helpers.

```sh
./cv80 prepare examples/paper-calibration/prints/window-source.jpg cv80-preview.jpg \
  --profile none --recipe cv80-preview.json
open cv80-preview.jpg
```

For your own print, replace the source path with a JPEG, PNG or HEIC photo. Omit `--profile none` to use your active paper pack.

**2. Pair and load the printer.** Hold the power button for about three seconds, then pair the printer in **System Settings → Bluetooth**. If prompted, press its power button briefly to confirm. Load 2 × 3 inch ZINK paper with the pack’s blue card underneath, printed side down. Run `./cv80 devices` and `./cv80 status`. A print status of `0` means ready. [Printer quick start guide](https://img.mvideo.ru/ins/10021671.pdf)

**3. Print one copy of the preview.** The recipe records the preset, paper profile and SHA-256 digest. This command checks that the JPEG matches, sends its exact bytes over Bluetooth Classic and waits for the printer to confirm completion.

```sh
./cv80 print --prepared cv80-preview.jpg --recipe cv80-preview.json
```

**Prefer Finder?** Run `./cv80 finder-install` once. Select one or two photos, then choose **Quick Actions → Preview on CV80**. Check the crop and paper pack, then click **Print One Copy**. Two selected photos open as a diptych. If you move the project folder, run the installer again.

## Android

Build **CV80 Pocket** with JDK 17 and Android SDK 36. For a USB-connected phone running Android 8 or later, enable USB debugging and run `(cd android && ./gradlew installDebug)` from the project folder. Approve the computer on the phone when prompted.

Pair the printer in the phone’s Bluetooth settings. In Gallery, **Share → CV80 Pocket**, tap **Choose paired printer**, check the preview and tap **Print one copy → Print**. To use a pack from the Mac, choose **Paper pack → Import JSON**. For a chart or photo already prepared on the Mac, choose **Send prepared unchanged**.

Photo sharing and rendering were tested on an Android 16 emulator. Physical printing was verified from a Mac on macOS 26.7.1 with CV80 firmware `00.73.00`. Handset-to-printer verification is still open. [Android build, install and test guide](android/README.md)

## What fits on one sheet

| Two-photo diptych | Amsterdam with a map | The potter’s hands |
| :---: | :---: | :---: |
| [<img src="examples/cards/diptych.jpg" width="200" alt="Monochrome diptych with a window portrait above a potter at work">](examples/cards/diptych.jpg) | [<img src="examples/cards/amsterdam-qr.jpg" width="200" alt="A cyclist on a canal bridge above a QR code for a map of Amsterdam">](examples/cards/amsterdam-qr.jpg) | [<img src="examples/paper-calibration/prints/potter-bw.jpg" width="200" alt="Print-ready monochrome study of hands shaping a clay bowl">](examples/paper-calibration/prints/potter-bw.jpg) |

Open any preview for the print-ready JPEG. The QR card links to a map of central Amsterdam. The pink tint in the prepared potter JPEG compensates for this pack’s green cast. The physical print still looks cool in places and shows faint streaks. [Potter print scan](examples/paper-calibration/scans/potter-pack2.jpg)

Make the first two cards from the bundled photos. Both commands write a preview JPEG in the current directory.

```sh
samples=examples/paper-calibration/prints
./cv80 sheet diptych pair.jpg "$samples/window-source.jpg" "$samples/potter-source.jpg" \
  --preset bw --profile none
./cv80 sheet qr map.jpg "$samples/cyclist-source.jpg" --caption 'After the rain · Amsterdam' \
  --url 'https://www.openstreetmap.org/#map=14/52.373/4.893' --focus 0.5,0.3 --profile none
```

For an individual photo, `photo` (preset B) lifts shadow detail and sharpens the resized image. Use `standard` for test graphics, `bw` for monochrome, or `compare` to put A and B on one sheet with gray patches beneath both. The default crop fills the sheet. Use `--fit contain` to keep the whole frame or `--focus X,Y` to move the crop. [A/B preview of the window portrait](examples/paper-calibration/prints/window-preset-comparison.jpg)

<details>
<summary>Crop coordinates, QR sizes and prepared JPEGs</summary>

- Crop coordinates range from `0,0` at the top left to `1,1` at the bottom right. The centre is `0.5,0.5`.
- The photo card uses a 20 mm QR code including the white border. To try your link at 12, 16 and 20 mm, run `./cv80 sheet qr-test sizes.jpg --url 'https://example.org'`.
- `print --prepared` accepts portrait or landscape JPEGs of 1056 × 1664 or 1664 × 1056 pixels, up to 1,153,433 bytes. A prepared JPEG already includes its paper correction.

</details>

## Calibrate your paper

On our second pack, plain gray midtones printed green. Correcting the midtones helped the portrait, and a separate chart helped us tune the bright curtain. Both picks were A3 on their respective step-16 charts. The original JPEG stores that chart’s starting profile and step, so the cell label travels with the chart. [Two packs, five charts and both profile exports](examples/paper-calibration/README.md)

Start a fresh profile for your own pack and print its midtone chart once.

```sh
./cv80 profile create "My ZINK pack"
./cv80 profile chart "My ZINK pack" midtones.jpg --zone midtones
./cv80 print --prepared midtones.jpg
```

Compare the **five gray patches across the top half** of each cell on paper. B2 shows the current settings. If A3 looks most neutral on *your* sheet, save it using the original chart JPEG. Then make the highlight chart with the new midtones in place.

```sh
./cv80 profile pick "My ZINK pack" midtones.jpg A3
./cv80 profile use "My ZINK pack"
./cv80 profile chart "My ZINK pack" highlights.jpg --zone highlights
```

The active pack now applies to newly prepared photos. You can also set shadows, saturation and a B&W correction, or export the pack as JSON. [Paper profile guide](docs/paper-profiles.md) · [B&W test sheet](examples/bw-calibration.jpg) · [Blue calibration cards](examples/paper-calibration/cards/README.md)

## When a print looks wrong

| What you see | What to check |
| --- | --- |
| Tint or repeating lines | Compare the prepared JPEG with the paper. Use the [RGB 128 gray sheet](examples/paper-calibration/charts/neutral-gray-128.jpg) to see a tint or banding, or the [colour and fine-line test card](examples/test-card.png) for a broader check. The two paper stocks behaved differently on our printer. [Scans and measurements](examples/paper-calibration/observations.md) |
| Printer missing or several paired | Run `./cv80 devices --scan --all`. For a specific printer, pass its Bluetooth address to `status` or `print` with `--address`. Charge the printer if the reported battery level is 0 or 1. |
| Connection lost or only the blue card came out | Check what physically came out before repeating the job. `./cv80 history --limit 5` shows the local receipts. An `unknown` outcome means the printer’s confirmation is missing. |

## For scripts and contributors

`./cv80 --help` lists the commands. `devices`, `status` and `history` produce JSON. Use `status --details` for the available temperature, lifetime sheet count and paper-type code, or add `--measure` to a print for post-print readings. The offline test suite runs against a simulated printer with `python3 -m unittest -v`.

[Bluetooth protocol](docs/protocol.md) · [Contribution guide](CONTRIBUTING.md) · [Instructions for agents](AGENTS.md) · [MIT license](LICENSE)
