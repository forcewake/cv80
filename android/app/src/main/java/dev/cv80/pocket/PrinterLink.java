package dev.cv80.pocket;

import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothSocket;

import java.io.Closeable;
import java.io.DataInputStream;
import java.io.IOException;
import java.util.UUID;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/** BluetoothSocket.close() interrupts blocking connect, read and write calls on Android. */
final class PrinterLink implements Closeable {
    private static final UUID SPP = UUID.fromString("00001101-0000-1000-8000-00805f9b34fb");
    private final BluetoothSocket socket;
    private final ScheduledThreadPoolExecutor timer = new ScheduledThreadPoolExecutor(1);
    private ScheduledFuture<?> timeout;
    private int generation;
    private volatile boolean expired;

    PrinterLink(BluetoothDevice device) throws IOException {
        try {
            if (device.getBondState() != BluetoothDevice.BOND_BONDED)
                throw new IOException("Pair this printer in Bluetooth settings first");
            socket = device.createRfcommSocketToServiceRecord(SPP);
        } catch (SecurityException e) {
            throw new IOException("Allow Nearby devices in app permissions", e);
        }
        timer.setRemoveOnCancelPolicy(true);
    }
    Cv80 connect() throws IOException {
        arm(20_000);
        socket.connect();
        return new Cv80(new DataInputStream(socket.getInputStream()), socket.getOutputStream(), this::arm);
    }
    private synchronized void arm(int millis) {
        int current = ++generation;
        if (timeout != null) timeout.cancel(false);
        timeout = timer.schedule(() -> {
            synchronized (this) {
                if (generation != current) return;
                expired = true;
            }
            closeSocket();
        }, millis, TimeUnit.MILLISECONDS);
    }
    boolean timedOut() { return expired; }
    private void closeSocket() {
        try { socket.close(); } catch (IOException ignored) { }
    }
    @Override public synchronized void close() {
        generation++;
        if (timeout != null) timeout.cancel(false);
        timer.shutdownNow();
        closeSocket();
    }
}
