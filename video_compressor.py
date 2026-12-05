#!/usr/bin/env python3
"""
Cross-platform batch video archive compressor (~75% size reduction profile).
Requires FFmpeg and FFprobe installed and available on PATH.
Targets ~75% savings (output ~25% of original size) via higher CRF,
more aggressive resolution scaling, and optional target-size enforcement.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi", ".m4v", ".mts", ".m2ts",
    ".mpg", ".mpeg", ".webm", ".wmv", ".flv", ".3gp"
}


def run(command: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True)


def require_tools() -> None:
    missing = [name for name in ("ffmpeg", "ffprobe") if shutil.which(name) is None]
    if missing:
        raise RuntimeError(
            "Eksik araç(lar): " + ", ".join(missing) +
            ". FFmpeg'i kurup ffmpeg ve ffprobe komutlarının PATH içinde olduğundan emin olun."
        )


def probe(path: Path) -> dict:
    cmd = [
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_type,width,height",
        "-of", "json", str(path)
    ]
    result = run(cmd)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "ffprobe dosyayı okuyamadı.")
    data = json.loads(result.stdout)
    duration = float(data.get("format", {}).get("duration") or 0)
    size = int(data.get("format", {}).get("size") or path.stat().st_size)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not video or not duration:
        raise RuntimeError("Video akışı veya süre bilgisi bulunamadı.")
    return {
        "duration": duration,
        "size": size,
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
    }


def even(value: int) -> int:
    return max(2, value - (value % 2))


def choose_scale(info: dict, max_long_side: int) -> tuple[int, int] | None:
    """
    %75 tasarruf için daha agresif çözünürlük politikası:
    - Uzun kenar max_long_side (varsayılan 1920 / 1080p) üzerindeyse küçültür.
    - 1080p (1920) ve yüksek bit hızı (> 6 GB/saat) varsa 720p (1280) bandına iner.
    """
    w, h = info["width"], info["height"]
    if not w or not h:
        return None

    gb_per_hour = (info["size"] / (1024 ** 3)) / max(info["duration"] / 3600, 1 / 3600)
    long_side = max(w, h)

    target_long: int | None = None
    if long_side > max_long_side:
        target_long = max_long_side
    elif long_side >= 1920 and gb_per_hour >= 6.0 and max_long_side >= 1280:
        target_long = 1280

    if target_long is None or target_long >= long_side:
        return None

    scale = target_long / long_side
    return even(round(w * scale)), even(round(h * scale))


def scale_down(dims: tuple[int, int] | None, orig_w: int, orig_h: int, factor: float) -> tuple[int, int]:
    w, h = dims if dims else (orig_w, orig_h)
    return even(round(w * factor)), even(round(h * factor))


def human_size(n: int) -> str:
    value = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.2f} {unit}"
        value /= 1024
    return f"{value:.2f} TB"


def build_ffmpeg_cmd(
    source: Path,
    temp_path: Path,
    crf: int,
    preset: str,
    audio_bitrate: str,
    scale: tuple[int, int] | None,
    max_video_kbps: int | None,
) -> list[str]:
    cmd = [
        "ffmpeg", "-hide_banner", "-y", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0",
        "-c:v", "libx265", "-preset", preset, "-crf", str(crf),
        "-tag:v", "hvc1", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", audio_bitrate,
        "-movflags", "+faststart",
    ]
    if max_video_kbps and max_video_kbps > 50:
        buf_kbps = max_video_kbps * 2
        cmd += ["-maxrate", f"{max_video_kbps}k", "-bufsize", f"{buf_kbps}k"]
    if scale:
        cmd += ["-vf", f"scale={scale[0]}:{scale[1]}:flags=lanczos"]
    cmd += [str(temp_path)]
    return cmd


def compress(
    source: Path,
    destination: Path,
    crf: int,
    preset: str,
    target_saving: float,
    max_long_side: int,
    audio_bitrate: str,
    enforce_target: bool,
    dry_run: bool,
) -> tuple[bool, str]:
    info = probe(source)
    source_size = source.stat().st_size
    target_ratio = max(0.05, min(0.95, 1.0 - target_saving))
    target_bytes = int(source_size * target_ratio)

    # Hedef boyuta ulaşmak için tahmini toplam bit hızı (kbps)
    duration_sec = max(info["duration"], 1.0)
    total_target_kbps = int((target_bytes * 8) / duration_sec / 1000)
    audio_kbps = int("".join(ch for ch in audio_bitrate if ch.isdigit()) or "96")
    max_video_kbps = max(120, total_target_kbps - audio_kbps)

    scale = choose_scale(info, max_long_side)

    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        return False, f"Atlandı (çıktı zaten var): {destination.name}"

    scale_label = f"{scale[0]}x{scale[1]}" if scale else "orijinal çözünürlük"
    gbph = (source_size / (1024 ** 3)) / max(info["duration"] / 3600, 1 / 3600)
    print(f"\nKaynak: {source}")
    print(
        f"Boyut: {human_size(source_size)} | Hedef (~%{target_saving*100:.0f} tasarruf): "
        f"{human_size(target_bytes)} | Süre: {info['duration']/60:.1f} dk"
    )
    print(
        f"Çözünürlük: {info['width']}x{info['height']} | {gbph:.2f} GB/saat | "
        f"HEDEF: H.265 / CRF {crf} / {scale_label} / ses {audio_bitrate}"
    )

    if dry_run:
        return True, "Deneme modu: dosya dönüştürülmedi."

    with tempfile.NamedTemporaryFile(
        prefix=destination.stem + "_", suffix=".tmp.mp4",
        dir=destination.parent, delete=False
    ) as temp:
        temp_path = Path(temp.name)

    try:
        current_crf = crf
        current_scale = scale
        current_max_v = max_video_kbps

        # İlk deneme + isteğe bağlı hedef boyuta inmek için tek ek sıkı geçiş
        attempts = 2 if enforce_target else 1
        for attempt in range(attempts):
            cmd = build_ffmpeg_cmd(
                source=source,
                temp_path=temp_path,
                crf=current_crf,
                preset=preset,
                audio_bitrate=audio_bitrate,
                scale=current_scale,
                max_video_kbps=current_max_v,
            )
            result = run(cmd)
            if result.returncode != 0:
                message = result.stderr[-1800:].strip()
                return False, "FFmpeg hatası:\n" + message

            out_info = probe(temp_path)
            if out_info["size"] <= 0:
                return False, "Doğrulama başarısız: çıktı dosyası boş."

            if not enforce_target or out_info["size"] <= target_bytes or attempt == attempts - 1:
                break

            # Hedef boyuttan büyük kaldıysa: CRF artır, çözünürlüğü %75'e çek ve bit hızını sıkılaştır
            ratio_over = out_info["size"] / max(target_bytes, 1)
            current_crf = min(36, current_crf + max(2, math.ceil(math.log2(ratio_over) * 3)))
            current_scale = scale_down(current_scale, info["width"], info["height"], 0.75)
            current_max_v = max(100, int(current_max_v / (ratio_over * 1.1)))

        temp_path.replace(destination)
        out_size = destination.stat().st_size
        delta = source_size - out_size
        pct = (delta / source_size) * 100
        if delta > 0:
            saving = f"{human_size(delta)} tasarruf (%{pct:.1f})"
        else:
            saving = f"çıktı {human_size(abs(delta))} daha büyük"
        status = "hedef tutturuldu" if out_size <= target_bytes else "hedefin üzerinde kaldı"
        return True, f"Tamamlandı: {human_size(out_size)} | {saving} [{status}]"
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Windows/macOS için ~%75 tasarruf hedefli toplu H.265 video sıkıştırıcısı."
    )
    parser.add_argument("source", type=Path, help="Video dosyası veya taranacak klasör")
    parser.add_argument("-o", "--output", type=Path, default=None,
                        help="Çıktı klasörü (varsayılan: kaynak yanında compressed)")
    parser.add_argument("--target-saving", type=float, default=0.75,
                        help="Hedef tasarruf oranı, örn. 0.75 = %75 küçülme (varsayılan 0.75)")
    parser.add_argument("--crf", type=int, default=28, choices=range(18, 37),
                        help="18-36; yüksek değer daha küçük dosya (varsayılan 28)")
    parser.add_argument("--preset", default="medium",
                        choices=["ultrafast", "superfast", "veryfast", "faster", "fast",
                                 "medium", "slow", "slower"],
                        help="Kodlama hızı/etkinliği (varsayılan medium)")
    parser.add_argument("--max-long-side", type=int, default=1920,
                        help="En fazla uzun kenar piksel değeri, örn. 1920 (1080p) veya 1280 (720p)")
    parser.add_argument("--audio-bitrate", default="96k",
                        help="AAC ses bit hızı, örn. 64k, 96k, 128k (varsayılan 96k)")
    parser.add_argument("--enforce-target", action="store_true",
                        help="Hedef boyuta ulaşılmazsa çözünürlük ve CRF'yi daha da düşürerek 2. geçiş yapar")
    parser.add_argument("--dry-run", action="store_true",
                        help="Dosyaları dönüştürmeden uygulanacak ayarları göster")
    args = parser.parse_args()

    try:
        require_tools()
        source = args.source.expanduser().resolve()
        if not source.exists():
            raise RuntimeError(f"Kaynak bulunamadı: {source}")

        if source.is_file():
            files = [source]
            base = source.parent
        else:
            files = sorted(p for p in source.rglob("*")
                           if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS)
            base = source

        if not files:
            print("Desteklenen video bulunamadı.")
            return 0

        output_root = (args.output.expanduser().resolve() if args.output
                       else base / "compressed")
        print(f"{len(files)} video bulundu. Çıktı klasörü: {output_root}")
        print("Not: Orijinal dosyalar silinmez veya değiştirilmez.")

        completed = failed = skipped = 0
        for file in files:
            relative = file.relative_to(base) if file != base else Path(file.name)
            destination = (output_root / relative).with_suffix(".mp4")
            if destination.resolve() == file.resolve():
                destination = destination.with_name(destination.stem + "_compressed.mp4")
            try:
                ok, message = compress(
                    source=file,
                    destination=destination,
                    crf=args.crf,
                    preset=args.preset,
                    target_saving=args.target_saving,
                    max_long_side=args.max_long_side,
                    audio_bitrate=args.audio_bitrate,
                    enforce_target=args.enforce_target,
                    dry_run=args.dry_run,
                )
                print(message)
                if ok:
                    completed += 1
                elif message.startswith("Atlandı"):
                    skipped += 1
                else:
                    failed += 1
            except Exception as exc:
                failed += 1
                print(f"HATA: {file.name}: {exc}")

        print("\n--- ÖZET ---")
        print(f"İşlenen/deneme: {completed} | Atlanan: {skipped} | Hatalı: {failed}")
        print(f"Çıktı klasörü: {output_root}")
        return 1 if failed else 0
    except Exception as exc:
        print(f"HATA: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())