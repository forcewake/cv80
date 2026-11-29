# What changed on paper

These prints were made on 29 November 2026 with one CV80 running MCU `00.73.00`. The operator identified the paper loaded for each job. The Polaroid-compatible stock was ZINK Premium 2 × 3 inch paper purchased in January 2023. Its manufacture date and storage history were unknown. A freshly opened inner pack from that purchase is called **pack 2** below.

The first test card checked colour bars, gray separation and line detail. A portrait comparison led to choosing B (`photo`) as the default treatment for photographs. On the Amsterdam monochrome image, mid-grays looked blue and light reflections looked pink. A separate nine-cell B&W chart varied the two corrections independently. Later pack-specific tests applied a shared RGB correction to both colour and B&W. [General test targets](../README.md) · [Photo examples](prints/README.md) · [Physical prints](scans/README.md)

## Colour and paper

| Comparison | Result on this printer |
| --- | --- |
| Original pack vs pack 2 | The first pack ran out after its midtone chart. C3 at step 6 was saved for that pack. On pack 2, the same input grays looked green. Pack 2 needed its own calibration. |
| Pack 2, supplied Polaroid card vs original Huawei card, prints 213 and 214 | Both prints used the same step-6 chart bytes. The neutral B2 patch remained green after the Huawei card pass. Each card has its own printed code and bar pattern. |
| Pack 2, midtones, print 222 | Starting from the earlier step-6 pick, step-16 A3 reduced the cast. The centre patch on the scan was approximately RGB (106, 110, 122), compared with (86, 128, 127) for that chart's B2. |
| Pack 2, highlights, print 224 | With the chosen midtones in place, a separate step-16 A3 brought the centre patch to about (197, 200, 205), compared with (135, 191, 183) for B2. The two palest patches retained some cyan. |
| Same portrait, prints 223 and 225 | With both corrections the light fold in the curtain moved closer to gray. The cheek in shadow changed little. The brightest area of the window still had a cyan tint. |

Scan values are approximate channel medians from the centres of patches. They help compare adjacent patches on one scan. Absolute colour depends on the scanner and viewing light. In the portrait comparison below, the upper print has both corrections and the lower print has only the midtone correction. [Full-resolution portrait comparison](scans/window-highlights-comparison.jpg)

<img src="scans/window-highlights-comparison.jpg" width="420" alt="Two scans of the backlit portrait. The upper print has a grayer curtain and the lower print a greener curtain.">

## Banding, cleaning and temperature

* **Huawei paper.** Prints 217 and 218 carried the original pack 2 chart at step 6 to hold the image constant. The operator reported narrow bands on both. The potter image at count 219 showed strong transverse lines across the hands, bowl and background. The operator could see them directly on the sheet. [Chart and potter scans](scans/README.md)
* **Blue card cleaning pass.** With the printer at 26 °C and all photo paper removed, the operator loaded one genuine Huawei card printed side down. A single print command fed it through. The card exited completely, followed by feed error −25. The next status read returned −20 (out of paper), and the sheet count stayed at 219. [Protocol notes](../../docs/protocol.md) · [Huawei's guidance for lines and cleaning](https://consumer.huawei.com/cn/support/content/zh-cn00749440/)
* **Same gray field on two papers.** After cleaning, print 220 on Huawei still showed stripes. Print 221 used the identical RGB (128, 128, 128) JPEG on pack 2. The operator reported an even but green sheet. Post-print readings were 39 °C and 44 °C respectively. [Gray input](charts/neutral-gray-128.jpg)
* **Monochrome at the end of the run.** At count 226 the `bw` render used both pack 2 corrections. Dense transverse lines on the earlier potter print were largely absent. Longitudinal cyan streaks remained visible on the bowl and near the edges. The stock and JPEG processing both differed between prints 219 and 226. [Two potter scans](scans/README.md) · [Source, prepared files and recipes](prints/README.md)

The device reported 48 °C just after print 226 and 38 °C on a later status read. The job completed without a head-temperature error. These post-print readings cannot establish what caused the streaks. A repeat of the exact prepared JPEG as the first print after cooling, on the same stock, would test the heat hypothesis. That comparison is still open. Huawei advises letting the printer cool after a series of prints if colours shift. [Huawei print-quality guidance](https://consumer.huawei.com/cn/support/content/zh-cn00749440/)

## Reading the run log

The [CSV](print-run.csv) contains 15 confirmed photo-paper jobs. The counter is the device's lifetime sheet count **after** each job. The first pack's chart has no post-print measurement, so those fields are empty. A blue-card pass that ended with a paper error appears in the notes above. The printer's media code varied even on the same stock.

Paths in `input_in_repo` are relative to this folder. `jpeg_sha256` identifies the exact bytes uploaded. For print 216 the input is a PNG. Its recorded JPEG was reproduced on the test Mac with `./cv80 prepare examples/test-card.png preview.jpg --preset standard --profile none` from the checkout root. All other listed inputs are the exact JPEGs. For rendered photos the adjacent recipe records the preset and pack at render time. For charts the starting pack and zone are embedded in the original JPEG. [Replay the chart selections](README.md)
