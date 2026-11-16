from pathlib import Path
import subprocess
import sys

folder = Path("frontend/foto sample").resolve()

images = sorted(
    [
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in {
            ".jpg", ".jpeg", ".png", ".webp"
        }
    ],
    key=lambda p: p.name
)

if not images:
    print("Tidak ada gambar yang ditemukan.")
    raise SystemExit(1)

print(f"Total gambar: {len(images)}")

for image in images:
    print("\n" + "=" * 70)
    print(f"Menguji gambar: {image.name}")
    print("=" * 70)

    result = subprocess.run(
        [
            sys.executable,
            "test_ml_inference.py",
            str(image),
        ],
        check=False,
    )

    if result.returncode != 0:
        print(f"Pengujian {image.name} gagal.")
