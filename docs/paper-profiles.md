# Calibrate a paper pack

A pack profile records the adjustments you prefer for one printer and batch of ZINK paper. Use the blue calibration card supplied with the pack first. Compare the printed cells under consistent, diffuse light. The numbers on the preview identify what to pick after you see the paper.

For a worked example, replay the recorded cell choices from the original JPEGs and compare your resulting JSON with the exported profiles. The accompanying scans show how separate corrections affected midtones and highlights on the same portrait. [Two-pack calibration run](../examples/paper-calibration/README.md)

## Print a chart and save your pick

From the Mac project folder, create a pack once. Choose a chart for the part of the picture you want to improve. The example starts with shadows.

```sh
./cv80 profile create "Canal pack"
./cv80 profile chart "Canal pack" 01-shadows.jpg --zone shadows --step 6
open 01-shadows.jpg
./cv80 print --prepared 01-shadows.jpg
./cv80 profile pick "Canal pack" 01-shadows.jpg C2
./cv80 profile show "Canal pack"
```

Replace C2 with the cell you chose on paper. Each generated JPEG embeds the pack name, its starting settings, the chart type and step. Use the original JPEG for both printing and picking. If you change the profile before making your pick, the tool rejects a stale chart. Generate a fresh chart with a new filename for the next adjustment. Picking the same cell again on an already applied chart is repeatable.

| `--zone` | What to compare on the print | How to read the grid |
| --- | --- | --- |
| `shadows` | Dark gray steps and coloured patches around level 64 | Columns move from cooler to warmer. Rows move from magenta toward green. B2 keeps the current settings. |
| `midtones` | Mid-grays, skin and muted colours around level 128 | Same axes. Pick the cell with the most natural midtones. |
| `highlights` | Pale gray steps and tints around level 220 | Same axes. Inspect the light patches beside white. |
| `color` | Colour intensity and midtone brightness | Saturation increases from column 1 to 3. Midtones get brighter from row A to C. B2 keeps both current settings. |
| `bw` | The cyclist’s coat and the light sky on the Amsterdam scene | A1 is the baseline. Columns increase the correction for blue midtones, rows increase the correction for pink highlights. |

Each colour chart shows the pack name. The four colour charts offer `--step 1` through `--step 16` (default 6). A smaller step offers a finer comparison. On the `color` chart each column changes saturation by twice the step in percentage points. The `bw` sheet uses nine fixed corrections and incorporates the pack’s existing RGB adjustments. Its A1 cell keeps the shared RGB correction with zero extra B&W tint.

For example, after the shadow adjustment you might prepare a colour chart and then a B&W chart. Pick from one before generating the next.

```sh
./cv80 profile chart "Canal pack" 02-color.jpg --zone color --step 4
./cv80 print --prepared 02-color.jpg
./cv80 profile pick "Canal pack" 02-color.jpg B3
./cv80 profile chart "Canal pack" 03-bw.jpg --zone bw
./cv80 print --prepared 03-bw.jpg
./cv80 profile pick "Canal pack" 03-bw.jpg B2
```

## Apply the pack and keep a record

```sh
./cv80 profile use "Canal pack"
./cv80 prepare portrait.heic portrait.jpg --preset bw --recipe portrait.json
./cv80 print --prepared portrait.jpg --recipe portrait.json --measure
./cv80 history --limit 1
```

The active pack applies to ordinary photo preparation, sheet pictures and direct photo prints. The `compare` preset shows the original standard crop in A and the tuned crop with the pack in B. Card captions, QR symbols and reference patches keep their original tones. A prepared JPEG already contains its processing. Passing the optional matching recipe records the pack snapshot used to create those bytes, even if you have since selected another pack. A receipt without a recipe identifies the input as `prepared`.

To override the active pack, supply `--profile "Canal pack"` or `--profile none` when preparing an image. Use `list` to see the available packs and `use none` to clear the active selection.

```sh
./cv80 profile list
./cv80 profile use none
```

## Set values directly and share a pack

RGB offsets are three signed integers from −32 to +32. Shadows, midtones and highlights have anchors at encoded sRGB brightness levels 64, 128 and 220. The correction changes smoothly between them and tapers to zero at black and white. Saturation runs from 60% to 140% and defaults to 100%. The B&W conversion applies the selected cell before the shared RGB correction. Saturation adjusts colour photos.

```sh
./cv80 profile set "Canal pack" --midtones=4,0,-12 --highlights=-6,3,-9 --saturation 95
./cv80 profile set "Canal pack" --bw-cell A1 --saturation 100
./cv80 profile export "Canal pack" canal-pack.json
```

On another Mac, run `./cv80 profile import canal-pack.json` followed by `./cv80 profile use "Canal pack"`. To update an existing pack with the same name, run `./cv80 profile import --replace canal-pack.json`. Export and chart commands require new output filenames. On Android, transfer the profile JSON to the phone, then choose **Paper pack → Import JSON** in CV80 Pocket. It applies when preparing ordinary photos. A prepared JPEG already carries its chosen correction. [Android guide](../android/README.md)

A neutral version 1 profile looks like this. A missing `saturation` field defaults to 100.

```json
{
  "version": 1,
  "name": "Canal pack",
  "color": {
    "shadows": [0, 0, 0],
    "midtones": [0, 0, 0],
    "highlights": [0, 0, 0]
  },
  "saturation": 100,
  "bw_cell": "A1"
}
```

## Коротко по-русски

1. Создайте отдельный профиль для пачки командой `profile create`. После синей карточки из комплекта распечатайте таблицу нужного диапазона. Например, `--zone shadows` помогает убрать оттенок в тенях, `midtones` — в полутонах, `highlights` — в светах.
2. Для каждой таблицы используйте `print --prepared`. Сравните ячейки на бумаге при одинаковом освещении. На трёх тоновых таблицах столбцы меняют тепло, строки — баланс между пурпурным и зелёным. В таблице `color` слева направо растёт насыщенность, сверху вниз светлеют полутона. B2 соответствует текущим значениям.
3. В таблице `bw` исходная ячейка — A1. Оцените столбцы по цвету плаща, строки — по светлому небу. Сохраните свой выбор командой `profile pick`, указав оригинальный JPEG таблицы. Следующую таблицу создавайте с новым именем файла после сохранения текущего выбора.
4. Включите профиль через `profile use`. Чтобы перенести настройки на другой Mac или Android, экспортируйте JSON через `profile export`. На другом Mac команда `profile import --replace` обновит существующий профиль с тем же именем. Для записи настроек в историю готовьте JPEG с `--recipe` и передайте тот же JSON в `print --prepared`. Профиль пачки и рецепт конкретного JPEG — два разных файла.
