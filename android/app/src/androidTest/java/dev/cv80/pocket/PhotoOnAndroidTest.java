package dev.cv80.pocket;

import static org.junit.Assert.*;

import android.app.Instrumentation;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.media.ExifInterface;
import android.net.Uri;
import android.os.Build;
import android.os.SystemClock;
import android.provider.MediaStore;

import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.OutputStream;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.concurrent.atomic.AtomicBoolean;

import org.junit.Assume;
import org.junit.Test;
import org.junit.runner.RunWith;

@RunWith(AndroidJUnit4.class)
public final class PhotoOnAndroidTest {
    private final Instrumentation inst = InstrumentationRegistry.getInstrumentation();
    private final Context app = inst.getTargetContext();
    private byte[] jpeg(int w, int h) {
        Bitmap bitmap = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(bitmap);
        Paint p = new Paint();
        int[] colors = {Color.RED, Color.GREEN, Color.BLUE, Color.YELLOW};
        for (int i = 0; i < 4; i++) {
            p.setColor(colors[i]);
            int x = i % 2 * w / 2, y = i / 2 * h / 2;
            c.drawRect(x, y, x + w / 2, y + h / 2, p);
        }
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        assertTrue(bitmap.compress(Bitmap.CompressFormat.JPEG, 95, bytes));
        bitmap.recycle();
        return bytes.toByteArray();
    }
    private static void near(int expected, int actual) {
        assertTrue(Math.abs(Color.red(expected) - Color.red(actual)) < 12);
        assertTrue(Math.abs(Color.green(expected) - Color.green(actual)) < 12);
        assertTrue(Math.abs(Color.blue(expected) - Color.blue(actual)) < 12);
    }
    @Test public void appliesExifRotationAndMirrorBeforeNativeCenterCrop() throws Exception {
        byte[] jpeg = jpeg(160, 100);
        int[][] corners = {
                {1, Color.RED, Color.GREEN}, {2, Color.GREEN, Color.RED}, {3, Color.YELLOW, Color.BLUE},
                {4, Color.BLUE, Color.YELLOW}, {5, Color.RED, Color.BLUE}, {6, Color.BLUE, Color.RED},
                {7, Color.YELLOW, Color.GREEN}, {8, Color.GREEN, Color.YELLOW}};
        for (int[] orientation : corners) {
            File f = File.createTempFile("orientation", ".jpg", app.getCacheDir());
            Files.write(f.toPath(), jpeg);
            ExifInterface exif = new ExifInterface(f.getPath());
            exif.setAttribute(ExifInterface.TAG_ORIENTATION, Integer.toString(orientation[0]));
            exif.saveAttributes();
            PhotoSource source;
            try (java.io.InputStream in = Files.newInputStream(f.toPath())) {
                source = PhotoSource.copy(in, app.getCacheDir());
            }
            try {
                assertFalse(source.canSendUnchanged);
                PreparedPhoto result = source.render(PhotoSource.Mode.COLOR, PaperProfile.NEUTRAL);
                assertTrue(result.jpeg.length <= Cv80.MAX_JPEG);
                Bitmap preview = result.preview;
                assertEquals(orientation[0] <= 4, preview.getWidth() > preview.getHeight());
                near(orientation[1], preview.getPixel(preview.getWidth() / 4, preview.getHeight() / 4));
                near(orientation[2], preview.getPixel(preview.getWidth() * 3 / 4, preview.getHeight() / 4));
            } finally { source.file.delete(); f.delete(); }
        }
    }
    @Test public void nativePreparedBytesSurviveEvenWithCorrection() throws Exception {
        byte[] jpeg = jpeg(1056, 1664);
        PhotoSource source = PhotoSource.copy(new ByteArrayInputStream(jpeg), app.getCacheDir());
        try {
            assertTrue(source.canSendUnchanged);
            PaperProfile pack = PaperProfile.parse("{\"version\":1,\"name\":\"Test\",\"bw_cell\":\"C3\",\"color\":" +
                    "{\"shadows\":[9,8,7],\"midtones\":[8,-5,2],\"highlights\":[1,2,3]},\"saturation\":65}");
            assertArrayEquals(jpeg, source.render(PhotoSource.Mode.UNCHANGED, pack).jpeg);
            assertFalse(Arrays.equals(jpeg, source.render(PhotoSource.Mode.COLOR, pack).jpeg));
        } finally { source.file.delete(); }
    }
    @Test public void nativeSizeOversizedJpegIsPreparedUnderTheTransferCap() throws Exception {
        int width = 1056, height = 1664;
        Bitmap noisy = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
        java.util.Random random = new java.util.Random(80);
        int[] row = new int[width];
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) row[x] = random.nextInt() | 0xFF000000;
            noisy.setPixels(row, 0, width, 0, y, width, 1);
        }
        ByteArrayOutputStream encoded = new ByteArrayOutputStream();
        assertTrue(noisy.compress(Bitmap.CompressFormat.JPEG, 100, encoded));
        noisy.recycle();
        assertTrue(encoded.size() > Cv80.MAX_JPEG);
        PhotoSource source = PhotoSource.copy(new ByteArrayInputStream(encoded.toByteArray()), app.getCacheDir());
        try {
            assertFalse(source.canSendUnchanged);
            PreparedPhoto photo = source.render(PhotoSource.Mode.COLOR, PaperProfile.NEUTRAL);
            assertTrue(photo.jpeg.length <= Cv80.MAX_JPEG);
            assertTrue(photo.description.startsWith("1056 × 1664"));
        } finally { source.file.delete(); }
    }
    private Uri localFile(Uri collection, String name, String mime, byte[] bytes) throws Exception {
        ContentValues fields = new ContentValues();
        fields.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
        fields.put(MediaStore.MediaColumns.MIME_TYPE, mime);
        Uri uri = app.getContentResolver().insert(collection, fields);
        assertNotNull(uri);
        try (OutputStream out = app.getContentResolver().openOutputStream(uri)) { out.write(bytes); }
        return uri;
    }
    private void waitIdle(Pocket pocket) {
        long until = SystemClock.uptimeMillis() + 15000;
        AtomicBoolean idle = new AtomicBoolean();
        do {
            inst.runOnMainSync(() -> idle.set(!pocket.busy));
            if (idle.get()) return;
            SystemClock.sleep(25);
        } while (SystemClock.uptimeMillis() < until);
        fail("App did not become idle");
    }
    @Test public void ordinaryShareOpensPreviewAndPackCanBeImportedSelectedRemoved() throws Exception {
        Assume.assumeTrue(Build.VERSION.SDK_INT >= 29);
        Pocket pocket = (Pocket)app.getApplicationContext();
        Uri photo = localFile(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, "cv80-test.jpg", "image/jpeg", jpeg(160, 100));
        String json = "{\"version\":1,\"name\":\"Test media pack\",\"bw_cell\":\"B2\",\"color\":" +
                "{\"shadows\":[9,8,7],\"midtones\":[8,-5,2],\"highlights\":[1,2,3]},\"saturation\":65}";
        Uri profile = localFile(MediaStore.Downloads.EXTERNAL_CONTENT_URI, "cv80-test.json", "application/json",
                json.getBytes(java.nio.charset.StandardCharsets.UTF_8));
        Intent intent = new Intent(Intent.ACTION_SEND).setPackage(app.getPackageName()).setType("image/jpeg")
                .putExtra(Intent.EXTRA_STREAM, photo).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        assertNotNull(intent.resolveActivity(app.getPackageManager()));
        try (ActivityScenario<PrintActivity> scenario = ActivityScenario.launch(intent)) {
            waitIdle(pocket);
            scenario.onActivity(activity -> {
                assertNotNull(pocket.photo);
                assertEquals(PhotoSource.Mode.COLOR, pocket.mode);
                assertNull(pocket.printer);
                assertFalse(pocket.pending());
            });
            byte[] before = pocket.photo.jpeg;
            inst.runOnMainSync(() -> pocket.importPack(profile));
            waitIdle(pocket);
            assertEquals("Test media pack", pocket.profile.name);
            assertFalse(Arrays.equals(before, pocket.photo.jpeg));
            inst.runOnMainSync(() -> pocket.selectPack(null));
            waitIdle(pocket);
            assertArrayEquals(before, pocket.photo.jpeg);
            inst.runOnMainSync(() -> pocket.selectPack("Test media pack"));
            waitIdle(pocket);
            inst.runOnMainSync(() -> pocket.renderPhoto(PhotoSource.Mode.BW));
            waitIdle(pocket);
            assertEquals(PhotoSource.Mode.BW, pocket.mode);
            inst.runOnMainSync(pocket::removePack);
            waitIdle(pocket);
            assertFalse(pocket.packs().contains("Test media pack"));
            assertTrue(pocket.profile == PaperProfile.NEUTRAL);
        } finally {
            app.getContentResolver().delete(photo, null, null);
            app.getContentResolver().delete(profile, null, null);
        }
    }
}
