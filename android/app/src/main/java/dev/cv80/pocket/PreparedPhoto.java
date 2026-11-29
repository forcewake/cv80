package dev.cv80.pocket;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.Locale;

final class PreparedPhoto {
    final byte[] jpeg;
    final Bitmap preview;
    final String description;
    private PreparedPhoto(byte[] jpeg, Bitmap preview, int w, int h) {
        this.jpeg = jpeg;
        this.preview = preview;
        this.description = String.format(Locale.ROOT, "%d × %d pixels   ·   %,d bytes", w, h, jpeg.length);
    }
    static PreparedPhoto read(InputStream in) throws IOException {
        if (in == null) throw new IOException("File provider could not open the photo");
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        int count;
        while ((count = in.read(buffer)) != -1) {
            if (bytes.size() + count > Cv80.MAX_JPEG) throw new IOException("JPEG exceeds 1,153,433 bytes");
            bytes.write(buffer, 0, count);
        }
        byte[] jpeg = bytes.toByteArray();
        Cv80.checkEnvelope(jpeg);
        BitmapFactory.Options bounds = new BitmapFactory.Options();
        bounds.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length, bounds);
        int w = bounds.outWidth, h = bounds.outHeight;
        if (!"image/jpeg".equals(bounds.outMimeType) ||
                !((w == 1056 && h == 1664) || (w == 1664 && h == 1056)))
            throw new IOException("Choose a prepared JPEG, 1056 × 1664 or 1664 × 1056 pixels");
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inSampleSize = 2;
        Bitmap preview = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length, options);
        if (preview == null) throw new IOException("JPEG preview could not be decoded");
        return new PreparedPhoto(jpeg, preview, w, h);
    }
}
