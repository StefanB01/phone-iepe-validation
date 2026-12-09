package ro.catmaneasy.sensor;

import android.app.Activity;
import android.graphics.Typeface;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.BufferedWriter;
import java.io.File;
import java.io.IOException;
import java.io.OutputStreamWriter;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

import org.json.JSONArray;
import org.json.JSONObject;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;

public final class MainActivity extends Activity implements SensorEventListener {
    private static final int LAPTOP_PORT = 8766;
    private static final int RAW_PERIOD_US = 3_333;  // Request 300 Hz (validation protocol).

    private final AtomicBoolean running = new AtomicBoolean(false);
    private final AtomicLong sequence = new AtomicLong(0);
    private final AtomicBoolean wantsToStream = new AtomicBoolean(false);
    private Thread connectThread;
    private SensorManager sensorManager;
    private Sensor accelerometer;
    private Sensor linearAccelerometer;
    private HandlerThread sensorThread;
    private Handler sensorHandler;
    private Socket socket;
    private BufferedWriter writer;
    private TextView statusView;
    private TextView valueView;
    private TextView sensorView;
    private Button startButton;
    private long lastUiNs;
    private long previousSensorNs;
    private float linearX;
    private float linearY;
    private float linearZ;
    private boolean hasLinearSample;
    private long linearTimestampNs;

    // Band correction (validation protocol v1.3): one linear-phase FIR filter per axis, taps read from
    // corectie_telefon.json in the app folder (adb push). The corrected sample belongs to the centre of the
    // window, so it carries the timestamp of the sample (N-1)/2 places back. Raw values are always sent too.
    private static final String CORRECTION_FILE = "corectie_telefon.json";
    private double[][] corrTaps;
    private String corrVersion = "OFF";
    private float[] ringX, ringY, ringZ;
    private long[] ringT;
    private int ringHead;
    private long ringCount;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        sensorManager = (SensorManager) getSystemService(SENSOR_SERVICE);
        accelerometer = sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
        linearAccelerometer = sensorManager.getDefaultSensor(Sensor.TYPE_LINEAR_ACCELERATION);
        buildUi();
        if (accelerometer == null || linearAccelerometer == null) {
            statusView.setText("Error: raw or linear acceleration sensor unavailable.");
            startButton.setEnabled(false);
        } else {
            sensorView.setText(String.format(
                    Locale.US,
                    "Raw: %s — TYPE_ACCELEROMETER (1)\n" +
                    "Linear: %s — TYPE_LINEAR_ACCELERATION (10)\n" +
                    "Reported raw resolution: %.6f m/s²\nReported raw maximum: %.1f Hz",
                    accelerometer.getName(),
                    linearAccelerometer.getName(),
                    accelerometer.getResolution(),
                    accelerometer.getMinDelay() > 0 ? 1_000_000.0 / accelerometer.getMinDelay() : 0.0));
            // Instantly try connecting on startup
            startStreaming();
        }
    }

    private void buildUi() {
        int pad = Math.round(20 * getResources().getDisplayMetrics().density);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText("Android Accelerometer → catmanEasy");
        title.setTextSize(24);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        root.addView(title, matchWrap());

        sensorView = new TextView(this);
        sensorView.setTextSize(15);
        sensorView.setPadding(0, pad, 0, pad);
        root.addView(sensorView, matchWrap());

        statusView = new TextView(this);
        statusView.setText("Ready. Start the receiver on the laptop first.");
        statusView.setTextSize(17);
        root.addView(statusView, matchWrap());

        valueView = new TextView(this);
        valueView.setText("X: —\nY: —\nZ: —");
        valueView.setTextSize(22);
        valueView.setTypeface(Typeface.MONOSPACE);
        valueView.setPadding(0, pad, 0, pad);
        root.addView(valueView, matchWrap());

        startButton = new Button(this);
        startButton.setText("Start capture");
        startButton.setOnClickListener(v -> {
            if (wantsToStream.get()) stopStreaming(); else startStreaming();
        });
        root.addView(startButton, matchWrap());
        setContentView(root);
    }

    private LinearLayout.LayoutParams matchWrap() {
        return new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
    }

    private void startStreaming() {
        if (wantsToStream.getAndSet(true)) return;
        startButton.setEnabled(true);
        startButton.setText("Stop capture");
        connectThread = new Thread(() -> {
            while (wantsToStream.get()) {
                runOnUiThread(() -> statusView.setText("Connecting to the laptop over USB…"));
                sequence.set(0);
                previousSensorNs = 0;
                lastUiNs = 0;
                hasLinearSample = false;
                try {
                    Socket newSocket = new Socket();
                    newSocket.connect(new InetSocketAddress("127.0.0.1", LAPTOP_PORT), 3000);
                    newSocket.setTcpNoDelay(true);
                    BufferedWriter newWriter = new BufferedWriter(new OutputStreamWriter(
                            newSocket.getOutputStream(), StandardCharsets.US_ASCII));
                    
                    socket = newSocket;
                    writer = newWriter;
                    
                    sensorThread = new HandlerThread("catman-accelerometer");
                    sensorThread.start();
                    sensorHandler = new Handler(sensorThread.getLooper());
                    
                    loadCorrection();
                    running.set(true);
                    boolean registered = sensorManager.registerListener(
                            this, accelerometer, RAW_PERIOD_US, 0, sensorHandler);
                    boolean linearRegistered = sensorManager.registerListener(
                            this, linearAccelerometer, SensorManager.SENSOR_DELAY_FASTEST, 0, sensorHandler);
                    if (!registered || !linearRegistered) {
                        throw new IOException("Android a refuzat înregistrarea senzorilor");
                    }
                    runOnUiThread(() -> {
                        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                        statusView.setText("USB streaming: raw requested at 300 Hz; linear at fastest available rate.");
                    });
                    
                    while (running.get() && wantsToStream.get()) {
                        try {
                            Thread.sleep(250);
                        } catch (InterruptedException e) {
                            break;
                        }
                    }
                } catch (Exception error) {
                    stopStreamingInternal();
                    if (!wantsToStream.get()) break;
                    runOnUiThread(() -> statusView.setText("Connection failed: " + error.getMessage() + ". Retrying in 1 s…"));
                    try {
                        Thread.sleep(1000);
                    } catch (InterruptedException e) {
                        break;
                    }
                }
            }
        }, "catman-connect-loop");
        connectThread.start();
    }

    @Override
    public void onSensorChanged(SensorEvent event) {
        if (!running.get()) return;
        if (event.sensor.getType() == Sensor.TYPE_LINEAR_ACCELERATION) {
            linearX = event.values[0];
            linearY = event.values[1];
            linearZ = event.values[2];
            linearTimestampNs = event.timestamp;
            hasLinearSample = true;
            return;
        }
        if (event.sensor.getType() != Sensor.TYPE_ACCELEROMETER || !hasLinearSample) return;
        long seq = sequence.getAndIncrement();
        float x = event.values[0];
        float y = event.values[1];
        float z = event.values[2];
        String corrected = correct(x, y, z, event.timestamp);
        try {
            writer.write(String.format(Locale.US,
                    "{\"timestamp_ns\":%d,\"seq\":%d," +
                    "\"ax\":%.9f,\"ay\":%.9f,\"az\":%.9f," +
                    "\"lax\":%.9f,\"lay\":%.9f,\"laz\":%.9f,\"linear_timestamp_ns\":%d%s}\n",
                    event.timestamp, seq, x, y, z, linearX, linearY, linearZ, linearTimestampNs, corrected));
            writer.flush();
        } catch (IOException error) {
            runOnUiThread(() -> {
                getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                statusView.setText("Connection lost: " + error.getMessage() + ". Retrying in 1 s…");
            });
            stopStreamingInternal();
            return;
        }

        long now = SystemClock.elapsedRealtimeNanos();
        if (now - lastUiNs >= 100_000_000L) {
            double hz = previousSensorNs == 0 || event.timestamp == previousSensorNs
                    ? 0.0 : 1_000_000_000.0 / (event.timestamp - previousSensorNs);
            previousSensorNs = event.timestamp;
            lastUiNs = now;
            runOnUiThread(() -> valueView.setText(String.format(Locale.US,
                    "RAW (including gravity)\nX: % .6f  Y: % .6f  Z: % .6f\n" +
                    "LINEAR (excluding gravity)\nX: % .6f  Y: % .6f  Z: % .6f\n" +
                    "Sequence: %d   Instantaneous raw rate: %.1f Hz\nCorrection: %s",
                    x, y, z, linearX, linearY, linearZ, seq, hz, corrVersion)));
        } else {
            previousSensorNs = event.timestamp;
        }
    }

    @Override
    public void onAccuracyChanged(Sensor sensor, int accuracy) {
    }

    /** Reads the FIR taps; without the file (or with a bad file) the app sends raw data only, as before. */
    private void loadCorrection() {
        corrTaps = null;
        corrVersion = "OFF";
        try {
            File dir = getExternalFilesDir(null);
            File file = dir == null ? null : new File(dir, CORRECTION_FILE);
            if (file == null || !file.exists()) return;
            JSONObject doc = new JSONObject(new String(Files.readAllBytes(file.toPath()), StandardCharsets.UTF_8));
            JSONArray taps = doc.getJSONArray("taps");
            int n = taps.getJSONArray(0).length();
            if (taps.length() != 3 || n % 2 == 0) throw new IOException("taps must be 3 x odd length");
            double[][] t = new double[3][n];
            for (int k = 0; k < 3; k++) {
                JSONArray row = taps.getJSONArray(k);
                if (row.length() != n) throw new IOException("taps rows differ");
                for (int i = 0; i < n; i++) t[k][i] = row.getDouble(i);
            }
            ringX = new float[n]; ringY = new float[n]; ringZ = new float[n]; ringT = new long[n];
            ringHead = 0;
            ringCount = 0;
            corrTaps = t;
            corrVersion = doc.optString("version", "?") + " (" + n + " taps)";
        } catch (Exception error) {
            corrTaps = null;
            corrVersion = "OFF (" + error.getMessage() + ")";
        }
    }

    /** Pushes one raw sample; returns the corrected fields for the JSON line, or "" until the window is full. */
    private String correct(float x, float y, float z, long timestampNs) {
        double[][] t = corrTaps;
        if (t == null) return "";
        int n = t[0].length;
        ringX[ringHead] = x; ringY[ringHead] = y; ringZ[ringHead] = z; ringT[ringHead] = timestampNs;
        ringHead = (ringHead + 1) % n;
        ringCount++;
        if (ringCount < n) return "";
        double cx = 0, cy = 0, cz = 0;
        // oldest sample is at ringHead; taps are symmetric (linear phase), so the order is the same either way
        for (int i = 0; i < n; i++) {
            int j = (ringHead + i) % n;
            cx += t[0][i] * ringX[j];
            cy += t[1][i] * ringY[j];
            cz += t[2][i] * ringZ[j];
        }
        long centreNs = ringT[(ringHead + (n - 1) / 2) % n];
        return String.format(Locale.US, ",\"cax\":%.9f,\"cay\":%.9f,\"caz\":%.9f,\"c_timestamp_ns\":%d",
                cx, cy, cz, centreNs);
    }

    private void stopStreaming() {
        wantsToStream.set(false);
        if (connectThread != null) {
            connectThread.interrupt();
            connectThread = null;
        }
        stopStreamingInternal();
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        runOnUiThread(() -> {
            statusView.setText("USB streaming stopped.");
            startButton.setText("Start capture");
            startButton.setEnabled(true);
        });
    }

    private void stopStreamingInternal() {
        running.set(false);
        sensorManager.unregisterListener(this);
        if (sensorThread != null) sensorThread.quitSafely();
        sensorThread = null;
        sensorHandler = null;
        try {
            if (writer != null) writer.close();
        } catch (IOException ignored) {
        }
        try {
            if (socket != null) socket.close();
        } catch (IOException ignored) {
        }
        writer = null;
        socket = null;
    }

    @Override
    protected void onDestroy() {
        stopStreamingInternal();
        super.onDestroy();
    }
}
