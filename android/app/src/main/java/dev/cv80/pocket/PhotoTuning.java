package dev.cv80.pocket;

/** The Mac photo preset, applied to final-size, opaque sRGB pixels. */
final class PhotoTuning {
    private PhotoTuning() {}

    static void luminance(int[] row, float[] destination) {
        for (int x = 0; x < row.length; x++) {
            int pixel = row[x];
            destination[x] = 0.2126f * (pixel >> 16 & 255)
                    + 0.7152f * (pixel >> 8 & 255) + 0.0722f * (pixel & 255);
        }
    }

    private static float smoothstep(float lower, float upper, float value) {
        float t = Math.min(1f, Math.max(0f, (value - lower) / (upper - lower)));
        return t * t * (3f - 2f * t);
    }

    static void tuneRow(int[] pixels, float[] above, float[] current, float[] below) {
        for (int x = 0; x < pixels.length; x++) {
            int pixel = pixels[x];
            int r = pixel >> 16 & 255, g = pixel >> 8 & 255, b = pixel & 255;
            int peak = Math.max(r, Math.max(g, b));
            int chroma = peak - Math.min(r, Math.min(g, b));
            float light = current[x];
            float protection = (1f - smoothstep(90, 210, chroma)) * (1f - smoothstep(195, 225, light));
            if (light <= 0 || protection <= 0) continue;

            float lift = 18f * smoothstep(0, 74, light) * (1f - smoothstep(74, 218, light));
            float detail = 0;
            if (above != null && below != null && x > 0 && x + 1 < pixels.length) {
                float tl = above[x - 1], t = above[x], tr = above[x + 1];
                float l = current[x - 1], rr = current[x + 1];
                float bl = below[x - 1], bot = below[x], br = below[x + 1];
                float blurred = (tl + tr + bl + br + 2f * (t + l + rr + bot) + 4f * light) / 16f;
                float delta = light - blurred;
                float darkest = Math.min(light, Math.min(Math.min(tl, tr), Math.min(bl, br)));
                darkest = Math.min(darkest, Math.min(Math.min(t, bot), Math.min(l, rr)));
                float brightest = Math.max(light, Math.max(Math.max(tl, tr), Math.max(bl, br)));
                brightest = Math.max(brightest, Math.max(Math.max(t, bot), Math.max(l, rr)));
                float edgeWeight = 1f - smoothstep(32, 72, brightest - darkest);
                float amount = Math.min(3f, 0.40f * Math.max(0f, Math.abs(delta) - 1.5f)) * edgeWeight;
                detail = delta < 0 ? -amount : amount;
            }

            float gain = Math.min(255f / peak, Math.max(0f, 1f + protection * (lift + detail) / light));
            pixels[x] = 0xFF000000 | Math.round(r * gain) << 16 | Math.round(g * gain) << 8 | Math.round(b * gain);
        }
    }
}
