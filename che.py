import cv2
from ultralytics import YOLO

# Load YOLO model
model = YOLO("best.pt")

# ESP32 / IP Camera stream URL
url = "http://10.39.242.61:8080/video"

cap = cv2.VideoCapture(url)

if not cap.isOpened():
    print("Error: Unable to open video stream")
    exit()

while True:
    ret, frame = cap.read()
    if not ret:
        print("Failed to grab frame")
        break

    # Run YOLO detection
    results = model(frame, conf=0.3, imgsz=640)

    # Draw results
    annotated_frame = results[0].plot()

    # Show output
    cv2.imshow("ESP32 YOLO Detection", annotated_frame)

    # Exit on 'q'
    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

cap.release()
cv2.destroyAllWindows()