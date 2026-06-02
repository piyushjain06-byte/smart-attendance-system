from flask import Flask, render_template, request, jsonify
import face_recognition
import cv2
import pickle
import pandas as pd
import os
import base64
import numpy as np
from datetime import datetime

app = Flask(__name__)

KNOWN_FACES_DIR = "known_faces"
ENCODINGS_FILE  = "encodings.pkl"
ATTENDANCE_FILE = "attendance.csv"

os.makedirs(KNOWN_FACES_DIR, exist_ok=True)

# ── helpers ──────────────────────────────────────────────────────────────────

def load_encodings():
    if os.path.exists(ENCODINGS_FILE):
        with open(ENCODINGS_FILE, "rb") as f:
            return pickle.load(f)
    return {"encodings": [], "names": []}

def save_encodings(data):
    with open(ENCODINGS_FILE, "wb") as f:
        pickle.dump(data, f)

def load_attendance():
    if os.path.exists(ATTENDANCE_FILE):
        return pd.read_csv(ATTENDANCE_FILE)
    return pd.DataFrame(columns=["Name", "Date", "Time", "Status", "Method"])

def save_attendance(df):
    df.to_csv(ATTENDANCE_FILE, index=False)

def today():
    return datetime.now().strftime("%Y-%m-%d")

# ── pages ─────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")

# ── students ──────────────────────────────────────────────────────────────────

@app.route("/students")
def get_students():
    enc_data = load_encodings()
    return jsonify(enc_data["names"])

@app.route("/add_student", methods=["POST"])
def add_student():
    try:
        data        = request.get_json()
        raw_name    = data["name"].strip()
        image_data  = data["image"]
        file_name   = raw_name.replace(" ", "_")

        img_bytes   = base64.b64decode(image_data.split(",")[1])
        nparr       = np.frombuffer(img_bytes, np.uint8)
        img         = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

        filepath    = os.path.join(KNOWN_FACES_DIR, f"{file_name}.jpg")
        cv2.imwrite(filepath, img)

        rgb         = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        encodings   = face_recognition.face_encodings(rgb)

        if not encodings:
            return jsonify({"success": False,
                            "message": "No face detected. Please use a clearer photo."})

        enc_data     = load_encodings()
        display_name = raw_name

        if display_name in enc_data["names"]:
            idx = enc_data["names"].index(display_name)
            enc_data["encodings"][idx] = encodings[0]
        else:
            enc_data["encodings"].append(encodings[0])
            enc_data["names"].append(display_name)

        save_encodings(enc_data)
        return jsonify({"success": True,
                        "message": f"{display_name} enrolled successfully!"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

@app.route("/delete_student", methods=["POST"])
def delete_student():
    try:
        name     = request.get_json()["name"]
        enc_data = load_encodings()
        if name in enc_data["names"]:
            idx = enc_data["names"].index(name)
            enc_data["names"].pop(idx)
            enc_data["encodings"].pop(idx)
            save_encodings(enc_data)
            for ext in [".jpg", ".jpeg", ".png"]:
                fp = os.path.join(KNOWN_FACES_DIR, name.replace(" ", "_") + ext)
                if os.path.exists(fp):
                    os.remove(fp)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

# ── face scan ─────────────────────────────────────────────────────────────────

@app.route("/scan_frame", methods=["POST"])
def scan_frame():
    try:
        image_data  = request.get_json()["image"]
        img_bytes   = base64.b64decode(image_data.split(",")[1])
        nparr       = np.frombuffer(img_bytes, np.uint8)
        img         = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        rgb         = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)

        enc_data    = load_encodings()
        if not enc_data["encodings"]:
            return jsonify({"faces": [], "newly_marked": [],
                            "message": "No students enrolled yet."})

        face_locs   = face_recognition.face_locations(rgb)
        face_encs   = face_recognition.face_encodings(rgb, face_locs)

        t           = today()
        df          = load_attendance()
        today_rows  = df[df["Date"] == t]
        already     = dict(zip(today_rows["Name"], today_rows["Status"]))

        results      = []
        newly_marked = []

        for enc, loc in zip(face_encs, face_locs):
            matches   = face_recognition.compare_faces(enc_data["encodings"], enc, tolerance=0.5)
            distances = face_recognition.face_distance(enc_data["encodings"], enc)
            name      = "Unknown"
            status    = "unknown"

            if True in matches:
                best = int(np.argmin(distances))
                if matches[best]:
                    name = enc_data["names"][best]
                    if name not in already:
                        now = datetime.now()
                        new_row = {
                            "Name":   name,
                            "Date":   now.strftime("%Y-%m-%d"),
                            "Time":   now.strftime("%H:%M:%S"),
                            "Status": "Present",
                            "Method": "Face Scan"
                        }
                        df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
                        save_attendance(df)
                        already[name] = "Present"
                        newly_marked.append(name)
                        status = "marked"
                    elif already[name] == "Present":
                        status = "already_marked"
                    else:
                        status = "absent"

            top, right, bottom, left = loc
            results.append({"name": name, "status": status,
                             "box": {"top": top, "right": right,
                                     "bottom": bottom, "left": left}})

        return jsonify({"faces": results, "newly_marked": newly_marked})
    except Exception as e:
        return jsonify({"faces": [], "newly_marked": [], "error": str(e)})

# ── attendance CRUD ───────────────────────────────────────────────────────────

@app.route("/attendance")
def get_attendance():
    df       = load_attendance()
    t        = today()
    today_df = df[df["Date"] == t].sort_values("Time", ascending=False)
    return jsonify(today_df.to_dict(orient="records"))

@app.route("/attendance_full")
def get_attendance_full():
    """All students with today's status (present / absent / not-marked)."""
    enc_data = load_encodings()
    all_names = enc_data["names"]

    df       = load_attendance()
    t        = today()
    today_df = df[df["Date"] == t]
    marked   = {row["Name"]: row for row in today_df.to_dict(orient="records")}

    result = []
    for name in all_names:
        if name in marked:
            result.append(marked[name])
        else:
            result.append({
                "Name":   name,
                "Date":   t,
                "Time":   "—",
                "Status": "Not Marked",
                "Method": "—"
            })
    return jsonify(result)

@app.route("/mark_manual", methods=["POST"])
def mark_manual():
    """Manually set a student's attendance status for today."""
    try:
        data   = request.get_json()
        name   = data["name"]
        status = data["status"]   # "Present" or "Absent"
        t      = today()
        df     = load_attendance()

        existing = df[(df["Name"] == name) & (df["Date"] == t)]

        if not existing.empty:
            df.loc[(df["Name"] == name) & (df["Date"] == t), "Status"] = status
            df.loc[(df["Name"] == name) & (df["Date"] == t), "Method"] = "Manual"
            df.loc[(df["Name"] == name) & (df["Date"] == t), "Time"]   = \
                datetime.now().strftime("%H:%M:%S")
        else:
            new_row = {
                "Name":   name,
                "Date":   t,
                "Time":   datetime.now().strftime("%H:%M:%S"),
                "Status": status,
                "Method": "Manual"
            }
            df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)

        save_attendance(df)
        return jsonify({"success": True,
                        "message": f"{name} marked {status} manually."})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

@app.route("/stats")
def get_stats():
    enc_data  = load_encodings()
    total     = len(enc_data["names"])
    df        = load_attendance()
    t         = today()
    today_df  = df[df["Date"] == t]
    present   = len(today_df[today_df["Status"] == "Present"])
    absent    = len(today_df[today_df["Status"] == "Absent"])
    not_marked = total - present - absent
    return jsonify({
        "total":      total,
        "present":    present,
        "absent":     absent,
        "not_marked": not_marked
    })

if __name__ == "__main__":
    app.run(debug=True, port=5000)