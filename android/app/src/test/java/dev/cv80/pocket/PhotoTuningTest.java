package dev.cv80.pocket;

import org.junit.Test;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;

public class PhotoTuningTest {
    private static float[] luminance(int[] row) {
        float[] values = new float[row.length];
        PhotoTuning.luminance(row, values);
        return values;
    }

    // Golden sRGB pixel values from the Swift photoTuned function, before JPEG compression.
    @Test public void shadowsHighlightsAndChromaMatchMac() {
        int[] pixels = {0xFF000000, 0xFF101010, 0xFF303030, 0xFF4A4A4A, 0xFF808080, 0xFFC8C8C8,
                0xFFE0E0E0, 0xFFFFFFFF, 0xFFFF0000, 0xFF00FF00, 0xFF0000FF, 0xFFD02820, 0xFFA07050};
        PhotoTuning.tuneRow(pixels, null, luminance(pixels), null);
        assertArrayEquals(new int[]{0xFF000000, 0xFF121212, 0xFF3D3D3D, 0xFF5C5C5C, 0xFF8C8C8C, 0xFFC9C9C9,
                0xFFE0E0E0, 0xFFFFFFFF, 0xFFFF0000, 0xFF00FF00, 0xFF0000FF, 0xFFDA2A21, 0xFFB27D59}, pixels);
    }

    @Test public void fineDetailAndHardEdgesMatchMac() {
        // Surround, centre and expected output of the centre in a 3-by-3 gray patch.
        int[][] samples = {{96, 108, 126}, {108, 96, 110}, {15, 110, 125}, {110, 241, 241}, {96, 97, 114}};
        for (int[] sample : samples) {
            int edge = gray(sample[0]);
            int[] center = {edge, gray(sample[1]), edge};
            float[] neighbors = luminance(new int[]{edge, edge, edge});
            PhotoTuning.tuneRow(center, neighbors, luminance(center), neighbors);
            assertEquals(gray(sample[2]), center[1]);
        }
    }

    private static int gray(int value) {
        return 0xFF000000 | value * 0x010101;
    }
}
