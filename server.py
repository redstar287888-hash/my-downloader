import os
import time
import uuid
import glob
import shutil
from flask import Flask, request, send_file, jsonify
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app)

DOWNLOAD_FOLDER = "downloads"
os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

@app.route('/')
def home():
    return send_file('index.html')

@app.route('/download', methods=['GET'])
def download():
    video_url = request.args.get('url')
    if not video_url:
        return jsonify({"error": "No URL provided"}), 400

    # ১০ মিনিটের বেশি পুরোনো ফাইল/ফোল্ডার মুছে ফেলা যাতে সার্ভারের জায়গা না ভরে
    now = time.time()
    for item in glob.glob(os.path.join(DOWNLOAD_FOLDER, "*")):
        try:
            if now - os.path.getmtime(item) > 600:
                if os.path.isdir(item):
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    os.remove(item)
        except Exception:
            pass

    # প্রতিটি ডাউনলোডের জন্য আলাদা ফোল্ডার তৈরি (একসাথে একাধিক ইউজারের জন্য)
    job_folder = os.path.join(DOWNLOAD_FOLDER, str(uuid.uuid4()))
    os.makedirs(job_folder, exist_ok=True)

    ydl_opts = {
        'format': 'bestvideo[vcodec^=avc]+bestaudio[ext=m4a]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best',
        'outtmpl': os.path.join(job_folder, 'video.%(ext)s'),
        'merge_output_format': 'mp4',
        'quiet': True,
        'no_warnings': True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([video_url])

        files = glob.glob(os.path.join(job_folder, "*"))
        if files:
            return send_file(files[0], as_attachment=True, download_name="video.mp4")

        return jsonify({"error": "File not found"}), 404

    except Exception as e:
        shutil.rmtree(job_folder, ignore_errors=True)
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)