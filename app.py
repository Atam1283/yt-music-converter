import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse as urlparse
import webbrowser
import zipfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import yt_dlp
from ytmusicapi import YTMusic

# Script'in bulunduğu dizini bulup Path objesine dönüştürüyoruz (Windows yolları için %100 uyumlu)
BU_DIZIN = Path(__file__).resolve().parent
os.environ["PATH"] = str(BU_DIZIN) + os.pathsep + os.environ.get("PATH", "")

yt = YTMusic()
ONBELLEK = {}  # liste_id -> (zaman, veri)
ONBELLEK_SURESI = 600  # saniye

INDIRMELER = {}
INDIRME_LOCK = threading.Lock()
GECICI_KOK = Path(tempfile.gettempdir()) / "ytm_mp3_indirici"

TR_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")


class Hata(Exception):
    def __init__(self, mesaj, durum=400):
        super().__init__(mesaj)
        self.durum = durum


def liste_id_bul(girdi):
    girdi = girdi.strip()
    liste = urlparse.parse_qs(urlparse.urlparse(girdi).query).get("list")
    if liste:
        return liste[0]
    if girdi and "/" not in girdi and " " not in girdi and "." not in girdi:
        return girdi
    return None


def liste_getir(girdi):
    pid = liste_id_bul(girdi)
    if not pid:
        raise Hata("Geçerli bir YouTube Music çalma listesi bağlantısı bulunamadı.")
    if pid.startswith("RD"):
        raise Hata("YouTube’un otomatik oluşturduğu karışımlar (Mix) desteklenmiyor. Kayıtlı bir liste kullan.")
    if pid == "LM":
        raise Hata("Beğenilen şarkılar listesi giriş gerektirir. Onu kendi adına yeni bir listeye kopyala.")

    eski = ONBELLEK.get(pid)
    if eski and time.time() - eski[0] < ONBELLEK_SURESI:
        return eski[1]

    pl = yt.get_playlist(pid, limit=None)
    tracks = []
    for t in pl.get("tracks", []):
        sanatcilar = [a["name"] for a in (t.get("artists") or []) if a.get("name")]
        thumbs = t.get("thumbnails") or []
        vid = t.get("videoId") or ""
        tracks.append({
            "title": t.get("title") or "Bilinmeyen Şarkı",
            "artist_list": sanatcilar,
            "artists": ", ".join(sanatcilar),
            "album": (t.get("album") or {}).get("name", ""),
            "duration": t.get("duration") or "",
            "seconds": t.get("duration_seconds") or 0,
            "thumb": thumbs[0]["url"] if thumbs else "",
            "url": f"https://music.youtube.com/watch?v={vid}" if vid else "",
            "videoId": vid,
            "ok": t.get("isAvailable", True) is not False,
        })
    thumbs = pl.get("thumbnails") or []
    author = pl.get("author")
    veri = {
        "id": pid,
        "title": pl.get("title") or "Bilinmiyor",
        "author": author.get("name", "") if isinstance(author, dict) else "",
        "cover": thumbs[-1]["url"] if thumbs else "",
        "tracks": tracks,
    }
    ONBELLEK[pid] = (time.time(), veri)
    return veri


def eskileri_temizle():
    """Bitmiş ve 1 saatten eski indirmelerin geçici dosyalarını siler."""
    simdi = time.time()
    with INDIRME_LOCK:
        eskiler = [k for k, v in INDIRMELER.items()
                   if v.get("status") in ("tamamlandi", "hata") and simdi - v.get("_bitis", simdi) > 3600]
        for k in eskiler:
            klasor = INDIRMELER[k].get("_klasor")
            if klasor:
                shutil.rmtree(klasor, ignore_errors=True)
            del INDIRMELER[k]


def guvenli_ad(ad, varsayilan="muzikler"):
    return re.sub(r'[\\/:*?"<>|]+', "", ad or "").strip() or varsayilan


def ffmpeg_konumu():
    """ffmpeg ve ffprobe'un bulunduğu klasörü döndürür (önce script klasörü, sonra PATH)."""
    for ek in (".exe", ""):
        if (BU_DIZIN / f"ffmpeg{ek}").exists() and (BU_DIZIN / f"ffprobe{ek}").exists():
            return str(BU_DIZIN)
    ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ff and fp:
        return str(Path(ff).parent)
    return None


def indirme_basligi(ad):
    ascii_ad = ad.translate(TR_ASCII).encode("ascii", "ignore").decode()
    ascii_ad = ascii_ad.replace('"', "").replace("\\", "").strip() or "indirme"
    return f"attachment; filename=\"{ascii_ad}\"; filename*=UTF-8''{urlparse.quote(ad)}"


def indirme_islemci(download_id, urls, paket_adi):
    GECICI_KOK.mkdir(parents=True, exist_ok=True)
    klasor = Path(tempfile.mkdtemp(prefix="ytm_", dir=str(GECICI_KOK)))
    toplam = len(urls)
    dosyalar = []
    son_hata = ""

    with INDIRME_LOCK:
        INDIRMELER[download_id]["_klasor"] = str(klasor)

    ffmpeg_dizini = ffmpeg_konumu()
    if not ffmpeg_dizini:
        with INDIRME_LOCK:
            INDIRMELER[download_id].update({
                "status": "hata",
                "msg": "ffmpeg bulunamadı. MP3'e çevirmek için ffmpeg.exe ve ffprobe.exe gerekli.\n"
                       "Çözüm: Komut satırına  winget install Gyan.FFmpeg  yaz, sonra programı kapatıp yeniden aç. "
                       "Ya da ffmpeg.exe ve ffprobe.exe dosyalarını bu .py dosyasının yanına koy.",
                "_bitis": time.time(),
            })
        return

    def kanca(d):
        if d.get("status") == "downloading":
            gelen = d.get("downloaded_bytes") or 0
            boyut = d.get("total_bytes") or d.get("total_bytes_estimate")
            if boyut:
                with INDIRME_LOCK:
                    INDIRMELER[download_id]["percent"] = int(gelen * 100 / boyut)

    for idx, url in enumerate(urls):
        with INDIRME_LOCK:
            INDIRMELER[download_id]["status"] = "indirmada"
            INDIRMELER[download_id]["progress"] = f"{idx + 1}/{toplam}"
            INDIRMELER[download_id]["percent"] = 0

        onceki = set(klasor.glob("*.mp3"))
        ydl_opts = {
            'format': 'bestaudio/best',
            'outtmpl': str(klasor / f'{idx + 1:03d}_%(title).120s - %(artist,uploader).60s.%(ext)s'),
            'ffmpeg_location': ffmpeg_dizini,
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '320',
            }],
            'noplaylist': True,
            'windowsfilenames': True,
            'progress_hooks': [kanca],
            'quiet': True,
            'no_warnings': True,
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
            yeni = sorted(set(klasor.glob("*.mp3")) - onceki)
            if yeni:
                dosyalar.append(yeni[0])
            else:
                son_hata = "MP3 dosyası oluşturulamadı (ffmpeg bulunamıyor olabilir)."
        except Exception as e:
            son_hata = str(e)
            print(f"İndirme hatası ({url}): {e}")

    if not dosyalar:
        with INDIRME_LOCK:
            INDIRMELER[download_id].update({
                "status": "hata",
                "msg": "Hiçbir şarkı indirilemedi." + (f"\nSon hata: {son_hata}" if son_hata else ""),
                "_bitis": time.time(),
            })
        return

    liste = [{"yol": str(f), "ad": re.sub(r"^\d+_", "", f.name)} for f in dosyalar]
    zip_yolu = None
    zip_ad = None

    if len(liste) > 1:
        zip_ad = guvenli_ad(paket_adi) + ".zip"
        zip_yolu = klasor / "paket.zip"
        kullanilan = set()
        with zipfile.ZipFile(zip_yolu, "w", zipfile.ZIP_STORED) as z:  # mp3 zaten sıkışık, hızlı olsun
            for k in liste:
                ad, n = k["ad"], 2
                while ad.lower() in kullanilan:
                    ad = f"{Path(k['ad']).stem} ({n}){Path(k['ad']).suffix}"
                    n += 1
                kullanilan.add(ad.lower())
                z.write(k["yol"], arcname=ad)
        indir_url = f"/api/zip?id={download_id}"
        etiket = "ZIP'i tekrar indir"
    else:
        indir_url = f"/api/file?id={download_id}&i=0"
        etiket = "Dosyayı tekrar indir"

    mesaj = f"{len(liste)}/{toplam} şarkı hazır, indirme başlıyor."
    if len(liste) < toplam:
        mesaj += f" ({toplam - len(liste)} şarkı indirilemedi)"

    with INDIRME_LOCK:
        INDIRMELER[download_id].update({
            "status": "tamamlandi",
            "msg": mesaj,
            "file_url": indir_url,
            "link_label": etiket,
            "_files": liste,
            "_zip": str(zip_yolu) if zip_yolu else None,
            "_zip_ad": zip_ad,
            "_bitis": time.time(),
        })


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, yol, indirme_adi, ctype):
        try:
            boyut = os.path.getsize(yol)
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(boyut))
            self.send_header("Content-Disposition", indirme_basligi(indirme_adi))
            self.end_headers()
            with open(yol, "rb") as f:
                shutil.copyfileobj(f, self.wfile, 256 * 1024)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        p = urlparse.urlparse(self.path)
        q = urlparse.parse_qs(p.query)

        if p.path == "/":
            return self._send(200, HTML, "text/html")

        if p.path == "/api/playlist":
            url = q.get("url", [""])[0]
            try:
                return self._send(200, json.dumps(liste_getir(url)), "application/json")
            except Hata as e:
                return self._send(e.durum, json.dumps({"error": str(e)}), "application/json")
            except Exception as e:
                traceback.print_exc()
                msg = f"Liste alınamadı ({e}). Listenin “Gizli” olmadığından emin ol."
                return self._send(500, json.dumps({"error": msg}), "application/json")

        if p.path == "/api/download_status":
            did = q.get("id", [""])[0]
            with INDIRME_LOCK:
                st = INDIRMELER.get(did, {"status": "bulunamadi"})
                acik = {k: v for k, v in st.items() if not k.startswith("_")}
            return self._send(200, json.dumps(acik), "application/json")

        if p.path in ("/api/file", "/api/zip"):
            did = q.get("id", [""])[0]
            with INDIRME_LOCK:
                st = INDIRMELER.get(did)
                st = dict(st) if st else None
            if not st or st.get("status") != "tamamlandi":
                return self._send(404, "Bulunamadı", "text/plain")
            if p.path == "/api/zip":
                yol, ad, ctype = st.get("_zip"), st.get("_zip_ad"), "application/zip"
            else:
                try:
                    k = st["_files"][int(q.get("i", ["0"])[0])]
                except (ValueError, IndexError, KeyError):
                    return self._send(404, "Bulunamadı", "text/plain")
                yol, ad, ctype = k["yol"], k["ad"], "audio/mpeg"
            if not yol or not os.path.exists(yol):
                return self._send(404, "Dosya artık yok, tekrar indir.", "text/plain")
            return self._send_file(yol, ad, ctype)

        self._send(404, "Bulunamadı", "text/plain")

    def do_POST(self):
        p = urlparse.urlparse(self.path)
        if p.path == "/api/download":
            content_length = int(self.headers.get('Content-Length', 0))
            post_data = self.rfile.read(content_length)
            try:
                payload = json.loads(post_data.decode('utf-8'))
                urls = [u for u in payload.get("urls", []) if isinstance(u, str) and u.startswith(("http://", "https://"))]
                if not urls:
                    return self._send(400, json.dumps({"error": "İndirilecek URL verilmedi."}), "application/json")
                paket_adi = str(payload.get("name") or "muzikler")

                eskileri_temizle()
                download_id = str(int(time.time() * 1000))
                with INDIRME_LOCK:
                    INDIRMELER[download_id] = {"status": "baslatildi", "progress": "0/" + str(len(urls)), "percent": 0}

                t = threading.Thread(target=indirme_islemci, args=(download_id, urls, paket_adi))
                t.daemon = True
                t.start()

                return self._send(200, json.dumps({"download_id": download_id}), "application/json")
            except Exception as e:
                return self._send(500, json.dumps({"error": str(e)}), "application/json")

        self._send(404, "Bulunamadı", "text/plain")


HTML = r"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Liste Çıkarıcı & MP3 İndirici</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Figtree:wght@400;500;600;700&family=Instrument+Serif&display=swap" rel="stylesheet">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 40 40'%3E%3Ccircle cx='20' cy='20' r='20' fill='%23ff6680'/%3E%3Cpath d='M16.2 12.8v14.4l11.6-7.2z' fill='%23220a0e' stroke='%23220a0e' stroke-width='2.6' stroke-linejoin='round'/%3E%3C/svg%3E">
<style>
:root{
  --bg:#0a0b0f; --panel:rgba(255,255,255,.04); --panel2:rgba(255,255,255,.075); --line:rgba(255,255,255,.085); --line2:rgba(255,255,255,.18);
  --field:rgba(0,0,0,.28); --bar:#0a0b0f; --text:#f4f1ee; --muted:#9b99a6;
  --accent:#ff7a85; --on-accent:#220a0e; --err:#ffa7ae; --ring:rgba(255,122,133,.22); --glow:rgba(255,100,118,.42); --amb:.38;
  --font:"Figtree","Segoe UI",system-ui,-apple-system,sans-serif;
  --serif:"Instrument Serif","Iowan Old Style","Georgia",serif;
  color-scheme:dark;
}
@media (prefers-color-scheme:light){
  :root{--bg:#f4f5f9; --panel:rgba(255,255,255,.82); --panel2:rgba(25,22,40,.06); --line:rgba(25,22,40,.09); --line2:rgba(25,22,40,.2);
    --field:#fff; --bar:#f4f5f9; --text:#18161d; --muted:#6c6978; --accent:#e5435a; --on-accent:#fff; --err:#b3261e;
    --ring:rgba(229,67,90,.18); --glow:rgba(229,67,90,.3); --amb:.3; color-scheme:light}
}
*{box-sizing:border-box}
html{background:var(--bg)}
body{margin:0;background:transparent;color:var(--text);font:400 15px/1.55 var(--font);-webkit-font-smoothing:antialiased}
body::before{content:"";position:fixed;inset:-120px 0 auto;height:640px;z-index:-1;pointer-events:none;
  background:var(--cover,none) center/cover;filter:blur(100px) saturate(1.6);opacity:var(--amb);
  -webkit-mask-image:linear-gradient(#000 30%,transparent);mask-image:linear-gradient(#000 30%,transparent)}
.wrap{max-width:1260px;margin:0 auto;padding:40px 32px 110px;display:grid;grid-template-columns:340px minmax(0,1fr);gap:60px;align-items:start}
aside{position:sticky;top:32px;display:grid;gap:26px}

.ic{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round;flex:none}

.brand{display:flex;align-items:center;gap:13px}
.logo{width:42px;height:42px;flex:none;display:block;filter:drop-shadow(0 8px 16px var(--glow))}
h1{margin:0;font:400 1.85rem/1 var(--serif);letter-spacing:-.01em}
.sub{margin:16px 0 0;color:var(--muted);max-width:31ch}

form{background:var(--panel);border:1px solid var(--line);border-radius:24px;padding:20px;
  -webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px)}
label{font-weight:500;font-size:13.5px;display:block;margin-bottom:10px;color:var(--muted)}
textarea,input[type=search],select{width:100%;background:var(--field);border:1px solid var(--line);color:var(--text);
  border-radius:14px;padding:13px 15px;font:inherit;outline:none;transition:border-color .15s,box-shadow .15s}
textarea{resize:vertical;min-height:108px;line-height:1.5}
textarea::placeholder,input::placeholder{color:var(--muted)}
textarea:focus,input:focus,select:focus{border-color:var(--accent);box-shadow:0 0 0 4px var(--ring)}
input[type=search]{height:46px;padding:0 18px 0 44px;border-radius:99px;
  background:var(--field) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' fill='none' stroke='%239b99a6' stroke-width='1.9' stroke-linecap='round'%3E%3Ccircle cx='7' cy='7' r='5.2'/%3E%3Cpath d='m11 11 3.8 3.8'/%3E%3C/svg%3E") no-repeat 17px 50%}
select{height:46px;padding:0 40px 0 18px;border-radius:99px;appearance:none;-webkit-appearance:none;cursor:pointer;font-weight:500;
  background:var(--field) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' fill='none' stroke='%239b99a6' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m2.5 4.5 3.5 3.5 3.5-3.5'/%3E%3C/svg%3E") no-repeat right 17px center}
button{font:600 14px var(--font);border:0;border-radius:14px;padding:0 20px;height:42px;cursor:pointer;
  background:var(--accent);color:var(--on-accent);transition:transform .12s,opacity .15s,background .15s,border-color .15s,box-shadow .15s}
button:active{transform:scale(.98)}
button:disabled{opacity:.55;cursor:wait}
button.go{width:100%;height:50px;margin-top:14px;font-size:15px;box-shadow:0 14px 30px -14px var(--glow)}
button.go:hover:not(:disabled){box-shadow:0 18px 34px -12px var(--glow);transform:translateY(-1px)}
button.sec{display:inline-flex;align-items:center;gap:8px;background:var(--panel2);color:var(--text);height:38px;border-radius:99px;
  border:1px solid var(--line);padding:0 16px;font-weight:500}
button.sec:hover{border-color:var(--line2);background:var(--panel)}
button.dl{background:var(--accent);color:var(--on-accent);border:0}
button.dl:hover{opacity:.9}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
#msg{margin:0;color:var(--err);font-size:14px;white-space:pre-line}
#msg.info{color:var(--muted)}
#msg a{color:var(--accent);font-weight:600;margin-left:8px;text-decoration:none}
#msg a:hover{text-decoration:underline}

.hist h3{font:500 13.5px var(--font);margin:0 0 12px;display:flex;justify-content:space-between;align-items:center;color:var(--muted)}
.hist h3 button{height:auto;padding:3px 8px;background:none;color:var(--muted);font-weight:500;border-radius:99px;font-size:12.5px}
.hist h3 button:hover{color:var(--text);background:var(--panel2)}
.hist button.h{display:block;width:100%;text-align:left;height:auto;padding:11px 14px;margin-bottom:6px;background:transparent;
  color:var(--text);border:1px solid var(--line);font-weight:500;border-radius:14px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.hist button.h:hover{background:var(--panel);border-color:var(--line2)}
.hist button.h small{display:block;color:var(--muted);font-weight:400;font-size:12.5px}

.empty-state{background:var(--panel);border:1px solid var(--line);border-radius:32px;padding:96px 28px;color:var(--muted);text-align:center}
.empty-state b{display:block;color:var(--text);font:400 2.4rem/1.05 var(--serif);letter-spacing:-.01em;margin-bottom:12px}
.empty-state p{margin:0 auto;max-width:42ch}
.vinyl{width:150px;height:150px;color:var(--line2);margin:0 auto 30px;display:block}

.top{display:flex;gap:34px;align-items:flex-end;margin-bottom:38px}
.cover{width:204px;height:204px;border-radius:22px;background:var(--panel2) center/cover;flex:none;
  box-shadow:0 0 0 1px var(--line),0 34px 64px -26px rgba(0,0,0,.7)}
.top h2{font:400 clamp(2.8rem,5.6vw,4.9rem)/.98 var(--serif);letter-spacing:-.02em;margin:0 0 14px;overflow-wrap:anywhere}
.top p{margin:0;color:var(--muted)}

.stats{display:grid;grid-template-columns:repeat(4,1fr);padding:24px 0;border-block:1px solid var(--line)}
.stat{padding:0 0 0 26px;border-left:1px solid var(--line)}
.stat:first-child{border-left:0;padding-left:0}
.stat b{display:block;font:400 2.7rem/1 var(--serif);letter-spacing:-.01em;font-variant-numeric:tabular-nums;margin-bottom:6px}
.stat span{color:var(--muted);font-size:13.5px}
.spec{margin:22px 0 28px}
.spec .bar{display:flex;height:6px;gap:3px}
.spec .bar i{display:block;min-width:4px;border-radius:99px}
.leg{display:flex;flex-wrap:wrap;gap:8px 20px;margin-top:14px;font-size:13px;color:var(--muted)}
.leg span::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--c);margin-right:8px}

/* Sabit üst panel: yarı saydam, bulanık arka plan, yuvarlak köşeli ve kompakt */
.toolbar{position:sticky;top:14px;z-index:10;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px 16px;align-items:center;
  padding:12px 14px;margin-bottom:12px;border:1px solid var(--line);border-radius:22px;
  background:color-mix(in srgb,var(--bar) 74%,transparent);
  -webkit-backdrop-filter:blur(22px) saturate(1.5);backdrop-filter:blur(22px) saturate(1.5);
  box-shadow:0 18px 40px -24px rgba(0,0,0,.65)}
.tools{grid-column:1/-1;display:grid;grid-template-columns:minmax(0,1.8fr) minmax(0,1fr) minmax(0,1fr);gap:10px}
.toolbar input[type=search],.toolbar select{height:40px}
.opts{display:flex;gap:22px;flex-wrap:wrap;align-items:center}
.opts label{display:flex;align-items:center;gap:9px;margin:0;font-weight:500;font-size:14px;color:var(--text)}
.acts{display:flex;gap:8px;flex-wrap:wrap;align-items:center;justify-content:flex-end}
.acts .cnt{color:var(--muted);margin:0 10px 0 0;font-size:13.5px;order:-1}

input[type=checkbox]{appearance:none;-webkit-appearance:none;width:18px;height:18px;margin:0;border:1.5px solid var(--line2);border-radius:6px;
  background:transparent;cursor:pointer;display:inline-grid;place-content:center;flex:none;transition:background .12s,border-color .12s}
input[type=checkbox]:hover{border-color:var(--muted)}
input[type=checkbox]:checked{background:var(--accent);border-color:var(--accent)}
input[type=checkbox]:checked::after{content:"";width:8px;height:4px;border-left:2px solid var(--on-accent);border-bottom:2px solid var(--on-accent);transform:rotate(-45deg) translate(1px,-1px)}

#list{list-style:none;margin:0;padding:0}
li{display:grid;grid-template-columns:20px 28px 48px minmax(0,1fr) minmax(0,.7fr) 56px 68px;gap:12px;align-items:center;
  padding:8px 14px;border-radius:16px;transition:background .12s}
li:hover{background:var(--panel)}
li.hd{padding:12px 14px;border-radius:0;border-bottom:1px solid var(--line);margin-bottom:8px}
li.hd:hover{background:none}
li input[type=checkbox]{opacity:0}
li:hover input[type=checkbox],li:focus-within input[type=checkbox],li input[type=checkbox]:checked,li.hd input[type=checkbox]{opacity:1}
li.off{opacity:.5}
.hd .hc{all:unset;box-sizing:border-box;font:500 12.5px var(--font);color:var(--muted);cursor:pointer;white-space:nowrap;border-radius:6px}
.hd div.hc{cursor:default}
.hd .hc:hover{color:var(--text)}
.hd div.hc:hover{color:var(--muted)}
.hd .hc.on{color:var(--accent)}
.hd .hc:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.hd .hc:nth-child(2),.hd .hc:nth-child(6){text-align:right}
.n{color:var(--muted);text-align:right;font-variant-numeric:tabular-nums;font-size:13.5px}
.art{width:48px;height:48px;border-radius:10px;background:var(--panel2) center/cover;box-shadow:0 0 0 1px var(--line)}
.t{min-width:0}
.t a,.t div{color:var(--text);text-decoration:none;font-weight:600;font-size:15px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.t a:hover{color:var(--accent)}
.t span{color:var(--muted);font-size:13.5px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.al{color:var(--muted);font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.d{color:var(--muted);font-variant-numeric:tabular-nums;font-size:13.5px;text-align:right}
.tag{font-size:11px;font-weight:600;padding:2px 9px;border-radius:99px;background:var(--panel2);color:var(--muted);margin-left:9px;vertical-align:1px;display:inline}
.actions-cell{display:flex;gap:4px;align-items:center;justify-content:flex-end}
.cp,.dl-btn{display:grid;place-items:center;background:none;color:var(--muted);height:32px;padding:0;width:32px;border-radius:10px;opacity:0}
li:hover .cp,li:hover .dl-btn,.cp:focus-visible,.dl-btn:focus-visible{opacity:1}
.cp:hover,.dl-btn:hover{background:var(--panel2);color:var(--text)}
.dl-btn:hover{color:var(--accent)}
.none{padding:44px 14px;color:var(--muted)}
.sk{height:64px;border-radius:16px;margin-bottom:4px;background:linear-gradient(90deg,transparent,var(--panel),transparent) 0 0/200% 100%;animation:sh 1.3s linear infinite}
@keyframes sh{to{background-position:-200% 0}}
@media (hover:none){li input[type=checkbox],.cp,.dl-btn{opacity:1}}
@media (max-width:980px){
  .wrap{grid-template-columns:1fr;gap:36px;padding:26px 18px 80px}aside{position:static}
  .stats{grid-template-columns:repeat(2,1fr);row-gap:22px}.stat:nth-child(3){border-left:0;padding-left:0}
  .toolbar{position:static;grid-template-columns:1fr;background:none;border:0;padding:0;box-shadow:none;
    -webkit-backdrop-filter:none;backdrop-filter:none}
  .tools{grid-template-columns:1fr}.acts{justify-content:flex-start}
  li{grid-template-columns:20px 24px 44px minmax(0,1fr) 50px 64px;gap:8px}.al,.hd .al{display:none}
  .top{flex-direction:column;align-items:flex-start}.cover{width:150px;height:150px}}
@media (prefers-reduced-motion:reduce){.sk{animation:none}button,li,input{transition:none}button.go:hover:not(:disabled){transform:none}}
</style>
</head>
<body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
<symbol id="i-copy" viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11"/><path d="M5 15V5h10"/></symbol>
<symbol id="i-down" viewBox="0 0 24 24"><path d="M12 3v13M6 10l6 6 6-6M4 21h16"/></symbol>
<symbol id="i-check" viewBox="0 0 24 24"><path d="M4 12.5l5 5L20 6.5"/></symbol>
<symbol id="i-music" viewBox="0 0 24 24"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></symbol>
</defs></svg>
<div class="wrap">
  <aside>
    <div>
      <div class="brand"><svg class="logo" viewBox="0 0 40 40" aria-hidden="true"><defs><linearGradient id="lg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffa08f"/><stop offset="1" stop-color="#ff4f72"/></linearGradient></defs><circle cx="20" cy="20" r="20" fill="url(#lg)"/><path d="M16.2 12.8v14.4l11.6-7.2z" fill="#220a0e" stroke="#220a0e" stroke-width="2.6" stroke-linejoin="round"/></svg><h1>Liste Çıkarıcı</h1></div>
      <p class="sub">YouTube Music listelerini çıkar, düzenle, MP3 olarak indir.</p>
    </div>
    <form id="f">
      <label for="urls">Liste bağlantıları (her satıra bir tane)</label>
      <textarea id="urls" placeholder="https://music.youtube.com/playlist?list=..." spellcheck="false"></textarea>
      <button class="go" id="go" type="submit">Listeleri getir</button>
    </form>
    <p id="msg" role="status"></p>
    <div class="hist" id="hist" hidden>
      <h3>Son kullanılanlar <button type="button" id="hclear">Temizle</button></h3>
      <div id="hlist"></div>
    </div>
  </aside>

  <main>
    <div class="empty-state" id="empty"><svg class="vinyl" viewBox="0 0 160 160" fill="none" stroke="currentColor" stroke-width="1.2" aria-hidden="true"><circle cx="80" cy="80" r="76"/><circle cx="80" cy="80" r="62" opacity=".7"/><circle cx="80" cy="80" r="48" opacity=".5"/><circle cx="80" cy="80" r="34" opacity=".35"/><circle cx="80" cy="80" r="10" fill="var(--accent)" stroke="none"/><path d="M14 80A66 66 0 0 1 80 14" stroke="var(--accent)" stroke-width="2.6" stroke-linecap="round"/></svg><b>Henüz liste yok</b>Soldaki kutuya bir veya birkaç bağlantı yapıştırıp “Listeleri getir”e bas. Birden fazla liste tek listede birleşir.</div>

    <section id="result" hidden>
      <div class="top">
        <div class="cover" id="cover"></div>
        <div><h2 id="ptitle"></h2><p id="pmeta"></p></div>
      </div>
      <div class="stats" id="stats"></div>
      <div class="spec" id="spec"><div class="bar" id="bar"></div><div class="leg" id="leg"></div></div>

      <div class="toolbar">
        <div class="tools">
          <input type="search" id="q" placeholder="Şarkı, sanatçı veya albüm ara ( / )" aria-label="Ara">
          <select id="sort" aria-label="Sırala">
            <option value="orig">Sıra: listedeki</option>
            <option value="title">Şarkı adı A-Z</option>
            <option value="artist">Sanatçı A-Z</option>
            <option value="long">En uzun önce</option>
            <option value="short">En kısa önce</option>
          </select>
          <select id="fmt" aria-label="Dışa aktarma biçimi">
            <option value="a">Sanatçı - Şarkı</option>
            <option value="b">Şarkı - Sanatçı</option>
            <option value="c">Sadece şarkı adı</option>
          </select>
        </div>
        <div class="opts">
          <label><input type="checkbox" id="num" checked> Numaralandır</label>
          <label><input type="checkbox" id="hidedup"> Tekrar edenleri gizle</label>
        </div>
        <div class="acts">
          <button class="sec dl" id="download_mp3" type="button"><svg class="ic" aria-hidden="true"><use href="#i-music"/></svg><span class="lbl">MP3 İndir</span></button>
          <button class="sec" id="copy" type="button"><svg class="ic" aria-hidden="true"><use href="#i-copy"/></svg><span class="lbl">Kopyala</span></button>
          <button class="sec" id="txt" type="button"><svg class="ic" aria-hidden="true"><use href="#i-down"/></svg>TXT</button>
          <button class="sec" id="csv" type="button"><svg class="ic" aria-hidden="true"><use href="#i-down"/></svg>CSV</button>
          <button class="sec" id="json" type="button"><svg class="ic" aria-hidden="true"><use href="#i-down"/></svg>JSON</button>
          <span class="cnt" id="cnt"></span>
        </div>
      </div>
      <ol id="list"></ol>
    </section>
  </main>
</div>

<script>
const $ = id => document.getElementById(id);
let lists = [], all = [], sel = new Set(), shown = [], indiriyor = false;

const dur = s => { const h = Math.floor(s/3600), m = Math.round((s%3600)/60); return h ? h + " sa " + m + " dk" : m + " dk"; };
const tr = s => (s || "").toLocaleLowerCase("tr");
const IC = n => '<svg class="ic" aria-hidden="true"><use href="#i-' + n + '"/></svg>';

/* geçmiş */
const HK = "ytm_gecmis";
const hget = () => { try { return JSON.parse(localStorage.getItem(HK)) || []; } catch { return []; } };
const hset = v => { try { localStorage.setItem(HK, JSON.stringify(v)); } catch {} };
function hrender(){
  const h = hget(); $("hist").hidden = !h.length;
  $("hlist").replaceChildren(...h.map(x => {
    const b = document.createElement("button"); b.type = "button"; b.className = "h";
    b.textContent = x.title; const s = document.createElement("small"); s.textContent = x.n + " şarkı"; b.append(s);
    b.onclick = () => { const cur = $("urls").value.trim(); $("urls").value = cur ? cur + "\n" + x.url : x.url; };
    return b;
  }));
}
$("hclear").onclick = () => { hset([]); hrender(); };

/* veri işleme */
function build(){
  all = []; const seen = new Set();
  lists.forEach((L, li) => L.tracks.forEach((t, i) => {
    const k = tr(t.artists + "|" + t.title);
    all.push({...t, uid: li + "-" + i, pos: all.length, list: L.title, dup: seen.has(k)});
    seen.add(k);
  }));
  sel = new Set();
}
function view(){
  const q = tr($("q").value.trim()), hide = $("hidedup").checked;
  let v = all.filter(t => (!q || tr(t.title + " " + t.artists + " " + t.album).includes(q)) && !(hide && t.dup));
  const s = $("sort").value, c = (a, b) => a.localeCompare(b, "tr");
  if (s === "title") v.sort((a, b) => c(a.title, b.title));
  else if (s === "artist") v.sort((a, b) => c(a.artists, b.artists) || c(a.title, b.title));
  else if (s === "long") v.sort((a, b) => b.seconds - a.seconds);
  else if (s === "short") v.sort((a, b) => a.seconds - b.seconds);
  return v;
}
function exportItems(){ const v = view(); return sel.size ? v.filter(t => sel.has(t.uid)) : v; }
function line(t, i){
  const a = t.artists || "Bilinmeyen sanatçı", f = $("fmt").value;
  const base = f === "a" ? a + " - " + t.title : f === "b" ? t.title + " - " + a : t.title;
  return ($("num").checked ? (i + 1) + ". " : "") + base;
}
const exportText = () => exportItems().map(line).join("\n");

/* sayaç + indirme butonu etiketi */
function updCnt(){
  $("cnt").textContent = shown.length + " şarkı" + (sel.size ? " • " + sel.size + " seçili" : "");
  const n = sel.size || shown.length;
  $("download_mp3").querySelector(".lbl").textContent = sel.size ? "Seçilenleri indir (" + n + ")" : "Hepsini indir (" + n + ")";
}

/* çizim */
function stats(){
  const secs = all.reduce((a, t) => a + t.seconds, 0);
  const artists = new Map();
  all.forEach(t => t.artist_list.forEach(a => artists.set(a, (artists.get(a) || 0) + 1)));
  const items = [[all.length, "şarkı"], [dur(secs), "toplam süre"], [artists.size, "farklı sanatçı"], [all.filter(t => t.dup).length, "tekrar eden"]];
  $("stats").replaceChildren(...items.map(([b, s]) => { const d = document.createElement("div"); d.className = "stat";
    const x = document.createElement("b"); x.textContent = b; const y = document.createElement("span"); y.textContent = s; d.append(x, y); return d; }));
  const top = [...artists].sort((a, b) => b[1] - a[1]).slice(0, 6);
  const sum = [...artists.values()].reduce((a, b) => a + b, 0), topSum = top.reduce((a, b) => a + b[1], 0);
  const parts = top.map(([n, c], i) => ({n, c, col: "hsl(" + (i * 57 + 8) + ",68%,56%)"}));
  if (sum > topSum) parts.push({n: "Diğerleri", c: sum - topSum, col: "var(--line)"});
  $("spec").hidden = !sum;
  $("bar").replaceChildren(...parts.map(p => { const i = document.createElement("i"); i.style.flex = p.c; i.style.background = p.col; i.title = p.n + ": " + p.c; return i; }));
  $("leg").replaceChildren(...parts.map(p => { const s = document.createElement("span"); s.style.setProperty("--c", p.col); s.textContent = p.n + " (" + p.c + ")"; return s; }));
}
function render(){
  shown = view();
  const ol = $("list"), fr = document.createDocumentFragment();
  updCnt();
  if (!shown.length){ const d = document.createElement("div"); d.className = "none"; d.textContent = "Bu filtreyle eşleşen şarkı yok."; ol.replaceChildren(d); return; }
  const head = document.createElement("li"); head.className = "hd";
  const ha = document.createElement("input"); ha.type = "checkbox"; ha.title = "Görünenlerin tümünü seç"; ha.setAttribute("aria-label", "Tümünü seç");
  ha.checked = shown.every(t => sel.has(t.uid));
  ha.onchange = () => { shown.forEach(t => ha.checked ? sel.add(t.uid) : sel.delete(t.uid)); render(); };
  const S = $("sort").value, setSort = v => { $("sort").value = v; render(); };
  const hc = (txt, on, fn) => { const c = document.createElement(fn ? "button" : "div"); if (fn) c.type = "button";
    c.className = "hc" + (on ? " on" : ""); c.textContent = txt; if (fn) c.onclick = fn; return c; };
  const hAlbum = hc("Albüm", false, null); hAlbum.classList.add("al");
  head.append(ha,
    hc("#", false, () => setSort("orig")),
    document.createElement("div"),
    hc(S === "artist" ? "Sanatçı ↓" : S === "title" ? "Şarkı ↓" : "Şarkı", S === "title" || S === "artist",
       () => setSort(S === "title" ? "artist" : S === "artist" ? "orig" : "title")),
    hAlbum,
    hc(S === "long" ? "Süre ↓" : S === "short" ? "Süre ↑" : "Süre", S === "long" || S === "short",
       () => setSort(S === "long" ? "short" : S === "short" ? "orig" : "long")),
    document.createElement("div"));
  fr.append(head);
  shown.forEach((t, i) => {
    const li = document.createElement("li"); if (!t.ok) li.className = "off";
    const cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = sel.has(t.uid); cb.setAttribute("aria-label", "Seç: " + t.title);
    cb.onchange = () => { cb.checked ? sel.add(t.uid) : sel.delete(t.uid); updCnt(); };
    const n = document.createElement("div"); n.className = "n"; n.textContent = i + 1;
    const art = document.createElement("div"); art.className = "art"; if (t.thumb) art.style.backgroundImage = "url('" + t.thumb + "')";
    const box = document.createElement("div"); box.className = "t";
    const a = document.createElement(t.url ? "a" : "div"); a.textContent = t.title;
    if (t.url){ a.href = t.url; a.target = "_blank"; a.rel = "noopener"; }
    if (t.dup){ const g = document.createElement("span"); g.className = "tag"; g.textContent = "tekrar"; a.append(g); }
    if (!t.ok){ const g = document.createElement("span"); g.className = "tag"; g.textContent = "kullanılamıyor"; a.append(g); }
    const s = document.createElement("span"); s.textContent = (t.artists || "Bilinmeyen sanatçı") + (lists.length > 1 ? " • " + t.list : "");
    box.append(a, s);
    const al = document.createElement("div"); al.textContent = t.album; al.className = "al";
    const d = document.createElement("div"); d.className = "d"; d.textContent = t.duration;

    const actionsCell = document.createElement("div"); actionsCell.className = "actions-cell";

    const dlBtn = document.createElement("button"); dlBtn.type = "button"; dlBtn.className = "dl-btn"; dlBtn.innerHTML = IC("music"); dlBtn.title = "Bu şarkıyı MP3 indir"; dlBtn.setAttribute("aria-label", "İndir: " + t.title);
    dlBtn.onclick = () => startDownload([t.url], t.title);

    const cp = document.createElement("button"); cp.type = "button"; cp.className = "cp"; cp.innerHTML = IC("copy"); cp.title = "Bu satırı kopyala"; cp.setAttribute("aria-label", "Kopyala: " + t.title);
    cp.onclick = async () => { try { await navigator.clipboard.writeText(line(t, 0).replace(/^1\. /, "")); cp.innerHTML = IC("check"); } catch { cp.textContent = "!"; } setTimeout(() => cp.innerHTML = IC("copy"), 1200); };

    actionsCell.append(dlBtn, cp);
    li.append(cb, n, art, box, al, d, actionsCell); fr.append(li);
  });
  ol.replaceChildren(fr);
}
function skeleton(){
  $("empty").hidden = true; $("result").hidden = false;
  $("ptitle").textContent = "Yükleniyor…"; $("pmeta").textContent = "Büyük listelerde bu birkaç saniye sürebilir.";
  $("cover").style.backgroundImage = ""; $("stats").replaceChildren(); $("spec").hidden = true;
  $("list").replaceChildren(...Array.from({length:6}, () => { const d = document.createElement("div"); d.className = "sk"; return d; }));
}
function say(t, info, link){
  const m = $("msg"); m.textContent = t; m.className = info ? "info" : "";
  if (link){ const a = document.createElement("a"); a.href = link.href; a.textContent = link.label; m.append(a); }
}

/* getirme */
$("f").addEventListener("submit", async e => {
  e.preventDefault();
  const urls = [...new Set($("urls").value.split("\n").map(s => s.trim()).filter(Boolean))];
  if (!urls.length){ say("Önce en az bir liste bağlantısı yapıştır."); return; }
  $("go").disabled = true; say(""); skeleton();
  const ok = [], errs = [];
  for (let i = 0; i < urls.length; i++){
    $("go").textContent = urls.length > 1 ? "Getiriliyor " + (i + 1) + "/" + urls.length : "Getiriliyor…";
    try {
      const r = await fetch("/api/playlist?url=" + encodeURIComponent(urls[i])), j = await r.json();
      if (!r.ok) throw new Error(j.error || "Bilinmeyen hata");
      if (!ok.some(x => x.id === j.id)) ok.push({...j, url: urls[i]});
    } catch (err) { errs.push((urls.length > 1 ? (i + 1) + ". bağlantı: " : "") + err.message); }
  }
  $("go").disabled = false; $("go").textContent = "Listeleri getir";
  if (errs.length) say(errs.join("\n"));
  if (!ok.length){ $("result").hidden = true; $("empty").hidden = false; return; }
  lists = ok; build();
  const hist = hget().filter(h => !ok.some(o => o.url === h.url));
  hset([...ok.map(o => ({url: o.url, title: o.title, n: o.tracks.length})), ...hist].slice(0, 8)); hrender();
  $("q").value = ""; $("hidedup").checked = false;
  $("ptitle").textContent = ok.length > 1 ? ok.length + " liste birleştirildi" : ok[0].title;
  $("pmeta").textContent = ok.length > 1 ? ok.map(o => o.title).join(" • ") : [ok[0].author, ok[0].tracks.length + " şarkı"].filter(Boolean).join(" • ");
  $("cover").style.backgroundImage = ok[0].cover ? "url('" + ok[0].cover + "')" : "";
  document.body.style.setProperty("--cover", ok[0].cover ? "url('" + ok[0].cover + "')" : "none");
  stats(); render();
});

/* indirme: sunucu MP3'leri hazırlar, tarayıcı direkt indirir (çoklu ise tek ZIP) */
function tetikleIndir(href){
  const a = document.createElement("a");
  a.href = href; a.download = ""; a.style.display = "none";
  document.body.appendChild(a); a.click(); a.remove();
}
function bitti(){ indiriyor = false; $("download_mp3").disabled = false; }

async function startDownload(urls, name){
  urls = (urls || []).filter(Boolean);
  if (!urls.length) return;
  if (indiriyor){ say("Önceki indirme sürüyor, bitmesini bekle.", true); return; }
  indiriyor = true; $("download_mp3").disabled = true;
  say("İndirme başlatılıyor...", true);
  try {
    const r = await fetch("/api/download", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({urls: urls, name: name || (lists.length ? base() : "muzikler")})
    });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || "İndirme başlatılamadı");
    pollDownloadStatus(j.download_id);
  } catch(e) {
    bitti(); say("İndirme hatası: " + e.message);
  }
}

function pollDownloadStatus(did){
  const timer = setInterval(async () => {
    try {
      const r = await fetch("/api/download_status?id=" + did);
      const j = await r.json();
      if (j.status === "indirmada" || j.status === "baslatildi") {
        say("MP3'e çevriliyor " + (j.progress || "") + (j.percent ? " (%" + j.percent + ")" : "") + "… Lütfen bekle.", true);
      } else if (j.status === "tamamlandi") {
        clearInterval(timer); bitti();
        say(j.msg, true, {href: j.file_url, label: j.link_label});
        tetikleIndir(j.file_url);
      } else if (j.status === "hata") {
        clearInterval(timer); bitti(); say(j.msg || "Hata oluştu.");
      } else {
        clearInterval(timer); bitti(); say("İndirme bulunamadı.");
      }
    } catch(e) {
      clearInterval(timer); bitti(); say("Sunucuyla bağlantı koptu.");
    }
  }, 1000);
}

$("download_mp3").onclick = () => {
  const items = exportItems().map(t => t.url).filter(Boolean);
  if (!items.length) { say("İndirilecek şarkı bulunamadı."); return; }
  if (items.length > 30 && !confirm(items.length + " şarkı indirilecek, bu uzun sürebilir. Devam edilsin mi?")) return;
  startDownload(items);
};

/* araçlar */
["q", "sort", "hidedup"].forEach(id => $(id).addEventListener("input", () => all.length && render()));
["fmt", "num"].forEach(id => $(id).addEventListener("input", () => {}));
document.addEventListener("keydown", e => { if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)){ e.preventDefault(); $("q").focus(); } });

function download(name, text, type){
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["\ufeff" + text], {type: type + ";charset=utf-8"}));
  a.download = name; a.click(); URL.revokeObjectURL(a.href);
}
const base = () => (lists.length > 1 ? "birlesik-liste" : lists[0].title.replace(/[\\/:*?"<>|]+/g, "").trim() || "liste");
$("copy").onclick = async () => {
  if (!all.length) return; const b = $("copy").querySelector(".lbl"), old = b.textContent;
  try { await navigator.clipboard.writeText(exportText()); b.textContent = "Kopyalandı"; } catch { b.textContent = "Kopyalanamadı"; }
  setTimeout(() => b.textContent = old, 1500);
};
$("txt").onclick = () => all.length && download(base() + ".txt", exportText() + "\n", "text/plain");
$("json").onclick = () => all.length && download(base() + ".json", JSON.stringify(exportItems().map(({title, artists, album, duration, url}) => ({title, artists, album, duration, url})), null, 2), "application/json");
$("csv").onclick = () => {
  if (!all.length) return;
  const q = v => '"' + String(v ?? "").replace(/"/g, '""') + '"';
  const rows = exportItems().map((t, i) => [i + 1, t.artists, t.title, t.album, t.duration, t.url].map(q).join(","));
  download(base() + ".csv", ["Sıra,Sanatçı,Şarkı,Albüm,Süre,Bağlantı", ...rows].join("\n") + "\n", "text/csv");
};

hrender();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sunucu = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    adres = f"http://127.0.0.1:{sunucu.server_address[1]}"
    print("\nYouTube Music Liste Çıkarıcı & MP3 İndirici (Güncel)")
    print(f"🎵 Arayüz açılıyor: {adres}")
    print("Kapatmak için bu pencerede CTRL+C'ye bas.\n")
    threading.Timer(0.6, lambda: webbrowser.open(adres)).start()
    try:
        sunucu.serve_forever()
    except KeyboardInterrupt:
        print("\nKapatıldı.")
    finally:
        shutil.rmtree(GECICI_KOK, ignore_errors=True)
