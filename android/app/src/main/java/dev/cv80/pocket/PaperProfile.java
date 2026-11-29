package dev.cv80.pocket;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.json.JSONTokener;

import java.io.IOException;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Iterator;
import java.util.Set;

/** Portable v1 pack, working in encoded 8-bit sRGB. */
final class PaperProfile {
    final String name;
    private final int saturation;
    private final double[][] correction = new double[256][3];
    private final int[] cellRgb = new int[256];
    private static final int[] ANCHORS = {0, 64, 128, 220, 255};
    private static final double[] LINEAR = new double[256];
    static {
        for (int i = 0; i < 256; i++) {
            double s = i / 255.0;
            LINEAR[i] = s <= .04045 ? s / 12.92 : Math.pow((s + .055) / 1.055, 2.4);
        }
    }
    static final PaperProfile NEUTRAL = new PaperProfile("None", new int[3][3], "A1", 100);
    private PaperProfile(String name, int[][] vectors, String cell, int saturation) {
        this.name = name;
        this.saturation = saturation;
        int row = cell.charAt(0) - 'A', col = cell.charAt(1) - '1';
        for (int y = 0; y < 256; y++) {
            int high = 1;
            while (ANCHORS[high] < y) high++;
            double t = ramp(y, ANCHORS[high - 1], ANCHORS[high]);
            for (int c = 0; c < 3; c++) {
                int a = high == 1 ? 0 : vectors[high - 2][c];
                int b = high == 4 ? 0 : vectors[high - 1][c];
                correction[y][c] = a * (1 - t) + b * t;
            }
            double mid = col * ramp(y, 42, 112) * (1 - ramp(y, 144, 193));
            double light = row * ramp(y, 172, 212) * (1 - ramp(y, 231, 255));
            cellRgb[y] = rgb(round(y + 4 * mid - 6 * light), round(y + 3 * light), round(y - 12 * mid - 9 * light));
        }
    }
    static PaperProfile parse(String json) throws IOException {
        try {
            JSONTokener reader = new JSONTokener(json);
            Object root = reader.nextValue();
            if (!(root instanceof JSONObject) || reader.nextClean() != 0) throw new JSONException("Expected one object");
            JSONObject o = (JSONObject)root;
            String[] required = {"version", "name", "color", "bw_cell"};
            Set<String> keys = keys(o);
            keys.remove("saturation");
            if (!keys.equals(new HashSet<>(Arrays.asList(required)))) throw new JSONException("Unexpected profile fields");
            number(o.get("version"), 1, 1);
            Object name = o.get("name"), cell = o.get("bw_cell");
            if (!(name instanceof String) || !validName((String)name)) throw new JSONException("Invalid pack name");
            if (!(cell instanceof String) || !((String)cell).matches("[A-C][1-3]")) throw new JSONException("Invalid B&W cell");
            JSONObject color = o.getJSONObject("color");
            String[] zones = {"shadows", "midtones", "highlights"};
            if (!keys(color).equals(new HashSet<>(Arrays.asList(zones)))) throw new JSONException("Invalid color fields");
            int[][] vectors = new int[3][3];
            for (int i = 0; i < zones.length; i++) {
                JSONArray v = color.getJSONArray(zones[i]);
                if (v.length() != 3) throw new JSONException("Expected three RGB offsets");
                for (int c = 0; c < 3; c++) vectors[i][c] = number(v.get(c), -32, 32);
            }
            int sat = o.has("saturation") ? number(o.get("saturation"), 60, 140) : 100;
            return new PaperProfile((String)name, vectors, (String)cell, sat);
        } catch (JSONException e) { throw new IOException("Invalid version 1 paper profile: " + e.getMessage(), e); }
    }
    private static Set<String> keys(JSONObject object) {
        Set<String> keys = new HashSet<>();
        for (Iterator<String> it = object.keys(); it.hasNext();) keys.add(it.next());
        return keys;
    }
    private static boolean validName(String n) {
        if (n.isEmpty() || n.codePointCount(0, n.length()) > 80 || n.equalsIgnoreCase("none") ||
                !n.equals(n.trim()) || n.startsWith(" ") || n.endsWith(" ")) return false;
        return n.codePoints().allMatch(c -> c == 32 || (!Character.isWhitespace(c) && !Character.isSpaceChar(c)
                && !Character.isISOControl(c) && Character.isDefined(c)
                && Character.getType(c) != Character.FORMAT && Character.getType(c) != Character.PRIVATE_USE
                && Character.getType(c) != Character.SURROGATE));
    }
    private static int number(Object n, int min, int max) throws JSONException {
        if (!(n instanceof Integer || n instanceof Long)) throw new JSONException("Expected integer");
        long value = ((Number)n).longValue();
        if (value < min || value > max) throw new JSONException("Integer outside " + min + " to " + max);
        return (int)value;
    }
    private static double ramp(int value, int a, int b) {
        double t = Math.max(0, Math.min(1, (double)(value - a) / (b - a)));
        return t * t * (3 - 2 * t);
    }
    private static int rgb(int r, int g, int b) { return 0xFF000000 | (r << 16) | (g << 8) | b; }
    private static int round(double v) { return Math.min(255, Math.max(0, (int)Math.round(v))); }
    private static int luma(int r, int g, int b) { return round(.2126 * r + .7152 * g + .0722 * b); }
    int correct(int color, boolean gray) {
        int r = color >> 16 & 255, g = color >> 8 & 255, b = color & 255;
        if (gray) {
            // Match the Mac's B&W conversion and shadow lift before applying the pack.
            double y = .30 * LINEAR[r] + .63 * LINEAR[g] + .07 * LINEAR[b];
            double s = y <= .0031308 ? 12.92 * y : 1.055 * Math.pow(y, 1 / 2.4) - .055;
            double rest = 1 - s;
            double lift = s * rest * (.04 + .26 * s + .32 * Math.pow(rest, 5));
            return correctGray(round(255 * (s + lift)));
        }
        if (saturation != 100) {
            int y = luma(r, g, b);
            double factor = saturation / 100.0;
            r = round(y + (r - y) * factor);
            g = round(y + (g - y) * factor);
            b = round(y + (b - y) * factor);
        }
        return offsets(r, g, b);
    }
    int correctGray(int gray) {
        int c = cellRgb[gray];
        return offsets(c >> 16 & 255, c >> 8 & 255, c & 255);
    }
    private int offsets(int r, int g, int b) {
        double[] off = correction[luma(r, g, b)];
        return rgb(round(r + off[0]), round(g + off[1]), round(b + off[2]));
    }
}
