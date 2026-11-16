from pathlib import Path
from collections import Counter
import shutil
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
EVAL = ROOT / "evaluation_results"
PROCESSED = ROOT.parent / "processed"
OUT = EVAL / "misclassified_analysis"

TASKS = {
    "jenis_kerusakan": (EVAL / "jenis_kerusakan_predictions.csv", PROCESSED / "jenis_kerusakan"),
    "severity": (EVAL / "severity_predictions.csv", PROCESSED / "severity"),
}
MODES = {
    "original": ("prediction_original", "confidence_original", "correct_original"),
    "tta": ("prediction_tta", "confidence_tta", "correct_tta"),
}


def safe(value):
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in str(value))


def contact_sheet(records, path, title, limit=60):
    records = records[:limit]
    if not records:
        return
    w, h, text_h, cols = 220, 165, 76, 3
    rows = (len(records) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * w, rows * (h + text_h) + 40), "white")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("arial.ttf", 13)
    except OSError:
        font = ImageFont.load_default()
    draw.text((8, 10), title, fill="black", font=font)

    for i, r in enumerate(records):
        x, y = (i % cols) * w, 40 + (i // cols) * (h + text_h)
        try:
            with Image.open(r["image_path"]) as im:
                im = im.convert("RGB")
                im.thumbnail((w - 8, h - 8))
                sheet.paste(im, (x + (w-im.width)//2, y + (h-im.height)//2))
        except Exception:
            draw.text((x+5, y+5), "Gagal membuka gambar", fill="red", font=font)
        for j, line in enumerate([
            f"File: {r['filename']}",
            f"Actual: {r['actual']}",
            f"Prediksi: {r['prediction']}",
            f"Confidence: {r['confidence']:.4f}",
        ]):
            draw.text((x+5, y+h+j*17), line, fill="black", font=font)
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path, quality=90)


def analyze(task, prediction_file, dataset):
    print(f"\n=== {task} ===")
    manifest_file = dataset / "manifest.csv"
    for p in (prediction_file, manifest_file):
        if not p.is_file():
            raise FileNotFoundError(f"File tidak ditemukan: {p}")

    df = pd.read_csv(prediction_file)
    manifest = pd.read_csv(manifest_file)
    needed = {
        "filename", "file_asal", "actual", "prediction_original",
        "confidence_original", "correct_original", "prediction_tta",
        "confidence_tta", "correct_tta"
    }
    if not needed.issubset(df.columns):
        raise ValueError(f"Kolom prediksi kurang: {sorted(needed - set(df.columns))}")
    if not {"split", "kelas", "file_baru"}.issubset(manifest.columns):
        raise ValueError("Manifest harus memiliki kolom split, kelas, file_baru.")

    test = manifest[manifest["split"].astype(str).str.lower() == "test"]
    lookup = {
        (str(r.file_baru), str(r.kelas)): dataset / "test" / str(r.kelas) / str(r.file_baru)
        for r in test.itertuples(index=False)
    }
    df["filename"] = df["filename"].astype(str)
    df["actual"] = df["actual"].astype(str)
    df["image_path"] = df.apply(
        lambda r: str(lookup.get((r["filename"], r["actual"]), "")), axis=1
    )
    missing = [r["filename"] for _, r in df.iterrows()
               if not r["image_path"] or not Path(r["image_path"]).is_file()]
    if missing:
        raise FileNotFoundError(f"{len(missing)} gambar tidak ditemukan. Contoh: {missing[:10]}")

    task_out = OUT / task
    task_out.mkdir(parents=True, exist_ok=True)

    for mode, (pred_col, conf_col, correct_col) in MODES.items():
        wrong = df[~df[correct_col].astype(str).str.lower().isin(["true", "1"])].copy()
        mode_out = task_out / f"{mode}_errors"
        records = []
        for r in wrong.to_dict("records"):
            pred = str(r[pred_col])
            actual = str(r["actual"])
            src = Path(r["image_path"])
            dest_dir = mode_out / f"{safe(actual)}_to_{safe(pred)}"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / src.name
            if not dest.exists():
                shutil.copy2(src, dest)
            records.append({
                "filename": r["filename"], "file_asal": r["file_asal"],
                "actual": actual, "prediction": pred,
                "confidence": float(r[conf_col]), "image_path": str(src),
                "copied_image": str(dest),
            })

        pd.DataFrame(records).to_csv(
            task_out / f"{mode}_misclassified.csv", index=False, encoding="utf-8-sig"
        )
        contact_sheet(
            records, task_out / f"{mode}_contact_sheet.jpg",
            f"{task} | {mode.upper()} | {len(records)} kesalahan"
        )
        print(f"{mode.upper()}: {len(wrong)} salah dari {len(df)} gambar")

    def is_correct(value):
        return str(value).lower() in ("true", "1")

    def effect(r):
        a, b = is_correct(r["correct_original"]), is_correct(r["correct_tta"])
        if not a and b:
            return "diperbaiki_oleh_tta"
        if a and not b:
            return "menjadi_salah_oleh_tta"
        if not a and not b:
            return "tetap_salah"
        return "tetap_benar"

    comparison = df[[
        "filename", "file_asal", "actual", "image_path",
        "prediction_original", "confidence_original", "correct_original",
        "prediction_tta", "confidence_tta", "correct_tta"
    ]].copy()
    comparison["tta_effect"] = comparison.apply(effect, axis=1)
    comparison.to_csv(
        task_out / "original_vs_tta_comparison.csv", index=False, encoding="utf-8-sig"
    )
    print("Dampak TTA per gambar:")
    print(comparison["tta_effect"].value_counts().to_string())

    pairs = []
    for mode, (pred_col, _, correct_col) in MODES.items():
        wrong = df[~df[correct_col].astype(str).str.lower().isin(["true", "1"])]
        counts = Counter(zip(wrong["actual"].astype(str), wrong[pred_col].astype(str)))
        for (actual, pred), count in counts.most_common():
            pairs.append({"mode": mode, "actual": actual, "predicted_as": pred, "count": count})
    pd.DataFrame(pairs).to_csv(
        task_out / "confusion_pairs.csv", index=False, encoding="utf-8-sig"
    )
    print(f"Output: {task_out}")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for task, (predictions, dataset) in TASKS.items():
        analyze(task, predictions, dataset)
    print(f"\nSelesai. Seluruh hasil ada di: {OUT}")


if __name__ == "__main__":
    main()
