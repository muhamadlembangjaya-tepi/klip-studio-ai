from pathlib import Path
import cv2
import numpy as np
p=Path(cv2.data.haarcascades)/"haarcascade_frontalface_default.xml"
d=cv2.CascadeClassifier(str(p))
if d.empty():raise SystemExit("Face detector load failed")
d.detectMultiScale(np.zeros((120,160),np.uint8),1.12,5)
print("SMART FOCUS DETECTOR LOAD PASS")
