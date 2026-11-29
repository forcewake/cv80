# CV80 Pocket for Android

Share a photo from Gallery to **CV80 Pocket** to preview and print one sticker from a paired Huawei or Honor CV80. The app prepares the JPEG on the phone and uses Bluetooth Classic. It works offline and requests Nearby devices permission on Android 12 and later. Android 8 (API 26) is the minimum.

## Build and install

Open the `android` folder in Android Studio, or install JDK 17 or 21, Android SDK Platform 36, Build Tools 35.0.0 and Platform Tools. Set `ANDROID_HOME` to your SDK directory. Run these commands from the repository root.

```sh
cd android
./gradlew testDebugUnitTest lintDebug assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

For `adb install`, enable USB debugging on the phone and approve the computer. Alternatively, copy `app/build/outputs/apk/debug/app-debug.apk` to the phone and open it to install. The first build downloads the pinned Gradle distribution and build dependencies. Later builds with a populated cache can use `./gradlew --offline assembleDebug`. The debug build is signed with the builder’s local debug key.

## Print a photo

1. Turn on the CV80 and pair it in the phone’s Bluetooth settings. During pairing the printer may ask you to press its power button briefly. Close its connection to any other client.
2. Share a local image to **CV80 Pocket**, or open the app and tap **Choose photo**. Common camera JPEGs work directly. The phone’s decoder determines which other image formats it can open. Local originals up to 64 MiB are accepted.
3. Tap **Choose paired printer**, allow Nearby devices access if prompted, and select your CV80 by name and address. **Read printer status** reports firmware, device state, print state, charging state and the raw battery level.
4. Check the preview and its processing mode. Tap **Print one copy** and confirm **Print**. Keep the app in the foreground until the printer reports completion.

| Photo processing | What goes to the printer |
| --- | --- |
| **Prepare color photo** | An sRGB JPEG with a full-bleed center crop. The phone applies EXIF rotation or mirroring, chooses portrait or landscape, applies the active paper pack and adjusts JPEG quality to fit the transfer limit. |
| **Prepare B&W photo** | The same crop, converted to grayscale with a shadow lift. The active pack’s B&W cell and RGB offsets are applied. |
| **Send prepared unchanged** | The original JPEG, including its metadata, byte for byte. This is the default for complete JPEGs of 1056 × 1664 or 1664 × 1056 pixels and up to 1,153,433 bytes. The paper pack is bypassed. |

Tap the current processing mode to change it. The preview shows the JPEG for the selected mode. To reproduce a specific Mac preset or print a calibration sheet, share its prepared JPEG and leave **Send prepared unchanged** selected. Color preparation applies the Mac’s default photo treatment (B), gently lifting shadows and sharpening fine detail, before the paper-pack correction. [Included print samples](../examples/README.md)

## Bring a paper pack from the Mac

From the repository root, export the pack by name.

```sh
./cv80 profile export "Autumn" autumn.json
```

Transfer the JSON file to the phone. Tap **Paper pack · None** (or the current pack name), then **Import JSON**. Import selects the pack and refreshes a processed preview. Use the same menu to select another pack, choose **None**, or **Remove active…**. To replace a pack with a different file of the same name, remove the old entry first.

Version 1 profiles contain a name, three signed RGB offsets for each of the shadows, midtones and highlights, and a B&W cell from A1 through C3. Optional color saturation is 60–140%, with a default of 100%. The app stores imported packs in private app storage. The B&W correction follows the calibration sheet’s midtone and highlight curves. [Calibration sheet and interpretation](../examples/README.md)

To try a profile from the physical print tests, copy the [pack 2 JSON](../examples/paper-calibration/profiles/pack-2.json) to the phone and choose **Paper pack → Import JSON**. Use **Prepare color photo** or **Prepare B&W photo** for a new image. To use the exact Mac-rendered calibration JPEG, choose **Send prepared unchanged**. [Charts and reference prints](../examples/paper-calibration/README.md)

## Connection and recovery

The printer must appear in the phone’s list of paired devices. If it is missing, use **Bluetooth settings** from the picker to pair it, then choose it again. Grant Nearby devices in system app permissions if access was previously denied. Battery level 0 or 1 blocks a print. Check the cover, paper and temperature if the printer returns an error. [Android Bluetooth permissions](https://developer.android.com/develop/connectivity/bluetooth/bt-permissions)

The app verifies the uploaded JPEG’s SHA-256 before sending one print command. If the connection drops after submission, check the physical sheet. **I checked the previous print** clears the saved pending record. Starting a new copy requires another explicit confirmation. [CV80 wire protocol](../docs/protocol.md)

## Verification

The JVM tests compare all bytes of the nine reference requests, the Mac preset B pixel fixtures, both firmware chunk-acknowledgement modes, retained image IDs on MCU 00.73.00, low battery, missing or wrong completion, and paper-profile RGB/B&W behavior. Android instrumentation tests cover Gallery sharing, previews, exact prepared bytes, all eight EXIF orientations, oversized JPEG re-encoding, and pack import, selection and removal. Run them with an emulator selected in Android Studio or with a single emulator connected.

```sh
./gradlew connectedDebugAndroidTest
```

The debug APK passed the image tests on an Android 16 (API 36) emulator. The system file picker opened the bundled calibration sheet in unchanged mode. A stripped test image without DocumentsUI opened the alternate system photo picker. Physical RFCOMM printing is verified with the Mac client. An end-to-end print from an Honor or Android handset is still unverified.

The application code uses the [project MIT license](../LICENSE). The generated Gradle wrapper JAR and launcher scripts are distributed under the [Apache License 2.0](gradle/wrapper/LICENSE) with the [upstream notice](gradle/wrapper/NOTICE).
