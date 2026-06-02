import face_recognition
import os
import pickle

KNOWN_FACES_DIR = "known_faces"
ENCODINGS_FILE = "encodings.pkl"

known_encodings = []
known_names = []

print("[INFO] Processing student photos...")

for filename in os.listdir(KNOWN_FACES_DIR):
    if filename.lower().endswith((".jpg", ".jpeg", ".png")):
        name = os.path.splitext(filename)[0].replace("_", " ")
        filepath = os.path.join(KNOWN_FACES_DIR, filename)

        image = face_recognition.load_image_file(filepath)
        encodings = face_recognition.face_encodings(image)

        if len(encodings) == 0:
            print(f"  [WARN] No face found in {filename} — skipping")
            continue

        known_encodings.append(encodings[0])
        known_names.append(name)
        print(f"  [OK] Encoded: {name}")

with open(ENCODINGS_FILE, "wb") as f:
    pickle.dump({"encodings": known_encodings, "names": known_names}, f)

print(f"\n[DONE] {len(known_names)} students encoded → saved to {ENCODINGS_FILE}")