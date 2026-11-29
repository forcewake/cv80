# Calibrating two ZINK packs on one Huawei CV80

[По-русски](README.ru.md) · [Measured print results](observations.md)

The two packs needed different corrections. The first pack's gray midtones printed cool. The second pack, loaded with Polaroid-compatible 2 × 3 inch ZINK paper, produced a pronounced green cast. Compare the settings below with your own printed targets before using either profile for your paper.

| Pack | Midtone pick and RGB offset | Highlight pick and RGB offset | Importable profile |
| --- | --- | --- | --- |
| ZINK 2026-11 | C3 · (0, +6, −12) | (0, 0, 0), pack ended before a highlight test | [Pack 1 JSON](profiles/pack-1.json) |
| ZINK 2026-11 #2 | A3 · (+32, −22, 0) | A3 · (+32, −16, 0) | [Pack 2 JSON](profiles/pack-2.json) |

Both profiles use zero shadow offsets, 100% saturation and B&W cell A1. A1 leaves the separate B&W tint at zero. The shared midtone and highlight offsets still apply to photos rendered with `--preset bw`.

## Read the paper

The top half of each cell on the tonal charts contains five gray patches. The bottom half contains intentionally coloured patches. Compare the five grays under the same light. B2 keeps the settings in effect when that chart was generated. Coordinates such as A3 only have meaning together with their original chart.

| Target JPEG sent to the printer | Observation or selection |
| --- | --- |
| [Pack 1 midtones, step 6](charts/pack-1-midtones-step6.jpg) | Starting from neutral, C3 reduced the cool cast. |
| [Pack 2 midtones, step 6](charts/pack-2-midtones-step6.jpg) | Starting from neutral, A3 gave (+12, −6, 0). The gray still had a cast. |
| [Pack 2 midtones, step 10](charts/pack-2-midtones-step10.jpg) | An exploratory print from the (+12, −6, 0) starting point. The next chart used the same starting point. |
| [Pack 2 midtones, step 16](charts/pack-2-midtones-step16.jpg) | A3 reduced the green across the mid-gray strip. The middle patch looked slightly cool. |
| [Pack 2 highlights, step 16](charts/pack-2-highlights-step16.jpg) | After the midtone pick, A3 gave a near-neutral central patch. The palest patches retained some cyan. |
| [Uniform gray field](charts/neutral-gray-128.jpg) | Every decoded pixel is RGB (128, 128, 128). The same JPEG went through the printer on Huawei and Polaroid paper to compare banding. |

These JPEGs contain the exact bytes used in the tests. The five pack charts carry their calibration settings in a JPEG comment. Send a chart or gray field with `./cv80 print --prepared FILE` when you want one physical copy. Use the original chart JPEG for `profile pick`. A scan or a JPEG resaved by an editor can lose the embedded settings.

On the backlit portrait, adding the highlight pick brought the pale curtain closer to gray. The cheek in shadow looked similar in the two prints and the bright window kept some cyan. The potter's hands and bowl still showed a cool cast and localized streaks on the second pack. See the [scanned paper results](scans/README.md), [portrait and B&W print files](prints/README.md) and [blue Smart Sheets supplied with the paper](cards/README.md).

## Try the final profile on a photo

From the repository root, import the profile once. Specify its name when rendering to use it for just that image. If this name already exists in your registry, inspect it with `profile show` before deciding which version to keep.

```sh
./cv80 profile import examples/paper-calibration/profiles/pack-2.json
./cv80 prepare your-photo.jpg preview.jpg --preset photo --profile 'ZINK 2026-11 #2' --recipe preview.json
```

Choose `--preset bw` to render monochrome with the same paper profile. When you want to print the preview, run `./cv80 print --prepared preview.jpg --recipe preview.json --measure`. On Android, import the same profile JSON through **Paper pack → Import JSON**. [Paper profile guide](../../docs/paper-profiles.md) · [Android guide](../../android/README.md)

## Replay the picks offline

This shell block runs from the repository root with a temporary profile registry. It applies each accepted pick to the chart's original starting profile and compares both exports with the checked-in results. Both `cmp` commands are silent on success.

```sh
(
  set -eu
  replay_dir=$(mktemp -d)
  trap 'rm -rf "$replay_dir"' EXIT
  export CV80_PROFILE_DIR="$replay_dir/registry"
  sample=examples/paper-calibration
  first='ZINK 2026-11'
  second='ZINK 2026-11 #2'

  ./cv80 profile create "$first"
  ./cv80 profile pick "$first" "$sample/charts/pack-1-midtones-step6.jpg" C3
  ./cv80 profile export "$first" "$replay_dir/pack-1.json"
  cmp "$replay_dir/pack-1.json" "$sample/profiles/pack-1.json"

  ./cv80 profile create "$second"
  ./cv80 profile pick "$second" "$sample/charts/pack-2-midtones-step6.jpg" A3
  ./cv80 profile pick "$second" "$sample/charts/pack-2-midtones-step16.jpg" A3
  ./cv80 profile pick "$second" "$sample/charts/pack-2-highlights-step16.jpg" A3
  ./cv80 profile export "$second" "$replay_dir/pack-2.json"
  cmp "$replay_dir/pack-2.json" "$sample/profiles/pack-2.json"
)
```
