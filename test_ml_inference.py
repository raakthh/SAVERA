from pathlib import Path
import sys

import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image
from torchvision import transforms
from transformers import Dinov2Model


ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / "ml_models"

CHECKPOINTS = {
    "jenis_kerusakan": (
        MODEL_DIR / "diagnocar_cv_DINOv2_seed42_jenis_kerusakan.pt",
        [
            "bumper_dent",
            "bumper_scratch",
            "door_dent",
            "door_scratch",
            "glass_shatter",
            "head_lamp",
            "tail_lamp",
            "unknown",
        ],
    ),
    "severity": (
        MODEL_DIR / "diagnocar_cv_DINOv2_seed42_severity.pt",
        ["01-minor", "02-moderate", "03-severe"],
    ),
}

DEVICE = torch.device("cpu")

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
            [hidden[:, 0], hidden[:, 1:].mean(dim=1)],
            dim=1,
        )

        return self.head(features)


def load_model(name, checkpoint_path, labels):
    if not checkpoint_path.exists():
        raise FileNotFoundError(
            f"Checkpoint tidak ditemukan: {checkpoint_path}"
        )

    print(f"\nMemuat model: {name}")
    print(f"Checkpoint: {checkpoint_path.name}")

    model = DiagnoCarNet(num_classes=len(labels))

    state_dict = torch.load(
        checkpoint_path,
        map_location="cpu",
        weights_only=True,
    )

    model.load_state_dict(state_dict, strict=True)
    model.to(DEVICE)
    model.eval()

    print("Checkpoint berhasil dimuat dengan strict=True.")
    return model


@torch.inference_mode()
def predict(model, image_path, labels):
    with Image.open(image_path) as image:
        image = image.convert("RGB")
        tensor = TRANSFORM(image).unsqueeze(0).to(DEVICE)

    logits = model(tensor)
    probabilities = F.softmax(logits, dim=1)[0]

    predicted_index = int(probabilities.argmax().item())

    print(f"\nGambar: {image_path.name}")
    print(f"Prediksi: {labels[predicted_index]}")
    print(
        f"Skor model: "
        f"{probabilities[predicted_index].item() * 100:.2f}%"
    )
    print("Rincian probabilitas:")

    ranking = sorted(
        zip(labels, probabilities.tolist()),
        key=lambda item: item[1],
        reverse=True,
    )

    for label, probability in ranking:
        print(f"  {label}: {probability * 100:.2f}%")


def main():
    if len(sys.argv) != 2:
        print(
            'Penggunaan: python test_ml_inference.py "path\\gambar.jpg"'
        )
        raise SystemExit(1)

    image_path = Path(sys.argv[1])

    if not image_path.is_absolute():
        image_path = (Path.cwd() / image_path).resolve()

    if not image_path.is_file():
        raise FileNotFoundError(
            f"Gambar tidak ditemukan: {image_path}"
        )

    print("PyTorch:", torch.__version__)
    print("Device:", DEVICE)
    print("File gambar:", image_path)

    for name, (checkpoint, labels) in CHECKPOINTS.items():
        model = load_model(name, checkpoint, labels)
        predict(model, image_path, labels)
        del model

    print("\nPengujian inferensi selesai.")


if __name__ == "__main__":
    main()
