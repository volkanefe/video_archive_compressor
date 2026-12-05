# Toplu Video Arşiv Sıkıştırıcı (`video_compressor.py`)

`video_compressor.py`, video arşivlerinizi görsel kaliteyi mümkün olduğunca koruyarak **yaklaşık %75 dosya boyutu tasarrufu** (orijinal boyutun ~%25'ine indirme) hedefiyle toplu olarak sıkıştırmak için tasarlanmış, platform bağımsız (Windows, macOS, Linux) bir Python komut satırı aracıdır.

---

## 1. Öne Çıkan Özellikler

* **Yüksek Verimli Kodlama (H.265 / HEVC):** `libx265` video kodlayıcısını kullanır. Apple cihazları (iOS/macOS) ve modern tarayıcılarla tam uyumluluk için `hvc1` etiketi ve `yuv420p` piksel formatıyla çıktı üretir.
* **%75 Tasarruf Odaklı Varsayılanlar:** `CRF 28`, `96k` AAC ses bit hızı ve akıllı çözünürlük ölçeklendirme kurallarıyla agresif boyut küçültme sağlar.
* **Dinamik Bit Hızı Tavanı (`maxrate` & `bufsize`):** Hedeflenen tasarruf oranına göre video için izin verilen maksimum bit hızını ($\text{kbps}$) otomatik hesaplar.
* **İki Aşamalı Hedef Zorlama (`--enforce-target`):** İlk kodlama geçişinde hedeflenen boyuta ulaşılamazsa, sapma oranına göre `CRF` değerini artırıp çözünürlüğü `%75` oranında küçülterek ikinci bir sıkılaştırma geçişi uygular.
* **Güvenli Dosya İşleme:** Çıktıları önce geçici (`.tmp.mp4`) bir dosyaya yazar; işlem başarıyla bitip `ffprobe` ile doğrulandıktan sonra kalıcı dosya adına taşır. Orijinal dosyalarınız kesinlikle silinmez veya değiştirilmez.
* **Meta Veri ve Hızlı Akış:** Çekim tarihi gibi meta verileri (`-map_metadata 0`) korur ve internet/oynatıcı üzerinde hızlı açılış için `-movflags +faststart` ekler.

---

## 2. Gereksinimler ve Kurulum

### Sistem Gereksinimleri
* **Python:** 3.9 veya üzeri (yalnızca Python standart kütüphaneleri kullanılır, harici `pip` paketi gerekmez).
* **FFmpeg ve FFprobe:** Sisteminizde kurulu olmalı ve komut satırından (`PATH` üzerinden) doğrudan çalıştırılabilir olmalıdır.

### FFmpeg Kurulumu
* **Windows (Winget):**
  ```powershell
  winget install Gyan.FFmpeg
  ```
* **macOS (Homebrew):**
  ```bash
  brew install ffmpeg
  ```
* **Linux (Ubuntu / Debian):**
  ```bash
  sudo apt update && sudo apt install ffmpeg
  ```

Kurulumun başarılı olduğunu doğrulamak için terminalde `ffmpeg -version` ve `ffprobe -version` komutlarını test edebilirsiniz.

---

## 3. Kullanım Örnekleri

### Standart Kullanım (%75 Tasarruf Profili)
Belirtilen klasörü ve tüm alt klasörlerini tarar; sıkıştırılmış `.mp4` dosyalarını kaynak dizinin yanındaki `compressed` klasörüne kaydeder:
```bash
python3 video_compressor.py /videolar/arsiv
```

### Deneme Modu (`--dry-run`)
Herhangi bir dönüştürme yapmadan önce her video için hesaplanan hedef boyutu, çözünürlük değişikliğini ve uygulanacak ayarları önizlemek için:
```bash
python3 video_compressor.py /videolar/arsiv --dry-run
```

### Hedef Boyutu Zorunlu Tutma (`--enforce-target`)
İlk geçişte %75 tasarruf hedefine ulaşamayan videolarda otomatik ikinci geçiş yapılmasını sağlar:
```bash
python3 video_compressor.py /videolar/arsiv --enforce-target
```

### Özelleştirilmiş Parametrelerle Çalıştırma
```bash
python3 video_compressor.py /videolar/arsiv \
  -o /harici_disk/sikistirilmis \
  --target-saving 0.75 \
  --crf 27 \
  --preset slow \
  --max-long-side 1920 \
  --audio-bitrate 128k \
  --enforce-target
```

---

## 4. Komut Satırı Parametreleri

| Parametre | Varsayılan | Açıklama |
| :--- | :--- | :--- |
| `source` | *(Zorunlu)* | Sıkıştırılacak tek bir video dosyasının veya taranacak klasörün yolu. |
| `-o`, `--output` | `kaynak/compressed` | Sıkıştırılmış dosyaların kaydedileceği hedef dizin. |
| `--target-saving` | `0.75` | Hedef küçülme oranı (`0.75` = %75 tasarruf, yani orijinalin %25'i boyut). |
| `--crf` | `28` | Sabit Hız Faktörü (`18`–`36` arası). Değer arttıkça dosya boyutu küçülür. |
| `--preset` | `medium` | Kodlama hızı ve sıkıştırma verimliliği (`ultrafast` ... `slower`). |
| `--max-long-side` | `1920` | İzin verilen en büyük uzun kenar piksel değeri (`1920` = 1080p, `1280` = 720p). |
| `--audio-bitrate` | `96k` | AAC ses akışı bit hızı (örn. `64k`, `96k`, `128k`). |
| `--enforce-target` | `False` | Hedef boyuta ulaşılmazsa çözünürlük ve CRF'yi sıkılaştırıp 2. geçiş yapar. |
| `--dry-run` | `False` | Dosyaları dönüştürmeden uygulanacak analiz ve ayarları ekrana yazar. |

---

## 5. Kod Mimarisi ve Fonksiyonlar

Betikteki iş akışı aşağıdaki temel fonksiyonlar üzerinden yürütülür:

1. **`require_tools()`**
   `shutil.which` ile sistemde `ffmpeg` ve `ffprobe` yürütülebilir dosyalarının varlığını denetler; eksik varsa kurulum uyarısıyla işlemi durdurur.
2. **`probe(path)`**
   `ffprobe` aracını JSON formatında çalıştırarak videonun süresini (`duration`), dosya boyutunu (`size`), genişliğini (`width`) ve yüksekliğini (`height`) okur.
3. **`choose_scale(info, max_long_side)`**
   %75 tasarruf hedefine ulaşmak için akıllı çözünürlük ölçeklendirme kararı verir:
   * Videonun uzun kenarı `--max-long-side` (varsayılan `1920` px) üzerindeyse (örneğin 4K kayıtlar), en-boy oranını koruyarak `1920` piksele düşürür.
   * Video zaten 1080p (`1920` px) seviyesindeyse ancak veri yoğunluğu $6.0\text{ GB/saat}$ ve üzerindeyse, çözünürlüğü 720p (`1280` px) bandına çeker.
   * `even()` fonksiyonu ile genişlik ve yükseklik değerlerini `yuv420p` formatı için çift sayılara yuvarlar.
4. **`build_ffmpeg_cmd(...)`**
   `libx265`, `hvc1` etiketi, AAC ses bit hızı, hesaplanan maksimum video bit hızı (`-maxrate` / `-bufsize`) ve gerekiyorsa `lanczos` ölçekleme filtresiyle FFmpeg komutunu inşa eder.
5. **`compress(...)`**
   * Hedef dosya boyutunu ($\text{Kaynak Boyut} \times (1 - \text{Hedef Tasarruf})$) ve maksimum video bit hızını ($\text{kbps}$) hesaplar.
   * Hedef konumda aynı isimli bir dosya varsa işlemi atlar (kesintiye uğrayan toplu işlemlerde kaldığı yerden devam etmeyi sağlar).
   * `--enforce-target` seçiliyse ve ilk geçiş sonunda çıktı boyutu `target_bytes` değerini aşarsa, sapma oranına (`ratio_over`) göre daha yüksek bir `CRF`, `%75` oranında küçültülmüş yeni çözünürlük (`scale_down`) ve daha dar bir bit hızı tavanıyla ikinci geçişi gerçekleştirir.
   * Çıktıyı geçici dosyada doğruladıktan sonra nihai konuma taşır ve tasarruf yüzdesini raporlar.
6. **`main()`**
   Argümanları işler, desteklenen video uzantılarını (`.mp4`, `.mov`, `.mkv`, `.avi`, `.m4v`, `.mts`, `.m2ts`, `.mpg`, `.mpeg`, `.webm`, `.wmv`, `.flv`, `.3gp`) özyinelemeli (`rglob`) olarak tarar, klasör yapısını koruyarak dönüştürme döngüsünü yönetir ve işlem özetini ekrana basar.
