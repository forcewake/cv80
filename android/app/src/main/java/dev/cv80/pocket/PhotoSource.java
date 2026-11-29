package dev.cv80.pocket;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ColorSpace;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.RectF;
import android.media.ExifInterface;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;

/** Local copy of the selected URI so the same input can be prepared again after a pack change. */
final class PhotoSource {
    enum Mode {
        UNCHANGED("Send prepared unchanged"), COLOR("Prepare color photo"), BW("Prepare B&W photo");
        final String label;
        Mode(String label) { this.label = label; }
    }
    final File file;
    final boolean canSendUnchanged;
    private final int width, height;
    private PhotoSource(File file, int w, int h, boolean unchanged) {
        this.file = file; width = w; height = h; canSendUnchanged = unchanged;
    }
    static PhotoSource copy(InputStream in, File dir) throws IOException {
        if (in == null) throw new IOException("File provider could not open the photo");
        File copy = File.createTempFile("cv80-source-", ".image", dir);
        try {
            try (FileOutputStream out = new FileOutputStream(copy)) {
                byte[] buffer = new byte[32768];
                int count;
                long total = 0;
                while ((count = in.read(buffer)) != -1) {
                    total += count;
                    if (total > 64L * 1024 * 1024) throw new IOException("Choose a photo under 64 MiB");
                    out.write(buffer, 0, count);
                }
            }
            BitmapFactory.Options bounds = new BitmapFactory.Options();
            bounds.inJustDecodeBounds = true;
            BitmapFactory.decodeFile(copy.getPath(), bounds);
            int w = bounds.outWidth, h = bounds.outHeight;
            if (w <= 0 || h <= 0) throw new IOException("This phone could not decode the selected image");
            boolean nativeSize = (w == 1056 && h == 1664) || (w == 1664 && h == 1056);
            boolean exact = nativeSize && "image/jpeg".equals(bounds.outMimeType) && copy.length() >= 4
                    && copy.length() <= Cv80.MAX_JPEG && completeJpeg(copy);
            return new PhotoSource(copy, w, h, exact);
        } catch (IOException | RuntimeException e) {
            copy.delete();
            throw e;
        }
    }
    private static boolean completeJpeg(File file) throws IOException {
        try (RandomAccessFile in = new RandomAccessFile(file, "r")) {
            if (in.readUnsignedShort() != 0xFFD8) return false;
            in.seek(in.length() - 2);
            return in.readUnsignedShort() == 0xFFD9;
        }
    }
    PreparedPhoto render(Mode mode, PaperProfile profile) throws IOException {
        if (mode == Mode.UNCHANGED) {
            if (!canSendUnchanged) throw new IOException("Image is outside prepared JPEG limits");
            try (InputStream in = new FileInputStream(file)) { return PreparedPhoto.read(in); }
        }
        int sampling = 1;
        while ((long)Math.max(1, width / sampling) * Math.max(1, height / sampling) > 4_000_000
                || Math.max(width, height) / sampling > 8192) sampling *= 2;
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inSampleSize = sampling;
        options.inPreferredColorSpace = ColorSpace.get(ColorSpace.Named.SRGB);
        Bitmap decoded = BitmapFactory.decodeFile(file.getPath(), options);
        if (decoded == null) throw new IOException("Image decoding failed");
        int orientation = 1;
        try {
            orientation = new ExifInterface(file.getPath()).getAttributeInt(ExifInterface.TAG_ORIENTATION, 1);
        } catch (IOException ignored) { /* Images without EXIF already use raster orientation. */ }
        Matrix exif = orientationMatrix(orientation);
        Bitmap upright = Bitmap.createBitmap(decoded, 0, 0, decoded.getWidth(), decoded.getHeight(), exif, true);
        if (decoded != upright) decoded.recycle();
        boolean landscape = upright.getWidth() > upright.getHeight();
        int w = landscape ? 1664 : 1056, h = landscape ? 1056 : 1664;
        Bitmap output = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        try {
            Canvas canvas = new Canvas(output);
            canvas.drawColor(Color.WHITE);
            float scale = Math.max((float)w / upright.getWidth(), (float)h / upright.getHeight());
            float drawnW = upright.getWidth() * scale, drawnH = upright.getHeight() * scale;
            RectF rect = new RectF((w - drawnW) / 2, (h - drawnH) / 2, (w + drawnW) / 2, (h + drawnH) / 2);
            canvas.drawBitmap(upright, null, rect, new Paint(Paint.FILTER_BITMAP_FLAG));
            if (mode == Mode.COLOR) {
                tuneColor(output, profile);
            } else {
                int[] row = new int[w];
                for (int y = 0; y < h; y++) {
                    output.getPixels(row, 0, w, 0, y, w, 1);
                    for (int x = 0; x < w; x++) row[x] = profile.correct(row[x], true);
                    output.setPixels(row, 0, w, 0, y, w, 1);
                }
            }
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            for (int q = 95; q >= 5; q -= 5) {
                bytes.reset();
                if (!output.compress(Bitmap.CompressFormat.JPEG, q, bytes)) throw new IOException("JPEG encoding failed");
                if (bytes.size() <= Cv80.MAX_JPEG)
                    return PreparedPhoto.read(new ByteArrayInputStream(bytes.toByteArray()));
            }
            throw new IOException("Could not fit the JPEG within the printer’s limit");
        } finally { upright.recycle(); output.recycle(); }
    }
    private static void tuneColor(Bitmap image, PaperProfile profile) {
        // Read the original next row before overwriting this row. Scratch storage is O(width).
        int width = image.getWidth(), height = image.getHeight();
        int[] row = new int[width], nextRow = new int[width];
        float[] above = new float[width], current = new float[width], below = new float[width];
        image.getPixels(row, 0, width, 0, 0, width, 1);
        PhotoTuning.luminance(row, current);
        for (int y = 0; y < height; y++) {
            if (y + 1 < height) {
                image.getPixels(nextRow, 0, width, 0, y + 1, width, 1);
                PhotoTuning.luminance(nextRow, below);
            }
            PhotoTuning.tuneRow(row, y == 0 ? null : above, current, y + 1 < height ? below : null);
            if (profile != PaperProfile.NEUTRAL) {
                for (int x = 0; x < width; x++) row[x] = profile.correct(row[x], false);
            }
            image.setPixels(row, 0, width, 0, y, width, 1);
            int[] spare = row;
            row = nextRow;
            nextRow = spare;
            float[] oldest = above;
            above = current;
            current = below;
            below = oldest;
        }
    }

    private static Matrix orientationMatrix(int exif) {
        Matrix m = new Matrix();
        switch (exif) {
            case 2: m.setScale(-1, 1); break;
            case 3: m.setRotate(180); break;
            case 4: m.setScale(1, -1); break;
            case 5: m.setRotate(90); m.postScale(-1, 1); break;
            case 6: m.setRotate(90); break;
            case 7: m.setRotate(-90); m.postScale(-1, 1); break;
            case 8: m.setRotate(-90); break;
            default: break;
        }
        return m;
    }
}
