# Window portrait and potter print files

ImageGen created both scenes for this project. The [window portrait source](window-source.jpg) has a shaded face against a bright window, giving the two colour prints a common reference. The [potter source](potter-source.jpg) is a monochrome image of hands shaping a bowl, already cropped to 1056 × 1664. That file served both as the exact JPEG for print #219 and as the input for #226.

The numbers below are the printer’s lifetime sheet counts recorded after it confirmed each print. Each recipe contains the SHA-256 of the JPEG beside it and a snapshot of the paper profile used to render it.

| Print | JPEG sent | Preparation |
| --- | --- | --- |
| #219, Huawei paper | [Potter, original](potter-source.jpg) | Sent directly with `--prepared`. The receipt records the source JPEG’s digest. This print had no recipe. |
| #223, pack 2 | [Window, midtones](window-midtones.jpg) | `photo`, midtone A3 only. [Recipe](window-midtones.recipe.json) |
| #225, pack 2 | [Window, midtones and highlights](window-midtones-highlights.jpg) | `photo`, midtone A3 and highlight A3. [Recipe](window-midtones-highlights.recipe.json) |
| #226, pack 2 | [Potter, calibrated B&W](potter-bw.jpg) | `bw`, the same two shared corrections, with B&W cell A1. [Recipe](potter-bw.recipe.json) |

In the portrait scan, #225 is on top. The light curtain fold looks closer to neutral, the shaded cheek looks much like #223 and a slight cyan cast remains in the bright window. [Portrait comparison scan](../scans/window-highlights-comparison.jpg)

Transverse bands cross the potter’s hands and bowl on #219. They are much less visible on #226, which still has a cool cast and lengthwise streaks. The paper, processing and printer temperature all differed between the two prints. [Huawei scan](../scans/potter-huawei.jpg) · [Pack 2 scan](../scans/potter-pack2.jpg)

## Earlier preset and B&W comparisons

The window comparison places the same crop side by side. Panel A uses `standard`. Panel B uses `photo`, the default preset. Compare the face in shadow, then the matching patches below each panel. Both strips have neutral grays of 48, 128 and 255. [Window preset comparison](window-preset-comparison.jpg)

ImageGen created the Amsterdam cyclist scene for the nine-cell B&W calibration sheet. The sheet repeats a crop of the cyclist’s light coat and the sky to help judge midtones and highlights. [Cyclist source](cyclist-source.jpg) · [Nine-cell B&W sheet](../../bw-calibration.jpg)

## Reproduce the files offline

Run this from the repository root on a Mac. It uses a temporary paper-profile registry and checks the rendered JPEGs and recipes byte for byte with `cmp`. All six comparisons passed on the Mac that prepared the examples.

```sh
(
  set -eu
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  export CV80_PROFILE_DIR="$work/profiles"
  samples=examples/paper-calibration/prints
  pack='ZINK 2026-11 #2'

  render() {
    ./cv80 prepare "$samples/$1.jpg" "$work/$2.jpg" --preset "$3" \
      --profile "$pack" --recipe "$work/$2.recipe.json"
    cmp "$work/$2.jpg" "$samples/$2.jpg"
    cmp "$work/$2.recipe.json" "$samples/$2.recipe.json"
  }

  ./cv80 profile import "$samples/../profiles/pack-2.json"
  render window-source window-midtones-highlights photo
  render potter-source potter-bw bw

  ./cv80 profile set "$pack" --highlights=0,0,0
  render window-source window-midtones photo
)
```
