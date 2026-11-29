package dev.cv80.pocket;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.content.Intent;
import android.content.ActivityNotFoundException;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

public final class PrintActivity extends Activity {
    private static final int PICK = 1, BLUETOOTH = 2, PROFILE = 3;
    private Pocket state;
    private TextView description, message;
    private ImageView preview;
    private Button picker, device, status, print, acknowledge, mode, pack;
    private PreparedPhoto displayed;
    private final Runnable render = this::render;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        state = (Pocket)getApplication();
        ScrollView scroll = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding(dp(20), dp(16), dp(20), dp(28));
        scroll.addView(body);
        if (Build.VERSION.SDK_INT >= 30) {
            getWindow().setDecorFitsSystemWindows(false);
            scroll.setOnApplyWindowInsetsListener((v, insets) -> {
                android.graphics.Insets bars = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                scroll.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return insets;
            });
        }
        setContentView(scroll);
        TextView heading = label(body, "CV80 Pocket", 30);
        heading.setTypeface(android.graphics.Typeface.create("sans-serif-medium", android.graphics.Typeface.NORMAL));
        device = button(body, "Choose paired printer", this::choose);
        status = button(body, "Read printer status", () -> state.runJob(false));
        label(body, "Photo", 21).setPadding(0, dp(20), 0, dp(4));
        picker = button(body, "Choose photo", this::pick);
        mode = button(body, "", this::chooseMode);
        pack = button(body, "", this::choosePack);
        description = label(body, "", 15);
        preview = new ImageView(this);
        preview.setScaleType(ImageView.ScaleType.FIT_CENTER);
        preview.setContentDescription("Selected JPEG preview");
        body.addView(preview, -1, dp(245));
        print = button(body, "Print one copy", this::confirm);
        message = label(body, "", 16);
        message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        acknowledge = button(body, "I checked the previous print", () -> state.acknowledge());
        if (saved == null) receive(getIntent());
        render();
    }
    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
    private TextView label(LinearLayout body, String text, int size) {
        TextView item = new TextView(this);
        item.setText(text);
        item.setTextSize(size);
        item.setTextColor(Color.rgb(32, 43, 45));
        item.setPadding(0, dp(3), 0, dp(7));
        body.addView(item);
        return item;
    }
    private Button button(LinearLayout body, String text, Runnable action) {
        Button btn = new Button(this);
        btn.setText(text);
        btn.setAllCaps(false);
        btn.setOnClickListener(v -> action.run());
        body.addView(btn, -1, -2);
        return btn;
    }
    @Override protected void onStart() { super.onStart(); state.listener = render; render(); }
    @Override protected void onStop() {
        if (state.listener == render) state.listener = null;
        super.onStop();
    }
    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        receive(intent);
    }
    @SuppressWarnings("deprecation")
    private void receive(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) return;
        if (state.busy) {
            android.widget.Toast.makeText(this, "Wait for the current operation, then share again.", android.widget.Toast.LENGTH_LONG).show();
            return;
        }
        Uri uri;
        if (Build.VERSION.SDK_INT >= 33) uri = intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri.class);
        else {
            android.os.Parcelable value = intent.getParcelableExtra(Intent.EXTRA_STREAM);
            uri = value instanceof Uri ? (Uri)value : null;
        }
        if (uri == null && intent.getClipData() != null && intent.getClipData().getItemCount() > 0)
            uri = intent.getClipData().getItemAt(0).getUri();
        state.open(uri);
    }
    private void pick() { pickFile(PICK, "image/*"); }
    private void pickFile(int request, String mime) {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType(mime).putExtra(Intent.EXTRA_LOCAL_ONLY, true);
        try { startActivityForResult(intent, request); }
        catch (ActivityNotFoundException noDocumentsUi) {
            try { startActivityForResult(intent.setAction(Intent.ACTION_GET_CONTENT), request); }
            catch (ActivityNotFoundException noPicker) {
                state.message = request == PICK ? "No file picker is installed. Share a photo from Gallery instead."
                        : "Enable the system file picker to import a paper profile.";
                state.changed();
            }
        }
    }
    private void bluetoothSettings() {
        try { startActivity(new Intent(Settings.ACTION_BLUETOOTH_SETTINGS)); }
        catch (ActivityNotFoundException e) {
            state.message = "Pair the CV80 through the phone’s system Bluetooth settings.";
            state.changed();
        }
    }
    @Override protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        if (result != RESULT_OK || data == null) return;
        if (code == PICK) state.open(data.getData());
        if (code == PROFILE) state.importPack(data.getData());
    }
    private void choose() {
        if (Build.VERSION.SDK_INT >= 31 && checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.BLUETOOTH_CONNECT}, BLUETOOTH);
            return;
        }
        chooseBonded();
    }
    @Override public void onRequestPermissionsResult(int code, String[] names, int[] grant) {
        super.onRequestPermissionsResult(code, names, grant);
        if (code != BLUETOOTH) return;
        if (grant.length > 0 && grant[0] == PackageManager.PERMISSION_GRANTED) chooseBonded();
        else {
            state.printer = null;
            state.message = "Allow Nearby devices in the app’s permissions to use a paired printer.";
            state.changed();
        }
    }
    private static String name(BluetoothDevice device) {
        try {
            String name = device.getName();
            return name == null ? "Unnamed device" : name;
        } catch (SecurityException e) { return "Unavailable device"; }
    }
    private void chooseBonded() {
        BluetoothManager manager = getSystemService(BluetoothManager.class);
        BluetoothAdapter adapter = manager == null ? null : manager.getAdapter();
        if (adapter == null) { state.message = "This phone has no Bluetooth adapter."; state.changed(); return; }
        List<BluetoothDevice> paired = new ArrayList<>();
        try {
            if (adapter.isEnabled()) paired.addAll(adapter.getBondedDevices());
            paired.sort(Comparator.comparing(PrintActivity::name, String.CASE_INSENSITIVE_ORDER)
                    .thenComparing(BluetoothDevice::getAddress));
            String[] labels = new String[paired.size()];
            for (int i = 0; i < labels.length; i++) {
                BluetoothDevice d = paired.get(i);
                labels[i] = name(d) + "\n" + d.getAddress();
            }
            AlertDialog.Builder dialog = new AlertDialog.Builder(this).setTitle("Choose your paired CV80")
                    .setNeutralButton("Bluetooth settings", (d, w) -> bluetoothSettings())
                    .setNegativeButton("Cancel", null);
            if (paired.isEmpty())
                dialog.setMessage("Turn Bluetooth on and pair the printer in system settings. Then choose it here.");
            else dialog.setItems(labels, (d, which) -> {
                state.printer = paired.get(which);
                state.printerName = labels[which].split("\n", 2)[0];
                state.message = "";
                state.changed();
            });
            dialog.show();
        } catch (SecurityException e) {
            state.message = "Check Bluetooth permission in the app’s settings.";
            state.changed();
        }
    }
    private void chooseMode() {
        List<PhotoSource.Mode> modes = new ArrayList<>();
        if (state.source.canSendUnchanged) modes.add(PhotoSource.Mode.UNCHANGED);
        modes.add(PhotoSource.Mode.COLOR);
        modes.add(PhotoSource.Mode.BW);
        String[] labels = new String[modes.size()];
        for (int i = 0; i < labels.length; i++) labels[i] = modes.get(i).label;
        new AlertDialog.Builder(this).setTitle("Photo processing").setItems(labels, (d, i) -> {
            if (!state.busy) state.renderPhoto(modes.get(i));
        }).show();
    }
    private void choosePack() {
        List<String> names = state.packs();
        String[] labels = new String[names.size() + 1];
        labels[0] = "None";
        for (int i = 0; i < names.size(); i++) labels[i + 1] = names.get(i);
        AlertDialog.Builder dialog = new AlertDialog.Builder(this).setTitle("Paper pack")
                .setItems(labels, (d, i) -> state.selectPack(i == 0 ? null : names.get(i - 1)))
                .setPositiveButton("Import JSON", (d, w) -> pickFile(PROFILE, "*/*"));
        if (state.profile != PaperProfile.NEUTRAL) dialog.setNeutralButton("Remove active…", (d, w) ->
                new AlertDialog.Builder(this).setTitle("Remove " + state.profile.name + "?")
                        .setNegativeButton("Cancel", null)
                        .setPositiveButton("Remove", (dialog2, yes) -> state.removePack()).show());
        dialog.show();
    }
    private void confirm() {
        PreparedPhoto shown = state.photo;
        BluetoothDevice selected = state.printer;
        new AlertDialog.Builder(this).setTitle("Print one copy?")
                .setMessage("Send the displayed JPEG to " + state.printerName + "?")
                .setNegativeButton("Cancel", null).setPositiveButton("Print", (d, w) -> {
                    if (shown == state.photo && selected == state.printer) state.runJob(true);
                }).show();
    }
    private void render() {
        boolean idle = !state.busy;
        if (idle) getWindow().clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        device.setText(state.printer == null ? "Choose paired printer" : "Printer · " + state.printerName);
        device.setEnabled(idle);
        status.setEnabled(idle && state.printer != null);
        picker.setEnabled(idle);
        mode.setVisibility(state.source == null ? View.GONE : View.VISIBLE);
        mode.setEnabled(idle);
        mode.setText(state.mode == null ? "Photo processing" : state.mode.label);
        pack.setEnabled(idle);
        pack.setText(getString(R.string.paper_pack, state.profile.name));
        print.setEnabled(idle && state.printer != null && state.photo != null && !state.pending());
        acknowledge.setVisibility(idle && state.pending() ? View.VISIBLE : View.GONE);
        String detail = "";
        if (state.photo != null)
            detail = state.photo.description + (state.mode == PhotoSource.Mode.UNCHANGED ? "\nOriginal JPEG bytes · pack bypassed" : "\nFull-bleed center crop");
        description.setText(detail);
        preview.setVisibility(state.photo != null ? View.VISIBLE : View.GONE);
        if (displayed != state.photo) {
            displayed = state.photo;
            preview.setImageBitmap(displayed == null ? null : displayed.preview);
        }
        message.setText(state.message);
    }
}
