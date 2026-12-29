import os
import time
import uuid
import glob
import zlib
import struct
import shutil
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
