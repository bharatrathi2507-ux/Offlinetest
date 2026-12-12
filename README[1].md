# FaceFind — private personal photo finder

## Windows
1. Extract the ZIP to a normal folder. Install Python 3.10–3.13 from python.org if needed (enable PATH).
2. Double-click START_WINDOWS.bat. The first launch installs dependencies. Leave the terminal open while using the site.
3. Your browser opens http://127.0.0.1:8765/. Paste a Google Drive folder link, choose one clear selfie, confirm permission, then Find my photos.
4. Review results; click Download ZIP or the arrow on an individual photo. Clear session deletes temporary files. Ctrl+C in the terminal stops the server.

## Mac / Linux
Run `python3 -m venv .venv`, then `source .venv/bin/activate`, `python -m pip install -r requirements.txt`, and `python app.py` in the extracted folder. If port 8765 is occupied, set FACEFIND_PORT to a free port before launch. Python 3.10–3.13 recommended.

## Drive access
The folder must already be shared with Anyone with the link and permit downloads. Only use albums you are authorized to process; do not make a private album public without the owner's permission. The default link-only method uses gdown and may fail or return an incomplete listing if Google restricts folder access. For important or large albums, use the official API option: create a Google Cloud project, enable Google Drive API, create an API key restricted to that API, and enter the key in Advanced. No key is included. Restricted/private folders are not supported by this version. Neither method changes Drive files. No Google password, browser cookies, or face API service is used.

## Matching and privacy
OpenCV YuNet detects faces and SFace compares the reference face to every detected face in a photo. It includes group photos. Default cosine threshold 0.363 is a starting point from OpenCV, not a probability; Strict uses 0.45 and Broad uses 0.25. False positives and misses are possible, especially with small, blurred, side-facing or obstructed faces. Review results manually. Image detection is downscaled to a maximum side of 2800 pixels. Original matched files are retained unchanged for export; some broad candidates are held temporarily even if not displayed. Images above 100 MB and selfies above 15 MB are unsupported. Download failures are listed. First scan downloads two OpenCV ONNX models from the official GitHub media URLs (roughly 38 MB); subsequent scans reuse them. The selfie is processed in memory; temporary originals and thumbnails are in the OS temp folder and normally removed when you clear or exit. If the process crashes, manually delete facefind-* folders from your OS temp directory. Models persist under models/. This is a single-user localhost application, not a publicly deployed website. Do not expose it to the internet or change its bind address without authentication and isolation.

## References
Google Drive API search: https://developers.google.com/workspace/drive/api/guides/search-files
OpenCV DNN Face: https://docs.opencv.org/4.x/d0/dd4/tutorial_dnn_face.html
OpenCV Zoo models: https://github.com/opencv/opencv_zoo
Public-link downloader: https://github.com/wkentaro/gdown
