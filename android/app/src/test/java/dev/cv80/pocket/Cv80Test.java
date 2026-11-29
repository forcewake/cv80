package dev.cv80.pocket;

import static org.junit.Assert.*;

import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.MessageDigest;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import org.junit.Test;

public final class Cv80Test {
    // From test_cv80.py, independently captured from Huawei's Android request serializer.
    private static final String[] GOLDEN = {
        "4162200005000009312e302e302e3132371e0400023237087d024d4143303830",
        "416206000600", "416206000601", "416206000401",
        "416212000700060000000100000000000000", "4162110008000101000600ffd80506ffd9",
        "41622b00080100010020000b1a113f677aacc0d4482092e122558e150c2f479e1338943b9ff4a72400bc32",
        "416206000601", "4162080004000100"
    };
    private static byte[] bytes(String hex) {
        byte[] out = new byte[hex.length() / 2];
        for (int i = 0; i < out.length; i++) out[i] = (byte)Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        return out;
    }
    private static String hex(byte[] data) {
        StringBuilder text = new StringBuilder();
        for (byte b : data) text.append(String.format("%02x", b & 255));
        return text.toString();
    }
    private static int u16(byte[] data, int at) {
        return (data[at] & 255) | ((data[at + 1] & 255) << 8);
    }
    private static byte[] photo(int length) {
        byte[] jpeg = new byte[length];
        for (int i = 2; i < length - 2; i++) jpeg[i] = (byte)i;
        jpeg[0] = jpeg[length - 2] = (byte)0xFF;
        jpeg[1] = (byte)0xD8;
        jpeg[length - 1] = (byte)0xD9;
        return jpeg;
    }
    private enum Fault { NONE, WRONG_VERIFY, LOST_ACK, WRONG_COMPLETION, LAST_BATTERY_LOW, PRINT_FAILURE }

    private static final class Sim implements Cv80.Observer {
        final ArrayDeque<Integer> inbox = new ArrayDeque<>();
        final List<String> frames = new ArrayList<>();
        final List<Integer> chunks = new ArrayList<>();
        final ByteArrayOutputStream uploaded = new ByteArrayOutputStream();
        final int firmware;
        int index, expectedLength, commits, saved, batteries;
        int beforeIndex = 2;
        Fault fault = Fault.NONE;
        Sim(int firmware) { this.firmware = firmware; }
        Cv80 connect() {
            InputStream in = new InputStream() {
                @Override public int read() { return inbox.isEmpty() ? -1 : inbox.remove(); }
            };
            OutputStream out = new OutputStream() {
                @Override public void write(int one) { fail("Expected a framed write"); }
                @Override public void write(byte[] frame) throws IOException { request(frame); }
            };
            return new Cv80(new DataInputStream(in), out, ms -> assertTrue(ms > 0));
        }
        @Override public void message(String ignored) { }
        @Override public void beforePrintCommand() { saved++; }
        private void enqueue(int group, int op, int result, byte... data) {
            int len = 7 + data.length;
            int[] header = {group == 0xEE ? 'A' : 'a', group == 0xEE ? 'b' : 'B', len & 255, len >> 8,
                    group, op, result & 255};
            for (int n : header) inbox.add(n);
            for (byte n : data) inbox.add(n & 255);
        }
        private void event(int op, int id) {
            enqueue(0xEE, op, 0, (byte)id, (byte)(id >> 8));
        }
        private void request(byte[] frame) throws IOException {
            assertTrue("Previous reply must be consumed", inbox.isEmpty());
            assertEquals('A', frame[0]);
            assertEquals('b', frame[1]);
            assertEquals(frame.length, u16(frame, 2));
            frames.add(hex(frame));
            int group = frame[4] & 255, op = frame[5] & 255;
            byte[] data = Arrays.copyOfRange(frame, 6, frame.length);
            byte[] response = {};
            switch ((group << 8) | op) {
                case 0x0500: response = new byte[]{3, 'v', 'e', 'r', 0, (byte)firmware, 0}; break;
                case 0x06F0: assertTrue(firmware >= 0x42); response = new byte[]{0}; break;
                case 0x0600: response = new byte[]{0, 0, 0}; break;
                case 0x0601:
                    batteries++;
                    response = new byte[]{(byte)(fault == Fault.LAST_BATTERY_LOW && batteries == 2 ? 1 : 4)};
                    break;
                case 0x0603:
                    assertEquals(0x73, firmware);
                    response = bytes("00000000000000000200007301007900");
                    response[8] = (byte)beforeIndex;
                    response[9] = (byte)(beforeIndex >> 8);
                    break;
                case 0x0401: break;
                case 0x0700:
                    expectedLength = u16(data, 0) | (u16(data, 2) << 16);
                    index = u16(data, 4);
                    assertEquals(0, u16(data, 6) | u16(data, 8) | u16(data, 10));
                    response = new byte[]{0};
                    break;
                case 0x0800:
                    assertEquals(index, u16(data, 1));
                    assertEquals(data.length - 5, u16(data, 3));
                    chunks.add(data.length - 5);
                    uploaded.write(data, 5, data.length - 5);
                    boolean last = uploaded.size() == expectedLength;
                    assertEquals(last ? 1 : 0, data[0]);
                    if (!last && firmware >= 0x1B) return;
                    break;
                case 0x0801:
                    assertEquals(0, data[0]);
                    assertEquals(index, u16(data, 1));
                    assertEquals(32, u16(data, 3));
                    try { assertArrayEquals(MessageDigest.getInstance("SHA-256").digest(uploaded.toByteArray()),
                            Arrays.copyOfRange(data, 5, data.length)); }
                    catch (java.security.NoSuchAlgorithmException e) { throw new AssertionError(e); }
                    event(0, index + 1);
                    if (fault != Fault.WRONG_VERIFY) event(0, index);
                    break;
                case 0x0400:
                    assertEquals(1, saved);
                    assertEquals(1, ++commits);
                    assertEquals(index, u16(data, 0));
                    if (fault == Fault.LOST_ACK) return;
                    if (fault == Fault.PRINT_FAILURE) { enqueue(group, op, -21); return; }
                    enqueue(group, op, 0);
                    enqueue(0xEE, 0x14, 0, (byte)4);
                    event(1, fault == Fault.WRONG_COMPLETION ? index + 1 : index);
                    return;
                default: throw new AssertionError("Unexpected command " + group + "/" + op);
            }
            enqueue(group, op, 0, response);
        }
    }
    @Test public void matchesEveryGoldenFrame() throws IOException {
        Sim sim = new Sim(0x1B);
        sim.connect().print(bytes("ffd80506ffd9"), sim);
        assertEquals(Arrays.asList(GOLDEN), sim.frames);
        assertTrue(sim.inbox.isEmpty());
    }
    @Test public void readOnlyStatusExchangesOnlyThreeCommands() throws IOException {
        Sim sim = new Sim(0x1B);
        Cv80.Status state = sim.connect().status();
        assertEquals(0x001B00, state.mcu);
        assertEquals(4, state.battery);
        assertEquals(Arrays.asList(GOLDEN).subList(0, 3), sim.frames);
        assertEquals(0, sim.commits);
    }
    @Test public void streamsExactBytesWithBothAcknowledgementModesAndRetainedIndex() throws IOException {
        for (int mcu : new int[]{0x1A, 0x1B, 0x42, 0x73}) {
            Sim sim = new Sim(mcu);
            byte[] jpeg = photo(2564);
            sim.connect().print(jpeg, sim);
            assertArrayEquals(jpeg, sim.uploaded.toByteArray());
            assertEquals(Arrays.asList(979, 979, 606), sim.chunks);
            assertEquals(mcu == 0x73 ? 3 : 1, sim.index);
            assertEquals(1, sim.commits);
            assertEquals(mcu >= 0x42, sim.frames.contains("4162060006f0"));
            assertTrue(sim.inbox.isEmpty());
        }
    }
    @Test public void handlesRetainedSequenceWrapAndExactChunk() throws IOException {
        Sim sim = new Sim(0x73);
        sim.beforeIndex = 65535;
        sim.connect().print(photo(979), sim);
        assertEquals(0, sim.index);
        assertEquals(Arrays.asList(979), sim.chunks);
    }
    @Test public void noCommitOnMissingVerificationOrLowBattery() {
        for (Fault fault : new Fault[]{Fault.WRONG_VERIFY, Fault.LAST_BATTERY_LOW}) {
            Sim sim = new Sim(0x73);
            sim.fault = fault;
            IOException e = assertThrows(IOException.class, () -> sim.connect().print(photo(20), sim));
            assertFalse(e instanceof Cv80.UnknownPrint);
            assertEquals(0, sim.saved);
            assertEquals(0, sim.commits);
        }
    }
    @Test public void lostAckAndUnmatchedCompletionNeverResend() {
        for (Fault fault : new Fault[]{Fault.LOST_ACK, Fault.WRONG_COMPLETION}) {
            Sim sim = new Sim(0x73);
            sim.fault = fault;
            assertThrows(Cv80.UnknownPrint.class, () -> sim.connect().print(photo(20), sim));
            assertEquals(1, sim.saved);
            assertEquals(1, sim.commits);
        }
    }
    @Test public void physicalFailureReported() {
        Sim sim = new Sim(0x1B);
        sim.fault = Fault.PRINT_FAILURE;
        IOException e = assertThrows(IOException.class, () -> sim.connect().print(photo(20), sim));
        assertTrue(e.getMessage().contains("Paper jam"));
        assertEquals(1, sim.commits);
    }
    @Test public void protectsSizeAndJpegEnvelopeBeforeConnecting() throws IOException {
        Cv80.checkEnvelope(photo(Cv80.MAX_JPEG));
        Sim sim = new Sim(0x1B);
        for (byte[] bad : new byte[][]{photo(Cv80.MAX_JPEG + 1), bytes("ffd80102"), new byte[0]}) {
            assertThrows(IOException.class, () -> sim.connect().print(bad, sim));
        }
        assertTrue(sim.frames.isEmpty());
    }
}
