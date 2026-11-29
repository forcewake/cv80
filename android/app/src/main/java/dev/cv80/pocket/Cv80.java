package dev.cv80.pocket;

import java.io.DataInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Arrays;
import java.util.Locale;

/** One session on an already connected SPP socket. See docs/protocol.md in the project root. */
final class Cv80 {
    static final int MAX_JPEG = 1_153_433;
    private static final int CHUNK = 979;
    private static final int COMMAND_MS = 10_000;
    private final DataInputStream in;
    private final OutputStream out;
    private final Deadline deadline;
    private int eventOpcode = -1;
    private int eventIndex;
    private Reply earlyEvent;

    interface Deadline { void arm(int milliseconds); }
    interface Observer {
        void message(String message);
        void beforePrintCommand() throws IOException;
    }
    static final class UnknownPrint extends IOException {
        UnknownPrint(IOException cause) {
            super("Completion unknown. Check the physical printer before sending another copy.", cause);
        }
    }
    private static final class PrinterError extends IOException {
        PrinterError(String message) { super(message); }
    }
    static final class Status {
        final int mcu, device, printing, charging, battery;
        Status(int mcu, byte[] state, int battery) {
            this.mcu = mcu;
            this.device = state[0];
            this.printing = state[1];
            this.charging = state[2];
            this.battery = battery;
        }
        String describe() {
            return String.format(Locale.ROOT, "MCU %02X.%02X.%02X   ·   Battery level %d\nDevice %d   ·   Print %d   ·   Charging %d",
                    mcu >> 16, mcu >> 8 & 255, mcu & 255, battery, device, printing, charging);
        }
    }
    Cv80(DataInputStream in, OutputStream out, Deadline deadline) {
        this.in = in;
        this.out = out;
        this.deadline = deadline;
    }
    private static ByteBuffer little(int length) {
        return ByteBuffer.allocate(length).order(ByteOrder.LITTLE_ENDIAN);
    }
    private static int ushort(byte[] bytes, int at) {
        return (bytes[at] & 255) | ((bytes[at + 1] & 255) << 8);
    }
    private static void require(boolean condition, String message) throws IOException {
        if (!condition) throw new IOException(message);
    }
    private static final class Reply {
        final int group, opcode, result;
        final byte[] data;
        Reply(byte[] body) {
            group = body[0] & 255;
            opcode = body[1] & 255;
            result = body[2];
            data = Arrays.copyOfRange(body, 3, body.length);
        }
        void check() throws PrinterError {
            if (result != 0) throw new PrinterError(error(result));
        }
    }
    private static String error(int code) {
        String label;
        switch (code) {
            case -30: label = "Ejecting paper"; break;
            case -29: label = "Hardware error"; break;
            case -28: label = "Print head too cold"; break;
            case -27: label = "Battery too low"; break;
            case -26: label = "Print head too hot"; break;
            case -25: label = "Paper feed error"; break;
            case -24: label = "Invalid paper"; break;
            case -23: label = "Cover open"; break;
            case -22: label = "Image error"; break;
            case -21: label = "Paper jam"; break;
            case -20: label = "Out of paper"; break;
            case 10: label = "Huawei Share is busy"; break;
            default: label = "Printer error";
        }
        return label + " (" + code + ")";
    }
    private void write(int group, int opcode, byte[] payload) throws IOException {
        out.write(little(6 + payload.length).put((byte)'A').put((byte)'b')
                .putShort((short)(6 + payload.length)).put((byte)group).put((byte)opcode).put(payload).array());
    }
    private Reply read() throws IOException {
        byte[] header = new byte[4];
        in.readFully(header);
        int length = ushort(header, 2);
        boolean signature = (header[0] == 'A' && header[1] == 'b') || (header[0] == 'a' && header[1] == 'B');
        require(signature && length >= 7 && length <= 4096, "Invalid printer frame");
        byte[] body = new byte[length - 4];
        in.readFully(body);
        return new Reply(body);
    }
    private byte[] reply(int group, int opcode) throws IOException {
        while (true) {
            Reply r = read();
            if (r.group == 0xEE) { notice(r); continue; }
            require(r.group == group && r.opcode == opcode, "Unexpected printer reply");
            r.check();
            return r.data;
        }
    }
    private byte[] command(int group, int opcode, byte... data) throws IOException {
        deadline.arm(COMMAND_MS);
        write(group, opcode, data);
        return reply(group, opcode);
    }
    private void expect(int opcode, int index) {
        eventOpcode = opcode;
        eventIndex = index;
        earlyEvent = null;
    }
    private void notice(Reply r) throws IOException {
        if (r.opcode == eventOpcode) {
            require(r.data.length >= 2, "Printer event lacks an image index");
            if (ushort(r.data, 0) == eventIndex) earlyEvent = r;
        }
    }
    private void awaitEvent(int timeoutMs) throws IOException {
        deadline.arm(timeoutMs);
        while (earlyEvent == null) {
            Reply r = read();
            require(r.group == 0xEE, "Expected printer event");
            notice(r);
        }
        earlyEvent.check();
        eventOpcode = -1;
        earlyEvent = null;
    }
    private static void pause(int millis) throws IOException {
        try { Thread.sleep(millis); }
        catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IOException("Session interrupted", e);
        }
    }
    private int identify() throws IOException {
        byte[] hello = "\000\0111.0.0.127\036\004\000\00227\010\175\002MAC080".getBytes(StandardCharsets.US_ASCII);
        byte[] data = command(5, 0, hello);
        require(data.length > 0, "Missing printer information");
        int offset = 1 + (data[0] & 255);
        require(data.length >= offset + 3, "Missing MCU version");
        int version = ((data[offset] & 255) << 16) | ((data[offset + 1] & 255) << 8) | (data[offset + 2] & 255);
        if (version >= 0x004200) {
            for (int i = 0; i < 51; i++) {
                byte[] ready = command(6, 0xF0);
                require(ready.length > 0, "Missing printer ready state");
                if (ready[0] == 0) return version;
                pause(100);
            }
            throw new IOException("Printer did not become ready");
        }
        return version;
    }
    private int battery() throws IOException {
        byte[] data = command(6, 1);
        require(data.length > 0, "Missing battery level");
        return data[0] & 255;
    }
    Status status() throws IOException {
        int mcu = identify();
        byte[] state = command(6, 0);
        require(state.length >= 3, "Incomplete printer status");
        return new Status(mcu, state, battery());
    }
    private int begin(Status state, int size) throws IOException {
        int index = 1;
        if (state.mcu == 0x007300) {
            byte[] retained = command(6, 3);
            if (retained.length == 16) index = (ushort(retained, 8) + 1) & 0xFFFF;
        }
        command(4, 1);
        byte[] start = little(12).putInt(size).putShort((short)index).putShort((short)0).putInt(0).array();
        for (int i = 0; i < 100; i++) {
            byte[] ready = command(7, 0, start);
            require(ready.length > 0, "Missing transfer state");
            if (ready[0] == 0) return index;
            if (ready[0] != 1) throw new PrinterError(error(ready[0]));
            pause(250);
        }
        throw new IOException("Printer stayed busy");
    }
    static void checkEnvelope(byte[] jpeg) throws IOException {
        require(jpeg.length <= MAX_JPEG, "JPEG exceeds 1,153,433 bytes");
        require(jpeg.length >= 4 && jpeg[0] == (byte)0xFF && jpeg[1] == (byte)0xD8
                && jpeg[jpeg.length - 2] == (byte)0xFF && jpeg[jpeg.length - 1] == (byte)0xD9,
                "Choose a complete JPEG image");
    }
    private static byte[] digest(byte[] bytes) {
        try { return MessageDigest.getInstance("SHA-256").digest(bytes); }
        catch (NoSuchAlgorithmException e) { throw new AssertionError(e); }
    }
    void print(byte[] jpeg, Observer observer) throws IOException {
        checkEnvelope(jpeg);
        Status state = status();
        if (state.printing != 0) throw new PrinterError(error(state.printing));
        if (state.device != 0 && state.device != 2 && state.device != 3)
            throw new PrinterError(state.device == 1 ? "Printer is busy" : error(state.device));
        require(state.battery > 1, "Battery too low to print");
        int index = begin(state, jpeg.length);
        observer.message("Uploading JPEG…");
        for (int offset = 0; offset < jpeg.length; offset += CHUNK) {
            int length = Math.min(CHUNK, jpeg.length - offset);
            boolean last = offset + length == jpeg.length;
            byte[] chunk = little(5 + length).put((byte)(last ? 1 : 0)).putShort((short)index)
                    .putShort((short)length).put(jpeg, offset, length).array();
            deadline.arm(COMMAND_MS);
            write(8, 0, chunk);
            if (last || state.mcu < 0x001B00) reply(8, 0);
        }
        expect(0, index);
        byte[] sha = digest(jpeg);
        command(8, 1, little(5 + sha.length).put((byte)0).putShort((short)index)
                .putShort((short)sha.length).put(sha).array());
        awaitEvent(30_000);
        require(battery() > 1, "Battery too low to print");
        expect(1, index);
        observer.beforePrintCommand();
        try {
            command(4, 0, little(2).putShort((short)index).array());
            observer.message("Waiting for the printed sheet…");
            awaitEvent(150_000);
        } catch (PrinterError e) {
            throw e;
        } catch (IOException e) {
            throw new UnknownPrint(e);
        }
    }
}
