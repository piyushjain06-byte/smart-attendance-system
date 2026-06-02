import pandas as pd
from datetime import datetime

df = pd.read_csv("attendance.csv")q
today = datetime.now().strftime("%Y-%m-%d")
today_df = df[df["Date"] == today]

print(f"\n{'='*45}")
print(f"  ATTENDANCE REPORT — {today}")
print(f"{'='*45}")
print(f"  Total present: {len(today_df)}")
print(f"{'='*45}")
print(today_df[["Name", "Time", "Status"]].to_string(index=False))
print(f"{'='*45}\n")