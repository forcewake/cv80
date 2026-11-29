package dev.cv80.pocket;

import android.app.Application;
import android.bluetooth.BluetoothDevice;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Holds at most one foreground-initiated job across activity recreation. */
public final class Pocket extends Application {
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    Runnable listener;
    boolean busy;
    String message = "";
    BluetoothDevice printer;
    String printerName;
    PreparedPhoto photo;
    PhotoSource source;
    PhotoSource.Mode mode;
    PaperProfile profile = PaperProfile.NEUTRAL;
    private SharedPreferences prefs;

    @Override public void onCreate() {
        super.onCreate();
        prefs = getSharedPreferences("printer", MODE_PRIVATE);
        File[] old = getCacheDir().listFiles((dir, name) -> name.startsWith("cv80-source-"));
        if (old != null) for (File file : old) file.delete();
        String active = prefs.getString("activePack", null);
        if (active != null) {
            try { profile = PaperProfile.parse(prefs.getString("pack:" + active, "")); }
            catch (IOException e) { message = "Stored pack could not be loaded."; }
        }
        if (pending()) message = "A previous print has no confirmed outcome. Check the physical printer.";
    }
    boolean pending() { return prefs.getBoolean("awaitingSheet", false); }
    void changed() { if (listener != null) listener.run(); }
    void acknowledge() {
        message = prefs.edit().remove("awaitingSheet").commit()
                ? "Previous print acknowledged." : "Could not clear the previous print record.";
        changed();
    }
    private InputStream stream(Uri uri) throws IOException {
        if (uri == null || !"content".equals(uri.getScheme())) throw new IOException("Choose a local file");
        InputStream in = getContentResolver().openInputStream(uri);
        if (in == null) throw new IOException("File provider could not open the file");
        return in;
    }
    void open(Uri uri) {
        if (busy) return;
        busy = true;
        if (source != null) source.file.delete();
        source = null;
        mode = null;
        photo = null;
        message = "Opening photo…";
        changed();
        worker.execute(() -> {
            try (InputStream in = stream(uri)) {
                PhotoSource next = PhotoSource.copy(in, getCacheDir());
                main.post(() -> {
                    source = next;
                    renderPhoto(next.canSendUnchanged ? PhotoSource.Mode.UNCHANGED : PhotoSource.Mode.COLOR);
                });
            } catch (IOException | RuntimeException e) { main.post(() -> finish(describe(e))); }
        });
    }
    void renderPhoto(PhotoSource.Mode nextMode) {
        if (source == null) return;
        busy = true;
        photo = null;
        mode = nextMode;
        PhotoSource selected = source;
        PaperProfile pack = profile;
        message = nextMode == PhotoSource.Mode.UNCHANGED ? "Reading original JPEG…" : "Preparing preview…";
        changed();
        worker.execute(() -> {
            try {
                PreparedPhoto result = selected.render(nextMode, pack);
                main.post(() -> { photo = result; finish(""); });
            } catch (IOException | RuntimeException e) { main.post(() -> finish(describe(e))); }
        });
    }
    List<String> packs() {
        List<String> names = new ArrayList<>();
        for (String key : prefs.getAll().keySet()) if (key.startsWith("pack:")) names.add(key.substring(5));
        Collections.sort(names, String.CASE_INSENSITIVE_ORDER);
        return names;
    }
    void importPack(Uri uri) {
        if (busy) return;
        busy = true;
        message = "Reading paper profile…";
        changed();
        worker.execute(() -> {
            try (InputStream in = stream(uri)) {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                byte[] buffer = new byte[4096];
                int n;
                while ((n = in.read(buffer)) != -1) {
                    if (bytes.size() + n > 65536) throw new IOException("Profile exceeds 64 KiB");
                    bytes.write(buffer, 0, n);
                }
                String json = new String(bytes.toByteArray(), StandardCharsets.UTF_8);
                PaperProfile imported = PaperProfile.parse(json);
                String key = "pack:" + imported.name;
                if (prefs.contains(key) && !json.equals(prefs.getString(key, "")))
                    throw new IOException("A pack with that name exists. Remove it before importing its replacement.");
                prefs.edit().putString(key, json).apply();
                main.post(() -> { busy = false; activate(imported); });
            } catch (IOException | RuntimeException e) { main.post(() -> finish(describe(e))); }
        });
    }
    void selectPack(String name) {
        if (busy) return;
        try { activate(name == null ? PaperProfile.NEUTRAL : PaperProfile.parse(prefs.getString("pack:" + name, ""))); }
        catch (IOException e) { finish(describe(e)); }
    }
    void removePack() {
        if (busy || profile == PaperProfile.NEUTRAL) return;
        prefs.edit().remove("pack:" + profile.name).apply();
        activate(PaperProfile.NEUTRAL);
    }
    private void activate(PaperProfile pack) {
        profile = pack;
        if (pack == PaperProfile.NEUTRAL) prefs.edit().remove("activePack").apply();
        else prefs.edit().putString("activePack", pack.name).apply();
        if (source != null && mode != PhotoSource.Mode.UNCHANGED) renderPhoto(mode);
        else finish("");
    }
    void runJob(boolean print) {
        if (busy || printer == null || (print && (photo == null || pending()))) return;
        busy = true;
        BluetoothDevice target = printer;
        PreparedPhoto selected = photo;
        message = "Connecting to " + printerName + "…";
        changed();
        worker.execute(() -> {
            String result;
            try (PrinterLink link = new PrinterLink(target)) {
                try {
                    Cv80 session = link.connect();
                    if (print) {
                        session.print(selected.jpeg, new Cv80.Observer() {
                            @Override public void message(String text) {
                                main.post(() -> { message = text; changed(); });
                            }
                            @Override public void beforePrintCommand() throws IOException {
                                if (!prefs.edit().putBoolean("awaitingSheet", true).commit())
                                    throw new IOException("Could not save the pending print record");
                            }
                        });
                        result = prefs.edit().remove("awaitingSheet").commit()
                                ? "One sheet printed." : "One sheet printed. Acknowledge its saved record.";
                    } else result = session.status().describe();
                } catch (Cv80.UnknownPrint e) { throw e; }
                catch (IOException e) {
                    if (print && pending()) prefs.edit().remove("awaitingSheet").commit();
                    if (link.timedOut()) throw new IOException("Bluetooth timed out. Check the printer and connection.", e);
                    throw e;
                }
            } catch (IOException | RuntimeException e) { result = describe(e); }
            String detail = result;
            main.post(() -> finish(detail));
        });
    }
    private void finish(String text) { message = text; busy = false; changed(); }
    private static String describe(Throwable e) {
        return e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage();
    }
}
