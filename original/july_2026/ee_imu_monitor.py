import csv
import time
import datetime
import threading
import sys
import os
import subprocess
import socket
import matplotlib
try:
    matplotlib.use('TkAgg')
except Exception:
    pass  # Let matplotlib pick whatever GUI backend is available
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation

# Add catmaneasy bridge to path so we can import its modules directly
sys.path.append(r"C:\Users\rtyuiop\Documents\catmaneasy\bridge")
try:
    import catman_bridge
except ImportError as e:
    print(f"Error importing catman_bridge: {e}")
    sys.exit(1)

import utilities
from kortex_api.autogen.client_stubs.BaseCyclicClientRpc import BaseCyclicClient

def _free_port(port: int):
    """Kill any process holding a given TCP port (Windows only)."""
    try:
        out = subprocess.check_output(
            f'netstat -ano | findstr ":{port}"',
            shell=True, text=True, stderr=subprocess.DEVNULL
        )
        for line in out.splitlines():
            parts = line.split()
            if f':{port}' in parts[1] and parts[3] == 'LISTENING':
                pid = int(parts[4])
                subprocess.call(f'taskkill /PID {pid} /F', shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                print(f'  Freed port {port} (killed PID {pid})')
    except Exception:
        pass


class IMUMonitor:
    def __init__(self, args):
        self.args = args
        self.running = True
        
        # Data storage — Kinova EE linear accel (gravity removed via low-pass)
        self.times = []
        self.accel_x = []
        self.accel_y = []
        self.accel_z = []
        # Low-pass filter state for gravity estimation (alpha ~ 0.05 at 20 Hz)
        self._grav_alpha = 0.05
        self._gx = 0.0
        self._gy = 0.0
        self._gz = -9.81  # sensible initial guess
        # Data storage — Phone linear accel (gravity removed by Android OS)
        self.ph_x = []
        self.ph_y = []
        self.ph_z = []
        self.start_time = time.time()

        # Max points for the real-time graph window (10 s at 20 Hz = 200 pts)
        self.max_pts = 200
        
        # Output CSV setup
        timestamp_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.csv_filename = f"ee_imu_data_{timestamp_str}.csv"
        
        self.csv_file = open(self.csv_filename, mode='w', newline='')
        self.csv_writer = csv.writer(self.csv_file)
        self.csv_writer.writerow([
            "Timestamp", "Elapsed_s",
            "EE_Linear_X", "EE_Linear_Y", "EE_Linear_Z",
            "Phone_Linear_X", "Phone_Linear_Y", "Phone_Linear_Z"
        ])

    def poll_data(self):
        # Free any stale processes holding our ports
        print('Checking ports 8765/8766...')
        _free_port(8765)
        _free_port(8766)
        time.sleep(0.5)  # Give OS time to release the socket

        # Setup catman bridge natively
        store = catman_bridge.SampleStore(10000)
        phone_http = None
        phone_native = None
        adb_executable = None
        
        try:
            # Phone HTTP Server (for browser)
            phone_http = catman_bridge.PhoneHTTPServer(("127.0.0.1", 8765), store)
            http_thread = threading.Thread(target=phone_http.serve_forever, daemon=True)
            http_thread.start()
            
            # Phone Native TCP Server (for app)
            phone_native = catman_bridge.PhoneNativeTCPServer(("127.0.0.1", 8766), store)
            native_thread = threading.Thread(target=phone_native.serve_forever, daemon=True)
            native_thread.start()
        except OSError as e:
            print("\n[ERROR] Could not start the internal Android Bridge.")
            print(f"Details: {e}")
            print("Please make sure you have CLOSED any other Catman Bridge windows before running this script.")
            self.running = False
            return
        
        # ADB Reverse Proxies
        try:
            adb_path = "adb"
            local_adb = os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe")
            if os.path.exists(local_adb):
                adb_path = local_adb

            adb_executable = catman_bridge.configure_adb_reverse(adb_path, 8765)
            catman_bridge.configure_adb_reverse(adb_path, 8766)
            print("Android USB bridge started. Open the catman app on your phone and tap Start!")
        except Exception as e:
            print(f"Warning: Could not configure ADB reverse proxy: {e}")
            print("Is your phone connected and authorized with USB debugging?")

        try:
            with utilities.DeviceConnection.createTcpConnection(self.args) as router:
                base_cyclic = BaseCyclicClient(router)
                print(f"Connected to Kinova at {self.args.ip}.")
                print(f"Saving data to {self.csv_filename} ...")
                
                while self.running:
                    try:
                        # 1. Read Kinova EE IMU — strip gravity with low-pass filter
                        feedback = base_cyclic.RefreshFeedback()
                        raw_ax = feedback.interconnect.imu_acceleration_x
                        raw_ay = feedback.interconnect.imu_acceleration_y
                        raw_az = feedback.interconnect.imu_acceleration_z
                        # Exponential moving average tracks gravity (slow component)
                        a = self._grav_alpha
                        self._gx = a * raw_ax + (1 - a) * self._gx
                        self._gy = a * raw_ay + (1 - a) * self._gy
                        self._gz = a * raw_az + (1 - a) * self._gz
                        ee_ax = raw_ax - self._gx
                        ee_ay = raw_ay - self._gy
                        ee_az = raw_az - self._gz

                        # 2. Read Phone IMU — use linear_ax/ay/az (Android removes gravity)
                        ph_lax, ph_lay, ph_laz = 0.0, 0.0, 0.0
                        try:
                            sample = store.latest("phone")
                            ph_lax = sample.linear_ax if sample.linear_ax is not None else 0.0
                            ph_lay = sample.linear_ay if sample.linear_ay is not None else 0.0
                            ph_laz = sample.linear_az if sample.linear_az is not None else 0.0
                        except catman_bridge.ProtocolError:
                            pass  # No samples yet

                        now = time.time()
                        elapsed = now - self.start_time

                        self.times.append(elapsed)
                        self.accel_x.append(ee_ax)
                        self.accel_y.append(ee_ay)
                        self.accel_z.append(ee_az)
                        self.ph_x.append(ph_lax)
                        self.ph_y.append(ph_lay)
                        self.ph_z.append(ph_laz)

                        # Keep lists bounded
                        if len(self.times) > self.max_pts:
                            self.times.pop(0)
                            self.accel_x.pop(0)
                            self.accel_y.pop(0)
                            self.accel_z.pop(0)
                            self.ph_x.pop(0)
                            self.ph_y.pop(0)
                            self.ph_z.pop(0)

                        # Write to CSV
                        self.csv_writer.writerow([
                            now, elapsed,
                            ee_ax, ee_ay, ee_az,
                            ph_lax, ph_lay, ph_laz
                        ])
                        
                        time.sleep(0.05) # ~20Hz
                        
                    except Exception as e:
                        print(f"Error reading feedback: {e}")
                        time.sleep(1.0)
                        
        except Exception as e:
            print(f"Failed to connect: {e}")
        finally:
            if phone_http:
                phone_http.shutdown()
                phone_http.server_close()
            if phone_native:
                phone_native.shutdown()
                phone_native.server_close()
            if adb_executable:
                try:
                    catman_bridge.remove_adb_reverse(adb_executable, 8765)
                    catman_bridge.remove_adb_reverse(adb_executable, 8766)
                except Exception:
                    pass
            print("Data collection stopped.")
            self.running = False

    def run(self):
        # Start the polling thread
        self.thread = threading.Thread(target=self.poll_data, daemon=True)
        self.thread.start()

        # ── Two stacked subplots sharing the X axis ──────────────────────────
        self.fig, (self.ax_ee, self.ax_ph) = plt.subplots(
            2, 1, figsize=(12, 8), sharex=True
        )
        self.fig.suptitle(
            'Linear Acceleration — Kinova EE  vs  Android Phone',
            fontsize=13, fontweight='bold'
        )
        self.fig.canvas.manager.set_window_title('IMU Monitor')

        # ── Kinova EE subplot (solid lines) ──────────────────────────────────
        self.ln_ee_x, = self.ax_ee.plot([], [], color='#e74c3c', lw=1.5, label='EE  X (linear)')
        self.ln_ee_y, = self.ax_ee.plot([], [], color='#2ecc71', lw=1.5, label='EE  Y (linear)')
        self.ln_ee_z, = self.ax_ee.plot([], [], color='#3498db', lw=1.5, label='EE  Z (linear)')
        self.ax_ee.set_ylabel('Linear Accel (m/s²)')
        self.ax_ee.set_title('Kinova End-Effector — Linear Acceleration (gravity removed)', fontsize=10)
        self.ax_ee.legend(loc='upper right', fontsize=8, ncol=3)
        self.ax_ee.grid(True, alpha=0.4)

        # ── Phone subplot (dashed lines) ──────────────────────────────────────
        self.ln_ph_x, = self.ax_ph.plot([], [], color='#e74c3c', lw=1.5, ls='--', label='Phone X (linear)')
        self.ln_ph_y, = self.ax_ph.plot([], [], color='#2ecc71', lw=1.5, ls='--', label='Phone Y (linear)')
        self.ln_ph_z, = self.ax_ph.plot([], [], color='#3498db', lw=1.5, ls='--', label='Phone Z (linear)')
        self.ax_ph.set_xlabel('Elapsed time (s)')
        self.ax_ph.set_ylabel('Linear Accel (m/s²)')
        self.ax_ph.set_title('Android Phone — Linear Acceleration (TYPE_LINEAR_ACCELERATION, 0.0 until connected)', fontsize=10)
        self.ax_ph.legend(loc='upper right', fontsize=8, ncol=3)
        self.ax_ph.grid(True, alpha=0.4)

        self.fig.tight_layout()

        all_lines = (
            self.ln_ee_x, self.ln_ee_y, self.ln_ee_z,
            self.ln_ph_x, self.ln_ph_y, self.ln_ph_z,
        )

        def update_plot(frame):
            if not self.times:
                return all_lines

            t = self.times
            x_min = max(0, t[-1] - 10)
            x_max = max(10, t[-1])

            # EE lines
            self.ln_ee_x.set_data(t, self.accel_x)
            self.ln_ee_y.set_data(t, self.accel_y)
            self.ln_ee_z.set_data(t, self.accel_z)
            self.ax_ee.set_xlim(x_min, x_max)
            ee_vals = self.accel_x + self.accel_y + self.accel_z
            if ee_vals:
                pad = max(0.5, (max(ee_vals) - min(ee_vals)) * 0.1)
                self.ax_ee.set_ylim(min(ee_vals) - pad, max(ee_vals) + pad)

            # Phone lines
            self.ln_ph_x.set_data(t, self.ph_x)
            self.ln_ph_y.set_data(t, self.ph_y)
            self.ln_ph_z.set_data(t, self.ph_z)
            ph_vals = self.ph_x + self.ph_y + self.ph_z
            if ph_vals:
                pad = max(0.5, (max(ph_vals) - min(ph_vals)) * 0.1)
                self.ax_ph.set_ylim(min(ph_vals) - pad, max(ph_vals) + pad)

            return all_lines

        self.anim = FuncAnimation(
            self.fig, update_plot, interval=100, blit=False, cache_frame_data=False
        )

        try:
            plt.show()
        except KeyboardInterrupt:
            pass
        finally:
            self.running = False
            self.thread.join(timeout=2.0)
            self.csv_file.close()
            print("Shutdown complete.")


if __name__ == "__main__":
    args = utilities.parseConnectionArguments()
    monitor = IMUMonitor(args)
    monitor.run()
