import os
import re
import time
import uuid
import glob
import zlib
import struct
import shutil
import subprocess
import requests
from flask import Flask, request, send_file, jsonify, Response
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app)

DOWNLOAD_FOLDER = "downloads"
os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

def build_logo_png():
    size = 192
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            dx = abs(x - 95.5) - 50.0
            dy = abs(y - 95.5) - 50.0
            dist_box = (max(dx, 0.0)**2 + max(dy, 0.0)**2)**0.5 + min(max(dx, dy), 0.0) - 38.0
            alpha_box = max(0.0, min(1.0, 0.5 - dist_box))

            if alpha_box <= 0.0:
                row.extend((0, 0, 0, 0))
                continue

            t = (x + y) / (2.0 * (size - 1))
            r = 239.0 * (1.0 - t) + 99.0 * t
            g = 68.0 * (1.0 - t) + 102.0 * t
            b = 68.0 * (1.0 - t) + 241.0 * t

            sx = abs(x - 95.5) - 6.5
            sy = abs(y - 70.0) - 25.0
            dist_shaft = (max(sx, 0.0)**2 + max(sy, 0.0)**2)**0.5 + min(max(sx, sy), 0.0) - 5.0

            if 89.0 <= y <= 131.0:
                hw = 37.5 * (130.0 - y) / 40.0
                dist_arrow = max(90.0 - y, (abs(x - 95.5) - hw) * 0.73)
            else:
                dist_arrow = 10.0

            bx = abs(x - 95.5) - 37.5
            by = abs(y - 145.0) - 1.0
            dist_bar = (max(bx, 0.0)**2 + max(by, 0.0)**2)**0.5 + min(max(bx, by), 0.0) - 6.0

            dist_icon = min(dist_shaft, dist_arrow, dist_bar)
            alpha_icon = max(0.0, min(1.0, 0.5 - dist_icon))

            rr = int(r * (1.0 - alpha_icon) + 255.0 * alpha_icon)
            gg = int(g * (1.0 - alpha_icon) + 255.0 * alpha_icon)
            bb = int(b * (1.0 - alpha_icon) + 255.0 * alpha_icon)
            aa = int(255.0 * alpha_box)
            row.extend((rr, gg, bb, aa))
        rows.append(bytes(row))

    def png_chunk(chunk_type, data):
        return (
            struct.pack('!I', len(data))
            + chunk_type
            + data
            + struct.pack('!I', zlib.crc32(chunk_type + data) & 0xffffffff)
        )

    ihdr = struct.pack('!IIBBBBB', size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(b''.join(rows), 9)
    return b'\x89PNG\r\n\x1a\n' + png_chunk(b'IHDR', ihdr) + png_chunk(b'IDAT', idat) + png_chunk(b'IEND', b'')

LOGO_PNG = build_logo_png()

def extract_youtube_id(url):
    patterns = [
        r'[?&]v=([0-9A-Za-z_-]{11})',
        r'youtu\.be/([0-9A-Za-z_-]{11})',
        r'youtube\.com/shorts/([0-9A-Za-z_-]{11})',
        r'youtube\.com/live/([0-9A-Za-z_-]{11})',
        r'youtube\.com/embed/([0-9A-Za-z_-]{11})',
    ]
    for pattern in patterns:
        m = re.search(pattern, url)
        if m:
            return m.group(1)
    return None

def download_file(url, dest_path):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    with requests.get(url, headers=headers, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(dest_path, 'wb') as f:
            for chunk in r.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)

def download_youtube_via_rapidapi(video_id, job_folder, api_key):
    api_url = "https://youtube-media-downloader.p.rapidapi.com/v2/video/details"
    headers = {
        "x-rapidapi-key": api_key,
        "x-rapidapi-host": "youtube-media-downloader.p.rapidapi.com",
    }
    params = {
        "videoId": video_id,
        "urlAccess": "normal",
        "videos": "auto",
        "audios": "auto",
    }
    resp = requests.get(api_url, headers=headers, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    if data.get("errorId") != "Success":
        raise Exception(data.get("reason") or "RapidAPI error")

    videos = data.get("videos", {}).get("items", [])
    audios = data.get("audios", {}).get("items", [])

    mp4_avc = [v for v in videos if v.get("extension") == "mp4" and "avc1" in v.get("mimeType", "")]
    chosen_video = None
    for q in ("720p", "1080p", "480p", "360p"):
        chosen_video = next((v for v in mp4_avc if v.get("quality") == q), None)
        if chosen_video:
            break
    if not chosen_video:
        chosen_video = mp4_avc[0] if mp4_avc else next((v for v in videos if v.get("extension") == "mp4"), None)
    if not chosen_video and videos:
        chosen_video = videos[0]
    if not chosen_video:
        raise Exception("No video stream found")

    output_path = os.path.join(job_folder, "video.mp4")

    if chosen_video.get("hasAudio"):
        download_file(chosen_video["url"], output_path)
        return output_path

    m4a_list = [a for a in audios if a.get("extension") == "m4a"]
    orig_m4a = [a for a in m4a_list if "acont%3Doriginal" in a.get("url", "") and not a.get("isDrc")]
    chosen_audio = orig_m4a[0] if orig_m4a else (m4a_list[0] if m4a_list else (audios[0] if audios else None))

    video_tmp = os.path.join(job_folder, "v_only." + chosen_video.get("extension", "mp4"))
    download_file(chosen_video["url"], video_tmp)

    if chosen_audio:
        audio_tmp = os.path.join(job_folder, "a_only." + chosen_audio.get("extension", "m4a"))
        download_file(chosen_audio["url"], audio_tmp)
        codec_args = (
            ["-c:v", "copy", "-c:a", "copy"]
            if video_tmp.endswith(".mp4") and audio_tmp.endswith(".m4a")
            else ["-c:v", "libx264", "-c:a", "aac"]
        )
        subprocess.run(
            ["ffmpeg", "-y", "-i", video_tmp, "-i", audio_tmp, *codec_args, output_path],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return output_path

    return video_tmp

@app.route('/')
def home():
    return send_file('index.html')

@app.route('/logo.png')
@app.route('/favicon.ico')
def logo():
    return Response(LOGO_PNG, mimetype='image/png')

@app.route('/sitemap.xml')
def sitemap():
    xml = '''<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://my-downloader-tjud.onrender.com/</loc>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>
</urlset>'''
    return Response(xml, mimetype='application/xml')

@app.route('/robots.txt')
def robots():
    txt = '''User-agent: *
Allow: /
Sitemap: https://my-downloader-tjud.onrender.com/sitemap.xml'''
    return Response(txt, mimetype='text/plain')

@app.route('/<filename>')
def google_verify(filename):
    safe_name = os.path.basename(filename)
    if safe_name.startswith('google') and safe_name.endswith('.html') and os.path.isfile(safe_name):
        return send_file(safe_name)
    return jsonify({"error": "Not found"}), 404

@app.route('/download', methods=['GET'])
def download():
    video_url = request.args.get('url')
    if not video_url:
        return jsonify({"error": "No URL provided"}), 400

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

    job_folder = os.path.join(DOWNLOAD_FOLDER, str(uuid.uuid4()))
    os.makedirs(job_folder, exist_ok=True)

    rapidapi_key = os.environ.get("RAPIDAPI_KEY", "").strip()
    is_youtube = ("youtube.com" in video_url.lower()) or ("youtu.be" in video_url.lower())

    try:
        if is_youtube and rapidapi_key:
            video_id = extract_youtube_id(video_url)
            if not video_id:
                return jsonify({"error": "Invalid YouTube URL"}), 400
            final_file = download_youtube_via_rapidapi(video_id, job_folder, rapidapi_key)
            return send_file(final_file, as_attachment=True, download_name="video.mp4")

        ydl_opts = {
            'format': 'bestvideo[vcodec^=avc]+bestaudio[ext=m4a]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best',
            'outtmpl': os.path.join(job_folder, 'video.%(ext)s'),
            'merge_output_format': 'mp4',
            'quiet': True,
            'no_warnings': True,
        }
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
