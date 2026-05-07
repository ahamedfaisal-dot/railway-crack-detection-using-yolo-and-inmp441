from flask import Flask, Response, render_template, request, jsonify
import cv2
from ultralytics import YOLO
import threading
import time
import math
import csv
import io
from datetime import datetime
from collections import deque

app = Flask(__name__)

# 🔥 Load YOLO model
model = YOLO("best.pt")

# 🔥 ESP32 stream URL
STREAM_URL = "http://10.39.242.61:8080/video"

# Shared resources
output_frame = None
lock = threading.Lock()

# ═══════════════════════════════════════════════════
# 📡 SENSOR DATA STORAGE & ANOMALY DETECTION
# ═══════════════════════════════════════════════════

sensor_data = []
anomalies = []
yolo_detections = []       # YOLO visual crack detections
data_lock = threading.Lock()
session_start = datetime.now()

# Anomaly detection config
DISTANCE_HISTORY = deque(maxlen=10)
DISTANCE_SPIKE_THRESHOLD = 3.0
SOUND_ANOMALY_THRESHOLD = 75
SOUND_HISTORY = deque(maxlen=10)
SOUND_SPIKE_THRESHOLD = 20  # dB sudden change


def haversine(lat1, lon1, lat2, lon2):
    """Calculate distance between two GPS points in meters."""
    R = 6371000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlam/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))


def detect_anomaly(data_point):
    """Detect cracks via distance spikes/drops and abnormal sound levels."""
    anomaly_reasons = []
    distance = float(data_point.get('distance', 0))
    sound = float(data_point.get('sound_level', 0))

    # Distance anomaly
    if len(DISTANCE_HISTORY) >= 3:
        avg = sum(DISTANCE_HISTORY) / len(DISTANCE_HISTORY)
        delta = abs(distance - avg)
        if delta >= DISTANCE_SPIKE_THRESHOLD:
            direction = "spike" if distance > avg else "drop"
            anomaly_reasons.append(
                f"Distance {direction}: {distance:.1f} cm (avg: {avg:.1f} cm, Δ{delta:.1f} cm)"
            )
    DISTANCE_HISTORY.append(distance)

    # Sound level anomaly
    if sound >= SOUND_ANOMALY_THRESHOLD:
        anomaly_reasons.append(f"High sound: {sound:.1f} dB (threshold: {SOUND_ANOMALY_THRESHOLD} dB)")

    # Sound spike anomaly
    if len(SOUND_HISTORY) >= 3:
        avg_s = sum(SOUND_HISTORY) / len(SOUND_HISTORY)
        delta_s = abs(sound - avg_s)
        if delta_s >= SOUND_SPIKE_THRESHOLD:
            anomaly_reasons.append(f"Sound spike: {sound:.1f} dB (avg: {avg_s:.1f} dB, Δ{delta_s:.1f} dB)")
    SOUND_HISTORY.append(sound)

    return anomaly_reasons


# ═══════════════════════════════════════════════════
# 🎥 VIDEO CAPTURE + YOLO DETECTION TRACKING
# ═══════════════════════════════════════════════════

yolo_fps = 0
yolo_detection_count = 0

def capture_frames():
    global output_frame, yolo_fps, yolo_detection_count

    cap = cv2.VideoCapture(STREAM_URL, cv2.CAP_FFMPEG)
    prev_time = 0

    while True:
        success, frame = cap.read()

        if not success:
            print("⚠️ Stream lost... reconnecting")
            cap.release()
            time.sleep(2)
            cap = cv2.VideoCapture(STREAM_URL, cv2.CAP_FFMPEG)
            continue

        frame = cv2.resize(frame, (640, 640))
        results = model(frame, conf=0.15, imgsz=640, verbose=False)
        annotated = results[0].plot(conf=True, labels=True)

        # Track YOLO detections
        det_count = len(results[0].boxes) if results[0].boxes is not None else 0
        yolo_detection_count = det_count

        if det_count > 0:
            with data_lock:
                yolo_detections.append({
                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "count": det_count,
                })

        # FPS
        current_time = time.time()
        fps = 1 / (current_time - prev_time) if prev_time != 0 else 0
        prev_time = current_time
        yolo_fps = int(fps)

        cv2.putText(annotated, f"FPS: {int(fps)}",
                    (10, 30), cv2.FONT_HERSHEY_SIMPLEX,
                    1, (0, 255, 0), 2)

        with lock:
            output_frame = annotated.copy()


def generate():
    global output_frame

    while True:
        with lock:
            if output_frame is None:
                continue
            frame = output_frame.copy()

        ret, buffer = cv2.imencode(".jpg", frame)
        if not ret:
            continue

        frame_bytes = buffer.tobytes()
        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' +
               frame_bytes +
               b'\r\n')


# ═══════════════════════════════════════════════════
# 🌐 ROUTES
# ═══════════════════════════════════════════════════

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/video_feed')
def video_feed():
    return Response(generate(),
                    mimetype='multipart/x-mixed-replace; boundary=frame')


@app.route('/data', methods=['POST'])
def receive_data():
    data = request.json
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    reading = {
        "timestamp": timestamp,
        "distance": float(data.get('distance', 0)),
        "latitude": float(data.get('latitude', 0)),
        "longitude": float(data.get('longitude', 0)),
        "sound_level": float(data.get('sound_level', 0)),
        "servo_angle": float(data.get('servo_angle', 0)),
    }

    reasons = detect_anomaly(reading)

    with data_lock:
        sensor_data.append(reading)

        if reasons:
            anomaly = {
                "id": len(anomalies) + 1,
                "timestamp": timestamp,
                "latitude": reading["latitude"],
                "longitude": reading["longitude"],
                "distance": reading["distance"],
                "sound_level": reading["sound_level"],
                "reasons": reasons,
                "severity": "critical" if len(reasons) > 1 else "warning",
            }
            anomalies.append(anomaly)

    return jsonify({"status": "success", "anomalies_detected": len(reasons)})


@app.route('/api/sensor_data')
def get_sensor_data():
    n = request.args.get('n', 50, type=int)
    with data_lock:
        return jsonify(sensor_data[-n:])


@app.route('/api/anomalies')
def get_anomalies():
    with data_lock:
        return jsonify(anomalies)


@app.route('/api/latest')
def get_latest():
    with data_lock:
        latest = sensor_data[-1] if sensor_data else None

        # Calculate total distance traveled
        total_dist = 0
        for i in range(1, len(sensor_data)):
            p1, p2 = sensor_data[i-1], sensor_data[i]
            if p1['latitude'] != 0 and p2['latitude'] != 0:
                total_dist += haversine(p1['latitude'], p1['longitude'],
                                        p2['latitude'], p2['longitude'])

        # Track health score (100 = perfect, degrades with anomalies)
        total = len(sensor_data)
        health = max(0, 100 - (len(anomalies) / max(total, 1)) * 500)

        # Session uptime
        uptime = (datetime.now() - session_start).total_seconds()

        return jsonify({
            "latest": latest,
            "total_readings": total,
            "total_anomalies": len(anomalies),
            "track_distance_m": round(total_dist, 2),
            "health_score": round(health, 1),
            "uptime_seconds": int(uptime),
            "yolo_fps": yolo_fps,
            "yolo_detections": yolo_detection_count,
        })


@app.route('/api/export_csv')
def export_csv():
    """Export all anomalies as downloadable CSV."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['ID', 'Timestamp', 'Latitude', 'Longitude', 'Distance_cm',
                     'Sound_dB', 'Severity', 'Reasons'])
    with data_lock:
        for a in anomalies:
            writer.writerow([a['id'], a['timestamp'], a['latitude'], a['longitude'],
                             a['distance'], a['sound_level'], a['severity'],
                             ' | '.join(a['reasons'])])

    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=crack_report.csv'}
    )


@app.route('/api/clear', methods=['POST'])
def clear_data():
    """Clear all data and reset session."""
    global session_start
    with data_lock:
        sensor_data.clear()
        anomalies.clear()
        yolo_detections.clear()
        DISTANCE_HISTORY.clear()
        SOUND_HISTORY.clear()
        session_start = datetime.now()
    return jsonify({"status": "cleared"})


# 🔥 Start capture thread
thread = threading.Thread(target=capture_frames)
thread.daemon = True
thread.start()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True, threaded=True, use_reloader=False)