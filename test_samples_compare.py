from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image
from torchvision import transforms
from transformers import Dinov2Model


ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / "ml_models"
IMAGE_DIR = ROOT / "frontend" / "foto sample"

DEVICE = torch.device("cpu")

MODEL_CONFIGS = {
    "jenis_kerusakan": {
        "checkpoint": MODEL_DIR / "diagnocar_cv_DINOv2_seed42_jenis_kerusakan.pt",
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
        "checkpoint": MODEL_DIR / "diagnocar_cv_DINOv2_seed42_severity.pt",
        "classes": [
            "01-minor",
            "02-moderate",
            "03-severe",
        ],
    },
}

TRANSFORM = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(
        mean=(0.485, 0.456, 0.406),
        std=(0.229, 0.224, 0.225),
    ),
])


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


def load_model(name, config):
    checkpoint = config["checkpoint"]

    if not checkpoint.exists():
        raise FileNotFoundError(
            f"Checkpoint tidak ditemukan: {checkpoint}"
        )

    print(f"\nMemuat model: {name}")

    model = DiagnoCarNet(
        num_classes=len(config["classes"])
    )

    state_dict = torch.load(
        checkpoint,
        map_location="cpu",
        weights_only=True,
    )

    model.load_state_dict(state_dict, strict=True)
    model.to(DEVICE)
    model.eval()

    print("Checkpoint berhasil dimuat.")
    return model


def load_image(image_path):
    with Image.open(image_path) as image:
        image = image.convert("RGB")
        tensor = TRANSFORM(image).unsqueeze(0)

    return tensor.to(DEVICE)


@torch.inference_mode()
def predict_comparison(model, image_tensor):
    # Prediksi gambar asli
    logits_original = model(image_tensor)
    prob_original = F.softmax(logits_original.float(), dim=1)

    # TTA: membalik gambar secara horizontal
    flipped_tensor = torch.flip(image_tensor, dims=[3])

    logits_flipped = model(flipped_tensor)
    prob_flipped = F.softmax(logits_flipped.float(), dim=1)

    # Sama dengan implementasi TTA pada notebook
    prob_tta = (prob_original + prob_flipped) / 2

    return prob_original[0], prob_tta[0]


def show_prediction(title, probabilities, classes):
    index = int(probabilities.argmax().item())
    confidence = probabilities[index].item() * 100

    print(f"  {title}")
    print(f"    Prediksi : {classes[index]}")
    print(f"    Skor     : {confidence:.2f}%")

    ranking = sorted(
        zip(classes, probabilities.tolist()),
        key=lambda item: item[1],
        reverse=True,
    )

    print("    Top 3:")
    for label, score in ranking[:3]:
        print(f"      {label}: {score * 100:.2f}%")

    return classes[index], confidence


def main():
    if not IMAGE_DIR.exists():
        raise FileNotFoundError(
            f"Folder gambar tidak ditemukan: {IMAGE_DIR}"
        )

    images = sorted(
        [
            path for path in IMAGE_DIR.iterdir()
            if path.is_file()
            and path.suffix.lower() in {
                ".jpg", ".jpeg", ".png", ".webp"
            }
        ],
        key=lambda path: path.name,
    )

    if not images:
        print("Tidak ada gambar untuk diuji.")
        return

    print("PyTorch:", torch.__version__)
    print("Device:", DEVICE)
    print("Jumlah gambar:", len(images))

    for model_name, config in MODEL_CONFIGS.items():
        model = load_model(model_name, config)
        classes = config["classes"]

        print("\n" + "=" * 75)
        print("HASIL MODEL:", model_name)
        print("=" * 75)

        for image_path in images:
            print(f"\nGambar: {image_path.name}")

            try:
                image_tensor = load_image(image_path)

                original, tta = predict_comparison(
                    model,
                    image_tensor,
                )

                result_original = show_prediction(
                    "Tanpa TTA",
                    original,
                    classes,
                )

                result_tta = show_prediction(
                    "Dengan TTA",
                    tta,
                    classes,
                )

                if result_original[0] == result_tta[0]:
                    print("  Perbandingan: Prediksi kelas tetap.")
                else:
                    print(
                        "  Perbandingan: Prediksi kelas berubah "
                        f"({result_original[0]} -> {result_tta[0]})."
                    )

            except Exception as exc:
                print(
                    f"  Gagal memproses gambar: "
                    f"{type(exc).__name__}: {exc}"
                )

        del model

    print("\n" + "=" * 75)
    print("PENGUJIAN SELESAI")
    print("=" * 75)


if __name__ == "__main__":
    main()
