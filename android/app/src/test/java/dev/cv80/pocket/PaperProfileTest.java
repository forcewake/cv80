package dev.cv80.pocket;

import static org.junit.Assert.*;
import java.io.IOException;
import org.junit.Test;

public final class PaperProfileTest {
    private static final String PACK = "{\"version\":1,\"name\":\"Autumn\",\"bw_cell\":\"B2\",\"color\":" +
            "{\"shadows\":[0,0,0],\"midtones\":[0,0,0],\"highlights\":[0,0,0]}}";
    @Test public void neutralAndAnchorsWithSmoothTransitions() throws IOException {
        PaperProfile p = PaperProfile.parse(PACK.replace("\"midtones\":[0,0,0]", "\"midtones\":[20,-4,-8]"));
        assertEquals(0xFF000000, p.correct(0xFF000000, false));
        assertEquals(0xFFFFFFFF, p.correct(0xFFFFFFFF, false));
        assertEquals(0xFF947C78, p.correct(0xFF808080, false));
        assertEquals(0xFF6A5E5C, p.correct(0xFF606060, false));
        assertEquals(0xFF404040, p.correct(0xFF404040, false));
    }
    @Test public void correctsBwCellBeforeCommonRgbAndSkipsSaturation() throws IOException {
        PaperProfile p = PaperProfile.parse(PACK);
        assertEquals(0xFF848074, p.correctGray(128));
        assertEquals(0xFFD6DFD3, p.correctGray(220));
        assertEquals(0xFFFFFFFF, p.correctGray(255));
        assertEquals(0xFF000000, p.correctGray(0));
        PaperProfile common = PaperProfile.parse(PACK.replace("\"midtones\":[0,0,0]", "\"midtones\":[4,-2,1]"));
        assertEquals(0xFF887E75, common.correctGray(128));
        PaperProfile vivid = PaperProfile.parse(PACK.replace("\"version\":1", "\"version\":1,\"saturation\":140"));
        assertEquals(p.correct(0xFFC86432, true), vivid.correct(0xFFC86432, true));
        assertEquals(0xFFE95D17, vivid.correct(0xFFC86432, false));
        assertEquals(0xFFC86432, p.correct(0xFFC86432, false));
    }
    @Test public void validatesPortableSchema() {
        for (String bad : new String[]{
                PACK.replace("B2", "D1"), PACK.replace("Autumn", "none"), PACK.replace("Autumn", " Autumn"),
                PACK.replace("[0,0,0]", "[0,0,33]"), PACK.replace("[0,0,0]", "[0,0]"),
                PACK.replace("[0,0,0]", "[false,1,2]"), PACK.replace("\"version\":1", "\"version\":2"),
                PACK.replace("\"version\":1", "\"version\":1,\"saturation\":141"),
                PACK.replace("\"version\":1", "\"version\":1,\"saturation\":\"100\""),
                PACK.replace("\"version\":1", "\"version\":1,\"x\":0"), PACK + " extra"}) {
            assertThrows(IOException.class, () -> PaperProfile.parse(bad));
        }
    }
}
