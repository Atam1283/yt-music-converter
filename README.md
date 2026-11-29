# 🎵 YouTube Music Playlist Extractor & MP3 Downloader
# 🎵 YouTube Music Liste Çıkarıcı & MP3 İndirici

[🇬🇧 English](#-english) | [🇹🇷 Türkçe](#-türkçe)

---

## 🇬🇧 English

A lightweight, self-hosted web interface built with Python that extracts tracks from YouTube Music playlists, merges multiple playlists, displays detailed analytics, and downloads tracks as high-quality (320 kbps) MP3 files—individually or bundled into a single ZIP archive.

### ✨ Features
* **Playlist Extraction & Merging:** Fetch single or multiple public/unlisted YouTube Music playlists and combine them into one unified list.
* **MP3 Conversion (320 kbps):** Download individual songs or bulk-download selected/all tracks as a `.zip` file.
* **Analytics & Insights:** View total duration, unique artist count, duplicate detection, and top artist distribution.
* **Search, Filter & Sort:** Filter by track, artist, or album; hide duplicates; and sort by original order, title, artist, or duration.
* **Multiple Export Formats:** Copy formatted tracklists to clipboard or export as **TXT**, **CSV**, or **JSON**.
* **Zero-Config Web UI:** Runs locally via Python's built-in HTTP server and automatically opens in your default browser with Dark/Light mode support.

### 📋 Prerequisites
1. **Python 3.8+**
2. **FFmpeg & FFprobe** (Required for MP3 audio extraction)

### 🚀 Installation & Usage

1. **Clone the repository:**
   ```bash
   git clone [https://github.com/Atam1283/yt-music-converter.git](https://github.com/Atam1283/yt-music-converter.git)
   cd yt-music-converter
   ```

2. **Install Python dependencies:**
   ```bash
   pip install yt-dlp ytmusicapi
   ```

3. **Install FFmpeg:**
   * **Windows (via winget):**
     ```cmd
     winget install Gyan.FFmpeg
     ```
     *(Alternatively, place `ffmpeg.exe` and `ffprobe.exe` directly in the same folder as the `.py` script.)*
   * **macOS (via Homebrew):**
     ```bash
     brew install ffmpeg
     ```
   * **Linux (Ubuntu/Debian):**
     ```bash
     sudo apt update && sudo apt install ffmpeg
     ```

4. **Run the application:**
   ```bash
   python app.py
   ```
   *(Replace `app.py` with your actual `.py` filename if different.)*

   The web interface will automatically open in your browser. Paste one or more playlist URLs (one per line) and click **"Listeleri getir"**.

### ⚠️ Limitations
* **Private playlists**, **Liked Music (`LM`)**, and auto-generated **YouTube Mixes (`RD...`)** are not supported as they require user authentication or are dynamically generated. Set your playlist visibility to **Public** or **Unlisted**.

---

## 🇹🇷 Türkçe

YouTube Music çalma listelerindeki şarkıları çıkaran, birden fazla listeyi tek listede birleştiren, detaylı istatistikler sunan ve şarkıları tek tek veya toplu ZIP paketi halinde yüksek kaliteli (320 kbps) MP3 olarak indiren Python tabanlı yerel web arayüzü.

### ✨ Özellikler
* **Liste Çıkarma ve Birleştirme:** Tek bir listeyi veya birden fazla YouTube Music listesini çekip tek bir listede birleştirin.
* **MP3 İndirme (320 kbps):** Şarkıları tek tek indirin ya da seçtiğiniz/tüm şarkıları tek bir `.zip` arşivi halinde bilgisayarınıza kaydedin.
* **İstatistikler ve Analiz:** Toplam süre, farklı sanatçı sayısı, tekrar eden şarkı tespiti ve en çok yer alan sanatçı dağılımını görüntüleyin.
* **Arama, Filtreleme ve Sıralama:** Şarkı, sanatçı veya albüme göre arama yapın; tekrar edenleri gizleyin; listedeki sıraya, isme veya süreye göre sıralayın.
* **Farklı Dışa Aktarma Seçenekleri:** Listeyi panoya kopyalayın veya **TXT**, **CSV** ya da **JSON** formatında dışa aktarın.
* **Kurulumsuz Arayüz:** Harici bir web sunucusu gerektirmez; Python'ın yerleşik sunucusuyla çalışır ve sistem temanıza (Koyu/Açık mod) uyum sağlar.

### 📋 Gereksinimler
1. **Python 3.8 veya üzeri**
2. **FFmpeg & FFprobe** (Ses dosyalarını MP3'e dönüştürmek için gereklidir)

### 🚀 Kurulum ve Kullanım

1. **Depoyu klonlayın:**
   ```bash
   git clone [https://github.com/Atam1283/yt-music-converter.git](https://github.com/Atam1283/yt-music-converter.git)
   cd yt-music-converter
   ```

2. **Gerekli Python kütüphanelerini yükleyin:**
   ```bash
   pip install yt-dlp ytmusicapi
   ```

3. **FFmpeg kurulumunu yapın:**
   * **Windows (winget ile):**
     ```cmd
     winget install Gyan.FFmpeg
     ```
     *(Alternatif olarak `ffmpeg.exe` ve `ffprobe.exe` dosyalarını doğrudan `.py` dosyasının bulunduğu klasöre atabilirsiniz.)*
   * **macOS (Homebrew ile):**
     ```bash
     brew install ffmpeg
     ```
   * **Linux (Ubuntu/Debian):**
     ```bash
     sudo apt update && sudo apt install ffmpeg
     ```

4. **Programı çalıştırın:**
   ```bash
   python app.py
   ```
   *(Dosya adınız farklıysa `app.py` yerine kendi `.py` dosyanızın adını yazın.)*

   Arayüz varsayılan tarayıcınızda otomatik olarak açılacaktır. Sol taraftaki kutuya her satıra bir tane gelecek şekilde çalma listesi bağlantılarını yapıştırıp **"Listeleri getir"** butonuna tıklayın.

### ⚠️ Kısıtlamalar
* **Gizli (Private)** listeler, **Beğenilen Müzikler (`LM`)** listesi ve YouTube'un otomatik oluşturduğu **Karışımlar (`RD...`)** desteklenmez. Listelerinizi **Herkese Açık** veya **Liste Dışı** olarak ayarlamalısınız.

---

### ⚖️ Disclaimer / Yasal Uyarı
This tool is intended for personal and educational use only. Users are responsible for complying with YouTube's Terms of Service and local copyright laws.

Bu araç yalnızca kişisel ve eğitim amaçlı kullanım içindir. Kullanıcılar YouTube Hizmet Şartları'na ve yerel telif hakkı yasalarına uymaktan kendileri sorumludur.
