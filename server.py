"""MP4 Downloader - 인터넷 서버(Render)에 올려 쓰는 버전."""
import hashlib
import hmac
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import imageio_ffmpeg
import yt_dlp
from flask import Flask, abort, jsonify, request, send_file
from waitress import serve

PORT = int(os.environ.get("PORT", "10000"))
PASSWORD = os.environ.get("SITE_PASSWORD", "")
BASE = Path(__file__).resolve().parent
WORK = Path(tempfile.mkdtemp(prefix="video-saver-"))
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

SITES = {
    "youtube": ("youtube.com", "youtu.be"),
    "x": ("twitter.com", "x.com"),
    "instagram": ("instagram.com",),
}
QUALITIES = {360, 480, 720, 1080, 1440, 2160}
MAX_GIF_SECONDS = 30
MAX_ITEMS = 20          # 한 게시물에서 받을 최대 영상 수
KEEP_SECONDS = 15 * 60  # 완성된 파일을 서버에 두는 시간
MAX_BYTES = 500 * 1024 * 1024  # 영상 하나의 최대 크기
MAX_WRONG = 10          # 비밀번호를 이만큼 틀리면
LOCK_SECONDS = 60   # 이 시간 동안 잠금

app = Flask(__name__)
jobs = {}
lock = threading.Lock()
slots = threading.Semaphore(1)  # 작은 서버라 한 번에 하나씩
wrong = {"count": 0, "until": 0.0}


# 서버가 다시 켜져도 로그인이 유지되도록 비밀번호에서 만든 값. 비밀번호를 바꾸면 모두 로그아웃됨
TOKEN = hmac.new(PASSWORD.encode(), b"mp4-downloader-login", hashlib.sha256).hexdigest()


def is_allowed():
    return hmac.compare_digest(request.cookies.get("login", "").encode(), TOKEN.encode())


class UserError(Exception):
    """화면에 그대로 보여 줄 오류."""


def find_site(url):
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    for site, domains in SITES.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return site
    return None


def read_request():
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    match = re.search(r"https?://\S+", str(data.get("url") or ""))
    url = match.group(0) if match else ""
    site = find_site(url)
    if not site:
        raise UserError("유튜브, X(트위터), 인스타그램 링크만 받을 수 있어요.")
    return data, url, site


def base_options(site):
    options = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "ffmpeg_location": FFMPEG,
        "noplaylist": site == "youtube",
        "playlistend": 1 if site == "youtube" else MAX_ITEMS,
        "socket_timeout": 20,
        "js_runtimes": {"deno": {}, "node": {}},
    }
    return options


def explain(error):
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(error))
    low = text.lower()
    if "not a bot" in low or "error 429" in low:
        return "이 사이트가 서버에서 오는 접속을 막았어요. 이 영상은 컴퓨터용 버전으로 받아 주세요."
    if any(w in low for w in ("login", "log in", "sign in", "logged-in", "authentication", "empty media response", "rate-limit")):
        return "로그인해야 볼 수 있거나 서버 접속이 막힌 영상이에요. 컴퓨터용 버전으로 받아 주세요."
    if "no video" in low or "there is no video" in low:
        return "이 게시물에는 영상이나 GIF가 없어요."
    if "private" in low:
        return "비공개 영상이라 받을 수 없어요."
    if "drm" in low:
        return "복제 방지(DRM)가 걸린 영상은 받을 수 없어요."
    if "unavailable" in low or "not available" in low or "404" in low:
        return "삭제됐거나 이 지역에서 볼 수 없는 영상이에요."
    if any(w in low for w in ("timed out", "resolve", "connection", "unable to connect")):
        return "사이트에 연결하지 못했어요. 잠시 뒤 다시 해 주세요."
    return "받지 못했어요. 자세한 내용: " + text[:200]


@app.before_request
def check_visitor():
    # 다른 웹사이트가 몰래 이 서버를 부르지 못하게 막음
    origin = request.headers.get("Origin")
    if origin and urlparse(origin).netloc != request.host:
        abort(403)
    if request.endpoint not in ("home", "me", "login") and not is_allowed():
        return jsonify(error="비밀번호를 다시 입력해 주세요.", login=True), 401


@app.after_request
def add_headers(response):
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(UserError)
def show_user_error(error):
    return jsonify(error=str(error)), 400


@app.get("/")
def home():
    return send_file(BASE / "index.html", max_age=0)


@app.get("/api/me")
def me():
    return jsonify(allowed=is_allowed())


@app.post("/api/login")
def login():
    data = request.get_json()
    password = str(data.get("password") or "") if isinstance(data, dict) else ""
    with lock:
        if time.time() < wrong["until"]:
            raise UserError("여러 번 틀려서 잠겼어요. 1분 뒤에 다시 해 주세요.")
        if not hmac.compare_digest(password.encode(), PASSWORD.encode()):
            wrong["count"] += 1
            if wrong["count"] >= MAX_WRONG:
                wrong.update(count=0, until=time.time() + LOCK_SECONDS)
            raise UserError("비밀번호가 달라요.")
        wrong["count"] = 0
    response = jsonify(ok=True)
    response.set_cookie("login", TOKEN, max_age=180 * 86400, httponly=True, secure=True, samesite="Lax")
    return response


@app.post("/api/info")
def info():
    _, url, site = read_request()
    try:
        with yt_dlp.YoutubeDL(base_options(site)) as ydl:
            found = ydl.extract_info(url, download=False)
    except Exception as error:
        raise UserError(explain(error))
    items = [i for i in found["entries"] if i] if found.get("entries") is not None else [found]
    if not items:
        raise UserError("이 게시물에는 영상이나 GIF가 없어요.")
    first = items[0]
    if first.get("is_live"):
        raise UserError("실시간 방송은 끝난 뒤에 받을 수 있어요.")
    sizes = set()
    for item in items:
        for f in item.get("formats") or []:
            sides = [s for s in (f.get("width"), f.get("height")) if s]
            if sides and f.get("vcodec") != "none":
                sizes.add(min(sides))
    best = max(sizes, default=0)
    qualities = [q for q in sorted(QUALITIES, reverse=True) if any(q * 0.9 <= s <= q * 1.1 for s in sizes)]
    return jsonify(
        site=site,
        title=found.get("title") or first.get("title") or "영상",
        author=first.get("uploader") or first.get("channel") or "",
        thumbnail=first.get("thumbnail") or "",
        duration=first.get("duration"),
        count=len(items),
        best=best,
        qualities=qualities,
    )


def number(value, default):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if 0 <= result < 86400 else default


@app.post("/api/download")
def download():
    data, url, site = read_request()
    kind = data.get("kind")
    if kind not in ("mp4", "gif", "mp3"):
        abort(400)
    quality = int(number(data.get("quality"), 0))
    if quality not in QUALITIES:
        quality = 0
    start = number(data.get("start"), 0.0)
    length = min(max(number(data.get("length"), 10.0), 0.5), MAX_GIF_SECONDS)
    clean_up()
    job_id = uuid.uuid4().hex
    with lock:
        jobs[job_id] = {"state": "working", "step": "기다리는 중", "percent": 0, "time": time.time()}
    threading.Thread(
        target=run_job, args=(job_id, url, site, kind, quality, start, length), daemon=True
    ).start()
    return jsonify(id=job_id)


@app.get("/api/jobs/<job_id>")
def job_status(job_id):
    job = jobs.get(job_id)
    if not job:
        raise UserError("작업을 찾을 수 없어요. 다시 받아 주세요.")
    return jsonify({k: job.get(k) for k in ("state", "step", "percent", "error", "name", "size")})


@app.get("/api/file/<job_id>")
def job_file(job_id):
    job = jobs.get(job_id)
    if not job or job["state"] != "done" or not Path(job["path"]).exists():
        abort(404)
    return send_file(job["path"], as_attachment=True, download_name=job["name"])


def run_job(job_id, url, site, kind, quality, start, length):
    job = jobs[job_id]
    folder = WORK / job_id
    try:
        with slots:
            folder.mkdir()
            files = fetch(job, folder, url, site, kind, quality)
            if kind == "gif":
                files = [make_gif(job, f, start, length) for f in files]
            result = files[0] if len(files) == 1 else make_zip(job, folder, files)
        job.update(state="done", step="완료", percent=100, path=str(result), name=result.name,
                   size=result.stat().st_size, time=time.time())
    except UserError as error:
        shutil.rmtree(folder, ignore_errors=True)
        job.update(state="error", error=str(error), time=time.time())
    except Exception as error:
        print("작업 오류:", error, file=sys.stderr)
        shutil.rmtree(folder, ignore_errors=True)
        job.update(state="error", error=explain(error), time=time.time())


def fetch(job, folder, url, site, kind, quality):
    def progress(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if max(total or 0, d.get("downloaded_bytes") or 0) > MAX_BYTES:
                raise UserError("파일이 너무 커요 (최대 500MB). 더 낮은 화질을 골라 주세요.")
            part = d.get("info_dict", {}).get("vcodec") == "none" and kind != "mp3"
            job.update(step="소리 받는 중" if part else "받는 중",
                       percent=round(100 * d.get("downloaded_bytes", 0) / total) if total else None)
        elif d["status"] == "finished":
            job.update(step="파일 만드는 중", percent=None)

    job.update(step="영상 찾는 중", percent=None)
    options = base_options(site)
    options.update({
        "outtmpl": str(folder / "%(title).80B [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        "progress_hooks": [progress],
        "match_filter": yt_dlp.utils.match_filter_func("!is_live"),
    })
    if kind == "mp3":
        options["format"] = "bestaudio/best"
        options["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
    elif kind == "gif":
        options["format"] = "bestvideo/best"
        options["format_sort"] = ["res:480", "vcodec:h264"]
    else:
        # 1080p까지는 어디서나 재생되는 H.264를 우선 고름
        options["format"] = "bestvideo+bestaudio/best"
        options["format_sort"] = [f"res:{quality}" if quality else "res", "vcodec:h264", "acodec:aac"]
        options["merge_output_format"] = "mp4"
        options["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}]
    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.extract_info(url, download=True)
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix not in (".part", ".ytdl"))
    if not files:
        raise UserError("받을 수 있는 영상이 없어요.")
    return files


def make_gif(job, source, start, length):
    job.update(step="GIF로 바꾸는 중", percent=None)
    target = source.with_suffix(".gif")
    filters = ("fps=15,scale='min(480,iw)':-2:flags=lanczos,split[a][b];"
               "[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4")
    result = subprocess.run(
        [FFMPEG, "-y", "-v", "error", "-ss", str(start), "-t", str(length), "-i", str(source),
         "-vf", filters, "-loop", "0", str(target)],
        capture_output=True, text=True, errors="replace")
    if result.returncode or not target.exists() or target.stat().st_size < 100:
        raise UserError("GIF로 바꾸지 못했어요. 시작 시간이 영상 길이보다 길지 않은지 확인해 주세요.")
    source.unlink()
    return target


def make_zip(job, folder, files):
    job.update(step="하나로 묶는 중", percent=None)
    target = folder / f"영상 {len(files)}개.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as archive:
        for f in files:
            archive.write(f, f.name)
            f.unlink()
    return target


def clean_up():
    limit = time.time() - KEEP_SECONDS
    with lock:
        old = [i for i, j in jobs.items() if j["state"] != "working" and j["time"] < limit]
        for i in old:
            jobs.pop(i)
    for i in old:
        shutil.rmtree(WORK / i, ignore_errors=True)


if __name__ == "__main__":
    if len(PASSWORD) < 8:
        sys.exit("SITE_PASSWORD 환경 변수에 8자 이상의 비밀번호를 넣어 주세요.")
    print(f"MP4 Downloader 시작 (포트 {PORT})", flush=True)
    serve(app, host="0.0.0.0", port=PORT, threads=8)
