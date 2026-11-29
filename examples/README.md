# Print samples

The test card and Amsterdam B&W target below are included under the project's [MIT license](../LICENSE).

For a full paper-pack example, start with the two exported profiles, printable charts, blue card references and scans. You can replay the saved picks offline or compare the finished portrait and B&W prints. [November calibration run](paper-calibration/README.md) · [По-русски](paper-calibration/README.ru.md)

For examples of the Mac’s sheet layouts, open the [two-photo diptych](cards/diptych.jpg) or the [Amsterdam photo with a QR map](cards/amsterdam-qr.jpg). Both JPEGs are ready for printing. [Reproduce the cards from the bundled photos](../README.md#what-fits-on-one-sheet)

The [test card](test-card.png) contains six colour bars, nine gray levels, and line pairs drawn with 2, 4 and 8 pixel stripes. Use the `standard` preset to keep its input tones. From the project root, preview the prepared JPEG before connecting a printer.

```sh
./cv80 prepare examples/test-card.png cv80-preview.jpg --preset standard --profile none
open cv80-preview.jpg
```

## Compare black-and-white corrections

The [Amsterdam sheet](bw-calibration.jpg) shows the same crop nine times. Each strip contains patches with input gray levels of 48, 96, 128, 176, 220, 240 and 255. The source is an ImageGen illustration prepared for this project. The sheet is the same JPEG used in the physical calibration test.

To print **one copy**, run `./cv80 print --prepared examples/bw-calibration.jpg`. It preserves the deliberately tinted pixels used in the experiment.

![Nine crops of a cyclist on a canal bridge. Columns vary the midtone correction and rows vary the highlight correction.](bw-calibration.jpg)

Look at the paper in diffuse daylight. A1 is the untreated grayscale image. Compare the cyclist’s coat across columns 1–3 to choose a correction for blue midtones. Compare the sky down rows A–C to choose a correction for pink highlights. Record the cell that looks most neutral for your paper pack. B2, for example, combines the mild settings on both axes.

| Strength | Midtones (columns) | Highlights (rows) |
| --- | --- | --- |
| Original | 1 · RGB (0, 0, 0) | A · RGB (0, 0, 0) |
| Mild | 2 · RGB (+4, 0, −12) | B · RGB (−6, +3, −9) |
| Strong | 3 · RGB (+8, 0, −24) | C · RGB (−12, +6, −18) |

These are peak channel offsets in 8-bit sRGB. To reproduce them, start with three equal channels at gray level `g`. The midtone weight rises from zero at 42 to one at 112, stays at one through 144 and falls to zero at 193. The highlight weight rises from zero at 172 to one at 212, stays at one through 231 and falls to zero at 255. Each transition uses `3t² − 2t³` for a normalized position between 0 and 1. Add both weighted offsets to the original channels and round to the nearest integer. The `bw` preset starts with neutral grayscale. To apply your chosen cell to another photograph, save it on your pack and prepare the next image with that pack.


```sh
./cv80 profile create "Amsterdam pack"
./cv80 profile set "Amsterdam pack" --bw-cell B2
./cv80 prepare portrait.heic portrait-bw.jpg --preset bw --profile "Amsterdam pack"
```

For a chart that includes your pack’s current colour corrections, generate a fresh JPEG with `./cv80 profile chart "Amsterdam pack" pack-bw.jpg --zone bw`. Print it with `--prepared` and record your chosen cell with `./cv80 profile pick "Amsterdam pack" pack-bw.jpg B2`. The bundled sample can be used directly with `profile set`. [Full chart and profile guide](../docs/paper-profiles.md)

## Как читать таблицу

Оцените бумагу при рассеянном дневном свете. A1 — исходный Ч/Б. По плащу велосипедистки выберите столбец 1–3, где полутона выглядят нейтральнее всего. По светлому небу выберите строку A–C. Сохраните ячейку в существующем профиле командой `./cv80 profile set "Ноябрьская пачка" --bw-cell B2`. При подготовке следующего снимка укажите `--preset bw --profile "Ноябрьская пачка"`. Чтобы отправить таблицу с исходными значениями плашек, выполните `./cv80 print --prepared examples/bw-calibration.jpg`.
