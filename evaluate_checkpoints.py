from pathlib import Path
import csv
import json

import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image
from torchvision import transforms
from transformers import Dinov2Model
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
)


# =========================================================
# 1. KONFIGURASI
# =========================================================

ROOT = Path(__file__).resolve().parent

# processed berada satu tingkat di atas folder repository SAVERA
PROCESSED_DIR = ROOT.parent / "processed"

MODEL_DIR = ROOT / "ml_models"
OUTPUT_DIR = ROOT / "evaluation_results"

DEVICE = torch.device("cpu")

MODEL_CONFIGS = {
    "jenis_kerusakan": {
        "checkpoint": (
            MODEL_DIR
            / "diagnocar_cv_DINOv2_seed42_jenis_kerusakan.pt"
        ),
        "dataset_dir": PROCESSED_DIR / "jenis_kerusakan",
        "classes": [
            "bumper_dent",
            "bumper_scratch",
            "door_dent",
            "door_scratch",
            "glass_shatter",
            "head_lamp",
            "tail_lamp",
            "unknown",
        ],
    },
    "severity": {
        "checkpoint": (
            MODEL_DIR
            / "diagnocar_cv_DINOv2_seed42_severity.pt"
        ),
        "dataset_dir": PROCESSED_DIR / "severity",
        "classes": [
            "01-minor",
            "02-moderate",
            "03-severe",
        ],
    },
}


# =========================================================
# 2. PREPROCESSING
# Harus konsisten dengan notebook training
# =========================================================

TRANSFORM = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(
        mean=(0.485, 0.456, 0.406),
        std=(0.229, 0.224, 0.225),
    ),
])


# =========================================================
# 3. ARSITEKTUR MODEL
# =========================================================

class DiagnoCarNet(nn.Module):

    def __init__(self, num_classes):
        super().__init__()

        self.backbone = Dinov2Model.from_pretrained(
            "facebook/dinov2-base"
        )

        self.head = nn.Sequential(
            nn.Linear(1536, 128),
            nn.ReLU(),
            nn.BatchNorm1d(128),
            nn.Dropout(0.5),
            nn.Linear(128, num_classes),
        )

    def forward(self, x):

        output = self.backbone(pixel_values=x)
        hidden = output.last_hidden_state

        features = torch.cat(
            [
                hidden[:, 0],
                hidden[:, 1:].mean(dim=1),
            ],
            dim=1,
        )

        return self.head(features)


# =========================================================
# 4. MEMUAT CHECKPOINT
# =========================================================

def load_model(model_name, config):

    checkpoint_path = config["checkpoint"]

    if not checkpoint_path.exists():
        raise FileNotFoundError(
            f"Checkpoint tidak ditemukan: {checkpoint_path}"
        )

    print(f"\nMemuat checkpoint: {model_name}")

    model = DiagnoCarNet(
        num_classes=len(config["classes"])
    )

    state_dict = torch.load(
        checkpoint_path,
        map_location="cpu",
        weights_only=True,
    )

    model.load_state_dict(
        state_dict,
        strict=True,
    )

    model.to(DEVICE)
    model.eval()

    print("Checkpoint berhasil dimuat.")
    return model


# =========================================================
# 5. MEMBACA MANIFEST TEST
# =========================================================

def load_test_manifest(dataset_dir, classes):

    manifest_path = dataset_dir / "manifest.csv"

    if not manifest_path.exists():
        raise FileNotFoundError(
            f"Manifest tidak ditemukan: {manifest_path}"
        )

    samples = []

    with open(
        manifest_path,
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as file:

        reader = csv.DictReader(file)

        required_columns = {
            "split",
            "kelas",
            "file_baru",
            "file_asal",
        }

        if not required_columns.issubset(reader.fieldnames or []):
            raise ValueError(
                f"Kolom manifest tidak lengkap: {reader.fieldnames}"
            )

        for row in reader:

            if row["split"].strip() != "test":
                continue

            label = row["kelas"].strip()
            filename = row["file_baru"].strip()

            if label not in classes:
                raise ValueError(
                    f"Label tidak dikenal dalam manifest: {label}"
                )

            image_path = (
                dataset_dir
                / "test"
                / label
                / filename
            )

            if not image_path.is_file():
                raise FileNotFoundError(
                    f"Gambar test tidak ditemukan: {image_path}"
                )

            samples.append({
                "label": label,
                "path": image_path,
                "file_asal": row["file_asal"],
            })

    if not samples:
        raise ValueError(
            f"Tidak ada sampel test pada {manifest_path}"
        )

    return samples


# =========================================================
# 6. MEMUAT GAMBAR
# =========================================================

def load_image(image_path):

    with Image.open(image_path) as image:
        image = image.convert("RGB")
        tensor = TRANSFORM(image).unsqueeze(0)

    return tensor.to(DEVICE)


# =========================================================
# 7. PREDIKSI TANPA TTA DAN DENGAN TTA
# =========================================================

@torch.inference_mode()
def predict_comparison(model, image_tensor):

    # Prediksi gambar asli
    logits_original = model(image_tensor)

    prob_original = F.softmax(
        logits_original.float(),
        dim=1,
    )

    # Prediksi gambar horizontal flip
    flipped_tensor = torch.flip(
        image_tensor,
        dims=[3],
    )

    logits_flipped = model(flipped_tensor)

    prob_flipped = F.softmax(
        logits_flipped.float(),
        dim=1,
    )

    # Rata-rata probabilitas
    prob_tta = (
        prob_original + prob_flipped
    ) / 2

    return (
        prob_original[0].cpu(),
        prob_tta[0].cpu(),
    )


# =========================================================
# 8. MENYIMPAN HASIL EVALUASI
# =========================================================

def save_csv(path, rows, fieldnames):

    with open(
        path,
        "w",
        encoding="utf-8-sig",
        newline="",
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames,
        )

        writer.writeheader()
        writer.writerows(rows)


def evaluate_method(
    model_name,
    method_name,
    y_true,
    y_pred,
    classes,
):

    accuracy = accuracy_score(
        y_true,
        y_pred,
    )

    report = classification_report(
        y_true,
        y_pred,
        labels=classes,
        target_names=classes,
        output_dict=True,
        zero_division=0,
    )

    matrix = confusion_matrix(
        y_true,
        y_pred,
        labels=classes,
    )

    metrics = {
        "model": model_name,
        "method": method_name,
        "total_test": len(y_true),
        "accuracy": accuracy,
        "macro_precision": report["macro avg"]["precision"],
        "macro_recall": report["macro avg"]["recall"],
        "macro_f1": report["macro avg"]["f1-score"],
        "weighted_precision": report["weighted avg"]["precision"],
        "weighted_recall": report["weighted avg"]["recall"],
        "weighted_f1": report["weighted avg"]["f1-score"],
        "per_class": {
            label: report[label]
            for label in classes
        },
    }

    # Simpan metrik dalam JSON
    json_path = (
        OUTPUT_DIR
        / f"{model_name}_{method_name}_metrics.json"
    )

    with open(
        json_path,
        "w",
        encoding="utf-8",
    ) as file:

        json.dump(
            metrics,
            file,
            indent=4,
            ensure_ascii=False,
        )

    # Simpan confusion matrix
    matrix_rows = []

    for index, label in enumerate(classes):

        row = {"Actual": label}

        for column_index, predicted_label in enumerate(classes):
            row[predicted_label] = int(
                matrix[index, column_index]
            )

        matrix_rows.append(row)

    matrix_path = (
        OUTPUT_DIR
        / f"{model_name}_{method_name}_confusion_matrix.csv"
    )

    save_csv(
        matrix_path,
        matrix_rows,
        ["Actual"] + classes,
    )

    # Simpan classification report
    report_path = (
        OUTPUT_DIR
        / f"{model_name}_{method_name}_classification_report.csv"
    )

    report_rows = []

    for label in classes:
        report_rows.append({
            "Class": label,
            "Precision": report[label]["precision"],
            "Recall": report[label]["recall"],
            "F1-score": report[label]["f1-score"],
            "Support": report[label]["support"],
        })

    save_csv(
        report_path,
        report_rows,
        [
            "Class",
            "Precision",
            "Recall",
            "F1-score",
            "Support",
        ],
    )

    return metrics


# =========================================================
# 9. MENJALANKAN EVALUASI SATU MODEL
# =========================================================

def evaluate_model(model_name, config):

    classes = config["classes"]

    print("\n" + "=" * 75)
    print(f"EVALUASI MODEL: {model_name}")
    print("=" * 75)

    # Validasi manifest dan gambar
    samples = load_test_manifest(
        config["dataset_dir"],
        classes,
    )

    print("Jumlah gambar test:", len(samples))

    # Muat model
    model = load_model(
        model_name,
        config,
    )

    y_true = []
    y_pred_original = []
    y_pred_tta = []

    prediction_rows = []

    # Prediksi semua gambar test
    for index, sample in enumerate(samples, start=1):

        image_path = sample["path"]
        true_label = sample["label"]

        try:
            image_tensor = load_image(image_path)

            prob_original, prob_tta = predict_comparison(
                model,
                image_tensor,
            )

            original_index = int(
                prob_original.argmax().item()
            )

            tta_index = int(
                prob_tta.argmax().item()
            )

            original_label = classes[original_index]
            tta_label = classes[tta_index]

            original_confidence = float(
                prob_original[original_index].item()
            )

            tta_confidence = float(
                prob_tta[tta_index].item()
            )

            y_true.append(true_label)
            y_pred_original.append(original_label)
            y_pred_tta.append(tta_label)

            prediction_rows.append({
                "filename": image_path.name,
                "file_asal": sample["file_asal"],
                "actual": true_label,
                "prediction_original": original_label,
                "confidence_original": round(
                    original_confidence, 6
                ),
                "correct_original": (
                    original_label == true_label
                ),
                "prediction_tta": tta_label,
                "confidence_tta": round(
                    tta_confidence, 6
                ),
                "correct_tta": (
                    tta_label == true_label
                ),
            })

            if index % 25 == 0 or index == len(samples):
                print(
                    f"Progress: {index}/{len(samples)}"
                )

        except Exception as exc:
            raise RuntimeError(
                f"Gagal memproses {image_path}: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

    # Simpan prediksi per gambar
    prediction_path = (
        OUTPUT_DIR
        / f"{model_name}_predictions.csv"
    )

    save_csv(
        prediction_path,
        prediction_rows,
        [
            "filename",
            "file_asal",
            "actual",
            "prediction_original",
            "confidence_original",
            "correct_original",
            "prediction_tta",
            "confidence_tta",
            "correct_tta",
        ],
    )

    # Hitung metrik kedua metode
    metrics_original = evaluate_method(
        model_name,
        "no_tta",
        y_true,
        y_pred_original,
        classes,
    )

    metrics_tta = evaluate_method(
        model_name,
        "tta",
        y_true,
        y_pred_tta,
        classes,
    )

    # Tampilkan ringkasan
    print("\nHASIL EVALUASI")
    print("-" * 75)

    print(
        f"{'Metrik':<25}"
        f"{'Tanpa TTA':>20}"
        f"{'Dengan TTA':>20}"
    )

    print("-" * 75)

    metric_pairs = [
        ("Accuracy", "accuracy"),
        ("Macro Precision", "macro_precision"),
        ("Macro Recall", "macro_recall"),
        ("Macro F1-score", "macro_f1"),
        ("Weighted Precision", "weighted_precision"),
        ("Weighted Recall", "weighted_recall"),
        ("Weighted F1-score", "weighted_f1"),
    ]

    for label, key in metric_pairs:

        value_original = metrics_original[key] * 100
        value_tta = metrics_tta[key] * 100

        print(
            f"{label:<25}"
            f"{value_original:>19.2f}%"
            f"{value_tta:>19.2f}%"
        )

    print("-" * 75)

    # Bersihkan model dari memori
    del model

    if DEVICE.type == "cuda":
        torch.cuda.empty_cache()

    return metrics_original, metrics_tta


# =========================================================
# 10. MAIN
# =========================================================

def main():

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    print("=" * 75)
    print("SAVERA - CHECKPOINT EVALUATION")
    print("=" * 75)

    print("PyTorch:", torch.__version__)
    print("Device:", DEVICE)
    print("Dataset:", PROCESSED_DIR)
    print("Output:", OUTPUT_DIR)

    if not PROCESSED_DIR.exists():
        raise FileNotFoundError(
            f"Folder dataset tidak ditemukan: {PROCESSED_DIR}"
        )

    all_results = []

    for model_name, config in MODEL_CONFIGS.items():

        original, tta = evaluate_model(
            model_name,
            config,
        )

        all_results.extend([
            original,
            tta,
        ])

    # Simpan ringkasan kedua model
    summary_rows = []

    for result in all_results:

        summary_rows.append({
            "Model": result["model"],
            "Method": result["method"],
            "Total_Test": result["total_test"],
            "Accuracy": result["accuracy"],
            "Macro_Precision": result["macro_precision"],
            "Macro_Recall": result["macro_recall"],
            "Macro_F1": result["macro_f1"],
            "Weighted_Precision": result["weighted_precision"],
            "Weighted_Recall": result["weighted_recall"],
            "Weighted_F1": result["weighted_f1"],
        })

    save_csv(
        OUTPUT_DIR / "evaluation_summary.csv",
        summary_rows,
        [
            "Model",
            "Method",
            "Total_Test",
            "Accuracy",
            "Macro_Precision",
            "Macro_Recall",
            "Macro_F1",
            "Weighted_Precision",
            "Weighted_Recall",
            "Weighted_F1",
        ],
    )

    print("\n" + "=" * 75)
    print("SEMUA EVALUASI SELESAI")
    print("=" * 75)

    print("Hasil tersimpan di:")
    print(OUTPUT_DIR)


if __name__ == "__main__":
    main()