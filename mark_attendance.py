import face_recognition
import cv2
import pickle
import pandas as pd
import os
from datetime import datetime

ENCODINGS_FILE = "encodings.pkl"
ATTENDANCE_FILE = "attendance.csv"
TOLERANCE = 0.5   # lower = stricter matching (0.4–0.6 is good)

# Load encoded faces
with open(ENCODINGS_FILE, "rb") as f:
    data = pickle.load(f)

known_encodings = data["encodings"]
known_names = data["names"]

# Load or create today's attendance sheet
today = datetime.now().strftime("%Y-%m-%d")

if os.path.exists(ATTENDANCE_FILE):
    df = pd.read_csv(ATTENDANCE_FILE)
else:
    df = pd.DataFrame(columns=["Name", "Date", "Time", "Status"])

already_marked = set(df[df["Date"] == today]["Name"].tolist())

# Start webcam
cap = cv2.VideoCapture(0)
print("[INFO] Webcam started. Press 'Q' to quit.")

while True:
    ret, frame = cap.read()
    if not ret:
        break

    # Resize for faster processing
    small = cv2.resize(frame, (0, 0), fx=0.25, fy=0.25)
    rgb_small = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)

    face_locations = face_recognition.face_locations(rgb_small)
    face_encodings = face_recognition.face_encodings(rgb_small, face_locations)

    for encoding, location in zip(face_encodings, face_locations):
        matches = face_recognition.compare_faces(known_encodings, encoding, tolerance=TOLERANCE)
        distances = face_recognition.face_distance(known_encodings, encoding)

        name = "Unknown"
        color = (0, 0, 255)   # red for unknown

        if True in matches:
            best_idx = distances.argmin()
            if matches[best_idx]:
                name = known_names[best_idx]
                color = (0, 255, 0)  # green for known

                if name not in already_marked:
                    now = datetime.now()
                    new_row = {
                        "Name": name,
                        "Date": now.strftime("%Y-%m-%d"),
                        "Time": now.strftime("%H:%M:%S"),
                        "Status": "Present"
                    }
                    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
                    df.to_csv(ATTENDANCE_FILE, index=False)
                    already_marked.add(name)
                    print(f"  [MARKED] {name} — Present at {now.strftime('%H:%M:%S')}")

        # Scale location back to full size
        top, right, bottom, left = [v * 4 for v in location]

        # Draw box and name
        cv2.rectangle(frame, (left, top), (right, bottom), color, 2)
        cv2.rectangle(frame, (left, bottom - 30), (right, bottom), color, cv2.FILLED)
        cv2.putText(frame, name, (left + 6, bottom - 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

    cv2.imshow("Smart Attendance System — Press Q to quit", frame)

    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

cap.release()
cv2.destroyAllWindows()
print(f"\n[DONE] Attendance saved to {ATTENDANCE_FILE}")
print(df[df["Date"] == today].to_string(index=False))